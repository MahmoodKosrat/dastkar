"""Phase 8 end to end, against a disposable server and database. Usage (from backend/, with the same
environment as `scripts/demo-env.sh server`): orders_e2e.py <file containing the Super Admin password>

Drives the HTTP API as Customer, Artisan and Super Admin, and reads the database directly to check stock,
payments, timelines, notices, audit entries and snapshots after each step. Time is moved only inside
this process (expiry is run with a patched clock). Refuses anything but a dastkar_demo_* database."""

import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "dastkar.settings")
import django  # noqa: E402

django.setup()
from django.db import IntegrityError, connection, transaction  # noqa: E402
from django.utils import timezone  # noqa: E402

with connection.cursor() as cursor:
    cursor.execute("SELECT current_database()")
    assert cursor.fetchone()[0].startswith("dastkar_demo_"), "REFUSED: not a disposable database"

from PIL import Image  # noqa: E402

from accounts.models import AuditLog  # noqa: E402
from artisans.models import Notification, Product  # noqa: E402
from orders import checkout  # noqa: E402
from orders.models import AbandonedCheckout, Order, OrderEvent, OrderItem  # noqa: E402

BASE = os.environ.get("E2E_BASE", "http://127.0.0.1:8001/api/")
PW = Path(sys.argv[1]).read_text()
STAMP = str(int(time.time()))[-8:]
passed = failed = 0


def call(method, path, body=None, token=None, key=None, raw=None, kind="application/json"):
    headers = {"Content-Type": kind}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if key:
        headers["Idempotency-Key"] = key
    data = raw if raw is not None else None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + path, data, headers, method=method)) as r:
            text = r.read()
            return r.status, json.loads(text) if text else {}
    except urllib.error.HTTPError as e:
        text = e.read()
        return e.code, json.loads(text) if text else {}


def check(name, got, want):
    global passed, failed
    good = got == want
    passed, failed = passed + good, failed + (not good)
    print(("PASS  " if good else "FAIL  ") + f"{name}" + ("" if good else f": got {got!r}, wanted {want!r}"))


def login(email):
    s, r = call("POST", "auth/login/", {"email": email, "password": PW})
    return r["access"], r["user"]["id"]


def register(tag, n):
    s, r = call("POST", "auth/register/", {"email": f"{tag}{STAMP}@example.test", "full_name": tag.title(), "phone_number": f"+9647{n}{STAMP}", "password": PW})
    return r["access"], r["user"]["id"], f"{tag}{STAMP}@example.test", f"+9647{n}{STAMP}"


root, root_id = login("root@example.test")
cats = call("GET", "catalog/categories/")[1]["results"]
craft = next(c for c in cats if c["name"] == "Handmade Crafts")
sub = next(s for s in call("GET", f"catalog/categories/{craft['id']}/")[1]["subcategories"] if s["name"] == "Pottery and ceramics")["id"]


def make_artisan(tag, n):
    token, uid, email, phone = register(tag, n)
    call("POST", "artisans/application/", {}, token)
    call("PATCH", "artisans/application/", {"business_name": f"Shop {tag} {STAMP}", "description": "d", "operates_from": "home", "city": "Erbil", "district": "Ankawa",
         "public_phone": f"0750{n}{STAMP[-6:]}", "accept_terms": True, "accept_public_phone": True, "specialties": [sub]}, token)
    app = call("POST", "artisans/application/submit/", {}, token)[1]["id"]
    call("POST", f"admin/artisans/applications/{app}/approve/", {"specialties": [{"subcategory": sub, "approved": True, "reason": ""}]}, root)
    call("PATCH", "artisans/shop/", {"offers_delivery": True, "offers_pickup": True, "pickup_instructions": "Ring twice", "delivery_fee_iqd": 2000}, token)

    def product(title, **fields):
        pid = call("POST", "artisans/products/", {"subcategory": sub, "title": title, "description": "d", "attributes": {"materials": "Clay"}, **fields}, token)[1]["id"]
        buf = io.BytesIO()
        Image.new("RGB", (96, 96), "orange").save(buf, "PNG")
        body = b'--b\r\nContent-Disposition: form-data; name="image"; filename="a.png"\r\nContent-Type: image/png\r\n\r\n' + buf.getvalue() + b"\r\n--b--\r\n"
        call("POST", f"artisans/products/{pid}/images/", token=token, raw=body, kind="multipart/form-data; boundary=b")
        s, r = call("POST", f"artisans/products/{pid}/publish/", {}, token)
        assert s == 200, (s, r)
        return pid

    ready = product("Ready bowl", price_iqd=9000, stock_quantity=10)
    made = product("Made cup", price_iqd=4000, production_mode="made_to_order", prep_time_value=2, prep_time_unit="days")
    return {"token": token, "id": uid, "email": email, "phone": phone, "ready": ready, "made": made}


