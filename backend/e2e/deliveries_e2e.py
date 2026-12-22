"""Phase 11 end to end over HTTP against a disposable server and database, checking the database after each
step: stock, payment, timeline, notices, audit and attempts. Usage (from backend/, with the environment of
`scripts/demo-env.sh server`): deliveries_e2e.py <file containing the Super Admin password>

Accounts are made in this process (the register endpoint allows ten an hour) and their tokens minted with
`accounts.tokens`; everything else goes through the API. Refuses anything but dastkar_demo_*."""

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
from django.db import connection  # noqa: E402

with connection.cursor() as cursor:
    cursor.execute("SELECT current_database()")
    assert cursor.fetchone()[0].startswith("dastkar_demo_"), "REFUSED: not a disposable database"

from PIL import Image  # noqa: E402

from accounts.models import AuditLog, User  # noqa: E402
from accounts.tokens import AccessToken  # noqa: E402
from artisans.models import Notification, Product  # noqa: E402
from deliveries.models import Delivery, DriverProfile  # noqa: E402
from orders.models import Order, OrderEvent  # noqa: E402

BASE = os.environ.get("E2E_BASE", "http://127.0.0.1:8001/api/")
PW = Path(sys.argv[1]).read_text()
STAMP = str(int(time.time()))[-7:]
passed = failed = 0


def call(method, path, who=None, body=None, key=None, raw=None, kind="application/json"):
    headers = {"Content-Type": kind}
    if who is not None:
        headers["Authorization"] = f"Bearer {AccessToken.for_user(User.objects.get(pk=who))}"
    if key:
        headers["Idempotency-Key"] = key
    data = raw if raw is not None else None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + path, data, headers, method=method)) as r:
            text = r.read()
            return r.status, json.loads(text) if text and r.headers.get_content_type() == "application/json" else {}
    except urllib.error.HTTPError as e:
        text = e.read()
        try:
            return e.code, json.loads(text) if text else {}
        except ValueError:
            return e.code, {"raw": text[:200].decode(errors="replace")}


def check(name, got, want):
    global passed, failed
    good = got == want
    passed, failed = passed + good, failed + (not good)
    print(("PASS  " if good else "FAIL  ") + name + ("" if good else f": got {got!r}, wanted {want!r}"))


def code(answer):
    status, body = answer
    return status, (body.get("error") or {}).get("code")


def ok(answer, *statuses):
    status, body = answer
    assert status in (statuses or (200, 201, 204)), (status, body)
    return body


def section(title):
    print(f"--- {title}")


def person(tag, n, **flags):
    user = User.objects.create_user(
        email=f"{tag}{STAMP}@example.test", password=PW, full_name=f"{tag.title()} {STAMP}", phone_number=f"+9647{n:02d}{STAMP}", **flags
    )
    return user.pk


root = User.objects.get(email="root@example.test").pk
ok(call("POST", "auth/login/", body={"email": "root@example.test", "password": PW}))
cats = ok(call("GET", "catalog/categories/"))["results"]
craft = next(c for c in cats if c["name"] == "Handmade Crafts")
sub = next(s for s in ok(call("GET", f"catalog/categories/{craft['id']}/"))["subcategories"] if s["name"] == "Pottery and ceramics")["id"]
buf = io.BytesIO()
Image.new("RGB", (96, 96), "teal").save(buf, "PNG")
PNG = b'--b\r\nContent-Disposition: form-data; name="image"; filename="a.png"\r\nContent-Type: image/png\r\n\r\n' + buf.getvalue() + b"\r\n--b--\r\n"
MULTI = "multipart/form-data; boundary=b"


def shop(tag, n):
    uid = person(tag, n)
    ok(call("POST", "artisans/application/", uid, {}))
    ok(call("PATCH", "artisans/application/", uid, {
        "business_name": f"{tag.title()} {STAMP}", "description": "d", "operates_from": "home", "city": "Erbil", "district": "Ankawa",
        "public_phone": f"0750{n}{STAMP[-6:]}", "accept_terms": True, "accept_public_phone": True, "specialties": [sub],
    }))  # fmt: skip
    app = ok(call("POST", "artisans/application/submit/", uid, {}))["id"]
    ok(call("POST", f"admin/artisans/applications/{app}/approve/", root, {"specialties": [{"subcategory": sub, "approved": True, "reason": ""}]}))
    ok(call("PATCH", "artisans/shop/", uid, {
        "offers_delivery": True, "delivery_fee_iqd": 2500, "offers_pickup": True, "pickup_instructions": "Ring", "accepts_custom_orders": True,
    }))  # fmt: skip
    return uid


