"""Stages 9.3 and 9.4 end to end: custom requests from the Customer to the Artisan over HTTP, against a disposable server and
database. Usage (from backend/, with the same environment as `scripts/demo-env.sh server`):
custom_e2e.py <file containing the Super Admin password>

Stage 9.4 added the shop's side: the same run quotes, revises, withdraws and declines through the shop's
API. Stage 9.5 turns quotations into orders (cash and simulated) and takes them through fulfilment,
payment and cancellation. Stage 9.6 reads it all back as the Super Admin (and is refused as an Admin).
Time is moved only inside this process. Refuses anything but dastkar_demo_*."""

import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import timedelta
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

from accounts.models import User  # noqa: E402
from artisans.models import Notification  # noqa: E402
from customorders import services  # noqa: E402
from customorders.models import CustomEvent, CustomRequest, RequestImage  # noqa: E402

BASE = os.environ.get("E2E_BASE", "http://127.0.0.1:8001/api/")
PW = Path(sys.argv[1]).read_text()
STAMP = str(int(time.time()))[-8:]
REAL = [settings.BASE_DIR / "media", settings.BASE_DIR / "private_media"]
passed = failed = 0


def files(folder):
    return sorted(str(p) for p in Path(folder).rglob("*")) if Path(folder).is_dir() else []


real_before = [files(f) for f in REAL]


def call(method, path, body=None, token=None, raw=None, kind="application/json", full=False):
    headers = {"Content-Type": kind}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = raw if raw is not None else None if body is None else json.dumps(body).encode()
    url = path if path.startswith("http") else BASE + path
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers, method=method)) as r:
            text = r.read()
            if full:
                return r.status, text, r.headers
            return r.status, json.loads(text) if text else {}
    except urllib.error.HTTPError as e:
        text = e.read()
        if full:
            return e.code, text, e.headers
        return e.code, json.loads(text) if text else {}


def check(name, got, want):
    global passed, failed
    good = got == want
    passed, failed = passed + good, failed + (not good)
    print(("PASS  " if good else "FAIL  ") + name + ("" if good else f": got {got!r}, wanted {want!r}"))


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

# --- An approved Artisan whose shop takes custom requests, with one customizable product
maker, maker_id = register("maker", 5)
call("POST", "artisans/application/", {}, maker)
call("PATCH", "artisans/application/", {"business_name": f"Clay {STAMP}", "description": "d", "operates_from": "home", "city": "Erbil", "district": "Ankawa",
     "public_phone": f"07505{STAMP[-6:]}", "accept_terms": True, "accept_public_phone": True, "specialties": [sub]}, maker)
app = call("POST", "artisans/application/submit/", {}, maker)[1]["id"]
call("POST", f"admin/artisans/applications/{app}/approve/", {"specialties": [{"subcategory": sub, "approved": True, "reason": ""}]}, root)
check("the shop turns custom requests on", call("PATCH", "artisans/shop/", {"accepts_custom_orders": True}, maker)[0], 200)
slug = call("GET", "artisans/shop/", None, maker)[1]["slug"]
pid = call("POST", "artisans/products/", {"subcategory": sub, "title": "Plain bowl", "description": "d", "price_iqd": 9000, "stock_quantity": 3,
           "is_customizable": True, "attributes": {"materials": "Clay"}}, maker)[1]["id"]
call("POST", f"artisans/products/{pid}/images/", token=maker, raw=png(), kind="multipart/form-data; boundary=b")
check("the product is published", call("POST", f"artisans/products/{pid}/publish/", {}, maker)[0], 200)

buyer, buyer_id = register("buyer", 6)
stranger, _ = register("stranger", 8)
FORM = {"shop": slug, "subcategory": sub, "title": "A named bowl", "description": "Blue, with my name", "quantity": 2}