maker, maker2 = make_artisan("maker", 5), make_artisan("second", 7)
buyer_token, buyer_id, buyer_email, buyer_phone = register("buyer", 6)
buyer2_token, buyer2_id, _, _ = register("other", 8)
call("POST", "addresses/", {"recipient_name": "Dara", "phone": "+9647501112222", "city": "Erbil", "district": "Ankawa", "details": "House 4"}, buyer_token)
address = call("GET", "addresses/", None, buyer_token)[1]["results"][0]["id"]
n = 0


def place(items, fulfillment="delivery", method="cod", token=None, who=None):
    """Adds the items to the cart, reviews them as the app does and places the order."""
    global n
    n += 1
    token = token or buyer_token
    for product, quantity in items:
        assert call("POST", "cart/items/", {"product": product, "quantity": quantity}, token)[0] == 200
    choice = {"fulfillment": fulfillment, "address": address if fulfillment == "delivery" else None, "payment_method": method}
    quote = call("POST", "orders/preview/", choice, token)[1]
    body = {**choice, "items": [{"product": i["product"], "quantity": i["quantity"], "unit_price_iqd": i["unit_price_iqd"]} for i in quote["items"]],
            "delivery_fee_iqd": quote["delivery_fee_iqd"], "total_iqd": quote["total_iqd"]}
    key = f"e2e-key-{STAMP}-{n:04d}"
    s, r = call("POST", "orders/", body, token, key)
    assert s == 201, (s, r)
    return r["id"], key, body


def step(pk, action, who=None, **body):
    who = who or maker
    return call("POST", f"artisans/orders/{pk}/{action}/", body, who["token"])


def stock(p):
    row = Product.objects.get(pk=p)
    return row.stock_quantity, row.reserved_quantity


def timeline(pk):
    return [(e.from_status, e.to_status, e.to_payment) for e in OrderEvent.objects.filter(order=pk)]


def kinds(user_id, scope=None):
    qs = Notification.objects.filter(user_id=user_id).order_by("id")
    return [k for k in qs.values_list("kind", flat=True) if (scope is None or k.startswith(scope))]


def invariants(label):
    from django.db.models import Sum
    for p in Product.objects.all():
        held = OrderItem.objects.filter(product=p, production_mode="ready_made", order__stock_state="held").aggregate(s=Sum("quantity"))["s"] or 0
        check(f"{label}: stock held for {p.title} matches orders", p.reserved_quantity, held)


def notes(user_id):
    return sorted(Notification.objects.filter(user_id=user_id, read_at=None, kind__regex="^(shop_)?order_").values_list("kind", flat=True))


def mark(user_id):
    Notification.objects.filter(user_id=user_id).update(read_at=timezone.now())


def later(**delta):
    now = timezone.now()
    return mock.patch("django.utils.timezone.now", return_value=now + timedelta(**delta))


print("== 1. Ready-made product, cash on delivery")
pk, key, body = place([(maker["ready"], 2)])
check("reserved, not consumed", stock(maker["ready"]), (10, 2))
check("shop notified", notes(maker["id"]), ["shop_order_placed"])
for action in ("confirm", "prepare", "dispatch"):
    check(f"shop {action}", step(pk, action)[0], 200)
