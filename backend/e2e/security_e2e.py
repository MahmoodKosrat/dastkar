"""Hostile requests against the disposable server. Usage (from backend/, with the same environment as
`scripts/demo-env.sh server`): security_e2e.py <file containing the Super Admin password>"""

import json
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "dastkar.settings")
import django  # noqa: E402

django.setup()
from django.db import connection  # noqa: E402

with connection.cursor() as cursor:
    cursor.execute("SELECT current_database()")
    assert cursor.fetchone()[0].startswith("dastkar_demo_"), "REFUSED: not a disposable database"

BASE = os.environ.get("E2E_BASE", "http://127.0.0.1:8001/api/")  # the disposable server (scripts/demo-env.sh server), never the real one on 8000
PASSWORD = Path(sys.argv[1]).read_text()
stamp = str(int(time.time()))[-8:]
results = []


def call(method, path, body=None, token=None, key=None):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Idempotency-Key"] = key
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(BASE + path, data, headers, method=method)
    try:
        with urllib.request.urlopen(request) as r:
            status, text = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, text = e.code, e.read()
    return status, json.loads(text) if text else {}


def check(name, got, expected):
    results.append(got == expected)
    print(f"{'PASS' if got == expected else 'FAIL'}  {name}: {got} (expected {expected})")


def person(tag, n, **extra):
    return {"email": f"{tag}{stamp}@example.test", "full_name": tag,
            "phone_number": f"+9647{n}{stamp}0", "password": PASSWORD} | extra


# The server itself must be the disposable one, before anything is written to it: only a demo database has this
# account with this password.
if call("POST", "auth/login/", {"email": "root@example.test", "password": PASSWORD})[0] != 200:
    sys.exit("REFUSED: the server on 8001 is not the disposable one")

# Registration cannot grant privileges.
for field, value in [("is_staff", True), ("is_superuser", True), ("is_artisan", True),
                     ("is_driver", True), ("roles", ["admin"]), ("permissions", ["manage_users"])]:
    check(f"register with {field}", call("POST", "auth/register/", person("x", 1, **{field: value}))[0], 400)

status, customer = call("POST", "auth/register/", person("cust", 2))
check("customer registers", status, 201)
c_token, c_id = customer["access"], customer["user"]["id"]
status, root = call("POST", "auth/login/", {"email": "root@example.test", "password": PASSWORD})
check("super admin signs in", status, 200)
r_token, r_id = root["access"], root["user"]["id"]


def new_admin(tag, n, permissions):
    status, a = call("POST", "admin/admins/", person(tag, n, permissions=permissions), r_token)
    check(f"super admin creates {tag}", status, 201)
    status, login = call("POST", "auth/login/", {"email": a["email"], "password": PASSWORD})
    return a["id"], login["access"]


a_id, a_token = new_admin("limited", 3, ["manage_users", "manage_artisans"])
other_id, o_token = new_admin("other", 4, [])

# Guests and customers.
endpoints = [("GET", "admin/users/"), ("POST", "admin/users/"), ("GET", f"admin/users/{c_id}/"),
             ("PATCH", f"admin/users/{c_id}/"), ("DELETE", f"admin/users/{c_id}/"),
             ("GET", "admin/admins/"), ("POST", "admin/admins/"), ("PUT", f"admin/admins/{c_id}/"),
             ("DELETE", f"admin/admins/{a_id}/"), ("GET", "admin/audit-logs/")]
for method, path in endpoints:
    body = {} if method in ("POST", "PATCH", "PUT") else None
    check(f"guest {method} {path}", call(method, path, body)[0], 401)
    check(f"customer {method} {path}", call(method, path, body, c_token)[0], 403)
for method, path in [("GET", "auth/me/"), ("PATCH", "auth/me/")]:
    check(f"guest {method} {path}", call(method, path, {} if method == "PATCH" else None)[0], 401)
