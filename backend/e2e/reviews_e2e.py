"""Phase 12.2 (reviews) end to end, against a disposable server and database. Usage (from backend/, with the same
environment as `scripts/demo-env.sh server`): reviews_e2e.py <file containing the Super Admin password>

Drives the HTTP API as Customers, an Artisan and the Super Admin through purchase, delivery, review, edit, withdrawal,
republication, rating discovery, renewal after a second delivery, hostile input and visibility changes, and reads
the database directly to check the review rows and what raw SQL may not do. Time moves only inside this process.
Refuses anything but a dastkar_demo_* database."""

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



from django.db import DatabaseError  # noqa: E402

from reviews.models import Review  # noqa: E402

LIST = "products/"


def deliver(token, product, maker_=None):
    pk, _, _ = place([(product, 1)], fulfillment="pickup", token=token)
    for action in ("confirm", "prepare", "ready", "complete"):
        assert step(pk, action, maker_)[0] == 200, action
    return pk


def refused_by_database(sql, params=()):
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql, params)
    except DatabaseError:
        return True
    return False


print("== 1. Before any purchase")
product = maker["ready"]
check("guest cannot review", call("POST", "reviews/", {"product": product, "rating": 5})[0], 401)
check("the super admin cannot review", call("POST", "reviews/", {"product": product, "rating": 5}, root)[0], 403)
check("no purchase, no review", call("POST", "reviews/", {"product": product, "rating": 5}, buyer_token)[0], 403)
check("nothing to review yet", call("GET", "reviews/pending/", None, buyer_token)[1]["count"], 0)
check("an unreviewed product has no rating", call("GET", f"products/{product}/")[1]["rating"]["count"], 0)

print("== 2. A pending order is not a purchase")
pending, _, _ = place([(product, 1)], fulfillment="pickup")
check("still not eligible", call("POST", "reviews/", {"product": product, "rating": 5}, buyer_token)[0], 403)
step(pending, "reject", reason="No stock today")

print("== 3. Delivered, then reviewed")
first = deliver(buyer_token, product)
check("pending lists the product once", [r["product"] for r in call("GET", "reviews/pending/", None, buyer_token)[1]["results"]], [product])
line = call("GET", f"orders/{first}/", None, buyer_token)[1]["items"][0]
check("the order offers a review", (line["can_review"], line["review"]), (True, None))
s, review = call("POST", "reviews/", {"product": product, "rating": 4, "body": "  Lovely bowl "}, buyer_token)
check("created", (s, review["body"], review["version"], review["edits_left"], review["state"]), (201, "Lovely bowl", 1, 3, "published"))
check("the same request again is a replay", call("POST", "reviews/", {"product": product, "rating": 4, "body": "Lovely bowl"}, buyer_token)[0], 200)
check("a different request is refused, not applied", call("POST", "reviews/", {"product": product, "rating": 1}, buyer_token)[0], 409)
check("one row", Review.objects.filter(customer_id=buyer_id).count(), 1)
row = Review.objects.get(ref=review["ref"])
event = OrderEvent.objects.get(order_id=first, to_status="delivered")
check("anchor and its delivery time are the event's", (row.order_item.order_id, row.anchor_delivered_at), (first, event.created_at))
public = call("GET", f"products/{product}/reviews/")[1]
check("public fields only", sorted(public["results"][0]), ["body", "created_on", "edited", "rating", "ref", "verified_buyer"])
check("no identity in the public list", any(x in json.dumps(public) for x in (buyer_email, buyer_phone, "DK-", "Buyer")), False)
detail = call("GET", f"products/{product}/")[1]["rating"]
check("detail rating", (detail["average"], detail["count"], detail["distribution"]["4"]), (4.0, 1, 1))
check("order line shows the review", call("GET", f"orders/{first}/", None, buyer_token)[1]["items"][0]["review"]["ref"], review["ref"])

print("== 4. Rating discovery")
other_product = maker2["ready"]
deliver(buyer2_token, other_product, maker2)
call("POST", "reviews/", {"product": other_product, "rating": 5}, buyer2_token)
ids = [p["id"] for p in call("GET", f"{LIST}?sort=rating")[1]["results"]]
check("highest first, unrated last", ids[:2], [other_product, product])
check("minimum filter", [p["id"] for p in call("GET", f"{LIST}?min_rating=5")[1]["results"]], [other_product])
check("unrated products never pass a minimum", maker["made"] in [p["id"] for p in call("GET", f"{LIST}?min_rating=1")[1]["results"]], False)
check("bad sort and bad minimum", (call("GET", f"{LIST}?sort=stars")[0], call("GET", f"{LIST}?min_rating=0")[0]), (400, 400))

print("== 5. Edit, withdraw, republish with strict versions")
ref = review["ref"]
s, r = call("PATCH", f"reviews/{ref}/", {"expected_version": 1, "rating": 2}, buyer_token)
check("edit", (s, r["version"], r["edits_left"]), (200, 2, 2))
s, r = call("PATCH", f"reviews/{ref}/", {"expected_version": 1, "rating": 3}, buyer_token)
check("a stale edit is a conflict with the current summary", (s, r["error"]["code"], r["error"]["review"]["version"]), (409, "review_changed", 2))
check("an unchanged edit costs nothing", call("PATCH", f"reviews/{ref}/", {"expected_version": 2, "rating": 2}, buyer_token)[1]["version"], 2)
check("withdraw", call("POST", f"reviews/{ref}/withdraw/", {"expected_version": 2}, buyer_token)[1]["state"], "withdrawn")
check("an old withdrawal is not repeated", call("POST", f"reviews/{ref}/withdraw/", {"expected_version": 2}, buyer_token)[1]["error"]["code"], "review_changed")
check("withdrawn reviews leave the aggregates", call("GET", f"products/{product}/")[1]["rating"]["count"], 0)
s, r = call("POST", f"reviews/{ref}/republish/", {"expected_version": 3}, buyer_token)
check("republish spends an edit", (s, r["state"], r["edits_left"]), (200, "published", 1))
check("back in the aggregates", call("GET", f"products/{product}/")[1]["rating"]["count"], 1)