check("a delivery cannot be marked ready", step(pk, "ready")[0], 409)
check("shop completes", step(pk, "complete")[1]["payment_status"], "paid")
check("stock consumed once", stock(maker["ready"]), (8, 0))
check("completing again changes nothing", (step(pk, "complete")[0], stock(maker["ready"])), (200, (8, 0)))
check("timeline", timeline(pk), [("", "pending", "unpaid"), ("pending", "confirmed", ""), ("confirmed", "preparing", ""), ("preparing", "out_for_delivery", ""), ("out_for_delivery", "delivered", "paid")])
check("customer notices", notes(buyer_id), ["order_confirmed", "order_delivered", "order_out", "order_preparing"])
check("customer sees it", call("GET", f"orders/{pk}/", None, buyer_token)[1]["status"], "delivered")
check("a delivered order cannot be cancelled by the customer", call("POST", f"orders/{pk}/cancel/", None, buyer_token)[0], 409)
check("nor by the Super Admin", call("POST", f"admin/orders/{pk}/cancel/", {"reason": "x"}, root)[0], 409)
try:
    with transaction.atomic():
        OrderItem.objects.filter(order=pk).update(title="changed")
    check("an item cannot be rewritten", "rewritten", "refused")
except IntegrityError:
    check("an item cannot be rewritten", "refused", "refused")
try:
    with transaction.atomic():
        OrderEvent.objects.filter(order=pk).update(reason="changed")
    check("an event cannot be rewritten", "rewritten", "refused")
except IntegrityError:
    check("an event cannot be rewritten", "refused", "refused")
invariants("W1")

print("== 2. Simulated payment, pickup")
pk, key, body = place([(maker["ready"], 1)], "pickup", "simulated")
check("pickup place hidden while pending", call("GET", f"orders/{pk}/", None, buyer_token)[1]["pickup"], None)
check("unpaid orders cannot be confirmed", step(pk, "confirm")[1]["error"]["code"], "payment_required")
check("pay", call("POST", f"orders/{pk}/pay/", {"outcome": "success"}, buyer_token)[1]["payment_status"], "paid")
check("shop sees the payment", "shop_order_paid" in notes(maker["id"]), True)
check("confirm", step(pk, "confirm")[0], 200)
check("pickup place shown once confirmed", call("GET", f"orders/{pk}/", None, buyer_token)[1]["pickup"]["instructions"], "Ring twice")
check("prepare", step(pk, "prepare")[0], 200)
check("a pickup cannot be dispatched", step(pk, "dispatch")[0], 409)
check("ready and collected", (step(pk, "ready")[0], step(pk, "complete")[1]["status"]), (200, "delivered"))
check("stock", stock(maker["ready"]), (7, 0))
invariants("W2")

print("== 3. Made-to-order product")
pk, key, body = place([(maker["made"], 3)])
check("nothing reserved", stock(maker["made"]), (None, 0))
for action in ("confirm", "prepare", "dispatch", "complete"):
    step(pk, action)
check("delivered, still no physical stock", (Order.objects.get(pk=pk).status, stock(maker["made"])), ("delivered", (None, 0)))
invariants("W3")

print("== 4. Declined payment, then a successful retry")
pk, key, body = place([(maker["ready"], 1)], "delivery", "simulated")
mark(maker["id"])
check("decline", call("POST", f"orders/{pk}/pay/", {"outcome": "decline"}, buyer_token)[1]["can_pay"], True)
check("a decline notifies nobody", notes(maker["id"]), [])
check("retry", call("POST", f"orders/{pk}/pay/", {"outcome": "success"}, buyer_token)[1]["payment_status"], "paid")
check("repeating the payment changes nothing", (call("POST", f"orders/{pk}/pay/", {"outcome": "success"}, buyer_token)[0], notes(maker["id"])), (200, ["shop_order_paid"]))
check("a paid order cannot be declined", call("POST", f"orders/{pk}/pay/", {"outcome": "decline"}, buyer_token)[0], 409)
step(pk, "confirm")
call("POST", f"orders/{pk}/pay/", {"outcome": "success"}, buyer_token)
check("payment after confirmation changes nothing", Order.objects.get(pk=pk).status, "confirmed")
paid_confirmed = pk