check("guest health", call("GET", "health/")[0], 200)
check("customer promotes self on /me", call("PATCH", "auth/me/", {"preferred_language": "en", "is_staff": True}, c_token)[0], 400)
check("forged token", call("GET", "auth/me/", token=c_token[:-4] + "AAAA")[0], 401)

# Limited admin.
for label, path in [("self", a_id), ("another admin", other_id), ("super admin", r_id)]:
    check(f"admin edits {label}", call("PATCH", f"admin/users/{path}/", {"full_name": "Hacked"}, a_token)[0], 403)
    check(f"admin deletes {label}", call("DELETE", f"admin/users/{path}/", None, a_token)[0], 403)
check("admin views super admin", call("GET", f"admin/users/{r_id}/", None, a_token)[0], 404)
check("admin grants driver without permission", call("PATCH", f"admin/users/{c_id}/", {"is_driver": True}, a_token)[0], 403)
check("admin grants artisan with permission", call("PATCH", f"admin/users/{c_id}/", {"is_artisan": True}, a_token)[0], 200)
for field in ["is_staff", "is_superuser", "permissions", "password"]:
    check(f"admin sets {field}", call("PATCH", f"admin/users/{c_id}/", {field: True}, a_token)[0], 400)
check("admin creates admin", call("POST", "admin/admins/", person("evil", 5, permissions=[]), a_token)[0], 403)
check("admin creates staff via users", call("POST", "admin/users/", person("evil", 5, is_staff=True), a_token)[0], 400)
check("admin raises own permissions", call("PUT", f"admin/admins/{a_id}/", {"permissions": ["manage_drivers"]}, a_token)[0], 403)
check("admin reads audit log", call("GET", "admin/audit-logs/", None, a_token)[0], 403)

# Artisan applications: who may review, privilege fields, selling restriction.
for method, path in [("GET", "admin/artisans/summary/"), ("GET", "admin/artisans/applications/"),
                     ("POST", "admin/artisans/applications/1/approve/"), ("POST", "admin/artisans/profiles/1/restriction/")]:
    body = {} if method == "POST" else None
    check(f"guest {method} {path}", call(method, path, body)[0], 401)
    check(f"customer {method} {path}", call(method, path, body, c_token)[0], 403)
    check(f"admin without manage_artisans {method} {path}", call(method, path, body, o_token)[0], 403)
check("admin with manage_artisans reads the summary", call("GET", "admin/artisans/summary/", None, a_token)[0], 200)

status, applicant = call("POST", "auth/register/", person("applicant", 5))
check("applicant registers", status, 201)
ap_token = applicant["access"]
tree = call("GET", "catalog/categories/")[1]["results"][0]["id"]
sub_id = call("GET", f"catalog/categories/{tree}/")[1]["subcategories"][0]["id"]
check("applicant starts a draft", call("POST", "artisans/application/", {}, ap_token)[0], 201)
for field in ("is_artisan", "is_staff", "status", "slug"):
    check(f"draft with {field}", call("PATCH", "artisans/application/", {field: True}, ap_token)[0], 400)
check("draft with a made-up specialty", call("PATCH", "artisans/application/", {"specialties": [999999]}, ap_token)[0], 400)
full = {"business_name": "E2E Clay", "description": "Pots", "operates_from": "home", "city": "Erbil",
        "district": "Ankawa", "public_phone": "07501234567", "accept_terms": True,
        "accept_public_phone": True, "specialties": [sub_id]}