print("== 6. Other people see nothing private")
missing = call("POST", f"reviews/{'0' * 24}/withdraw/", {"expected_version": 1}, buyer2_token)
foreign = call("POST", f"reviews/{ref}/withdraw/", {"expected_version": 1}, buyer2_token)
check("a foreign review is the same 404 as a missing one", (foreign[0], foreign == missing), (404, True))
check("a malformed reference is not a route", call("PATCH", "reviews/xyz/", {"expected_version": 1, "rating": 1}, buyer_token)[0], 404)
check("another account's list has no review", [r["ref"] for r in call("GET", "reviews/mine/", None, buyer2_token)[1]["results"]].count(ref), 0)

print("== 7. Hostile input")
def raw(body, token=buyer2_token):
    return call("POST", "reviews/", None, token, raw=body)[0]
for name, body, want in [
    ("NUL in the text", b'{"product": %d, "rating": 5, "body": "a\\u0000bc"}' % other_product, 400),
    ("a lone surrogate in the text", b'{"product": %d, "rating": 5, "body": "\\ud800abc"}' % other_product, 400),
    ("a lone surrogate as a field name", b'{"product": %d, "rating": 5, "\\ud800": 1}' % other_product, 400),
    ("invalid UTF-8", b'{"product": 1, "rating": 5, "body": "\xff\xfe"}', 400),
    ("a boolean rating", b'{"product": %d, "rating": true}' % other_product, 400),
    ("a numeric string rating", b'{"product": %d, "rating": "5"}' % other_product, 400),
    ("a float rating", b'{"product": %d, "rating": 5.0}' % other_product, 400),
    ("a list body", b'[1, 2]', 400),
    ("an oversized request", b'{"product": 1, "rating": 5, "body": "' + b"x" * 40000 + b'"}', 413),
    ("deep nesting", b"[" * 10000 + b"]" * 10000, 400),
]:
    check(name, raw(body), want)
check("nothing was stored by any of them", Review.objects.filter(customer_id=buyer2_id).count(), 1)

print("== 8. A second delivery renews the editing window, and adds no vote")
second = deliver(buyer_token, product)
s, r = call("GET", "reviews/mine/", None, buyer_token)
mine = next(x for x in r["results"] if x["ref"] == ref)
second_event = OrderEvent.objects.get(order_id=second, to_status="delivered")
check("the window now ends 30 days after the new delivery", (mine["edits_left"], abs((timezone.datetime.fromisoformat(mine["edit_until"].replace("Z", "+00:00")) - (second_event.created_at + timedelta(days=30))).total_seconds()) < 1), (3, True))
check("still one review and one anchor", (Review.objects.filter(customer_id=buyer_id, product_id=product).count(), Review.objects.get(ref=ref).order_item.order_id), (1, first))
check("the later order offers no second opportunity", call("GET", f"orders/{second}/", None, buyer_token)[1]["items"][0]["can_review"], False)
s, r = call("PATCH", f"reviews/{ref}/", {"expected_version": 4, "rating": 5}, buyer_token)
check("the first edit of the new window", (s, r["edits_left"]), (200, 2))
check("the window was stored with it", (Review.objects.get(ref=ref).epoch_edits, Review.objects.get(ref=ref).epoch_start), (1, second_event.created_at))

print("== 9. What the database refuses")
check("an edit without a version bump", refused_by_database("UPDATE reviews_review SET rating = 1 WHERE ref = %s", [ref]), True)
check("a forged anchor time", refused_by_database("UPDATE reviews_review SET anchor_delivered_at = now(), version = version + 1 WHERE ref = %s", [ref]), True)
check("deleting a review", refused_by_database("DELETE FROM reviews_review WHERE ref = %s", [ref]), True)
check("a delivered order cannot be cancelled", refused_by_database("UPDATE orders_order SET status = 'cancelled', stock_state = 'released', payment_status = 'voided' WHERE id = %s", [first]), True)
check("the review is unchanged by all of it", Review.objects.get(ref=ref).version, 5)

print("== 10. Visibility changes never rewrite a review")
call("POST", f"artisans/products/{product}/hide/", {}, maker["token"])
check("a hidden product has no public reviews", call("GET", f"products/{product}/reviews/")[0], 404)
check("the author still has it", call("GET", "reviews/mine/", None, buyer_token)[1]["count"], 1)
call("POST", f"artisans/products/{product}/publish/", {}, maker["token"])
check("and it is public again with the product", call("GET", f"products/{product}/reviews/")[1]["count"], 1)
call("PATCH", f"admin/users/{buyer_id}/", {"status": "suspended"}, root)
check("a suspended reviewer cannot act", call("GET", "reviews/mine/", None, buyer_token)[0], 401)
check("but the review stays public", call("GET", f"products/{product}/reviews/")[1]["count"], 1)

print(f"\n{passed} passed, {failed} failed")
sys.exit(0 if failed == 0 else 1)
