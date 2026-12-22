"""Stage 10.5 end to end: the notification centre over real HTTP, against a disposable server and database. Usage
(from backend/, with the same environment as `scripts/demo-env.sh server`):
notifications_e2e.py <file containing the Super Admin password>

Real orders, a custom request, messages, application decisions and moderation produce the notices; then the two
audiences, targets, read state, counts against messaging's, legacy endpoints, role loss, restore, cursors and the
limit are checked. Refuses anything but dastkar_demo_*."""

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

BASE = os.environ.get("E2E_BASE", "http://127.0.0.1:8001/api/")
PW = Path(sys.argv[1]).read_text()
STAMP = str(int(time.time()))[-8:]
REAL = [settings.BASE_DIR / "media", settings.BASE_DIR / "private_media"]
KEYS = ["activity_at", "audience", "can_mark_read", "created_at", "id", "kind", "number", "read", "target"]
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


# Only the disposable server has this account with this password: checked before anything is written.
status, signed = call("POST", "auth/login/", {"email": "root@example.test", "password": PW})
if status != 200:
    sys.exit("REFUSED: the server on 8001 is not the disposable one")
root = signed["access"]


def register(tag, n):
    s, r = call("POST", "auth/register/", {"email": f"n{tag}{STAMP}@example.test", "full_name": f"{tag.title()} Person", "phone_number": f"+9647{n}{STAMP}", "password": PW})
    assert s == 201, (s, r)
    return r["access"], r["user"]["id"]


def png():
    buf = io.BytesIO()
    Image.new("RGB", (96, 96), "teal").save(buf, "PNG")
    return b'--b\r\nContent-Disposition: form-data; name="image"; filename="a.png"\r\nContent-Type: image/png\r\n\r\n' + buf.getvalue() + b"\r\n--b--\r\n"


def rows(token, side, query=""):
    s, r = call("GET", f"notifications/?audience={side}&limit=50{query}", None, token)
    assert s == 200, (s, r)
    return r["results"]


def kinds(token, side):
    return sorted(r["kind"] for r in rows(token, side))


def counts(token):
    return call("GET", "notifications/summary/", None, token)[1]


def agree(token, side):
    """Unread message notices in the centre = unread conversations in messaging = unread inbox rows."""
    centre = counts(token)[side]["unread_messages"]
    messaging = call("GET", "messages/summary/", None, token)[1][f"{side}_unread_conversations"]
    s, inbox = call("GET", f"messages/conversations/?audience={side}", None, token)
    return (centre, messaging, sum(r["unread"] for r in inbox["results"]) if s == 200 else 0)


cats = call("GET", "catalog/categories/")[1]["results"]
craft = next(c for c in cats if c["name"] == "Handmade Crafts")
sub = next(s for s in call("GET", f"catalog/categories/{craft['id']}/")[1]["subcategories"] if s["name"] == "Pottery and ceramics")["id"]

# --- A shop, a Customer, an applicant: every notice comes from a real action
maker, maker_id = register("maker", 5)
buyer, buyer_id = register("buyer", 6)
applicant, _ = register("applicant", 7)
FORM = {"description": "d", "operates_from": "home", "city": "Erbil", "district": "Ankawa", "accept_terms": True, "accept_public_phone": True, "specialties": [sub]}
for token, name, phone in ((maker, f"Clay {STAMP}", "05"), (applicant, f"Wood {STAMP}", "07")):
    call("POST", "artisans/application/", {}, token)
    call("PATCH", "artisans/application/", {**FORM, "business_name": name, "public_phone": f"075{phone}{STAMP[-6:]}"}, token)
    app = call("POST", "artisans/application/submit/", {}, token)[1]["id"]
    if token == maker:
        call("POST", f"admin/artisans/applications/{app}/approve/", {"specialties": [{"subcategory": sub, "approved": True, "reason": ""}]}, root)
    else:
        call("POST", f"admin/artisans/applications/{app}/request-changes/", {"message": "Please add a clearer picture"}, root)
call("PATCH", "artisans/shop/", {"accepts_custom_orders": True, "offers_pickup": True, "pickup_instructions": "Ring"}, maker)
slug = call("GET", "artisans/shop/", None, maker)[1]["slug"]
pid = call("POST", "artisans/products/", {"subcategory": sub, "title": "Plain bowl", "description": "d", "price_iqd": 9000, "stock_quantity": 5,
           "attributes": {"materials": "Clay"}}, maker)[1]["id"]