check("draft saved", call("PATCH", "artisans/application/", full, ap_token)[0], 200)
status, submitted = call("POST", "artisans/application/submit/", {}, ap_token)
check("application submitted", status, 200)
approve = {"specialties": [{"subcategory": sub_id, "approved": True, "reason": ""}]}
url = f"admin/artisans/applications/{submitted['id']}/approve/"
check("applicant approves own application", call("POST", url, approve, ap_token)[0], 403)
check("customer approves", call("POST", url, approve, c_token)[0], 403)
check("admin without permission approves", call("POST", url, approve, o_token)[0], 403)
check("guest approves", call("POST", url, approve)[0], 401)
status, approved = call("POST", url, approve, a_token)
check("reviewer approves", status, 200)
check("approving twice", call("POST", url, approve, a_token)[0], 400)
check("applicant is an Artisan afterwards", "artisan" in call("GET", "auth/me/", token=ap_token)[1]["roles"], True)
restriction = f"admin/artisans/profiles/{approved['profile_id']}/restriction/"
check("restriction without a reason", call("POST", restriction, {}, a_token)[0], 400)
check("Artisan restricts own selling", call("POST", restriction, {"reason": "x"}, ap_token)[0], 403)
check("restriction by admin without permission", call("POST", restriction, {"reason": "x"}, o_token)[0], 403)
check("restriction", call("POST", restriction, {"reason": "Under review"}, a_token)[0], 200)
status, mine = call("GET", "artisans/me/", token=ap_token)
check("Artisan sees the restriction and keeps the account", (status, mine["profile"]["restricted"]), (200, True))
# The public shop and who may change it.
check("guest PATCH shop", call("PATCH", "artisans/shop/", {"bio": "x"})[0], 401)
check("customer PATCH shop", call("PATCH", "artisans/shop/", {"bio": "x"}, c_token)[0], 403)
check("admin PATCH shop", call("PATCH", "artisans/shop/", {"bio": "x"}, a_token)[0], 403)
for field in ("slug", "restricted_at", "is_artisan", "specialties", "approved_at"):
    check(f"owner PATCH shop with {field}", call("PATCH", "artisans/shop/", {field: 1}, ap_token)[0], 400)
check("owner sets a private address", call("PATCH", "artisans/shop/", {"address_detail": "Secret Street 9", "bio": "Potter"}, ap_token)[0], 200)
check("phone change needs consent", call("PATCH", "artisans/shop/", {"public_phone": "07709998877"}, ap_token)[0], 400)
check("public address needs confirmation", call("PATCH", "artisans/shop/", {"address_public": True}, ap_token)[0], 400)
status, listing = call("GET", "shops/?search=E2E")
check("restricted shop is not listed", [r["slug"] for r in listing["results"]], [])
check("restricted shop is not served", call("GET", "shops/e2e-clay/")[0], 404)
check("owner cannot reopen a restricted shop", call("PATCH", "artisans/shop/", {"availability": "open"}, ap_token)[0], 200)
check("...it stays hidden", call("GET", "shops/e2e-clay/")[0], 404)
check("restricted Artisan cannot request specialties", call("POST", "artisans/specialties/requests/", {"subcategories": [sub_id]}, ap_token)[0], 400)
check("restore", call("DELETE", restriction, None, a_token)[0], 200)
status, shop = call("GET", "shops/e2e-clay/")
check("restored shop is public without sign-in", status, 200)
text = json.dumps(shop)
for secret in ("Secret Street", "@example.test", person("applicant", 5)["phone_number"], "restriction", "internal"):
    check(f"public shop hides {secret}", secret in text, False)
check("guest lists the shop", [r["slug"] for r in call("GET", "shops/?search=E2E")[1]["results"]], ["e2e-clay"])
check("customer reads public shops", call("GET", "shops/", None, c_token)[0], 200)
check("shop portfolio is public", call("GET", "shops/e2e-clay/portfolio/")[0], 200)
check("unknown shop", call("GET", "shops/nobody-here/")[0], 404)
# Products: eligibility, ownership, visibility and moderation.
status, setup = call("GET", "artisans/products/schema/", None, ap_token)
check("editor schema for the Artisan", (status, [x["id"] for x in setup["subcategories"]]), (200, [sub_id]))
check("guest products list", call("GET", "artisans/products/")[0], 401)
check("customer products list", call("GET", "artisans/products/", None, c_token)[0], 403)
check("admin products list", call("GET", "artisans/products/", None, a_token)[0], 403)
status, product = call("POST", "artisans/products/", {"subcategory": sub_id, "title": "E2E bowl", "description": "A bowl", "price_iqd": 9000, "stock_quantity": 2}, ap_token)
check("Artisan creates a draft", status, 201)
pid = product["id"]
other_sub = [s["id"] for s in call("GET", f"catalog/categories/{tree}/")[1]["subcategories"] if s["id"] != sub_id][0]
check("unapproved subcategory refused", call("POST", "artisans/products/", {"subcategory": other_sub, "title": "x"}, ap_token)[0], 400)
check("customer creates a product", call("POST", "artisans/products/", {"subcategory": sub_id}, c_token)[0], 403)
for field in ("status", "profile", "effective_price_iqd", "published_at", "removed_reason"):
    check(f"product with {field}", call("PATCH", f"artisans/products/{pid}/", {field: 1}, ap_token)[0], 400)