# --- Drafts
s, d = call("POST", "custom/requests/", {**FORM, "product": pid, "budget_iqd": 40000}, buyer)
check("a draft is created", (s, d.get("status"), d.get("product", {}).get("id")), (201, "draft", pid))
rid = d["id"]
check("a draft is edited", call("PATCH", f"custom/requests/{rid}/", {"quantity": 3, "instructions": "Gift wrap"}, buyer)[1]["quantity"], 3)
check("an unknown field is refused", code(call("POST", "custom/requests/", {**FORM, "status": "quoted"}, buyer)[1])[1].get("status"), ["unknown_field"])
check("a past date is refused", code(call("POST", "custom/requests/", {**FORM, "preferred_date": "2020-01-01"}, buyer)[1])[1].get("preferred_date"), ["in_the_past"])
check("the own shop is refused", code(call("POST", "custom/requests/", FORM, maker)[1])[1].get("shop"), ["own_shop"])
check("an unknown shop is refused", code(call("POST", "custom/requests/", {**FORM, "shop": "nope"}, buyer)[1])[1].get("shop"), ["unknown"])
extra = [call("POST", "custom/requests/", FORM, buyer)[1]["id"] for _ in range(2)]
check("the fourth draft is refused", code(call("POST", "custom/requests/", FORM, buyer)[1])[0], "draft_limit")
for x in extra:
    check("a draft is deleted", call("DELETE", f"custom/requests/{x}/", None, buyer)[0], 204)

# --- Pictures
s, d = call("POST", f"custom/requests/{rid}/images/", token=buyer, raw=png(), kind="multipart/form-data; boundary=b")
check("a picture is added", (s, len(d["images"])), (201, 1))
url = d["images"][0]["url"]
check("the picture address is an API path", url.startswith(f"{BASE}custom/requests/{rid}/images/"), True)
s, body, headers = call("GET", url, token=buyer, full=True)
check("the owner sees it, never cached", (s, headers.get("Cache-Control"), body[:4]), (200, "private, no-store", b"\x89PNG"))
for who, name in ((stranger, "another Customer"), (maker, "the shop before submission")):
    check(f"{name} gets 404 for the picture", call("GET", url, token=who, full=True)[0], 404)
    check(f"{name} gets 404 for the request", call("GET", f"custom/requests/{rid}/", None, who)[0], 404)
check("staff get no Customer API", call("GET", url, token=root, full=True)[0], 403)
check("no storage path or contact detail is sent", any(t in json.dumps(d) for t in ("customorders/requests", "@example.test", "0750")), False)
stored = RequestImage.objects.get(request_id=rid).image
check("the file is in the disposable private folder", Path(stored.path).is_relative_to(Path(settings.PRIVATE_MEDIA_ROOT)), True)

# --- Submission and the freeze
s, d = call("POST", f"custom/requests/{rid}/submit/", {}, buyer)
check("the request is submitted", (s, d["status"], d["can_edit"]), (200, "submitted", False))
check("a repeated submission changes nothing", (call("POST", f"custom/requests/{rid}/submit/", {}, buyer)[0], CustomEvent.objects.filter(request_id=rid).count()), (200, 1))
check("a submitted request cannot be edited", code(call("PATCH", f"custom/requests/{rid}/", {"title": "x"}, buyer)[1])[0], "not_a_draft")
check("its pictures are frozen", code(call("POST", f"custom/requests/{rid}/images/", token=buyer, raw=png(), kind="multipart/form-data; boundary=b")[1])[0], "not_a_draft")
check("the addressed shop sees the picture now", call("GET", url, token=maker, full=True)[0], 200)

# --- The shop's side (Stage 9.4): its tab, a quotation, the Customer's decline, a revision, withdrawals
SHOP = "custom/shop/requests/"
QUOTE = {"unit_price_iqd": 25000, "completion_days": 10, "terms": "Paint included"}


def kinds(uid):
    return list(Notification.objects.filter(user_id=uid, kind__contains="custom_").order_by("id").values_list("kind", flat=True))