maker, rival = shop("maker", 1), shop("rival", 2)
slug = ok(call("GET", "artisans/shop/", maker))["slug"]
product = ok(call("POST", "artisans/products/", maker, {
    "subcategory": sub, "title": "Cup", "description": "d", "price_iqd": 9000, "stock_quantity": 60, "is_customizable": True,
    "attributes": {"materials": "Clay"},
}))["id"]  # fmt: skip
ok(call("POST", f"artisans/products/{product}/images/", maker, raw=PNG, kind=MULTI))
ok(call("POST", f"artisans/products/{product}/publish/", maker, {}))

buyers = [person(f"buyer{i}", 10 + i) for i in range(3)]
addresses = {
    b: ok(call("POST", "addresses/", b, {"recipient_name": "Recipient Person", "phone": "07501112233", "city": "Erbil", "district": "Iskan", "details": "House 9"}))["id"]
    for b in buyers
}
stranger = person("stranger", 20)
manager = ok(call("POST", "admin/admins/", root, {
    "email": f"manager{STAMP}@example.test", "full_name": "Manager", "phone_number": f"+9647{21:02d}{STAMP}", "password": PW,
    "permissions": ["manage_drivers", "manage_users"],
}), 201)["id"]  # fmt: skip
drivers = [person(f"driver{i}", 30 + i) for i in range(1, 4)]
d1, d2, d3 = drivers

section("Driver role, profile and work phone")
check("the profile is for Drivers only", code(call("GET", "driver/profile/", d1)), (403, "permission_denied"))
for d in drivers:
    ok(call("PATCH", f"admin/users/{d}/", root, {"is_driver": True}))
check("availability is off by default", ok(call("GET", "driver/profile/", d1))["available"], False)
check("no availability without a number", code(call("PATCH", "driver/profile/", d1, {"available": True}))[0], 400)
check("a number needs consent", call("PATCH", "driver/profile/", d1, {"work_phone": "07509990001"})[0], 400)
for i, d in enumerate(drivers, 1):
    ok(call("PATCH", "driver/profile/", d, {"work_phone": f"0750999000{i}", "accept_work_phone": True, "available": True}))
check("unknown profile fields are refused", call("PATCH", "driver/profile/", d1, {"is_driver": False})[0], 400)
check("the pickup point is the shop's own", code(call("GET", "artisans/pickup-point/", d1)), (403, "permission_denied"))
ok(call("PUT", "artisans/pickup-point/", maker, {"city": "Erbil", "district": "Ankawa", "address": "Workshop lane 3", "directions": "Blue door"}))
check("another shop sees only its own point", ok(call("GET", "artisans/pickup-point/", rival))["pickup_point"], None)
public = json.dumps(ok(call("GET", f"shops/{slug}/")))
check("the public shop never carries the pickup address", "Workshop lane" in public, False)

offers_by = {maker: 0, root: 0}


def side(who):
    return "admin" if who == root else "artisans"


def ref(d):
    return DriverProfile.objects.get(user=d).ref


def offer(order, d, number, who=None):
    who = who or (maker if offers_by[maker] < 17 else root)
    offers_by[who] += 1
    return call("POST", f"{side(who)}/orders/{order}/driver/", who, {"driver": ref(d), "attempt": number})


def step(d, delivery, action, body=None):
    return call("POST", f"driver/deliveries/{delivery}/{action}/", d, body or {})


def shop_step(order, action, body=None):
    return call("POST", f"artisans/orders/{order}/{action}/", maker, body or {})


def place(buyer, method="cod", fulfillment="delivery", disclose=True, advance=True):
    ok(call("POST", "cart/items/", buyer, {"product": product, "quantity": 1}))
    choice = {"fulfillment": fulfillment, "address": addresses[buyer] if fulfillment == "delivery" else None, "payment_method": method}
    quote = ok(call("POST", "orders/preview/", buyer, choice))
    body = {
        **choice,
        "items": [{"product": i["product"], "quantity": i["quantity"], "unit_price_iqd": i["unit_price_iqd"]} for i in quote["items"]],
        "delivery_fee_iqd": quote["delivery_fee_iqd"], "total_iqd": quote["total_iqd"],
    }  # fmt: skip
    if disclose and fulfillment == "delivery":
        body["driver_disclosure"] = "v1"
    oid = ok(call("POST", "orders/", buyer, body, key=uuid.uuid4().hex), 201)["id"]
    if method == "simulated":
        ok(call("POST", f"orders/{oid}/pay/", buyer, {"outcome": "success"}))
    if advance:
        ok(shop_step(oid, "confirm"))
        ok(shop_step(oid, "prepare"))
    return oid