for bad in (0, -1, 1.5, "x", 10**9):
    check(f"price {bad!r}", call("PATCH", f"artisans/products/{pid}/", {"price_iqd": bad}, ap_token)[0], 400)
check("discount not lower", call("PATCH", f"artisans/products/{pid}/", {"discount_price_iqd": 9000}, ap_token)[0], 400)
check("publish without a picture", call("POST", f"artisans/products/{pid}/publish/", {}, ap_token)[0], 400)
check("draft is not public", call("GET", f"products/{pid}/")[0], 404)
check("another account cannot read it", call("GET", f"artisans/products/{pid}/", None, c_token)[0], 403)
check("no hard delete", call("DELETE", f"artisans/products/{pid}/", None, ap_token)[0], 405)
check("attribute admin refused to an Admin", call("GET", "admin/catalog/attributes/", None, a_token)[0], 403)
check("attribute admin refused to a customer", call("GET", "admin/catalog/attributes/", None, c_token)[0], 403)
check("product moderation refused to an Admin", call("POST", f"admin/artisans/products/{pid}/remove/", {"reason": "x"}, a_token)[0], 403)
check("product moderation refused to the Artisan", call("POST", f"admin/artisans/products/{pid}/remove/", {"reason": "x"}, ap_token)[0], 403)
check("attribute admin works for the Super Admin", call("GET", "admin/catalog/attributes/", None, r_token)[0], 200)
check("removal needs a reason", call("POST", f"admin/artisans/products/{pid}/remove/", {"reason": " "}, r_token)[0], 400)
status, removed = call("POST", f"admin/artisans/products/{pid}/remove/", {"reason": "E2E removal"}, r_token)
check("Super Admin removes the product", (status, removed["status"]), (200, "removed"))
for action in ("publish", "hide", "archive", "duplicate"):
    check(f"Artisan {action} on a removed product", call("POST", f"artisans/products/{pid}/{action}/", {}, ap_token)[0], 400)
check("Artisan edit on a removed product", call("PATCH", f"artisans/products/{pid}/", {"title": "again"}, ap_token)[0], 400)
check("Artisan still reads the reason", call("GET", f"artisans/products/{pid}/", None, ap_token)[1]["removed_reason"], "E2E removal")
check("shop products are public", call("GET", "shops/e2e-clay/products/")[0], 200)

