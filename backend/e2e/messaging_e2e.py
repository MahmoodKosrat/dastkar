"""Stage 10.3 end to end: the messaging REST API over real HTTP, against a disposable server and database. Usage (from
backend/, with the same environment as `scripts/demo-env.sh server`): messaging_e2e.py <file containing the Super Admin password>

A Customer and an Artisan's shop talk (creation, idempotent sends and replays, recovery, unread counts, acknowledgements,
paging and polling, closing), a custom request is discussed without the shop learning who asked, staff and strangers are
refused, and the per-account limits answer 429 with Retry-After. Refuses anything but dastkar_demo_*."""

import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "dastkar.settings")
import django  # noqa: E402

django.setup()
from django.conf import settings  # noqa: E402
from django.db import connection  # noqa: E402

with connection.cursor() as cursor:
    cursor.execute("SELECT current_database()")
    assert cursor.fetchone()[0].startswith("dastkar_demo_"), "REFUSED: not a disposable database"

from PIL import Image  # noqa: E402

from artisans.models import Notification  # noqa: E402
from artisans.notices import MESSAGE_KINDS  # noqa: E402
from messaging.models import Conversation, Message  # noqa: E402

BASE = os.environ.get("E2E_BASE", "http://127.0.0.1:8001/api/")
PW = Path(sys.argv[1]).read_text()
STAMP = str(int(time.time()))[-8:]
REAL = [settings.BASE_DIR / "media", settings.BASE_DIR / "private_media"]
passed = failed = 0


def files(folder):
    return sorted(str(p) for p in Path(folder).rglob("*")) if Path(folder).is_dir() else []


real_before = [files(f) for f in REAL]


def call(method, path, body=None, token=None, key=None, raw=None, kind="application/json", full=False):
    headers = {"Content-Type": kind}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if key:
        headers["Idempotency-Key"] = key
    data = raw if raw is not None else None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + path, data, headers, method=method)) as r:
            text, status, head = r.read(), r.status, r.headers
    except urllib.error.HTTPError as e:
        text, status, head = e.read(), e.code, e.headers
    payload = json.loads(text) if text else {}
    return (status, payload, head) if full else (status, payload)


def check(name, got, want):
    global passed, failed
    good = got == want
    passed, failed = passed + good, failed + (not good)
    print(("PASS  " if good else "FAIL  ") + name + ("" if good else f": got {got!r}, wanted {want!r}"))


def k():
    return uuid.uuid4().hex


def login(email):
    return call("POST", "auth/login/", {"email": email, "password": PW})[1]["access"]


def register(tag, n):
    s, r = call("POST", "auth/register/", {"email": f"{tag}{STAMP}@example.test", "full_name": tag.title(), "phone_number": f"+9647{n}{STAMP}", "password": PW})
    assert s == 201, (s, r)
    return r["access"], r["user"]["id"]


def png():
    buf = io.BytesIO()
    Image.new("RGB", (96, 96), "teal").save(buf, "PNG")
    return b'--b\r\nContent-Disposition: form-data; name="image"; filename="a.png"\r\nContent-Type: image/png\r\n\r\n' + buf.getvalue() + b"\r\n--b--\r\n"


def code(r):
    e = r.get("error", {})
    return e.get("code"), e.get("codes", {})


root = login("root@example.test")
cats = call("GET", "catalog/categories/")[1]["results"]
craft = next(c for c in cats if c["name"] == "Handmade Crafts")
sub = next(s for s in call("GET", f"catalog/categories/{craft['id']}/")[1]["subcategories"] if s["name"] == "Pottery and ceramics")["id"]

# --- A shop with a published product, a Customer, a stranger
maker, maker_id = register("maker", 5)
call("POST", "artisans/application/", {}, maker)
call("PATCH", "artisans/application/", {"business_name": f"Clay {STAMP}", "description": "d", "operates_from": "home", "city": "Erbil", "district": "Ankawa",
     "public_phone": f"07505{STAMP[-6:]}", "accept_terms": True, "accept_public_phone": True, "specialties": [sub]}, maker)
app = call("POST", "artisans/application/submit/", {}, maker)[1]["id"]
call("POST", f"admin/artisans/applications/{app}/approve/", {"specialties": [{"subcategory": sub, "approved": True, "reason": ""}]}, root)
call("PATCH", "artisans/shop/", {"accepts_custom_orders": True}, maker)
slug = call("GET", "artisans/shop/", None, maker)[1]["slug"]
pid = call("POST", "artisans/products/", {"subcategory": sub, "title": "Plain bowl", "description": "d", "price_iqd": 9000, "stock_quantity": 3,
           "attributes": {"materials": "Clay"}}, maker)[1]["id"]
call("POST", f"artisans/products/{pid}/images/", token=maker, raw=png(), kind="multipart/form-data; boundary=b")
call("POST", f"artisans/products/{pid}/publish/", {}, maker)
buyer, buyer_id = register("buyer", 6)
stranger, _ = register("stranger", 8)
M, C = "messages/", "messages/conversations/"
START = {"kind": "shop", "shop": slug, "body": "Is the bowl food safe?"}