check("the shop is told about the new request", kinds(maker_id), ["shop_custom_new"])
check("it is in the shop's New tab", [r["id"] for r in call("GET", f"{SHOP}?state=new", None, maker)[1]["results"]], [rid])
s, d = call("GET", f"{SHOP}{rid}/", None, maker)
check("the shop sees the requirements and its actions", (s, d["quantity"], d["budget_iqd"], d["actions"]), (200, 3, 40000, ["quote", "decline"]))
check("nothing names or reaches the Customer", any(t in json.dumps(d) for t in (f"buyer{STAMP}", "Buyer", f"+96476{STAMP}")), False)
rival, _ = register("rival", 9)
check("another account gets nothing", (call("GET", f"{SHOP}{rid}/", None, rival)[0], call("GET", f"{SHOP}{rid}/", None, buyer)[0]), (403, 403))
s, d = call("POST", f"{SHOP}{rid}/quote/", {**QUOTE, "expected_revision": 0}, maker)
check("a quotation is sent", (s, d["status"], d["quotes"][0]["total_iqd"], d["expected_revision"]), (200, "quoted", 75000, 1))
check("a repeated tap makes no second one", code(call("POST", f"{SHOP}{rid}/quote/", {**QUOTE, "expected_revision": 0}, maker)[1])[0], "quote_changed")
check("the quantity cannot be changed", code(call("POST", f"{SHOP}{rid}/quote/", {**QUOTE, "quantity": 9, "expected_revision": 1}, maker)[1])[1].get("quantity"), ["unknown_field"])
first = d["quotes"][0]["id"]
me = call("GET", "artisans/me/", None, buyer)[1]
check("one custom notice is waiting for the Customer", (me["unread_custom_notices"], me["unread_order_notices"], me["unread_notifications"]), (1, 0, 0))
check("its message is the number only", call("GET", "artisans/notifications/?scope=custom", None, buyer)[1][0]["message"], f"CR-{rid:06d}")
check("reading marks only custom notices", call("POST", "artisans/notifications/?scope=custom", None, buyer)[0], 204)
s, d = call("POST", f"custom/requests/{rid}/quotes/{first}/decline/", {"note": "A little lower"}, buyer)
check("the Customer declines with a note", (s, d["status"], d["quotes"][0]["status"]), (200, "submitted", "declined"))
check("the shop reads the note", [e["note"] for e in call("GET", f"{SHOP}{rid}/", None, maker)[1]["timeline"] if e["status"] == "declined"], ["A little lower"])
s, d = call("POST", f"{SHOP}{rid}/quote/", {**QUOTE, "unit_price_iqd": 22000, "expected_revision": 1}, maker)
check("a new version follows", (s, [q["status"] for q in d["quotes"]]), (200, ["offered", "declined"]))
check("version 1 never changed", call("GET", f"custom/requests/{rid}/", None, buyer)[1]["quotes"][1]["unit_price_iqd"], 25000)
second = d["quotes"][0]["id"]
check("the shop withdraws it", call("POST", f"{SHOP}{rid}/quotes/{second}/withdraw/", {}, maker)[1]["status"], "submitted")
call("POST", f"{SHOP}{rid}/quote/", {**QUOTE, "expected_revision": 2}, maker)
d = call("GET", f"custom/requests/{rid}/", None, buyer)[1]
check("the timeline names who acted", [(e["subject"], e["status"], e["by"]) for e in d["timeline"]][:3], [("request", "submitted", "customer"), ("quote", "offered", "shop"), ("request", "quoted", "shop")])