def stock():
    p = Product.objects.get(pk=product)
    return p.stock_quantity, p.reserved_quantity


def snap(order):
    """Everything a repeated request must leave alone."""
    o = Order.objects.get(pk=order)
    return (
        o.status, o.payment_status, o.stock_state, stock(), OrderEvent.objects.filter(order=o).count(),
        Notification.objects.filter(message=o.number).count(),
        AuditLog.objects.filter(object_type="order", object_id=order).count(),
        [(a.attempt_no, a.driver_id, a.outcome, bool(a.accepted_at), bool(a.ready_at), bool(a.collected_at), a.failure_count)
         for a in Delivery.objects.filter(order=o).order_by("attempt_no")],
    )  # fmt: skip


def again(name, order, fn, want=200):
    before = snap(order)
    status = fn()[0]
    check(f"repeating {name} changes nothing", (status, snap(order)), (want, before))


def refused(name, order, fn, want):
    before = snap(order)
    check(name, code(fn()), want)
    check(f"{name}: nothing changed", snap(order), before)


def latest(order):
    return Delivery.objects.filter(order=order).order_by("-attempt_no").first()


def to_collected(order, d, number=1, who=None):
    ok(offer(order, d, number, who))
    pk = latest(order).pk
    ok(step(d, pk, "accept"))
    ok(shop_step(order, "driver/ready", {"attempt": number}))
    ok(step(d, pk, "collect"))
    return pk


def view(d, delivery):
    return ok(call("GET", f"driver/deliveries/{delivery}/", d))


def total(order):
    return Order.objects.get(pk=order).total_iqd


section("Cash on delivery by a Driver")
before_stock = stock()
o = place(buyers[0])
check("the order reserves one", stock(), (before_stock[0], before_stock[1] + 1))
entry = ok(call("GET", f"artisans/orders/{o}/drivers/?search=driver1", maker))["results"]
check("the directory names a reference and a name only", [sorted(e) for e in entry], [["driver", "name"]])
check("the reference is not the account id", entry[0]["driver"] == str(d1), False)
check("a NUL in the search is a 400, not a crash", call("GET", f"artisans/orders/{o}/drivers/?search=%00", maker)[0], 400)
check("another shop cannot list Drivers for it", call("GET", f"artisans/orders/{o}/drivers/", rival)[0], 404)
refused("a forged reference", o, lambda: call("POST", f"artisans/orders/{o}/driver/", maker, {"driver": "forged", "attempt": 1}), (409, "driver_unavailable"))
refused("a skipped attempt number", o, lambda: offer(o, d1, 7, maker), (409, "delivery_changed"))
check("the offer", offer(o, d1, 1)[0], 201)
pk = latest(o).pk
again("the offer", o, lambda: offer(o, d1, 1))
refused("the same number for another Driver", o, lambda: offer(o, d2, 1), (409, "delivery_changed"))
offered = view(d1, pk)
check("an offer shows districts, count and cash only", (sorted(offered["pickup"]), sorted(offered["dropoff"]), "recipient" in offered, "shop_phone" in offered), (["city", "district"], ["city", "district"], False, False))
check("another Driver gets nothing", (call("GET", f"driver/deliveries/{pk}/", d2)[0], step(d2, pk, "accept")[0]), (404, 404))
check("a huge id is simply not found", call("GET", "driver/deliveries/999999999999999999999/", d1)[0], 404)
refused("collecting an unaccepted offer", o, lambda: step(d1, pk, "collect"), (409, "invalid_transition"))
check("accept", step(d1, pk, "accept")[0], 200)
again("accept", o, lambda: step(d1, pk, "accept"))
accepted = view(d1, pk)
check("accepted adds the pickup address, not the recipient", (accepted["pickup"].get("address"), "recipient" in accepted), ("Workshop lane 3", False))
refused("collecting before the shop says ready", o, lambda: step(d1, pk, "collect"), (409, "not_ready"))
check("an open attempt hides the shop's own dispatch", ok(call("GET", f"artisans/orders/{o}/", maker))["actions"].count("dispatch"), 0)
refused("the shop dispatching over a Driver", o, lambda: shop_step(o, "dispatch"), (409, "driver_assigned"))
check("ready", shop_step(o, "driver/ready", {"attempt": 1})[0], 200)
again("ready", o, lambda: shop_step(o, "driver/ready", {"attempt": 1}))
check("collect", step(d1, pk, "collect")[0], 200)
again("collect", o, lambda: step(d1, pk, "collect"))
check("collection dispatches the order", (Order.objects.get(pk=o).status, stock()), ("out_for_delivery", (before_stock[0], before_stock[1] + 1)))
collected = view(d1, pk)
check("the recipient appears with collection", collected["recipient"]["name"], "Recipient Person")
mine = ok(call("GET", f"orders/{o}/delivery/", buyers[0]))["delivery"]
check("the Customer sees the Driver", (mine["state"], mine["driver"]["work_phone"]), ("on_the_way", "+9647509990001"))
check("no one else does", (call("GET", f"orders/{o}/delivery/", stranger)[0], call("GET", f"orders/{o}/delivery/", buyers[1])[0]), (404, 404))
for name, fn in [
    ("the Customer cannot cancel goods a Driver holds", lambda: call("POST", f"orders/{o}/cancel/", buyers[0], {})),
    ("nor the shop", lambda: shop_step(o, "cancel", {"reason": "x"})),
    ("nor the Super Admin", lambda: call("POST", f"admin/orders/{o}/cancel/", root, {"reason": "x"})),
]:
    before = snap(o)
    check(name, (fn()[0] in (409, 400), snap(o) == before), (True, True))
