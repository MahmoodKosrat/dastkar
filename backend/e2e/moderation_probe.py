"""Measures query counts, timings and query plans of the Stage 12.4 report and moderation endpoints on a disposable
database holding synthetic reports. Only for a disposable database: `scripts/demo-env.sh probe <suffix>` runs the guard first,
and this file runs it again when imported. Run `moderation_e2e.py` first (it leaves a shop, products and reviews).
Usage (through the script or from backend/): python e2e/moderation_probe.py [reports]

Writes only synthetic rows (accounts `probe-mod-*@example.test`, reports on the existing products and shops)."""

import os
import random
import statistics
import sys
import time
from datetime import timedelta

sys.path.insert(0, os.getcwd())
import e2e.require_disposable  # noqa: E402,F401  (exits unless the connected database is dastkar_demo_*)

from django.db import connection  # noqa: E402
from django.test.utils import CaptureQueriesContext  # noqa: E402
from django.utils import timezone  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from accounts.models import User  # noqa: E402
from accounts.tokens import AccessToken  # noqa: E402
from artisans.models import BusinessProfile, Product  # noqa: E402
from moderation.models import Report  # noqa: E402
from reviews.models import Review  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
random.seed(11)
now = timezone.now()
boss = User.objects.filter(is_superuser=True).first()
products = list(Product.objects.filter(status="published").values_list("pk", "title", "profile__user_id"))
shops = list(BusinessProfile.objects.values_list("pk", "slug", "business_name", "user_id"))
reviews = list(Review.objects.filter(withdrawn_at__isnull=True, hidden_at__isnull=True).values_list("pk", "ref", "customer_id", "rating", "body", "version", "product__title"))
assert products and shops and reviews, "run e2e/moderation_e2e.py first (and leave a public review)"

STAMP = int(time.time())
users = User.objects.bulk_create(
    [User(email=f"probe-mod-{STAMP}-{i}@example.test", full_name=f"Probe {i}", phone_number=f"+9647{(STAMP % 1000) * 10000 + i:011d}", password="!") for i in range(N)]
)
rows = []
for i, user in enumerate(users):
    when = now - timedelta(minutes=N - i)
    kind = i % 3
    common = dict(reporter=user, request_key=f"probe-key-{i:08d}-aaaa", request_fingerprint="f" * 64, created_at=when)
    if kind == 0:
        pk, title, _ = products[i % len(products)]
        rows.append(Report(product_id=pk, target_key=str(pk), label=title, reason="unsafe", **common))
    elif kind == 1:
        pk, slug, name, _ = shops[i % len(shops)]
        rows.append(Report(shop_id=pk, target_key=slug, label=name, reason="inappropriate", **common))
    else:
        pk, ref, owner, rating, body, version, title = reviews[i % len(reviews)]
        if owner == user.pk:
            continue
        rows.append(Report(review_id=pk, target_key=ref, label=title, reason="abusive", snapshot_rating=rating, snapshot_body=body, snapshot_version=version, **common))
t = time.perf_counter()
Report.objects.bulk_create(rows, batch_size=500)
print(f"inserted {len(rows)} reports in {time.perf_counter() - t:.1f}s (triggers included)")
with connection.cursor() as cursor:
    # close a third of them the way a resolver would, with the database's own checks
    cursor.execute(
        "UPDATE moderation_report SET status = 'dismissed', closed_at = created_at + interval '1 hour', resolver_id = %s, "
        "resolution_note = 'synthetic', resolution_fingerprint = repeat('r', 64) WHERE id %% 3 = 0 AND status = 'open'", [boss.pk]
    )
    cursor.execute("ANALYZE moderation_report")
print("reports:", Report.objects.count(), "open:", Report.objects.filter(status="open").count())

client = APIClient(HTTP_HOST="127.0.0.1")


def measure(label, url, user, repeat=5):
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")
    times, counts = [], []
    for _ in range(repeat):
        with CaptureQueriesContext(connection) as queries:
            t0 = time.perf_counter()
            response = client.get(url)
            times.append((time.perf_counter() - t0) * 1000)
        counts.append(len(queries))
        assert response.status_code == 200, (label, response.status_code)
    print(f"{label:<42} queries {counts[-1]:>3}   median {statistics.median(times):6.1f} ms")
    return counts[-1]


some_report = Report.objects.filter(status="open", review__isnull=False).first()
heavy = Report.objects.values_list("reporter_id", flat=True).first()
reporter = User.objects.get(pk=heavy)
print("\n== endpoints (page of 25 over", Report.objects.count(), "reports)")
measure("admin queue (all)", "/api/admin/reports/", boss)
measure("admin queue (open)", "/api/admin/reports/?status=open", boss)
measure("admin queue (review, closed)", "/api/admin/reports/?status=dismissed&target_type=review", boss)
measure("admin queue, page 40", "/api/admin/reports/?page=40", boss)
measure("admin report detail (review)", f"/api/admin/reports/{some_report.pk}/", boss)
measure("admin report evidence", f"/api/admin/reports/{some_report.pk}/evidence/", boss)
measure("admin reviews list", "/api/admin/reviews/", boss)
measure("my reports", "/api/reports/mine/", reporter)
before = measure("admin overview", "/api/admin/overview/", boss)

print("\n== plans (the planner's own words, one line each)")
reviewer = Review.objects.first()
queries = {
    "queue, open, first page": "EXPLAIN SELECT id FROM moderation_report WHERE status = 'open' ORDER BY created_at, id LIMIT 25",
    "open report on a review (republish check)": f"EXPLAIN SELECT 1 FROM moderation_report WHERE review_id = {reviewer.pk} AND status = 'open'",
    "daily quota count": f"EXPLAIN SELECT count(*) FROM moderation_report WHERE reporter_id = {heavy} AND created_at > now() - interval '24 hours'",
    "cooldown (product)": f"EXPLAIN SELECT max(closed_at) FROM moderation_report WHERE reporter_id = {heavy} AND product_id = {products[0][0]} AND closed_at IS NOT NULL",
    "request key lookup": f"EXPLAIN SELECT id FROM moderation_report WHERE reporter_id = {heavy} AND request_key = 'x'",
    "overview aggregate": "EXPLAIN SELECT count(*) FILTER (WHERE status = 'open'), min(created_at) FILTER (WHERE status = 'open') FROM moderation_report",
}
with connection.cursor() as cursor:
    cursor.execute("SET enable_seqscan = off")  # only to show an index exists for the shape; the real plan is the first line below
    for name, sql in queries.items():
        cursor.execute("RESET enable_seqscan")
        cursor.execute(sql)
        real = [r[0] for r in cursor.fetchall()]
        cursor.execute("SET enable_seqscan = off")
        cursor.execute(sql)
        forced = [r[0] for r in cursor.fetchall()]
        print(f"- {name}\n    planner: {real[0].strip()}\n    with an index forced: {forced[0].strip()}")
    cursor.execute("RESET enable_seqscan")

print("\nprobe accounts and reports are synthetic; the disposable database is dropped by `demo-env.sh down`.")