# --- Who may call
check("a guest is refused", [call("GET", f"{M}summary/")[0], call("GET", C)[0], call("POST", C, START)[0]], [401] * 3)
check("the Super Admin has no private messaging", [call("GET", f"{M}summary/", None, root)[0], call("GET", C, None, root)[0], call("POST", C, START, root, k())[0]], [403] * 3)
check("no key, no message", code(call("POST", C, START, buyer)[1])[1].get("idempotency_key"), ["invalid"])

# --- The Customer starts a conversation; a repeat is a replay
base = (Message.objects.count(), Notification.objects.filter(kind__in=MESSAGE_KINDS).count())
key1 = k()
s, d = call("POST", C, {**START, "product": pid}, buyer, key1)
ref = d["conversation"]["ref"]
check("a conversation is created with its first message", (s, d["message"]["seq"], d["message"]["prev_seq"], d["replayed"], d["conversation"]["writable"]), (201, 1, 0, False, True))
check("the product reference is shown", (d["message"]["reference"] or {}).get("title"), "Plain bowl")
s, d2 = call("POST", C, {**START, "product": pid}, buyer, key1)
check("the same key replays with 200", (s, d2["replayed"], d2["conversation"]["ref"]), (200, True, ref))
check("a different body with the key is a conflict", (call("POST", C, {**START, "body": "Another"}, buyer, key1)[0]), 409)
check("recovery finds the message", call("GET", f"{M}submissions/{key1}/", None, buyer)[1]["message"]["seq"], 1)
check("another account cannot recover it", [call("GET", f"{M}submissions/{key1}/", None, t)[0] for t in (maker, stranger)], [404, 404])
check("one message, one notice", (Message.objects.count() - base[0], Notification.objects.filter(kind__in=MESSAGE_KINDS).count() - base[1]), (1, 1))
check("a forged field is refused", code(call("POST", C, {**START, "sender": maker_id, "seq": 9}, buyer, k())[1])[1].get("sender"), ["unknown"])
check("a stranger sees a missing conversation", [call("GET", f"{C}{ref}/", None, stranger)[0], call("GET", f"{C}{ref}/messages/", None, stranger)[0]], [404, 404])
check("staff are refused on a real reference", call("GET", f"{C}{ref}/", None, root)[0], 403)

# --- The shop answers
check("the shop has one unread conversation", call("GET", f"{M}summary/", None, maker)[1], {"customer_unread_conversations": 0, "shop_unread_conversations": 1})
s, inbox = call("GET", f"{C}?audience=shop", None, maker)
row = inbox["results"][0]
check("the shop's inbox row", (s, row["ref"], row["unread_count"], row["counterpart"]["name"], row["last_from_me"]), (200, ref, 1, None, False))
check("the Customer's own audience is empty for the shop", call("GET", f"{C}?audience=customer", None, maker)[1]["results"], [])
check("polling does not read", call("GET", f"{C}{ref}/messages/?after=0", None, maker)[1]["state"]["read_seq"], 0)
check("acknowledging moves the shop's marker", call("POST", f"{C}{ref}/read/", {"through": 1}, maker)[1]["read_seq"], 1)
check("the shop's count drops", call("GET", f"{M}summary/", None, maker)[1]["shop_unread_conversations"], 0)
check("a future sequence is refused", code(call("POST", f"{C}{ref}/read/", {"through": 99}, maker)[1])[1].get("through"), ["invalid_cursor"])
s, d = call("POST", f"{C}{ref}/messages/", {"body": "Yes, it is."}, maker, k())
check("the shop sends", (s, d["message"]["seq"], d["message"]["prev_seq"], d["message"]["mine"]), (201, 2, 1, True))
check("the Customer has one unread conversation, still unread after sending", (call("GET", f"{M}summary/", None, buyer)[1]["customer_unread_conversations"],
      call("POST", f"{C}{ref}/messages/", {"body": "Thanks"}, buyer, k())[0], call("GET", f"{M}summary/", None, buyer)[1]["customer_unread_conversations"]), (1, 201, 1))

# --- Paging and polling
from accounts.models import User  # noqa: E402
from messaging import services as service  # noqa: E402

people = [User.objects.get(pk=maker_id), User.objects.get(pk=buyer_id)]
for n in range(40):  # the history is built through the service layer: 40 sends would meet the real 30-a-minute limit
    service.send(people[n % 2], ref, {"body": f"line {n}"}, k())
s, page = call("GET", f"{C}{ref}/messages/?limit=10", None, buyer)
seqs = [m["seq"] for m in page["results"]]
check("the latest page", (s, seqs, page["has_older"], page["has_newer"]), (200, list(range(34, 44)), True, False))
older = call("GET", f"{C}{ref}/messages/?limit=10&before={page['before']}", None, buyer)[1]
check("the page before it", ([m["seq"] for m in older["results"]], older["has_newer"]), (list(range(24, 34)), True))
call("POST", f"{C}{ref}/messages/", {"body": "arrives meanwhile"}, maker, k())
check("polling after the last seen", [m["seq"] for m in call("GET", f"{C}{ref}/messages/?after={page['after']}", None, buyer)[1]["results"]], [44])
check("incompatible and malformed cursors", [code(call("GET", f"{C}{ref}/messages/?before=1&after=1", None, buyer)[1])[1].get("after"), code(call("GET", f"{C}{ref}/messages/?before=x", None, buyer)[1])[1].get("before")], [["incompatible_cursor"], ["invalid_cursor"]])
s, first = call("GET", f"{C}?audience=customer&limit=1", None, buyer)
check("the inbox pages by an opaque cursor", (s, len(first["results"]), first["next"]), (200, 1, None))