# --- Withdrawal by the Customer
s, d = call("POST", f"custom/requests/{rid}/withdraw/", {}, buyer)
check("the request is withdrawn with its quotation", (s, d["status"], d["quotes"][0]["status"], d["can_withdraw"]), (200, "withdrawn", "withdrawn", False))
check("it is in the closed tab", [r["id"] for r in call("GET", "custom/requests/?state=closed", None, buyer)[1]["results"]], [rid])
check("the shop cannot revive it", code(call("POST", f"{SHOP}{rid}/quote/", {**QUOTE, "expected_revision": 3}, maker)[1])[0], "request_withdrawn")
check("the Customer was told each shop step", kinds(buyer_id), ["custom_quoted", "custom_quote_revised", "custom_quote_withdrawn", "custom_quote_revised"])
check("the shop was told each Customer step", kinds(maker_id), ["shop_custom_new", "shop_custom_quote_declined", "shop_custom_withdrawn"])

# --- A decline by the shop
other = call("POST", "custom/requests/", FORM, buyer)[1]["id"]
call("POST", f"custom/requests/{other}/submit/", {}, buyer)
check("a reason is required", code(call("POST", f"{SHOP}{other}/decline/", {}, maker)[1])[1].get("reason"), ["required"])
s, d = call("POST", f"{SHOP}{other}/decline/", {"reason": "Not this month"}, maker)
check("the shop declines", (s, d["status"], d["actions"]), (200, "declined", []))
check("the Customer reads the reason", call("GET", f"custom/requests/{other}/", None, buyer)[1]["decline_reason"], "Not this month")
check("the Customer is told", kinds(buyer_id)[-1], "custom_declined")

# --- Expiry, applied by the list (bounded) with the clock moved in this process
late = call("POST", "custom/requests/", FORM, buyer)[1]["id"]
call("POST", f"custom/requests/{late}/submit/", {}, buyer)
row = CustomRequest.objects.get(pk=late)
check("a due deadline expires the request", services.lapse(late, now=row.expires_at + timedelta(seconds=1)), True)
check("both sides are told once", (list(Notification.objects.filter(user_id=buyer_id, kind="custom_expired").values_list("message", flat=True)), kinds(maker_id)[-1]), ([row.number], "shop_custom_expired"))
check("it shows as expired", call("GET", f"custom/requests/{late}/", None, buyer)[1]["status"], "expired")

# --- Stage 9.5: a quotation becomes an order, with no stock and no catalog product
from artisans.models import Product  # noqa: E402

call("PATCH", "artisans/shop/", {"offers_delivery": True, "delivery_fee_iqd": 2500, "offers_pickup": True, "pickup_instructions": "Ring twice"}, maker)
home = call("POST", "addresses/", {"recipient_name": "Buyer", "phone": f"07506{STAMP[-6:]}", "city": "Erbil", "district": "Ankawa", "details": "House 4"}, buyer)[1]["id"]
check("an ordinary cart line waits", call("POST", "cart/items/", {"product": pid}, buyer)[0], 200)


def quoted_request():
    r = call("POST", "custom/requests/", FORM, buyer)[1]["id"]
    call("POST", f"custom/requests/{r}/submit/", {}, buyer)
    return r, call("POST", f"{SHOP}{r}/quote/", {**QUOTE, "expected_revision": 0}, maker)[1]["quotes"][0]["id"]


