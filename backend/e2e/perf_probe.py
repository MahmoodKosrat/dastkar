"""Builds a representative temporary marketplace and measures query counts and timings.

Only for a disposable database: `scripts/demo-env.sh probe <suffix>` runs the guard first, and
this file runs it again when imported. Usage (through the script): python e2e/perf_probe.py [shops] [products_per_shop]
"""

import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.getcwd())
import e2e.require_disposable  # noqa: E402,F401  (exits unless the connected database is dastkar_demo_*)

from django.db import connection  # noqa: E402
from django.utils import timezone  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from accounts.models import User  # noqa: E402
from artisans.models import Application, ApprovedSpecialty, BusinessProfile, Product, ProductAttributeValue, ProductImage  # noqa: E402
from catalog.models import AttributeDefinition, AttributeOption, Category, Subcategory  # noqa: E402
from marketplace.models import FavoriteProduct, FavoriteShop  # noqa: E402

SHOPS = int(sys.argv[1]) if len(sys.argv) > 1 else 60
PER_SHOP = int(sys.argv[2]) if len(sys.argv) > 2 else 50
random.seed(7)
now = timezone.now()
boss = User.objects.filter(is_superuser=True).first()
cats = list(Category.objects.filter(is_active=True, archived_at=None))
subs = list(Subcategory.objects.filter(is_active=True, archived_at=None, category__in=cats))
category = cats[0]
color = AttributeDefinition.objects.create(category=category, key="probe_color", type="single", label_en="Color", label_ckb="a", label_ar="b", is_active=True)
options = [AttributeOption.objects.create(definition=color, key=k, label_en=k.title(), label_ckb="a", label_ar="b") for k in ("blue", "red", "green", "black")]
width = AttributeDefinition.objects.create(category=category, key="probe_width", type="measurement", unit="cm", label_en="Width", label_ckb="a", label_ar="b", is_active=True, min_value=1, max_value=200)
words = ["bowl", "candle", "cake", "scarf", "basket", "vase", "plate", "ring", "rug", "jar", "کاسە", "وعاء"]

started = time.perf_counter()
users = User.objects.bulk_create([
    User(email=f"probe{i}@example.test", full_name=f"Probe {i}", phone_number=f"+96475{i + 100:08d}", is_artisan=True, password="!") for i in range(SHOPS)
])
apps = Application.objects.bulk_create([Application(user=u, status="approved", business_name=f"Probe shop {i}", slug=f"probe-{i}") for i, u in enumerate(users)])
profiles = BusinessProfile.objects.bulk_create([
    BusinessProfile(
        user=u, application=a, slug=f"probe-{i}", business_name=f"Probe shop {i}", description="d", operates_from="home",
        city=random.choice(["Erbil", "Duhok", "Sulaymaniyah"]), district="D", public_phone="07501234567",
        public_phone_consent_version="v", public_phone_consent_at=now, approved_at=now,
    ) for i, (u, a) in enumerate(zip(users, apps))
])
for p in profiles:
    for sub in random.sample(subs, 3) + [s for s in subs if s.category_id == category.pk][:2]:
        ApprovedSpecialty.objects.get_or_create(profile=p, subcategory=sub, defaults={"approved_by": boss, "source": "application"})
specialties = {p.pk: list(ApprovedSpecialty.objects.filter(profile=p).values_list("subcategory_id", flat=True)) for p in profiles}
rows = []
for p in profiles:
    for n in range(PER_SHOP):
        price = random.randrange(2, 400) * 500
        rows.append(Product(
            profile=p, subcategory_id=random.choice(specialties[p.pk]), title=f"{random.choice(words)} {random.choice(words)} {n}", description="Hand made " + random.choice(words),
            status=random.choices(["published", "hidden", "draft"], [85, 10, 5])[0], price_iqd=price, discount_price_iqd=price // 2 if random.random() < 0.2 else None,
            stock_quantity=random.randrange(0, 9), published_at=now - timezone.timedelta(minutes=random.randrange(100000)),
        ))
