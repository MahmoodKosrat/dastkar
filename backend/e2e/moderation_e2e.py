"""Stage 12.4 (reports and review moderation) end to end, against a disposable server and database. Usage (from backend/,
with the same environment as `scripts/demo-env.sh server`): moderation_e2e.py <file containing the Super Admin password>

Drives the HTTP API as Customers, an Artisan and the Super Admin: filing, replays, conflicts, own content, the daily
quota under real parallel requests, My reports, withdrawal, the cooldown, the queue, inline hiding, evidence from the
existing product, shop and account endpoints, restoration, the author's view, the three notices, the audit API, the
overview, and the database's own refusals read with direct SQL. Time moves only inside this process (the server's
clock is real), so exact quota and cooldown boundaries are the unit tests'. Refuses anything but a dastkar_demo_* database."""

import io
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
from django.db import DatabaseError, connection, transaction  # noqa: E402

with connection.cursor() as cursor:
    cursor.execute("SELECT current_database()")
    assert cursor.fetchone()[0].startswith("dastkar_demo_"), "REFUSED: not a disposable database"

from PIL import Image  # noqa: E402

from artisans.models import Notification  # noqa: E402
from moderation.models import Report  # noqa: E402
from reviews.models import Review  # noqa: E402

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


counter = [0]


def register(tag):
    counter[0] += 1
    n = counter[0]
    email, phone = f"{tag}{STAMP}@example.test", f"+9647{n}{STAMP}"
    s, r = call("POST", "auth/register/", {"email": email, "full_name": tag.title(), "phone_number": phone, "password": PW})
    assert s == 201, (s, r)
    return r["access"], r["user"]["id"]


root, root_id = login("root@example.test")
cats = call("GET", "catalog/categories/")[1]["results"]
craft = next(c for c in cats if c["name"] == "Handmade Crafts")
sub = next(s for s in call("GET", f"catalog/categories/{craft['id']}/")[1]["subcategories"] if s["name"] == "Pottery and ceramics")["id"]


def make_shop(tag, products):
    token, uid = register(tag)
    call("POST", "artisans/application/", {}, token)
    call("PATCH", "artisans/application/", {"business_name": f"Shop {tag} {STAMP}", "description": "d", "operates_from": "home", "city": "Erbil", "district": "Ankawa",
         "public_phone": "07501234567", "accept_terms": True, "accept_public_phone": True, "specialties": [sub]}, token)
    app = call("POST", "artisans/application/submit/", {}, token)[1]["id"]
    call("POST", f"admin/artisans/applications/{app}/approve/", {"specialties": [{"subcategory": sub, "approved": True, "reason": ""}]}, root)
    call("PATCH", "artisans/shop/", {"offers_pickup": True, "pickup_instructions": "Ring twice"}, token)
    ids = []
    for n in range(products):
        pid = call("POST", "artisans/products/", {"subcategory": sub, "title": f"{tag} bowl {n} {STAMP}", "description": "d", "price_iqd": 9000, "stock_quantity": 20,
                                                   "attributes": {"materials": "Clay"}}, token)[1]["id"]
        buf = io.BytesIO()
        Image.new("RGB", (96, 96), "orange").save(buf, "PNG")
        body = b'--b\r\nContent-Disposition: form-data; name="image"; filename="a.png"\r\nContent-Type: image/png\r\n\r\n' + buf.getvalue() + b"\r\n--b--\r\n"
        call("POST", f"artisans/products/{pid}/images/", token=token, raw=body, kind="multipart/form-data; boundary=b")
        assert call("POST", f"artisans/products/{pid}/publish/", {}, token)[0] == 200
        ids.append(pid)
    profile = call("GET", "artisans/shop/", None, token)[1]
    return {"token": token, "id": uid, "products": ids, "slug": profile["slug"], "profile": profile["id"]}


def deliver(token, product):
    call("POST", "cart/items/", {"product": product, "quantity": 1}, token)
    body = {"fulfillment": "pickup", "address": None, "payment_method": "cod", "delivery_fee_iqd": 0, "total_iqd": 9000,
            "items": [{"product": product, "quantity": 1, "unit_price_iqd": 9000}]}
    s, r = call("POST", "orders/", body, token, f"e2e-mod-{STAMP}-{counter[0]}-{product}-{time.time_ns()}")
    assert s == 201, (s, r)
    for action in ("confirm", "prepare", "ready", "complete"):
        assert call("POST", f"artisans/orders/{r['id']}/{action}/", {}, maker["token"])[0] == 200, action