refused("a wrong cash amount", o, lambda: step(d1, pk, "deliver", {"cash_iqd": total(o) - 1}), (409, "amount_mismatch"))
check("no amount at all", step(d1, pk, "deliver")[0], 400)
for bad in ({"cash_iqd": -1}, {"cash_iqd": "x"}, {"cash_iqd": total(o), "paid": True}):
    check(f"malformed {sorted(bad)} is a 400", step(d1, pk, "deliver", bad)[0], 400)
check("an enormous amount is refused as not matching, not crashed on", code(step(d1, pk, "deliver", {"cash_iqd": 10**30})), (409, "amount_mismatch"))
check("deliver", step(d1, pk, "deliver", {"cash_iqd": total(o)})[0], 200)
done = Order.objects.get(pk=o)
check("delivered, paid, stock consumed once", (done.status, done.payment_status, done.stock_state, stock()), ("delivered", "paid", "consumed", (before_stock[0] - 1, before_stock[1])))
again("deliver", o, lambda: step(d1, pk, "deliver", {"cash_iqd": total(o)}))
check("a closed delivery keeps history only", sorted(set(view(d1, pk)) & {"recipient", "pickup", "shop_phone", "items"}), [])
check("the Customer's contact goes with it", ok(call("GET", f"orders/{o}/delivery/", buyers[0]))["delivery"], None)

section("Simulated prepaid by a Driver")
before_stock = stock()
o = place(buyers[0], method="simulated")
pk = to_collected(o, d1)
check("no cash to collect", view(d1, pk)["cash_to_collect_iqd"], 0)
refused("cash on a prepaid order", o, lambda: step(d1, pk, "deliver", {"cash_iqd": 0}), (400, "validation_error"))
ok(step(d1, pk, "deliver"))
done = Order.objects.get(pk=o)
check("delivered and still simulated paid", (done.status, done.payment_status, stock()), ("delivered", "paid", (before_stock[0] - 1, before_stock[1])))
again("deliver", o, lambda: step(d1, pk, "deliver"))

section("Artisan delivery and Customer pickup still work")
before_stock = stock()
o = place(buyers[0])
for action in ("dispatch", "complete"):
    ok(shop_step(o, action))
check("the shop delivers itself", (Order.objects.get(pk=o).status, stock()), ("delivered", (before_stock[0] - 1, before_stock[1])))
before_stock = stock()
o = place(buyers[0], fulfillment="pickup")
refused("a pickup order has no Driver", o, lambda: offer(o, d1, 1), (409, "order_not_assignable"))
for action in ("ready", "complete"):
    ok(shop_step(o, action))
check("pickup completes", (Order.objects.get(pk=o).status, stock()), ("delivered", (before_stock[0] - 1, before_stock[1])))
o = place(buyers[0], disclose=False)
refused("an order without the disclosure", o, lambda: offer(o, d1, 1), (409, "order_not_assignable"))
ok(shop_step(o, "cancel", {"reason": "x"}))