deal, offer = quoted_request()
ACCEPT = f"custom/requests/{deal}/quotes/{offer}/accept/"
choice = {"fulfillment": "delivery", "address": home, "payment_method": "cod"}
check("the Customer may accept", call("GET", f"custom/requests/{deal}/", None, buyer)[1]["actions"], ["accept_quote", "decline_quote"])
s, review = call("POST", ACCEPT + "preview/", choice, buyer)
check("the review: the agreed price and the shop's fee", (s, review["subtotal_iqd"], review["delivery_fee_iqd"], review["total_iqd"], review["starts_as"]), (200, 50000, 2500, 52500, "confirmed"))
body = {**choice, "unit_price_iqd": 25000, "quantity": 2, "delivery_fee_iqd": 2500, "total_iqd": 52500}
check("another account cannot accept", call("POST", ACCEPT, body, stranger)[0], 404)
check("a forged price is refused", code(call("POST", ACCEPT, {**body, "unit_price_iqd": 1}, buyer)[1])[0], "quote_changed")
check("a forged fee is refused", code(call("POST", ACCEPT, {**body, "delivery_fee_iqd": 0, "total_iqd": 50000}, buyer)[1])[0], "price_changed")
check("a status cannot be sent", code(call("POST", ACCEPT, {**body, "status": "delivered"}, buyer)[1])[1].get("status"), ["unknown_field"])
s, order = call("POST", ACCEPT, body, buyer)
check("cash: the order starts confirmed", (s, order["status"], order["payment_status"], order["custom"], order["can_cancel"]), (201, "confirmed", "unpaid", True, False))
check("its line has no product and carries the agreement", (order["items"][0]["product"], order["items"][0]["custom"]["terms"], order["items"][0]["custom"]["revision"]), (None, "Paint included", 1))
check("a repeat returns the same order", (lambda r: (r[0], r[1]["id"]))(call("POST", ACCEPT, body, buyer)), (200, order["id"]))
check("other choices conflict", code(call("POST", ACCEPT, {**body, "payment_method": "simulated"}, buyer)[1])[0], "idempotency_conflict")
d = call("GET", f"custom/requests/{deal}/", None, buyer)[1]
check("the request names its order", (d["status"], d["order"], d["actions"], d["quotes"][0]["status"]), ("ordered", {"id": order["id"], "number": order["number"]}, [], "accepted"))
check("the cart is untouched", [i["product_id"] for i in call("GET", "cart/", None, buyer)[1]["items"]], [pid])
check("the shop is told once", list(Notification.objects.filter(user_id=maker_id, message=order["number"]).values_list("kind", flat=True)), ["shop_order_placed"])
check("the shop cannot revise it", code(call("POST", f"{SHOP}{deal}/quote/", {**QUOTE, "expected_revision": 1}, maker)[1])[0], "request_ordered")
check("the Customer cannot cancel a confirmed order", code(call("POST", f"orders/{order['id']}/cancel/", {}, buyer)[1])[0], "invalid_transition")
shop_view = call("GET", f"artisans/orders/{order['id']}/", None, maker)[1]
check("the shop sees the custom order with its pictures", (shop_view["custom"], shop_view["actions"], len(shop_view["items"][0]["custom"]["images"])), (True, ["prepare", "cancel"], 0))
for step in ("prepare", "dispatch", "complete"):
    s, shop_view = call("POST", f"artisans/orders/{order['id']}/{step}/", {}, maker)
check("fulfilled and settled in cash", (s, shop_view["status"], shop_view["payment_status"]), (200, "delivered", "paid"))
check("no stock moved", Product.objects.values_list("stock_quantity", "reserved_quantity").get(pk=pid), (3, 0))
admin_view = call("GET", f"admin/orders/{order['id']}/", None, root)[1]
check("the Super Admin sees it without pictures", (admin_view["custom"], "images" in admin_view["items"][0]["custom"]), (True, False))

deal2, offer2 = quoted_request()
ACCEPT2 = f"custom/requests/{deal2}/quotes/{offer2}/accept/"
s, order2 = call("POST", ACCEPT2, {"fulfillment": "pickup", "address": None, "payment_method": "simulated", "unit_price_iqd": 25000, "quantity": 2,
                                   "delivery_fee_iqd": 0, "total_iqd": 50000}, buyer)  # fmt: skip