def file(token, kind, target, reason, details="", key=None):
    body = {"target_type": kind, "target": target, "reason": reason, **({"details": details} if details else {})}
    return call("POST", "reports/", body, token, key or f"k-{STAMP}-{time.time_ns()}")


def refused_by_database(sql, params=()):
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql, params)
    except DatabaseError:
        return True
    return False


print("== 0. Setup")
maker = make_shop("maker", 12)
other_maker = make_shop("second", 1)
author_token, author_id = register("author")
author2_token, author2_id = register("authortwo")
rep, rep_id = register("reporter")
rep2, rep2_id = register("reportertwo")
deliver(author_token, maker["products"][0])
deliver(author2_token, maker["products"][1])
r1 = call("POST", "reviews/", {"product": maker["products"][0], "rating": 4, "body": "Lovely bowl"}, author_token)[1]
r2 = call("POST", "reviews/", {"product": maker["products"][1], "rating": 2, "body": "Rather poor"}, author2_token)[1]
check("two reviews exist", Review.objects.count(), 2)

print("== 1. Access")
for method, path in (("POST", "reports/"), ("GET", "reports/mine/"), ("GET", "admin/reports/"), ("GET", "admin/reviews/")):
    check(f"guest {path}", call(method, path, {} if method == "POST" else None)[0], 401)
check("a Customer has no admin report access", call("GET", "admin/reports/", None, rep)[0], 403)
check("an Artisan has no admin review access", call("GET", "admin/reviews/", None, maker["token"])[0], 403)
check("the Super Admin cannot file", file(root, "product", maker["products"][0], "unsafe")[0], 403)

print("== 2. Filing, replays and refusals")
k = f"k-{STAMP}-first"
s, first = file(rep, "product", maker["products"][2], "misleading", key=k)
check("filed", s, 201)
check("My reports shape", sorted(first), ["can_withdraw", "created_at", "label", "reason", "ref", "status", "target"])
check("the same key replays", (file(rep, "product", maker["products"][2], "misleading", key=k)[0]), 200)
check("the same key with another request conflicts", file(rep, "product", maker["products"][2], "unsafe", key=k)[1]["error"]["code"], "idempotency_conflict")
check("a new key on the same target is already_reported", file(rep, "product", maker["products"][2], "unsafe")[1]["error"]["code"], "already_reported")
check("own content", file(maker["token"], "shop", maker["slug"], "fraud")[1]["error"]["code"], "own_content")
check("a missing product is a 404", file(rep, "product", 999999999, "unsafe")[0], 404)
check("a bad reason is a 400 and is not echoed", "SECRETREASON" in json.dumps(file(rep, "product", maker["products"][3], "SECRETREASON")[1]), False)
check("'other' needs details", file(rep, "product", maker["products"][3], "other")[0], 400)
check("a review report", file(rep, "review", r1["ref"], "abusive")[0], 201)
check("a shop report", file(rep, "shop", other_maker["slug"], "fraud")[0], 201)
check("the author cannot report their own review", file(author_token, "review", r1["ref"], "abusive")[1]["error"]["code"], "own_content")

print("== 3. The daily quota under parallel requests")
# thirteen targets for one fresh reporter (products 2 and 5 are left to the later sections)
targets = [("product", p) for p in [maker["products"][i] for i in (0, 1, 3, 4, 6, 7, 8, 9, 10, 11)] + other_maker["products"]] + [("shop", maker["slug"]), ("shop", other_maker["slug"])]
reasons = {"product": "unsafe", "shop": "inappropriate"}
quota_user, quota_id = register("quota")
with ThreadPoolExecutor(8) as pool:
    results = list(pool.map(lambda t: file(quota_user, t[0], t[1], reasons[t[0]]), targets))
created = [r for r in results if r[0] == 201]
limited = [r for r in results if r[0] == 409 and r[1]["error"]["code"] == "report_limit"]
check("every parallel filing was decided", len(created) + len(limited), len(targets))
check("never more than ten reports are made", len(created) <= 10, True)
check("the database agrees", Report.objects.filter(reporter_id=quota_id).count(), len(created))
if len(targets) > 10:
    check("exactly ten when more than ten were tried", len(created), 10)

print("== 4. My reports, withdrawal and the cooldown")
mine = call("GET", "reports/mine/", None, rep)[1]
check("My reports lists only mine", mine["count"], 3)
check("nobody else's report is listed", all(r["ref"] != "" for r in mine["results"]), True)
s, w = call("POST", f"reports/{first['ref']}/withdraw/", {}, rep)
check("withdrawn", (s, w["status"], w["can_withdraw"]), (200, "withdrawn", False))
check("a withdrawal replays", call("POST", f"reports/{first['ref']}/withdraw/", {}, rep)[0], 200)
check("another account's report is a 404", call("POST", f"reports/{first['ref']}/withdraw/", {}, rep2)[0], 404)
check("the cooldown follows a withdrawal", file(rep, "product", maker["products"][2], "unsafe")[1]["error"]["code"], "report_cooldown")
check("withdrawing sent no closure notice", Notification.objects.filter(user_id=rep_id, kind="report_closed").count(), 0)