Product.objects.bulk_create(rows, batch_size=1000)
products = list(Product.objects.filter(profile__in=profiles))
ProductImage.objects.bulk_create([ProductImage(product=p, image=f"probe/{p.pk}.jpg", is_cover=True) for p in products], batch_size=1000)
in_cat = [p for p in products if p.subcategory.category_id == category.pk]
values = []
for p in in_cat:
    values.append(ProductAttributeValue(product=p, definition=width, number_value=random.randrange(5, 150)))
ProductAttributeValue.objects.bulk_create(values)
for p in in_cat:
    row = ProductAttributeValue.objects.create(product=p, definition=color)
    row.options.set([random.choice(options)])
customers = User.objects.bulk_create([User(email=f"pc{i}@example.test", full_name=f"C {i}", phone_number=f"+96477{i:08d}", password="!") for i in range(20)])
FavoriteProduct.objects.bulk_create([FavoriteProduct(user=random.choice(customers), product=p) for p in random.sample(products, 200)], ignore_conflicts=True)
FavoriteShop.objects.bulk_create([FavoriteShop(user=random.choice(customers), profile=p) for p in random.sample(profiles, 30)], ignore_conflicts=True)
built = time.perf_counter() - started

public = Product.objects.filter(status="published").count()
print(f"dataset: {len(users)} shops, {len(products)} products ({public} published), {len(in_cat)} with attributes in '{category.name_en}', "
      f"{FavoriteProduct.objects.count()} favorites; built in {built:.1f}s; PostgreSQL server version number {connection.pg_version}")

class Counter:
    n = 0

    def __call__(self, execute, sql, params, many, context):
        self.n += 1
        return execute(sql, params, many, context)


anon, admin = APIClient(HTTP_HOST="127.0.0.1"), APIClient(HTTP_HOST="127.0.0.1")
admin.force_authenticate(boss)
reviewer = APIClient(HTTP_HOST="127.0.0.1")
reviewer.force_authenticate(boss)
opt = options[0].pk
cases = [
    ("public list, newest", anon, "/api/products/"),
    ("public list, page 20 of 20", anon, "/api/products/?page=20&page_size=20"),
    ("search 'bowl' (Latin)", anon, "/api/products/?search=bowl"),
    ("search 'کاسە' (Kurdish)", anon, "/api/products/?search=%DA%A9%D8%A7%D8%B3%DB%95"),
    ("search 2 words", anon, "/api/products/?search=bowl+vase"),
    ("price sort asc", anon, "/api/products/?sort=price_asc"),
    ("price range + sort desc", anon, "/api/products/?min_price=20000&max_price=80000&sort=price_desc"),
    ("category + city + available", anon, f"/api/products/?category={category.pk}&city=erbil&available=true"),
    ("attribute: option + width range", anon, f"/api/products/?category={category.pk}&attr={color.pk}:{opt}&attr={width.pk}:20~100"),
    ("filter schema", anon, f"/api/products/filters/?category={category.pk}"),
    ("shops directory", anon, "/api/shops/"),
    ("shop products", anon, "/api/shops/probe-3/products/"),
    ("admin shop list", reviewer, "/api/admin/artisans/profiles/"),
    ("admin shop list, state=open", reviewer, "/api/admin/artisans/profiles/?state=open&page_size=100"),
    ("admin product list", admin, "/api/admin/artisans/products/"),
    ("admin overview", admin, "/api/admin/overview/"),
    ("audit list", admin, "/api/admin/audit-logs/"),
]
print("| request | status | queries | median ms | max ms |\n|---|---|---|---|---|")
for name, client, url in cases:
    times, count = [], 0
    for _ in range(7):
        counter = Counter()
        with connection.execute_wrapper(counter):
            t = time.perf_counter()
            r = client.get(url)
            times.append((time.perf_counter() - t) * 1000)
        count = counter.n
    print(f"| {name} | {r.status_code} | {count} | {statistics.median(times):.0f} | {max(times):.0f} |")


# --- Stage 12.2: ratings. The same lists before and after reviews exist, then the review endpoints ---------------
from datetime import timedelta  # noqa: E402

from orders.models import Order, OrderEvent, OrderItem  # noqa: E402
from reviews.models import Review  # noqa: E402

REVIEWERS = int(os.environ.get("PROBE_REVIEWERS", "60"))
PER_REVIEWER = int(os.environ.get("PROBE_REVIEWS_EACH", "100"))