print("== 5. Customer cancellation, Artisan rejection, Artisan cancellation")
pk, key, body = place([(maker["ready"], 1)])
before = stock(maker["ready"])
check("customer cancels while pending", call("POST", f"orders/{pk}/cancel/", None, buyer_token)[1]["status"], "cancelled")
check("stock released once", stock(maker["ready"]), (before[0], before[1] - 1))
check("cancelling again changes nothing", (call("POST", f"orders/{pk}/cancel/", None, buyer_token)[0], stock(maker["ready"])), (200, (before[0], before[1] - 1)))
check("shop was told", "shop_order_cancelled" in notes(maker["id"]), True)
pk, key, body = place([(maker["ready"], 1)], "delivery", "simulated")
call("POST", f"orders/{pk}/pay/", {"outcome": "success"}, buyer_token)
check("rejection needs a reason", step(pk, "reject")[1]["error"]["code"], "validation_error")
r = step(pk, "reject", reason="No clay today")[1]
check("rejected and refunded", (r["status"], r["payment_status"]), ("rejected", "refunded"))
check("the customer sees the reason and who", [(e["by"], e["reason"]) for e in call("GET", f"orders/{pk}/", None, buyer_token)[1]["timeline"][-1:]], [("shop", "No clay today")])
check("refund notice", "order_refunded" in notes(buyer_id), True)
pk, key, body = place([(maker["ready"], 1)], "delivery", "simulated")
call("POST", f"orders/{pk}/pay/", {"outcome": "success"}, buyer_token)
step(pk, "confirm")
step(pk, "prepare")
r = step(pk, "cancel", reason="Kiln broke")[1]
check("artisan cancellation after confirmation refunds", (r["status"], r["payment_status"]), ("cancelled", "refunded"))
invariants("W5")

print("== 6. Expiration")
unpaid, _, _ = place([(maker["ready"], 1)], "delivery", "simulated")
paid, _, _ = place([(maker["ready"], 1)], "delivery", "simulated")
call("POST", f"orders/{paid}/pay/", {"outcome": "success"}, buyer_token)
cod, _, _ = place([(maker["ready"], 1)])
held = stock(maker["ready"])
with later(minutes=31):
    check("only the unpaid simulated order lapses at 31 minutes", checkout.expire_overdue(), 1)
o = Order.objects.get(pk=unpaid)
check("unpaid expired and voided", (o.status, o.payment_status), ("cancelled", "voided"))
check("stock released for it alone", stock(maker["ready"])[1], held[1] - 1)
with later(hours=25):
    check("paid-unconfirmed and cash orders lapse at 25 hours", checkout.expire_overdue(), 2)
check("paid expired and refunded", (Order.objects.get(pk=paid).status, Order.objects.get(pk=paid).payment_status), ("cancelled", "refunded"))
check("cash expired and voided", (Order.objects.get(pk=cod).status, Order.objects.get(pk=cod).payment_status), ("cancelled", "voided"))
check("confirmed orders never expire", Order.objects.get(pk=paid_confirmed).status, "confirmed")
check("both sides were told", ("order_expired" in notes(buyer_id), "shop_order_expired" in notes(maker["id"])), (True, True))
check("expired orders cannot be paid or confirmed", (call("POST", f"orders/{unpaid}/pay/", {"outcome": "success"}, buyer_token)[0], step(unpaid, "confirm")[0]), (409, 409))
check("expiring again does nothing", checkout.expire_overdue(), 0)
invariants("W6")