# --- Closing
kept = k()
check("a send to replay after closing", call("POST", f"{C}{ref}/messages/", {"body": "before closing"}, buyer, kept)[0], 201)
check("the Customer closes", call("POST", f"{C}{ref}/close/", {}, buyer)[1]["closed_by_me"], True)
check("nobody can send now", [code(call("POST", f"{C}{ref}/messages/", {"body": "x"}, t, k())[1])[0] for t in (buyer, maker)], ["conversation_closed"] * 2)
check("a replay still works while closed", call("POST", f"{C}{ref}/messages/", {"body": "before closing"}, buyer, kept)[0], 200)
check("reopening restores sending", (call("POST", f"{C}{ref}/reopen/", {}, buyer)[1]["closed_by_me"], call("POST", f"{C}{ref}/messages/", {"body": "back"}, maker, k())[0]), (False, 201))

# --- A custom request: the shop never learns who asked
FORM = {"shop": slug, "subcategory": sub, "title": "A named bowl", "description": "Blue, with my name", "quantity": 2}
rid = call("POST", "custom/requests/", FORM, buyer)[1]["id"]
check("a draft has no conversation yet", call("POST", C, {"kind": "custom", "request": rid, "body": "x"}, buyer, k())[0], 404)
call("POST", f"custom/requests/{rid}/submit/", {}, buyer)
s, d = call("POST", C, {"kind": "custom", "request": rid, "body": "Can it be blue?"}, buyer, k())
assert "conversation" in d, (s, d)
cref = d["conversation"]["ref"]
check("a custom conversation starts", (s, d["conversation"]["kind"]), (201, "custom"))
pages = [call("GET", f"{C}{cref}/", None, maker)[1], call("GET", f"{C}{cref}/messages/", None, maker)[1], call("POST", f"{C}{cref}/messages/", {"body": "Yes"}, maker, k())[1],
         call("GET", f"{C}lookup/?request={rid}", None, maker)[1]]
shop_text = json.dumps(pages + [call("GET", f"{C}?audience=shop", None, maker)[1]])
check("the shop's view holds no identity", [t in shop_text for t in (f"buyer{STAMP}@", f"+9647{6}{STAMP}", "Buyer", '"customer_id"', '"sender"')], [False] * 5)
check("nothing links the request to the Customer's other conversation", [ref in json.dumps(p) or ref[:6] in json.dumps(p) for p in pages], [False] * 4)
check("the inbox lists both threads separately", sorted(r["kind"] for r in call("GET", f"{C}?audience=shop", None, maker)[1]["results"] if r["ref"] in (ref, cref)), ["custom", "shop"])
check("the request's number is the label", call("GET", f"{C}{cref}/", None, maker)[1]["counterpart"]["code"].startswith("CR-"), True)
check("lookup by request", call("GET", f"{C}lookup/?request={rid}", None, buyer)[1]["conversation"]["ref"], cref)
before = (Conversation.objects.count(), Message.objects.count(), Notification.objects.count())
check("lookup creates nothing", (call("GET", f"{C}lookup/?request={rid}", None, stranger)[1]["conversation"], call("GET", f"{C}lookup/?shop={slug}", None, stranger)[1]["conversation"],
      (Conversation.objects.count(), Message.objects.count(), Notification.objects.count())), (None, None, before))
check("a stranger cannot reach the custom conversation", call("GET", f"{C}{cref}/", None, stranger)[0], 404)

# --- Limits answer 429 with Retry-After (a fresh account, so nothing above is affected)
tight, _ = register("tight", 9)
key2 = k()
call("POST", C, START, tight, key2)
statuses = [call("POST", C, START, tight, key2)[0] for _ in range(10)]
s, body, head = call("POST", C, START, tight, key2, full=True)
check("creating is limited to ten an hour", (200 in statuses, s, code(body)[0], int(head["Retry-After"]) > 0), (True, 429, "throttled", True))
spent, _ = register("spent", 4)
statuses = [call("GET", f"{M}summary/", None, spent)[0] for _ in range(121)]
check("reading is limited to 120 a minute", (statuses.count(200), statuses[-1]), (120, 429))
check("another account is not affected", call("GET", f"{M}summary/", None, buyer)[0], 200)

check("nothing a read does changes a marker", (Conversation.objects.get(ref=ref).customer_read_seq, Conversation.objects.get(ref=ref).shop_read_seq), (0, 1))
check("the real media folders were not touched", [files(f) for f in REAL], real_before)
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