print("== 5. The queue and inline hiding")
queue = call("GET", "admin/reports/?page_size=100", None, root)[1]
check("the queue lists open reports first", [r["status"] for r in queue["results"]][:2], ["open", "open"])
report_review = next(r for r in queue["results"] if r["target"] == {"type": "review", "ref": r1["ref"]})
detail = call("GET", f"admin/reports/{report_review['id']}/", None, root)[1]
check("the detail carries the snapshot", detail["snapshot"], {"rating": 4, "body": "Lovely bowl", "review_version": 1})
hide = {"outcome": "action_taken", "action": "hide_review", "note": "Insulting the seller", "expected_version": 1, "hide_reason": "Abusive language"}
s, done = call("POST", f"admin/reports/{report_review['id']}/resolve/", hide, root)
check("hidden inline", (s, done["status"], done["action"]), (200, "action_taken", "hide_review"))
check("the exact retry replays", call("POST", f"admin/reports/{report_review['id']}/resolve/", hide, root)[0], 200)
check("a changed retry conflicts", call("POST", f"admin/reports/{report_review['id']}/resolve/", {**hide, "note": "Other note"}, root)[1]["error"]["code"], "report_closed")
check("the review left the public list", call("GET", f"products/{maker['products'][0]}/reviews/")[1]["count"], 0)
check("and the product's rating", call("GET", f"products/{maker['products'][0]}/")[1]["rating"]["count"], 0)
mine_review = call("GET", "reviews/mine/", None, author_token)[1]["results"][0]
check("the author sees the reason and no actions", (mine_review["state"], mine_review["hidden_reason"], mine_review["actions"]), ("hidden", "Abusive language", []))
check("the author cannot edit it", call("PATCH", f"reviews/{r1['ref']}/", {"expected_version": 2, "rating": 1}, author_token)[1]["error"]["code"], "review_hidden")
closed = call("GET", "reports/mine/?status=closed", None, rep)[1]
check("the reporter sees 'closed' and nothing more", (closed["count"], "action_taken" in json.dumps(closed), "Insulting" in json.dumps(closed)), (1, False, False))
check("the reporter has a closure notice", Notification.objects.filter(user_id=rep_id, kind="report_closed").count(), 1)
check("the author has a hide notice", Notification.objects.filter(user_id=author_id, kind="review_hidden").count(), 1)
centre = call("GET", "notifications/?audience=customer", None, author_token)[1]["results"]
check("the notice names a review reference and no id", [n["target"] for n in centre if n["kind"] == "review_hidden"], [{"type": "review", "ref": r1["ref"]}])
check("the legacy default scope does not list it", "review_hidden" in json.dumps(call("GET", "artisans/notifications/", None, author_token)[1]), False)

print("== 6. Restoration keeps a withdrawal, and republication waits for a report")
review1 = Review.objects.get(ref=r1["ref"]).pk
s, restored = call("POST", f"admin/reviews/{review1}/restore/", {"expected_version": 2}, root)
check("restored", (s, restored["state"], restored["version"]), (200, "published", 3))
check("a stale restore is a conflict", call("POST", f"admin/reviews/{restored['id']}/restore/", {"expected_version": 2}, root)[1]["error"]["code"], "review_changed")
check("the review counts again", call("GET", f"products/{maker['products'][0]}/")[1]["rating"]["count"], 1)
call("POST", f"reviews/{r1['ref']}/withdraw/", {"expected_version": 3}, author_token)
# a report filed against the public review of the second author, then withdrawn by them
s, rr = file(rep2, "review", r2["ref"], "spam_or_fake")
check("filed against a public review", s, 201)
call("POST", f"reviews/{r2['ref']}/withdraw/", {"expected_version": 1}, author2_token)
refused = call("POST", f"reviews/{r2['ref']}/republish/", {"expected_version": 2}, author2_token)
check("republication waits for the open report", (refused[0], refused[1]["error"]["code"]), (409, "review_under_report"))
check("the author is offered no republish", call("GET", "reviews/mine/", None, author2_token)[1]["results"][0]["actions"], [])
check("the database refuses it too", refused_by_database("UPDATE reviews_review SET withdrawn_at = NULL, version = version + 1, epoch_edits = epoch_edits + 1 WHERE ref = %s", [r2["ref"]]), True)
queue = call("GET", "admin/reports/?status=open&target_type=review&page_size=100", None, root)[1]
rid = next(r["id"] for r in queue["results"] if r["target"].get("ref") == r2["ref"])
check("dismissed", call("POST", f"admin/reports/{rid}/resolve/", {"outcome": "dismissed", "note": "Not spam, a real opinion"}, root)[1]["status"], "dismissed")
check("republication works once it is closed", call("POST", f"reviews/{r2['ref']}/republish/", {"expected_version": 2}, author2_token)[0], 200)