print("== 7. Administrative cancellation of stuck orders")
check("nothing is stuck while the Artisans are active", call("GET", "admin/orders/?attention=1", None, root)[1]["count"], 0)
stuck_a, _, _ = place([(maker["ready"], 1)])
step(stuck_a, "confirm")
stuck_b, _, _ = place([(maker2["ready"], 1)], "delivery", "simulated")
call("POST", f"orders/{stuck_b}/pay/", {"outcome": "success"}, buyer_token)
step(stuck_b, "confirm", who=maker2)
check("suspend the first Artisan", call("PATCH", f"admin/users/{maker['id']}/", {"status": "suspended"}, root)[0], 200)
check("remove the second Artisan's role", call("PATCH", f"admin/users/{maker2['id']}/", {"is_artisan": False}, root)[0], 200)
check("the suspended Artisan can do nothing", step(stuck_a, "prepare")[0], 401)
check("the other can do nothing either", step(stuck_b, "prepare", who=maker2)[0], 403)
listed = call("GET", "admin/orders/?attention=1", None, root)[1]
reasons = {o["id"]: o["stuck_reason"] for o in listed["results"]}
check("both are stuck, for the right reasons", reasons, {stuck_a: "account_suspended", stuck_b: "role_removed", paid_confirmed: "account_suspended"})
text = json.dumps(listed)
for secret in ("+9647501112222", "House 4", buyer_email, buyer_phone, maker["email"], maker["phone"]):
    check(f"administrative response hides {secret[:9]}", secret in text, False)
ov = call("GET", "admin/overview/", None, root)[1]
check("overview counts them", (ov["orders"]["needs_attention"], [a["count"] for a in ov["attention"] if a["key"] == "stuck_orders"]), (3, [3]))
check("only the Super Admin: customer", call("GET", "admin/orders/", None, buyer_token)[0], 403)
check("only the Super Admin: artisan", call("GET", "admin/orders/", None, maker2["token"])[0], 403)
check("cancel needs a reason", call("POST", f"admin/orders/{stuck_a}/cancel/", {}, root)[0], 400)
held_a, held_b = stock(maker["ready"]), stock(maker2["ready"])
a = call("POST", f"admin/orders/{stuck_a}/cancel/", {"reason": "Artisan account suspended"}, root)[1]
b = call("POST", f"admin/orders/{stuck_b}/cancel/", {"reason": "Artisan lost the role"}, root)[1]
check("cancelled, cash voided, simulated refunded", ((a["status"], a["payment_status"]), (b["status"], b["payment_status"])), (("cancelled", "voided"), ("cancelled", "refunded")))
check("stock released", (stock(maker["ready"])[1], stock(maker2["ready"])[1]), (held_a[1] - 1, held_b[1] - 1))
check("repeat changes nothing", (call("POST", f"admin/orders/{stuck_a}/cancel/", {"reason": "again"}, root)[0], OrderEvent.objects.filter(order=stuck_a, to_status="cancelled").count()), (200, 1))
check("audit entries, one each", sorted(AuditLog.objects.filter(action="order_cancelled").values_list("object_id", flat=True)), sorted([stuck_a, stuck_b]))
entry = AuditLog.objects.get(action="order_cancelled", object_id=stuck_b)
check("audit content", (entry.object_type, entry.changes["payment_status"], entry.target_id), ("order", ["paid", "refunded"], None))
check("customer notices", [k for k in notes(buyer_id) if "admin" in k], ["order_admin_cancelled", "order_admin_cancelled"])
check("the shops were told", ("shop_order_admin" in notes(maker["id"]), "shop_order_admin" in notes(maker2["id"])), (True, True))
check("the customer sees who", call("GET", f"orders/{stuck_a}/", None, buyer_token)[1]["timeline"][-1]["by"], "admin")
check("reinstate the first Artisan", call("PATCH", f"admin/users/{maker['id']}/", {"status": "active"}, root)[0], 200)
check("the suspended session stays dead after reinstating", step(paid_confirmed, "prepare")[0], 401)  # permanent session invalidation (Stage 11.4)
maker["token"] = login(maker["email"])[0]  # a fresh sign-in works
check("its confirmed order is not stuck any more", call("GET", "admin/orders/?attention=1", None, root)[1]["count"], 0)
check("and can be finished by the Artisan", (step(paid_confirmed, "prepare")[0], step(paid_confirmed, "dispatch")[0], step(paid_confirmed, "complete")[0]), (200, 200, 200))
invariants("W7")