# Phase 5: discovery and favorites.
check("guest product search", call("GET", "products/?search=bowl")[0], 200)
check("bad price range", call("GET", "products/?min_price=9&max_price=1")[0], 400)
check("bad sort", call("GET", "products/?sort=stars")[0], 400)
check("rating sort is valid (Stage 12.2)", call("GET", "products/?sort=rating&min_rating=1")[0], 200)
check("bad minimum rating", call("GET", "products/?min_rating=9")[0], 400)
check("attribute filter without a category", call("GET", "products/?attr=1:true")[0], 400)
check("removed product is not discoverable", pid in [p["id"] for p in call("GET", "products/")[1]["results"]], False)
check("guest favorites list", call("GET", "favorites/products/")[0], 401)
check("guest save", call("PUT", f"favorites/products/{pid}/")[0], 401)
check("admin save", call("PUT", f"favorites/products/{pid}/", None, a_token)[0], 403)
check("customer cannot save a removed product", call("PUT", f"favorites/products/{pid}/", None, c_token)[0], 404)
check("customer cannot save an unknown shop", call("PUT", "favorites/shops/nope/", None, c_token)[0], 404)
check("customer saves the shop", call("PUT", "favorites/shops/e2e-clay/", None, c_token)[0], 200)
check("customer saves the shop twice", call("PUT", "favorites/shops/e2e-clay/", None, c_token)[0], 200)
check("one saved shop", call("GET", "favorites/shops/", None, c_token)[1]["count"], 1)
check("another account sees none", call("GET", "favorites/shops/", None, r_token)[0], 403)
check("customer removes the shop", call("DELETE", "favorites/shops/e2e-clay/", None, c_token)[0], 204)
check("restore twice", call("DELETE", restriction, None, a_token)[0], 400)
check("Artisan role cannot be added through application data", call("PATCH", "artisans/application/", {"is_artisan": True}, ap_token)[0] in (400, 404), True)

# Phase 8.2: cart and addresses.
check("guest cart", call("GET", "cart/")[0], 401)
check("admin cart", call("GET", "cart/", None, a_token)[0], 403)
check("guest addresses", call("GET", "addresses/")[0], 401)
home = {"recipient_name": "E", "phone": "07501112233", "city": "Erbil", "district": "A", "details": "1"}
status, address = call("POST", "addresses/", home, c_token)
check("customer saves an address", status, 201)
check("another account cannot read it", call("GET", f"addresses/{address['id']}/", None, ap_token)[0], 404)
check("address owner cannot be forged", call("POST", "addresses/", {**home, "user": 1}, c_token)[0], 400)
check("removed product cannot be added", call("POST", "cart/items/", {"product": pid}, c_token)[0], 404)
check("price cannot be sent", call("POST", "cart/items/", {"product": pid, "unit_price_iqd": 1}, c_token)[0], 400)
check("reserved stock cannot be edited", call("PATCH", f"artisans/products/{pid}/", {"reserved_quantity": 0}, ap_token)[0], 400)
check("negative delivery fee", call("PATCH", "artisans/shop/", {"delivery_fee_iqd": -1}, ap_token)[0], 400)

# Phase 8.3: checkout.
pickup = {"fulfillment": "pickup"}
sent = {**pickup, "items": [{"product": pid, "quantity": 1, "unit_price_iqd": 1}], "delivery_fee_iqd": 0, "total_iqd": 1}
check("guest checkout preview", call("POST", "orders/preview/", pickup)[0], 401)
check("guest places an order", call("POST", "orders/", sent)[0], 401)
check("admin places an order", call("POST", "orders/", sent, a_token)[0], 403)
check("preview of an empty cart", call("POST", "orders/preview/", pickup, c_token)[0], 409)
check("order without an idempotency key", call("POST", "orders/", sent, c_token)[0], 400)
check("order status cannot be sent", call("POST", "orders/", {**sent, "status": "delivered"}, c_token)[0], 400)
check("cancel of an unknown order", call("POST", "orders/999999/cancel/", {}, c_token)[0], 404)

# Phase 8.4: payment and recovery.
check("guest pays", call("POST", "orders/1/pay/", {"outcome": "success"})[0], 401)
check("admin pays", call("POST", "orders/1/pay/", {"outcome": "success"}, a_token)[0], 403)
check("paying an unknown order", call("POST", "orders/999999/pay/", {"outcome": "success"}, c_token)[0], 404)
check("card data is refused", call("POST", "orders/1/pay/", {"outcome": "success", "card": "4111"}, c_token)[0], 400)
check("guest reads an order", call("GET", "orders/1/")[0], 401)
check("guest looks up a key", call("GET", "orders/lookup/")[0], 401)
check("lookup without a key", call("GET", "orders/lookup/", None, c_token)[0], 400)
check("abandon without a key", call("POST", "orders/abandon/", {}, c_token)[0], 400)