def measure(label, client, url, runs=7):
    times, count = [], 0
    for _ in range(runs):
        counter = Counter()
        with connection.execute_wrapper(counter):
            t = time.perf_counter()
            r = client.get(url)
            times.append((time.perf_counter() - t) * 1000)
        count = counter.n
    print(f"| {label} | {r.status_code} | {count} | {statistics.median(times):.0f} | {max(times):.0f} |")


rating_cases = [
    ("list, newest (rating shown)", anon, "/api/products/"),
    ("list, sort=rating", anon, "/api/products/?sort=rating"),
    ("list, sort=rating, page 20 of 20", anon, "/api/products/?sort=rating&page=20&page_size=20"),
    ("list, min_rating=4", anon, "/api/products/?min_rating=4"),
    ("list, min_rating=4 + sort=rating + search", anon, "/api/products/?min_rating=4&sort=rating&search=bowl"),
    ("shop products (rating shown)", anon, "/api/shops/probe-3/products/"),
]
print("\nRatings, before any review exists\n| request | status | queries | median ms | max ms |\n|---|---|---|---|---|")
for case in rating_cases:
    measure(*case)

started = time.perf_counter()
published = [p for p in products if p.status == "published"]
buyers = User.objects.bulk_create([User(email=f"rv{i}@example.test", full_name=f"Reviewer {i}", phone_number=f"+96478{i:08d}", password="!") for i in range(REVIEWERS)])
pairs = [(b, p) for b in buyers for p in random.sample(published, min(PER_REVIEWER, len(published)))]
orders = Order.objects.bulk_create([
    Order(customer=b, shop_id=p.profile_id, shop_name="S", shop_phone="07501234567", status="delivered", payment_method="cod", payment_status="paid",
          stock_state="consumed", fulfillment="pickup", pickup_instructions="Ring", subtotal_iqd=100, delivery_fee_iqd=0, total_iqd=100,
          idempotency_key=f"probe-{b.pk}-{p.pk}", fingerprint="f") for b, p in pairs
], batch_size=1000)
items = OrderItem.objects.bulk_create([
    OrderItem(order=o, product=p, title="P", subcategory_names={}, list_price_iqd=100, unit_price_iqd=100, quantity=1, line_total_iqd=100, production_mode="ready_made")
    for o, (b, p) in zip(orders, pairs)
], batch_size=1000)
events = OrderEvent.objects.bulk_create([OrderEvent(order=o, from_status="ready_for_pickup", to_status="delivered") for o in orders], batch_size=1000)
stamp = now - timedelta(days=1)
Review.objects.bulk_create([
    Review(customer=b, product=p, order_item=i, anchor_delivered_at=e.created_at, rating=random.choices([1, 2, 3, 4, 5], [1, 1, 2, 4, 6])[0],
           body="Nice" if n % 3 else "", created_at=stamp, epoch_start=stamp)
    for n, ((b, p), i, e) in enumerate(zip(pairs, items, events))
], batch_size=1000)
reviewed = Review.objects.values("product").distinct().count()
print(f"\nreview dataset: {Review.objects.count()} reviews on {reviewed} products by {REVIEWERS} Customers; built in {time.perf_counter() - started:.1f}s")

top = Review.objects.values("product").annotate(n=__import__("django.db.models", fromlist=["Count"]).Count("id")).order_by("-n").first()
mine = APIClient(HTTP_HOST="127.0.0.1")
mine.force_authenticate(buyers[0])
print("\nRatings, with reviews\n| request | status | queries | median ms | max ms |\n|---|---|---|---|---|")
for case in rating_cases:
    measure(*case)
measure(f"product detail with distribution ({top['n']} reviews)", anon, f"/api/products/{top['product']}/")
measure(f"public review list ({top['n']} reviews)", anon, f"/api/products/{top['product']}/reviews/")
measure(f"public review list, page 2 of size 2", anon, f"/api/products/{top['product']}/reviews/?page=2&page_size=2")
measure(f"own reviews ({PER_REVIEWER})", mine, "/api/reviews/mine/?page_size=100")
measure("own pending", mine, "/api/reviews/pending/")