print("== 8. Lost checkout response, lookup, retry and abandonment")
n += 1
call("POST", "cart/items/", {"product": maker["ready"], "quantity": 1}, buyer_token)
choice = {"fulfillment": "pickup", "address": None, "payment_method": "cod"}
q = call("POST", "orders/preview/", choice, buyer_token)[1]
body = {**choice, "items": [{"product": i["product"], "quantity": i["quantity"], "unit_price_iqd": i["unit_price_iqd"]} for i in q["items"]], "delivery_fee_iqd": q["delivery_fee_iqd"], "total_iqd": q["total_iqd"]}
lost = f"e2e-key-{STAMP}-lost"
count = Order.objects.count()
call("POST", "orders/", body, buyer_token, lost)  # the answer is "lost": only the key and the body are kept
check("lookup finds the order", call("GET", "orders/lookup/", None, buyer_token, lost)[0], 200)
check("retry returns the same order", (call("POST", "orders/", body, buyer_token, lost)[0], Order.objects.count()), (200, count + 1))
check("same key, other payload", call("POST", "orders/", {**body, "total_iqd": 1}, buyer_token, lost)[1]["error"]["code"], "idempotency_conflict")
never = f"e2e-key-{STAMP}-never"
check("lookup of a request that never arrived creates nothing", (call("GET", "orders/lookup/", None, buyer_token, never)[0], Order.objects.count()), (404, count + 1))
call("POST", "cart/items/", {"product": maker["ready"], "quantity": 1}, buyer_token)
check("giving the attempt up", call("POST", "orders/abandon/", None, buyer_token, never)[0], 204)
check("the abandoned key can never place", call("POST", "orders/", body, buyer_token, never)[1]["error"]["code"], "attempt_abandoned")
check("abandoning an attempt that made an order returns it", call("POST", "orders/abandon/", None, buyer_token, lost)[0], 200)
check("another account sees nothing", (call("GET", "orders/lookup/", None, buyer2_token, lost)[0], call("GET", f"orders/{Order.objects.latest('id').pk}/", None, buyer2_token)[0]), (404, 404))
call("DELETE", "cart/", None, buyer_token)

print("== 9. Forgery and isolation")
call("POST", "cart/items/", {"product": maker["ready"], "quantity": 1}, buyer_token)
quote = call("POST", "orders/preview/", choice, buyer_token)[1]
forged = {**choice, "items": [{"product": quote["items"][0]["product"], "quantity": 1, "unit_price_iqd": 1}], "delivery_fee_iqd": 0, "total_iqd": 1}
check("a forged price is refused", call("POST", "orders/", forged, buyer_token, f"e2e-key-{STAMP}-forged")[1]["error"]["code"], "price_changed")
check("a forged status is refused", call("POST", "orders/", {**forged, "status": "delivered"}, buyer_token, f"e2e-key-{STAMP}-forged2")[0], 400)
check("a guest cannot order", call("POST", "orders/", forged)[0], 401)
call("DELETE", "cart/", None, buyer_token)
mine = Order.objects.filter(customer_id=buyer_id).latest("id").pk
check("another Customer cannot read, pay or cancel", [call("GET", f"orders/{mine}/", None, buyer2_token)[0], call("POST", f"orders/{mine}/pay/", {"outcome": "success"}, buyer2_token)[0], call("POST", f"orders/{mine}/cancel/", None, buyer2_token)[0]], [404, 404, 404])
check("a plain account cannot use the shop's steps", step(mine, "confirm", who={"token": buyer2_token})[0], 403)
check("a Customer cannot use the shop's side", call("GET", "artisans/orders/", None, buyer_token)[0], 403)

print("== 10. Notices, read state, ledger")
mark(buyer_id)
call("POST", "artisans/notifications/?scope=orders", None, buyer_token)
me = call("GET", "artisans/me/", None, buyer_token)[1]
check("customer counters", (me["unread_order_notices"], me["unread_shop_order_notices"]), (0, 0))
for note in Notification.objects.filter(kind__regex="^(shop_)?order_"):
    check("notice holds only the order number", note.message.startswith("DK-") and len(note.message) == 9, True)
check("orders in total", Order.objects.count() > 10, True)
invariants("final")
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