# Phase 8.5: My Orders.
check("guest lists orders", call("GET", "orders/")[0], 401)
check("admin lists orders", call("GET", "orders/", None, a_token)[0], 403)
check("unknown order state", call("GET", "orders/?state=everyone", None, c_token)[0], 400)
check("an unknown parameter does not widen the list", call("GET", "orders/?customer=1", None, c_token)[1]["count"], 0)
check("reading an unknown order", call("GET", "orders/999999/", None, c_token)[0], 404)

# Phase 8.6: shop orders.
check("guest lists shop orders", call("GET", "artisans/orders/")[0], 401)
check("customer lists shop orders", call("GET", "artisans/orders/", None, c_token)[0], 403)
check("admin lists shop orders", call("GET", "artisans/orders/", None, a_token)[0], 403)
check("customer confirms an order", call("POST", "artisans/orders/1/confirm/", {}, c_token)[0], 403)
check("artisan confirms an unknown order", call("POST", "artisans/orders/999999/confirm/", {}, ap_token)[0], 404)

# Phase 8.7: administration.
check("guest lists admin orders", call("GET", "admin/orders/")[0], 401)
check("customer lists admin orders", call("GET", "admin/orders/", None, c_token)[0], 403)
check("limited admin lists admin orders", call("GET", "admin/orders/", None, a_token)[0], 403)
check("limited admin cancels an order", call("POST", "admin/orders/1/cancel/", {"reason": "x"}, a_token)[0], 403)
check("unknown order filter", call("GET", "admin/orders/?status=nope", None, r_token)[0], 400)
check("cancelling an unknown order", call("POST", "admin/orders/999999/cancel/", {"reason": "x"}, r_token)[0], 404)
check("cancelling without a reason", call("POST", "admin/orders/999999/cancel/", {}, r_token)[0], 400)

# Phase 7: review additions.
check("garbage token", call("GET", "auth/me/", None, "garbage")[0], 401)
check("page size is capped", len(call("GET", "products/?page_size=100000")[1]["results"]) <= 100, True)
check("forged shop slug", call("PATCH", "artisans/shop/", {"slug": "stolen"}, ap_token)[0], 400)
check("forged restriction on the shop", call("PATCH", "artisans/shop/", {"restricted_at": None}, ap_token)[0], 400)
status, audit = call("GET", "admin/audit-logs/?page_size=100", None, r_token)
check("audit shows no picture paths", all(isinstance(v, bool) for e in audit["results"] for v in e["changes"].get("image", [])), True)
check("audit shows no secret keys", any(k for e in audit["results"] for k in e["changes"] if k in ("password", "token", "refresh", "access")), False)
check("audit scrub keeps moderation reasons", any(e["changes"].get("reason") == "E2E removal" for e in audit["results"]), True)

# Phase 6: the control center.
check("overview for a guest", call("GET", "admin/overview/")[0], 401)
check("overview for a customer", call("GET", "admin/overview/", None, c_token)[0], 403)
check("overview for an Artisan", call("GET", "admin/overview/", None, ap_token)[0], 403)
check("overview for an Admin", call("GET", "admin/overview/", None, a_token)[0], 403)
status, ov = call("GET", "admin/overview/", None, r_token)
check("overview for the Super Admin", (status, ov["accounts"]["super_admins"]), (200, 1))
check("overview statuses add up", sum(ov["accounts"][k] for k in ("active", "inactive", "suspended", "deleted")), ov["accounts"]["total"])
check("audit with a bad action", call("GET", "admin/audit-logs/?action=nope", None, r_token)[0], 400)
check("audit with a bad date", call("GET", "admin/audit-logs/?date_from=x", None, r_token)[0], 400)
check("audit for an Admin", call("GET", "admin/audit-logs/", None, a_token)[0], 403)
check("audit cannot be written", call("DELETE", "admin/audit-logs/", None, r_token)[0], 405)
check("shops list for a customer", call("GET", "admin/artisans/profiles/", None, c_token)[0], 403)
check("shop edit by the Super Admin", call("PATCH", "admin/artisans/profiles/1/", {"business_name": "x"}, r_token)[0], 405)