section("Custom-origin order")
before_stock = stock()
rid = ok(call("POST", "custom/requests/", buyers[1], {"shop": slug, "subcategory": sub, "title": "Named bowl", "description": "With my name", "quantity": 1}), 201)["id"]
ok(call("POST", f"custom/requests/{rid}/images/", buyers[1], raw=PNG, kind=MULTI), 201)
ok(call("POST", f"custom/requests/{rid}/submit/", buyers[1], {}))
quoted = ok(call("POST", f"custom/shop/requests/{rid}/quote/", maker, {"unit_price_iqd": 25000, "completion_days": 5, "terms": "t", "expected_revision": 0}))
qid = quoted["quotes"][0]["id"]
body = {"fulfillment": "delivery", "address": addresses[buyers[1]], "payment_method": "cod", "unit_price_iqd": 25000, "quantity": 1,
        "delivery_fee_iqd": 2500, "total_iqd": 27500, "driver_disclosure": "v1"}  # fmt: skip
accept = f"custom/requests/{rid}/quotes/{qid}/accept/"
o = ok(call("POST", accept, buyers[1], body), 201)["id"]
check("accepting again returns the same order", ok(call("POST", accept, buyers[1], body))["id"], o)
check("the order keeps its request", ok(call("GET", f"custom/requests/{rid}/", buyers[1]))["order"]["id"], o)
ok(shop_step(o, "prepare"))
pk = to_collected(o, d1)
line = view(d1, pk)["items"][0]
check("a custom line has no title for the Driver", (line["custom"], line["title"]), (True, None))
whole = json.dumps(view(d1, pk))
check("nothing of the request reaches the Driver", any(t in whole for t in ("Named bowl", "With my name", "CR-")), False)
picture = ok(call("GET", f"custom/requests/{rid}/", buyers[1]))["images"][0]["url"].split("/api/")[-1]
check("nor its picture", call("GET", picture, d1)[0] in (403, 404), True)
check("nor the request", (call("GET", f"custom/requests/{rid}/", d1)[0], call("GET", f"custom/shop/requests/{rid}/", d1)[0] ), (404, 403))
conv = ok(call("POST", "messages/conversations/", buyers[1], {"kind": "custom", "request": rid, "body": "Hello"}, key=uuid.uuid4().hex), 201)["conversation"]["ref"]
check("Drivers get no access to conversations", call("GET", f"messages/conversations/{conv}/", d1)[0], 404)
ok(step(d1, pk, "deliver", {"cash_iqd": 27500}))
check("delivered without touching stock", (Order.objects.get(pk=o).status, stock()), ("delivered", before_stock))
check("the conversation is still the Customer's", call("GET", f"messages/conversations/{conv}/", buyers[1])[0], 200)

section("Decline, release, withdraw and the Super Admin's offers")
o = place(buyers[0])
ok(offer(o, d2, 1))
pk = latest(o).pk
ok(step(d2, pk, "decline"))
again("decline", o, lambda: step(d2, pk, "decline"))
refused("a Driver who declined is not offered it again", o, lambda: offer(o, d2, 2), (409, "driver_unavailable"))
ok(offer(o, d3, 2))
pk = latest(o).pk
ok(step(d3, pk, "accept"))
ok(step(d3, pk, "release"))
again("release", o, lambda: step(d3, pk, "release"))
refused("nor one who gave it back", o, lambda: offer(o, d3, 3), (409, "driver_unavailable"))
before = snap(o)
check("the Super Admin offers it", offer(o, d1, 3, root)[0], 201)
check("audited and told to the shop", (snap(o)[6] - before[6], Notification.objects.filter(user_id=maker, kind="shop_order_admin_offer", message=Order.objects.get(pk=o).number).count()), (1, 1))
check("a manager of Drivers is not the Super Admin", (
    call("POST", f"admin/orders/{o}/driver/withdraw/", manager, {"attempt": 3})[0],
    call("GET", f"admin/orders/{o}/driver/", manager)[0],
    call("POST", f"admin/orders/{o}/driver/write-off/", manager, {"attempt": 3, "confirm": True, "reason": "x"})[0],
    call("POST", f"admin/orders/{o}/driver/withdraw/", d1, {"attempt": 3})[0],
    call("POST", f"admin/orders/{o}/driver/withdraw/", maker, {"attempt": 3})[0],
), (403, 403, 403, 403, 403))
check("another shop cannot withdraw it", call("POST", f"artisans/orders/{o}/driver/withdraw/", rival, {"attempt": 3})[0], 404)
ok(call("POST", f"admin/orders/{o}/driver/withdraw/", root, {"attempt": 3}))
again("withdraw", o, lambda: call("POST", f"admin/orders/{o}/driver/withdraw/", root, {"attempt": 3}))
check("the withdrawn Driver has only history", sorted(set(view(d1, latest(o).pk)) & {"recipient", "pickup", "shop_phone"}), [])
ok(offer(o, d1, 4))
pk = latest(o).pk
ok(shop_step(o, "driver/withdraw", {"attempt": 4}))
refused("accepting a withdrawn offer", o, lambda: step(d1, pk, "accept"), (409, "delivery_closed"))
ok(offer(o, d1, 5, root))
ok(shop_step(o, "driver/withdraw", {"attempt": 5}))
refused("the sixth offer in a day", o, lambda: offer(o, d1, 6, root), (409, "offer_limit"))
ok(shop_step(o, "cancel", {"reason": "x"}))