call("POST", f"artisans/products/{pid}/images/", token=maker, raw=png(), kind="multipart/form-data; boundary=b")
call("POST", f"artisans/products/{pid}/publish/", {}, maker)

call("POST", "cart/items/", {"product": pid, "quantity": 1}, buyer)
choice = {"fulfillment": "pickup", "address": None, "payment_method": "cod"}
quote = call("POST", "orders/preview/", choice, buyer)[1]
body = {**choice, "items": [{"product": i["product"], "quantity": i["quantity"], "unit_price_iqd": i["unit_price_iqd"]} for i in quote["items"]],
        "delivery_fee_iqd": quote["delivery_fee_iqd"], "total_iqd": quote["total_iqd"]}  # fmt: skip
order_key = k()
s, order = call("POST", "orders/", body, buyer, order_key)
check("an order is placed", s, 201)
before = Notification.objects.count()
call("POST", "orders/", body, buyer, order_key)
check("a replayed order writes no second notice", Notification.objects.count(), before)
call("POST", f"artisans/orders/{order['id']}/confirm/", {}, maker)
rid = call("POST", "custom/requests/", {"shop": slug, "subcategory": sub, "title": "A named bowl", "description": "With my name", "quantity": 1}, buyer)[1]["id"]
call("POST", f"custom/requests/{rid}/submit/", {}, buyer)
sent = call("POST", "messages/conversations/", {"kind": "shop", "shop": slug, "body": "private words one"}, buyer, k())[1]
ref = sent["conversation"]["ref"]
call("POST", f"messages/conversations/{ref}/messages/", {"body": "private words two"}, maker, k())
call("POST", f"admin/artisans/products/{pid}/remove/", {"reason": "A moderation reason"}, root)

# --- Who may call
N = "notifications/"
routes = [("GET", N), ("GET", f"{N}summary/"), ("POST", f"{N}read/"), ("POST", f"{N}1/read/")]
check("a guest is refused", [call(m, p, {"audience": "customer"} if m == "POST" else None)[0] for m, p in routes], [401] * 4)
check("the Super Admin has no notification centre", [call(m, p, {"audience": "customer"} if m == "POST" else None, root)[0] for m, p in routes], [403] * 4)

# --- The two audiences
check("the Customer's side", kinds(buyer, "customer"), ["message_new", "order_confirmed"])
check("the shop's side", kinds(maker, "shop"), ["application_approved", "product_removed", "shop_custom_new", "shop_message_new", "shop_order_placed"])
check("the two do not mix", (kinds(buyer, "shop"), kinds(maker, "customer")), ([], []))
check("an applicant sees the decision", kinds(applicant, "shop"), ["application_changes_requested"])
every = rows(buyer, "customer") + rows(maker, "shop") + rows(applicant, "shop")
check("an item holds only its allowlisted fields", sorted({tuple(sorted(r)) for r in every}), [tuple(KEYS)])
text = json.dumps(every)
check("no words, reasons or identities", [t in text for t in ("private words", "moderation reason", "clearer picture", f"nbuyer{STAMP}@", "Buyer Person", f"+9647{6}{STAMP}")], [False] * 6)
by_kind = {r["kind"]: r for r in every}
check("targets", [by_kind[x]["target"] for x in ("order_confirmed", "shop_order_placed", "shop_custom_new", "product_removed", "message_new", "shop_message_new", "application_approved")],
      [{"type": "order", "id": order["id"]}, {"type": "order", "id": order["id"]}, {"type": "custom_request", "id": rid}, {"type": "product", "id": pid},
       {"type": "conversation", "ref": ref}, {"type": "conversation", "ref": ref}, None])  # fmt: skip
check("order notices carry the number", by_kind["order_confirmed"]["number"], order["number"])