# Phase 9: custom requests, quotations, acceptance and their administration.
for path in ("custom/requests/", "custom/shop/requests/", "admin/custom/requests/", "admin/custom/statistics/"):
    check(f"{path} for a guest", call("GET", path)[0], 401)
for token, who in ((c_token, "customer"), (ap_token, "Artisan"), (a_token, "Admin")):
    check(f"custom administration for an {who}", call("GET", "admin/custom/requests/", None, token)[0], 403)
check("the shop's requests for a customer", call("GET", "custom/shop/requests/", None, c_token)[0], 403)
for token, who in ((a_token, "Admin"), (r_token, "Super Admin")):
    check(f"the Customer API for the {who}", call("GET", "custom/requests/", None, token)[0], 403)
check("a request cannot be created with a status", call("POST", "custom/requests/", {"status": "ordered", "title": "x"}, c_token)[0], 400)
check("acceptance refuses a forged status", call("POST", "custom/requests/999999/quotes/1/accept/", {"fulfillment": "pickup", "status": "delivered"}, c_token)[0], 400)
check("acceptance of somebody else's quotation", call("POST", "custom/requests/999999/quotes/1/accept/",
      {"fulfillment": "pickup", "address": None, "payment_method": "cod", "unit_price_iqd": 1, "quantity": 1, "delivery_fee_iqd": 0, "total_iqd": 1}, c_token)[0], 404)  # fmt: skip
check("a picture of somebody else's request", call("GET", "custom/requests/999999/images/1/", None, c_token)[0], 404)
check("custom administration is read only", [call(m, "admin/custom/requests/1/", {}, r_token)[0] for m in ("POST", "PATCH", "DELETE")], [405] * 3)
check("custom administration refuses drafts", call("GET", "admin/custom/requests/?status=draft", None, r_token)[0], 400)
check("custom search is not a query", call("GET", "admin/custom/requests/?search=1%20OR%201=1", None, r_token)[1].get("count"), 0)
status, stats = call("GET", "admin/custom/statistics/", None, r_token)
check("custom statistics for the Super Admin", (status, set(stats) >= {"submitted", "decided", "conversion_rate"}), (200, True))

# Messaging (Stage 10.3): private endpoints for guests, staff, strangers and hostile input.
GHOST = "AAAAAAAAAAAAAAAA"
messaging = [("GET", "messages/summary/"), ("GET", "messages/conversations/"), ("GET", "messages/conversations/lookup/?shop=x"), ("POST", "messages/conversations/"),
             ("GET", f"messages/conversations/{GHOST}/"), ("GET", f"messages/conversations/{GHOST}/messages/"), ("POST", f"messages/conversations/{GHOST}/messages/"),
             ("POST", f"messages/conversations/{GHOST}/read/"), ("POST", f"messages/conversations/{GHOST}/close/"), ("POST", f"messages/conversations/{GHOST}/reopen/"),
             ("GET", "messages/submissions/0123456789abcdef0123/")]
for method, path in messaging:
    body = {} if method == "POST" else None
    check(f"guest {method} {path}", call(method, path, body)[0], 401)
    check(f"limited admin {method} {path}", call(method, path, body, a_token)[0], 403)
    check(f"super admin {method} {path}", call(method, path, body, r_token)[0], 403)
for method, path, body in [("GET", f"messages/conversations/{GHOST}/", None), ("GET", f"messages/conversations/{GHOST}/messages/", None),
                           ("POST", f"messages/conversations/{GHOST}/read/", {"through": 1}), ("POST", f"messages/conversations/{GHOST}/close/", {}),
                           ("POST", f"messages/conversations/{GHOST}/reopen/", {}), ("GET", "messages/submissions/0123456789abcdef0123/", None)]:
    check(f"customer {method} {path} cannot tell a missing conversation", call(method, path, body, c_token)[0], 404)