section("The five-delivery limit")
held = []
for i in range(5):
    order = place(buyers[i % 3])
    ok(offer(order, d2, 1))
    ok(step(d2, latest(order).pk, "accept"))
    held.append(order)
sixth = place(buyers[2])
refused("a Driver with five is not offered more", sixth, lambda: offer(sixth, d2, 1), (409, "driver_unavailable"))
check("and is left out of the directory", [e["name"] for e in ok(call("GET", f"artisans/orders/{sixth}/drivers/?search=driver2", maker))["results"]], [])
check("the work phone cannot be cleared with work in hand", code(call("PATCH", "driver/profile/", d2, {"work_phone": "", "available": False})), (409, "work_phone_in_use"))
for order in [*held, sixth]:
    ok(shop_step(order, "cancel", {"reason": "x"}))
check("cancelling closes the attempts", sorted({latest(order).outcome for order in held}), ["order_cancelled"])

section("Failure, verified return, reassignment and recollection")
before_stock = stock()
o = place(buyers[0])
pk = to_collected(o, d1)
report = {"failure": 1, "reason": "unreachable"}
check("a failed try", step(d1, pk, "fail", report)[0], 200)
again("the failed try", o, lambda: step(d1, pk, "fail", report))
refused("a skipped try number", o, lambda: step(d1, pk, "fail", {"failure": 5, "reason": "other"}), (409, "delivery_changed"))
for bad in ({"failure": 0, "reason": "lost"}, {"failure": 2, "reason": "gone"}, {"failure": 2}):
    check(f"a malformed report {bad} is a 400", step(d1, pk, "fail", bad)[0], 400)
check("the goods stay reserved and with the Driver", (Order.objects.get(pk=o).status, stock(), "recipient" in view(d1, pk)), ("out_for_delivery", (before_stock[0], before_stock[1] + 1), True))
check("a confirmation is required", call("POST", f"artisans/orders/{o}/driver/returned/", maker, {"attempt": 1, "confirm": False})[0], 400)
check("the Super Admin does not confirm for an available shop", code(call("POST", f"admin/orders/{o}/driver/returned/", root, {"attempt": 1, "confirm": True, "reason": "x"})), (409, "shop_must_confirm"))
returned = lambda: call("POST", f"artisans/orders/{o}/driver/returned/", maker, {"attempt": 1, "confirm": True})
check("the shop confirms the return", returned()[0], 200)
again("the return", o, returned)
check("returned: still reserved, contact gone", (stock(), ok(call("GET", f"orders/{o}/delivery/", buyers[0]))["delivery"], "recipient" in view(d1, pk)), ((before_stock[0], before_stock[1] + 1), {"state": "returned", "driver": None}, False))
pk2 = to_collected(o, d3, 2)
check("collected again, the Customer is told again", Notification.objects.filter(user_id=buyers[0], kind="order_out", message=Order.objects.get(pk=o).number).count(), 2)
ok(step(d3, pk2, "deliver", {"cash_iqd": total(o)}))
check("delivered after reassignment, consumed once", (Order.objects.get(pk=o).status, stock()), ("delivered", (before_stock[0] - 1, before_stock[1])))