check("simulated: pending until paid", (s, order2["status"], order2["payment_status"], order2["can_pay"]), (201, "pending", "unpaid", True))
check("a decline keeps it pending", call("POST", f"orders/{order2['id']}/pay/", {"outcome": "decline"}, buyer)[1]["payment_status"], "failed")
s, order2 = call("POST", f"orders/{order2['id']}/pay/", {"outcome": "success"}, buyer)
check("a successful retry confirms it by itself", (order2["status"], order2["payment_status"], order2["timeline"][-1]["by"]), ("confirmed", "paid", "system"))
s, order2 = call("POST", f"artisans/orders/{order2['id']}/cancel/", {"reason": "Kiln broke"}, maker)
check("the shop's cancellation refunds", (order2["status"], order2["payment_status"]), ("cancelled", "refunded"))
check("the request stays ordered", call("GET", f"custom/requests/{deal2}/", None, buyer)[1]["status"], "ordered")
check("no stock moved at all", Product.objects.values_list("stock_quantity", "reserved_quantity").get(pk=pid), (3, 0))

# --- Stage 9.6: the Super Admin's read-only view and statistics
from django.contrib.auth.models import Permission  # noqa: E402

from accounts.models import ADMIN_PERMISSIONS  # noqa: E402

ADMIN = "admin/custom/"
helper = User.objects.create_user(email=f"helper{STAMP}@example.test", full_name="Helper", phone_number=f"+9647507{STAMP[-6:]}", password=PW, is_staff=True)
helper.user_permissions.set(Permission.objects.filter(content_type__app_label="accounts", codename__in=ADMIN_PERMISSIONS))
helper_token = login(helper.email)
check("an Admin with every permission is refused", [call("GET", f"{ADMIN}{u}", None, helper_token)[0] for u in ("requests/", f"requests/{rid}/", "statistics/")], [403] * 3)
check("a Customer and an Artisan are refused", (call("GET", f"{ADMIN}requests/", None, buyer)[0], call("GET", f"{ADMIN}requests/", None, maker)[0]), (403, 403))
s, listed = call("GET", f"{ADMIN}requests/", None, root)
expected = CustomRequest.objects.exclude(status="draft").count()
check("the Super Admin lists every submitted request, no draft", (s, listed["count"]), (200, expected))
check("search by number finds it", [r["id"] for r in call("GET", f"{ADMIN}requests/?search=CR-{deal:06d}", None, root)[1]["results"]], [deal])
check("the status filter", {r["status"] for r in call("GET", f"{ADMIN}requests/?status=ordered", None, root)[1]["results"]}, {"ordered"})
check("a draft status is refused", call("GET", f"{ADMIN}requests/?status=draft", None, root)[0], 400)
s, d = call("GET", f"{ADMIN}requests/{rid}/", None, root)
text = json.dumps(d)
check("a request with a picture shows none of it", (s, d["images"], "customorders/requests" in text, "/images/" in text), (200, [], False, False))
check("no contact detail or key", any(t in text for t in (f"buyer{STAMP}@", f"+96476{STAMP}", "custom:", "fingerprint")), False)
check("the staff cannot open the picture", call("GET", url, token=root, full=True)[0], 403)
d = call("GET", f"{ADMIN}requests/{deal}/", None, root)[1]
check("the linked order", (d["order"]["number"], call("GET", f"admin/orders/{d['order']['id']}/", None, root)[1]["custom"]), (order["number"], True))
check("nothing can be changed", call("POST", f"{ADMIN}requests/{deal}/", {}, root)[0], 405)
stats = call("GET", f"{ADMIN}statistics/", None, root)[1]
counts = {k: CustomRequest.objects.filter(status=k).count() for k in ("submitted", "quoted", "ordered", "declined", "withdrawn", "expired")}
decided = counts["ordered"] + counts["declined"] + counts["withdrawn"] + counts["expired"]
check("the statistics match the database", (stats["submitted"], stats["awaiting_quotation"], stats["ordered"], stats["decided"], stats["conversion_rate"]),
      (expected, counts["submitted"], counts["ordered"], decided, round(100 * counts["ordered"] / decided, 1)))  # fmt: skip
check("the overview carries the same statistics", call("GET", "admin/overview/", None, root)[1]["custom_requests"], stats)

check("the real media folders were not touched", [files(f) for f in REAL], real_before)
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