check("a customer's forged sender", call("POST", "messages/conversations/", {"kind": "shop", "shop": "x", "body": "y", "sender": r_id}, c_token, "e2e-key-0000000001")[1]["error"]["codes"].get("sender"), ["unknown"])
check("a message with no key", call("POST", "messages/conversations/", {"kind": "shop", "shop": "x", "body": "y"}, c_token)[1]["error"]["codes"].get("idempotency_key"), ["invalid"])
check("a message to a shop that is not there", call("POST", "messages/conversations/", {"kind": "shop", "shop": "no-such-shop", "body": "y"}, c_token, "e2e-key-0000000002")[0], 404)
check("malformed pagination", [call("GET", f"messages/conversations/?{q}", None, c_token)[0] for q in ("limit=0", "limit=999", "cursor=%00", "audience=x", "other=1")], [400] * 5)
# (this customer was given the Artisan role above and has no shop; the 403 for a plain Customer is in messaging/test_api.py)
check("an Artisan with no shop has an empty shop inbox", call("GET", "messages/conversations/?audience=shop", None, c_token)[1].get("results"), [])

# Notification centre (Stage 10.5): private to its recipient, closed to staff, firm with hostile input.
centre = [("GET", "notifications/"), ("GET", "notifications/summary/"), ("POST", "notifications/read/"), ("POST", "notifications/1/read/")]
for method, path in centre:
    body = {"audience": "customer"} if method == "POST" else None
    check(f"guest {method} {path}", call(method, path, body)[0], 401)
    check(f"limited admin {method} {path}", call(method, path, body, a_token)[0], 403)
    check(f"super admin {method} {path}", call(method, path, body, r_token)[0], 403)
check("a customer marking a missing notice", call("POST", "notifications/999999999/read/", None, c_token)[0], 404)
check("an id past the database's range", call("POST", "notifications/99999999999999999999/read/", None, c_token)[0], 404)
check("a forged recipient", call("POST", "notifications/read/", {"audience": "customer", "user": r_id}, c_token)[1]["error"]["codes"].get("user"), ["unknown"])
check("a forged audience", [call("GET", f"notifications/?{q}", None, c_token)[0] for q in ("audience=admin", "audience=%00", "cursor=%00", "limit=1000", "user=1")], [400] * 5)

# The Super Admin account itself.
for method, path, body in [("PATCH", f"admin/users/{r_id}/", {"status": "suspended"}),
                           ("DELETE", f"admin/users/{r_id}/", None),
                           ("PUT", f"admin/admins/{r_id}/", {"permissions": []}),
                           ("DELETE", f"admin/admins/{r_id}/", None)]:
    check(f"super admin {method} on itself", call(method, path, body, r_token)[0], 403)

# Revoking and suspending apply at once.
call("DELETE", f"admin/admins/{a_id}/", None, r_token)
check("revoked admin's live token", call("GET", "admin/users/", None, a_token)[0], 403)
call("PATCH", f"admin/users/{c_id}/", {"status": "suspended"}, r_token)
check("suspended user's live token", call("GET", "auth/me/", token=c_token)[0], 401)
check("suspended user's refresh", call("POST", "auth/refresh/", {"refresh": customer["refresh"]})[0], 401)

# One refresh token, eight simultaneous redemptions, real server.
with ThreadPoolExecutor(8) as pool:
    codes = sorted(pool.map(lambda _: call("POST", "auth/refresh/", {"refresh": root["refresh"]})[0], range(8)))
check("simultaneous refresh", codes, [200] + [401] * 7)

# Rate limit.
codes = [call("POST", "auth/login/", {"email": f"nobody{i}@example.test", "password": "x"})[0] for i in range(12)]
check("login is rate limited", 429 in codes, True)

print(f"\n{sum(results)} passed, {len(results) - sum(results)} failed")
sys.exit(0 if all(results) else 1)