section("After a return: the shop completes, or cancels")
for ending, expected in [("complete", ("delivered", "consumed")), ("cancel", ("cancelled", "released"))]:
    before_stock = stock()
    o = place(buyers[0])
    pk = to_collected(o, d1)
    ok(step(d1, pk, "fail", {"failure": 1, "reason": "refused"}))
    ok(call("POST", f"artisans/orders/{o}/driver/returned/", maker, {"attempt": 1, "confirm": True}))
    ok(shop_step(o, ending, {"reason": "x"} if ending == "cancel" else {}))
    done = Order.objects.get(pk=o)
    want = (before_stock[0] - 1, before_stock[1]) if ending == "complete" else before_stock
    check(f"{ending} after a return", ((done.status, done.stock_state), stock()), (expected, want))
    check(f"{ending}: stock moved once", shop_step(o, ending, {"reason": "x"} if ending == "cancel" else {})[0] in (200, 409), True)
    check(f"{ending}: repeated, stock the same", stock(), want)

section("Driver revocation before and after collection")
before_stock = stock()
o = place(buyers[0])
ok(offer(o, d3, 1))
pk = latest(o).pk
ok(step(d3, pk, "accept"))
ok(call("PATCH", f"admin/users/{d3}/", root, {"is_driver": False}))
check("before collection the attempt closes, the order stays", (latest(o).outcome, Order.objects.get(pk=o).status, stock()), ("revoked", "preparing", (before_stock[0], before_stock[1] + 1)))
check("the former Driver is refused", call("GET", f"driver/deliveries/{pk}/", d3)[0], 403)
ok(call("PATCH", f"admin/users/{d3}/", root, {"is_driver": True}))
check("restored, the old attempt stays gone", (call("GET", f"driver/deliveries/{pk}/", d3)[0], step(d3, pk, "collect")[0]), (404, 404))
check("availability stays off after restoring", ok(call("GET", "driver/profile/", d3))["available"], False)
ok(shop_step(o, "cancel", {"reason": "x"}))

o = place(buyers[0])
ok(call("PATCH", "driver/profile/", d3, {"available": True}))
pk = to_collected(o, d3)
number = Order.objects.get(pk=o).number
ok(call("PATCH", f"admin/users/{d3}/", root, {"status": "suspended"}))
check("after collection the attempt freezes open", (latest(o).revoked_at is not None, latest(o).closed_at, stock()), (True, None, (before_stock[0], before_stock[1] + 1)))
check("the revoked Driver gets nothing", call("GET", f"driver/deliveries/{pk}/", d3)[0], 401)
check("the Customer learns only that it stopped", ok(call("GET", f"orders/{o}/delivery/", buyers[0]))["delivery"], {"state": "interrupted", "driver": None})
kinds = sorted(Notification.objects.filter(message=number, kind__in=["shop_order_driver_revoked", "order_delivery_interrupted"]).values_list("kind", flat=True))
check("one revocation notice each, to shop and Customer", kinds, ["order_delivery_interrupted", "shop_order_driver_revoked"])
check("the shop keeps the phone to get its goods back", ok(call("GET", f"artisans/orders/{o}/driver/", maker))["results"][0]["driver"]["work_phone"], "+9647509990003")
check("and is told the Driver was removed", ok(call("GET", f"artisans/orders/{o}/driver/", maker))["results"][0]["revoked"], True)
listed = ok(call("GET", f"admin/orders/{o}/", root))
check("the Super Admin sees it needs attention", (listed["stuck_reason"], listed["actions"]), ("driver_revoked", []))
refused("nobody can cancel revoked custody", o, lambda: call("POST", f"admin/orders/{o}/cancel/", root, {"reason": "x"}), (409, "goods_with_driver"))
ok(call("PATCH", f"admin/users/{d3}/", root, {"status": "active"}))
check("reactivated, still nothing back", call("GET", f"driver/deliveries/{pk}/", d3)[0], 404)
check("and no new work while custody is unresolved", code(call("PATCH", "driver/profile/", d3, {"available": True})), (409, "unresolved_delivery"))
ok(call("POST", f"artisans/orders/{o}/driver/returned/", maker, {"attempt": 1, "confirm": True}))
ok(call("PATCH", "driver/profile/", d3, {"available": True}))
ok(shop_step(o, "cancel", {"reason": "x"}))
check("resolved: released once", stock(), before_stock)