# --- Counts, read state and messaging
check("the Customer's counts", counts(buyer), {"customer": {"unread": 2, "unread_messages": 1}, "shop": {"unread": 0, "unread_messages": 0}})
check("centre, messaging and inbox agree", (agree(buyer, "customer"), agree(maker, "shop")), ((1, 1, 1), (1, 1, 1)))
legacy_before = {key: value for key, value in call("GET", "artisans/me/", None, maker)[1].items() if key.startswith("unread")}
rows(maker, "shop")
check("looking changes no legacy counter", {key: value for key, value in call("GET", "artisans/me/", None, maker)[1].items() if key.startswith("unread")}, legacy_before)
mine = by_kind["order_confirmed"]["id"]
check("another account's notice is not there", [call("POST", f"{N}{mine}/read/", None, t)[0] for t in (maker, applicant)], [404, 404])
s, item = call("POST", f"{N}{mine}/read/", None, buyer)
check("one notice is marked read", (s, item["read"]), (200, True))
message_id = by_kind["message_new"]["id"]
s, refused = call("POST", f"{N}{message_id}/read/", None, buyer)
check("a message notice cannot be marked", (s, refused["error"]["code"]), (409, "message_notice"))
s, after = call("POST", f"{N}read/", {"audience": "shop"}, maker)
check("mark all leaves the message notice", (s, after["shop"]), (200, {"unread": 1, "unread_messages": 1}))
check("and the conversation unread", agree(maker, "shop"), (1, 1, 1))
check("the legacy shop counters follow the shared rows", {key: value for key, value in call("GET", "artisans/me/", None, maker)[1].items() if key.startswith("unread")},
      {"unread_notifications": 0, "unread_order_notices": 0, "unread_shop_order_notices": 0, "unread_custom_notices": 0, "unread_shop_custom_notices": 0})
legacy = call("GET", "artisans/notifications/", None, maker)[1]
check("the legacy list is unchanged", (sorted(legacy[0]), any("message" in n["kind"] for n in legacy), [n["id"] for n in legacy] == sorted((n["id"] for n in legacy), reverse=True)),
      (["created_at", "id", "kind", "message", "read"], False, True))
call("POST", f"messages/conversations/{ref}/read/", {"through": 2}, buyer)
check("reading the conversation clears its notice", (agree(buyer, "customer"), rows(buyer, "customer")[0]["read"] if rows(buyer, "customer")[0]["kind"] == "message_new" else None),
      ((0, 0, 0), True))

# --- A former Artisan
check("the role is removed", call("PATCH", f"admin/users/{maker_id}/", {"is_artisan": False}, root)[0], 200)
check("decisions and moderation stay, the shop's work and messages go", kinds(maker, "shop"), ["application_approved", "product_removed"])
check("counts follow", (counts(maker)["shop"], agree(maker, "shop")), ({"unread": 0, "unread_messages": 0}, (0, 0, 0)))
check("the moderation notice stays without naming the product", [r["target"] for r in rows(maker, "shop") if r["kind"] == "product_removed"], [None])
hidden = Notification.objects.get(user_id=maker_id, kind="shop_message_new")
check("a hidden notice cannot be marked", call("POST", f"{N}{hidden.pk}/read/", None, maker)[0], 404)
call("PATCH", f"admin/users/{maker_id}/", {"is_artisan": True}, root)
check("everything comes back as it was", (kinds(maker, "shop"), agree(maker, "shop")),
      (["application_approved", "product_removed", "shop_custom_new", "shop_message_new", "shop_order_placed"], (1, 1, 1)))

# --- Paging, hostile input, the limit
s, first = call("GET", f"{N}?audience=shop&limit=2", None, maker)
seen = [r["id"] for r in first["results"]]
cursor = first["next"]
while cursor:
    page = call("GET", f"{N}?audience=shop&limit=2&cursor={cursor}", None, maker)[1]
    seen += [r["id"] for r in page["results"]]
    cursor = page["next"]
check("pages cover every row once", (len(seen), len(set(seen)), seen == [r["id"] for r in rows(maker, "shop")]), (5, 5, True))
check("another account's cursor reaches only one's own rows", [r["id"] for r in call("GET", f"{N}?audience=shop&cursor={first['next']}", None, applicant)[1]["results"]
      if r["id"] in seen], [])
check("malformed input is 400", [call("GET", f"{N}?{q}", None, buyer)[0] for q in ("limit=0", "limit=999", "cursor=%00", "cursor=abc", "audience=staff", "user=1")], [400] * 6)
check("hostile bodies are 400", [call("POST", f"{N}read/", b, buyer)[0] for b in ({}, {"audience": "customer", "user": 1}, {"audience": "\x00"}, {"audience": ["shop"]})], [400] * 4)
check("a huge id is not found", call("POST", f"{N}99999999999999999999/read/", None, buyer)[0], 404)
spent, _ = register("spent", 4)
statuses = [call("GET", f"{N}summary/", None, spent)[0] for _ in range(120)]
s, limited, head = call("GET", N, None, spent, full=True)
check("the centre is limited to 120 a minute", (statuses.count(200), s, int(head["Retry-After"]) > 0), (120, 429, True))
check("messaging has its own budget", call("GET", "messages/summary/", None, spent)[0], 200)

check("the real media folders were not touched", [files(f) for f in REAL], real_before)
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