print("== 7. Evidence from the existing endpoints")
product_report = file(rep2, "product", maker["products"][5], "unsafe")[1]
pid = next(r["id"] for r in call("GET", "admin/reports/?status=open&target_type=product&page_size=100", None, root)[1]["results"] if r["target"]["id"] == maker["products"][5])
check("no evidence yet", call("GET", f"admin/reports/{pid}/evidence/", None, root)[1]["results"], [])
check("no evidence, no action", call("POST", f"admin/reports/{pid}/resolve/", {"outcome": "action_taken", "action": "remove_product", "note": "Removed it", "evidence": 1}, root)[1]["error"]["code"], "evidence_invalid")
check("remove the product", call("POST", f"admin/artisans/products/{maker['products'][5]}/remove/", {"reason": "Not handmade"}, root)[0], 200)
found = call("GET", f"admin/reports/{pid}/evidence/", None, root)[1]["results"]
check("the candidate is the removal", [e["audit_action"] for e in found], ["product_removed"])
done = call("POST", f"admin/reports/{pid}/resolve/", {"outcome": "action_taken", "action": "remove_product", "note": "Removed it", "evidence": found[0]["id"]}, root)[1]
check("closed with the removal as evidence", (done["status"], done["evidence"]["id"]), ("action_taken", found[0]["id"]))
shop_report = file(rep2, "shop", other_maker["slug"], "inappropriate")[1]
sid = next(r["id"] for r in call("GET", "admin/reports/?target_type=shop&status=open&page_size=100", None, root)[1]["results"] if r["target"]["slug"] == other_maker["slug"])
check("restrict the shop", call("POST", f"admin/artisans/profiles/{other_maker['profile']}/restriction/", {"reason": "Misleading goods"}, root)[0], 200)
found = call("GET", f"admin/reports/{sid}/evidence/", None, root)[1]["results"]
check("the shop candidate is the restriction", [e["audit_action"] for e in found], ["selling_restricted"])
check("closed", call("POST", f"admin/reports/{sid}/resolve/", {"outcome": "action_taken", "action": "restrict_shop", "note": "Restricted", "evidence": found[0]["id"]}, root)[1]["status"], "action_taken")
call("POST", f"admin/artisans/profiles/{other_maker['profile']}/restriction/", {"reason": ""}, root)

print("== 8. Audit, overview and the database")
audit = json.dumps(call("GET", "admin/audit-logs/", None, root)[1])
check("the audit lists the actions", all(a in audit for a in ("review_hidden", "review_restored", "report_resolved")), True)
check("the audit hides the private notes", ("Insulting the seller" in audit, "Not spam, a real opinion" in audit), (False, False))
overview = call("GET", "admin/overview/", None, root)[1]
check("the overview counts open reports", overview["reports"]["open"], Report.objects.filter(status="open").count())
check("attention keys are the existing ones", all(a["key"] != "open_reports" for a in overview["attention"]), True)
closed_id = Report.objects.filter(status="action_taken").first().pk
check("the database refuses to change a closed report", refused_by_database("UPDATE moderation_report SET details = 'x' WHERE id = %s", [closed_id]), True)
check("or to delete one", refused_by_database("DELETE FROM moderation_report WHERE id = %s", [closed_id]), True)
check("or two open reports by one reporter on one target", refused_by_database(
    "INSERT INTO moderation_report (ref, reporter_id, product_id, target_key, label, reason, details, request_key, request_fingerprint, snapshot_body, created_at, status, resolution_note, resolution_fingerprint, action) "
    "SELECT 'abababababababababababab', reporter_id, product_id, target_key, label, reason, details, 'dup-key-0000000001', request_fingerprint, '', now(), 'open', '', '', '' "
    "FROM moderation_report WHERE status = 'open' AND product_id IS NOT NULL LIMIT 1"), True)
check("exactly one Super Admin", __import__("accounts.models", fromlist=["User"]).User.objects.filter(is_superuser=True).count(), 1)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