section("The shop unavailable before and after collection")
o = place(buyers[0])
ok(offer(o, d1, 1))
pk = latest(o).pk
ok(step(d1, pk, "accept"))
ok(shop_step(o, "driver/ready", {"attempt": 1}))
ok(call("PATCH", f"admin/users/{maker}/", root, {"status": "suspended"}))
refused("collection needs an available shop", o, lambda: step(d1, pk, "collect"), (409, "shop_unavailable"))
ok(call("PATCH", f"admin/users/{maker}/", root, {"status": "active"}))
ok(step(d1, pk, "collect"))
ok(call("PATCH", f"admin/users/{maker}/", root, {"status": "suspended"}))
check("after collection the Driver can still deliver", step(d1, pk, "deliver", {"cash_iqd": total(o)})[0], 200)
ok(call("PATCH", f"admin/users/{maker}/", root, {"status": "active"}))
before_stock = stock()
o = place(buyers[0])
pk = to_collected(o, d1)
ok(step(d1, pk, "fail", {"failure": 1, "reason": "wrong_address"}))
ok(call("PATCH", f"admin/users/{maker}/", root, {"status": "suspended"}))
confirm = lambda: call("POST", f"admin/orders/{o}/driver/returned/", root, {"attempt": 1, "confirm": True, "reason": "Shop closed"})
check("the Super Admin confirms the return instead", confirm()[0], 200)
again("the admin's return", o, confirm)
check("audited once", AuditLog.objects.filter(object_id=o, action="delivery_returned").count(), 1)
ok(call("PATCH", f"admin/users/{maker}/", root, {"status": "active"}))
ok(shop_step(o, "cancel", {"reason": "x"}))
check("released once", stock(), before_stock)

section("Recorded delivery and write-off")
for method in ("cod", "simulated"):
    before_stock = stock()
    o = place(buyers[0], method=method)
    pk = to_collected(o, d1)
    exception = {"attempt": 1, "confirm": True, "reason": "Confirmed by phone"}
    refused("recording needs a failed or revoked delivery", o, lambda: call("POST", f"admin/orders/{o}/driver/delivered/", root, exception), (409, "resolution_not_allowed"))
    ok(step(d1, pk, "fail", {"failure": 1, "reason": "other"}))
    check("a reason is required", call("POST", f"admin/orders/{o}/driver/delivered/", root, {"attempt": 1, "confirm": True, "reason": "  "})[0], 400)
    if method == "cod":
        refused("recording with the wrong cash", o, lambda: call("POST", f"admin/orders/{o}/driver/delivered/", root, {**exception, "cash_iqd": 1}), (409, "amount_mismatch"))
        exception["cash_iqd"] = total(o)
    record = lambda: call("POST", f"admin/orders/{o}/driver/delivered/", root, exception)
    check(f"recorded ({method})", record()[0], 200)
    done = Order.objects.get(pk=o)
    check(f"recorded ({method}): delivered, paid, consumed once", (done.status, done.payment_status, stock()), ("delivered", "paid", (before_stock[0] - 1, before_stock[1])))
    again("the recorded delivery", o, record)
    check("audited once", AuditLog.objects.filter(object_id=o, action="delivery_recorded").count(), 1)

for method, payment in (("cod", "voided"), ("simulated", "refunded")):
    before_stock = stock()
    o = place(buyers[0], method=method)
    pk = to_collected(o, d1)
    ok(step(d1, pk, "fail", {"failure": 1, "reason": "lost"}))
    write = lambda: call("POST", f"admin/orders/{o}/driver/write-off/", root, {"attempt": 1, "confirm": True, "reason": "Lost on the road"})
    check(f"written off ({method})", write()[0], 200)
    done = Order.objects.get(pk=o)
    check("lost goods leave stock for good", (done.status, done.stock_state, done.payment_status, stock()), ("cancelled", "lost", payment, (before_stock[0] - 1, before_stock[1])))
    again("the write-off", o, write)
    check("audited once", AuditLog.objects.filter(object_id=o, action="delivery_written_off").count(), 1)
    check("the reason stays in the audit log", "Lost on the road" in json.dumps(ok(call("GET", f"orders/{o}/", buyers[0]))), False)

section("Unauthenticated and outsiders")
check("signed out", (call("GET", "driver/deliveries/")[0], call("GET", f"orders/{o}/delivery/")[0], call("GET", f"admin/orders/{o}/driver/")[0]), (401, 401, 401))
check("a Customer is not a Driver", call("GET", "driver/deliveries/", buyers[0])[0], 403)
check("no private detail in any notice", Notification.objects.filter(message__regex=r"(\+964|House|Workshop|Recipient)").count(), 0)
reserved = sum(i.quantity for x in Order.objects.filter(stock_state="held").prefetch_related("items") for i in x.items.all() if i.product_id == product)
check("reserved stock equals the open orders", stock()[1], reserved)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
