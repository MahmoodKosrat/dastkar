from django.db import IntegrityError, transaction
from django.test import TransactionTestCase

from accounts.test_rbac import account
from artisans.models import BusinessProfile, Product
from artisans import test_products as tp  # a module import, so its tests are not collected again
from artisans.test_products import PRODUCTS, ProductCase

from .models import Address, Cart, CartItem

CART = "/api/cart/"
ITEMS = CART + "items/"
ADDR = "/api/addresses/"
ADDRESS = {"recipient_name": "Sara", "phone": "07501112233", "city": "Erbil", "district": "Ankawa", "details": "House 4"}


def reserve(pid, n):
    """Ordering does not exist yet: set the reservation directly."""
    Product.objects.filter(pk=pid).update(reserved_quantity=n)


class InventoryTests(ProductCase):
    def test_the_database_keeps_reservations_inside_the_stock(self):
        pid = self.live(stock_quantity=5)
        reserve(pid, 5)
        for bad in ({"reserved_quantity": 6}, {"stock_quantity": 4}, {"stock_quantity": None}, {"production_mode": "made_to_order"}):
            with self.assertRaises(IntegrityError, msg=bad), transaction.atomic():
                Product.objects.filter(pk=pid).update(**bad)

    def test_public_numbers_are_available_stock_and_the_owner_sees_both(self):
        pid = self.live(stock_quantity=5)
        reserve(pid, 3)
        public = self.call("get", f"/api/products/{pid}/").json()
        self.assertEqual((public["stock_quantity"], public["in_stock"]), (2, True))
        self.assertNotIn("reserved_quantity", public)
        mine = self.call("get", f"{PRODUCTS}{pid}/", self.artisan).json()
        self.assertEqual((mine["stock_quantity"], mine["reserved_quantity"], mine["available_quantity"]), (5, 3, 2))
        self.assertNotIn("reserved_quantity", mine["preview"])
        reserve(pid, 5)  # everything is held: out of stock everywhere
        self.assertFalse(self.call("get", f"/api/products/{pid}/").json()["in_stock"])
        item = self.call("get", "/api/products/").json()["results"][0]
        self.assertFalse(item["in_stock"])
        self.assertEqual(self.call("get", "/api/products/?available=true").json()["count"], 0)
        self.assertEqual(self.call("get", "/api/products/?available=false").json()["count"], 1)

    def test_edits_cannot_cut_into_reserved_units(self):
        pid = self.live(stock_quantity=5)
        reserve(pid, 3)
        url = f"{PRODUCTS}{pid}/"
        for bad in ({"stock_quantity": 2, "expected_stock_quantity": 5}, {"stock_quantity": None, "expected_stock_quantity": 5}):
            self.assertCode(self.call("patch", url, self.artisan, bad), "below_reserved", "stock_quantity")
        change = {"production_mode": "made_to_order", "prep_time_value": 2, "prep_time_unit": "days"}
        self.assertCode(self.call("patch", url, self.artisan, change | {"expected_stock_quantity": 5}), "has_reservations", "production_mode")
        self.assertEqual(self.call("patch", url, self.artisan, {"stock_quantity": 3, "expected_stock_quantity": 5}).status_code, 200)
        self.assertEqual(self.call("patch", url, self.artisan, {"reserved_quantity": 0}).status_code, 400)  # not editable
        reserve(pid, 0)
        self.assertEqual(self.call("patch", url, self.artisan, change | {"expected_stock_quantity": 3}).status_code, 200)

    def test_delivery_fee_is_a_whole_nonnegative_number_set_by_the_owner(self):
        shop = "/api/artisans/shop/"
        self.assertEqual(self.call("get", shop, self.artisan).json()["delivery_fee_iqd"], 0)
        for bad in (-1, 1.5, True, 1_000_001, "x"):
            self.assertEqual(self.call("patch", shop, self.artisan, {"delivery_fee_iqd": bad}).status_code, 400, bad)
        self.assertEqual(self.call("patch", shop, self.artisan, {"delivery_fee_iqd": 3000}).status_code, 200)
        slug = BusinessProfile.objects.get(user=self.artisan).slug
        self.assertEqual(self.call("get", f"/api/shops/{slug}/").json()["delivery_fee_iqd"], 3000)


class AddressTests(ProductCase):
    def setUp(self):
        super().setUp()
        self.me = account("customer")

    def add(self, user=None, **fields):
        return self.call("post", ADDR, user or self.me, {**ADDRESS, **fields})

    def defaults(self):
        return list(Address.objects.filter(user=self.me, is_default=True).values_list("pk", flat=True))

    def test_who_may_keep_addresses(self):
        for who, code in [(None, 401), (self.boss, 403), (self.reviewer, 403)]:
            self.assertEqual(self.call("get", ADDR, who).status_code, code)
            self.assertEqual(self.call("post", ADDR, who, ADDRESS).status_code, code)
        for who in (self.me, self.artisan, account("driver")):
            self.assertEqual(self.call("get", ADDR, who).status_code, 200)

    def test_five_addresses_at_most_and_one_default(self):
        first = self.add().json()
        self.assertTrue(first["is_default"])
        self.assertEqual(first["phone"], "+9647501112233")
        second = self.add(is_default=True).json()
        self.assertEqual(self.defaults(), [second["id"]])
        for _ in range(3):
            self.assertEqual(self.add().status_code, 201)
        self.assertCode(self.add(), "too_many_addresses")
        self.assertCode(self.call("patch", f"{ADDR}{second['id']}/", self.me, {"is_default": False}), "default_required", "is_default")
        self.call("patch", f"{ADDR}{first['id']}/", self.me, {"is_default": True, "city": "Duhok"})
        self.assertEqual(self.defaults(), [first["id"]])
        self.assertEqual(self.call("delete", f"{ADDR}{first['id']}/", self.me).status_code, 204)
        self.assertEqual(len(self.defaults()), 1)  # another one took over

    def test_bad_values_are_refused(self):
        for fields in ({"phone": "123"}, {"city": ""}, {"details": "x" * 256}, {"user": 1}, {"id": 5}):
            self.assertEqual(self.call("post", ADDR, self.me, {**ADDRESS, **fields}).status_code, 400, fields)
        self.assertEqual(Address.objects.count(), 0)

    def test_nobody_reaches_another_accounts_address(self):
        pk = self.add().json()["id"]
        other = account("customer")
        for method, body in [("get", None), ("patch", {"city": "x"}), ("delete", None)]:
            self.assertEqual(self.call(method, f"{ADDR}{pk}/", other, body).status_code, 404, method)
        self.assertEqual(self.call("get", ADDR, other).json()["results"], [])
        self.assertEqual(Address.objects.get(pk=pk).city, "Erbil")


class CartTests(ProductCase):
    def setUp(self):
        super().setUp()
        self.me = account("customer")
        self.pid = self.live(price_iqd=10000, stock_quantity=5)

    def add(self, pid=None, quantity=1, user=None, **extra):
        return self.call("post", ITEMS, user or self.me, {"product": pid or self.pid, "quantity": quantity, **extra})

    def cart(self, user=None):
        return self.call("get", CART, user or self.me).json()

    def test_who_has_a_cart(self):
        for who, code in [(None, 401), (self.boss, 403), (self.reviewer, 403)]:
            self.assertEqual(self.call("get", CART, who).status_code, code)
            self.assertEqual(self.call("post", ITEMS, who, {"product": self.pid}).status_code, code)
        self.assertEqual(self.add(user=account("driver")).status_code, 200)
        rival = self.approved_artisan()
        self.assertEqual(self.add(user=rival).status_code, 200)  # Artisans shop elsewhere
        self.assertCode(self.add(user=self.artisan), "own_product", "product")  # never from their own shop

    def test_adding_merges_lines_reserves_nothing_and_prices_are_live(self):
        self.assertEqual(self.add(quantity=2).status_code, 200)
        body = self.add(quantity=1).json()
        self.assertEqual((len(body["items"]), body["items"][0]["quantity"], body["subtotal_iqd"], body["count"]), (1, 3, 30000, 3))
        self.assertEqual(Product.objects.get(pk=self.pid).reserved_quantity, 0)
        self.call("patch", f"{PRODUCTS}{self.pid}/", self.artisan, {"price_iqd": 12000, "discount_price_iqd": 9000})
        line = self.cart()["items"][0]
        self.assertEqual((line["price_iqd"], line["unit_price_iqd"], line["line_total_iqd"]), (12000, 9000, 27000))

    def test_totals_include_the_shop_fee_only_for_delivery(self):
        self.call("patch", "/api/artisans/shop/", self.artisan, {"delivery_fee_iqd": 2500, "offers_pickup": True, "offers_delivery": True, "pickup_instructions": "Ring"})
        self.add(quantity=2)
        body = self.cart()
        self.assertEqual(body["totals"], {"delivery": 22500, "pickup": 20000})
        self.assertTrue(body["ready"])
        self.call("patch", "/api/artisans/shop/", self.artisan, {"offers_pickup": False})
        self.assertIsNone(self.cart()["totals"]["pickup"])

    def test_quantity_limits_and_stock(self):
        self.assertCode(self.add(quantity=6), "insufficient_stock", "quantity")
        self.assertEqual(self.add(quantity=51).status_code, 400)
        self.assertEqual(self.add(quantity=0).status_code, 400)
        self.add(quantity=5)
        self.assertCode(self.add(), "insufficient_stock", "quantity")  # 5 + 1
        self.assertEqual(self.call("patch", f"{PRODUCTS}{self.pid}/", self.artisan, {"stock_quantity": 2, "expected_stock_quantity": 5}).status_code, 200)
        line = self.cart()["items"][0]
        self.assertEqual((line["issues"], line["max_quantity"], self.cart()["ready"], self.cart()["subtotal_iqd"]), (["insufficient_stock"], 2, False, 0))
        url = f"{ITEMS}{self.pid}/"
        self.assertCode(self.call("put", url, self.me, {"quantity": 6}), "insufficient_stock", "quantity")
        self.assertEqual(self.call("put", url, self.me, {"quantity": 4}).status_code, 200)  # lowering is always allowed
        self.assertEqual(self.call("put", url, self.me, {"quantity": 2}).json()["ready"], True)
        made = self.live(stock_quantity=None, production_mode="made_to_order", prep_time_value=2, prep_time_unit="days")
        self.assertEqual(self.add(made, 50).status_code, 200)
        self.assertCode(self.add(made), "max_quantity", "quantity")

    def test_thirty_lines_at_most(self):
        cart = Cart.objects.create(user=self.me)
        original = Product.objects.get(pk=self.pid)
        for n in range(30):
            original.pk = None
            original.title = f"copy {n}"
            original.save()
            CartItem.objects.create(cart=cart, product_id=original.pk, quantity=1)
        self.assertCode(self.add(), "cart_full")

    def test_another_shop_needs_an_explicit_replacement(self):
        self.add(quantity=2)
        other = self.approved_artisan()
        theirs = self.live(other, title="Theirs", stock_quantity=1)
        r = self.add(theirs)
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (409, "different_shop"))
        self.assertCode(self.add(theirs, 2, replace=True), "insufficient_stock", "quantity")  # a refused add removes nothing
        self.assertEqual([i["product_id"] for i in self.cart()["items"]], [self.pid])
        body = self.add(theirs, replace=True).json()
        self.assertEqual([i["product_id"] for i in body["items"]], [theirs])
        self.assertEqual(body["shop"]["slug"], BusinessProfile.objects.get(user=other).slug)

    def test_nonpublic_products_cannot_be_added_and_show_nothing_once_hidden(self):
        draft = self.newdraft(title="Secret draft")
        self.assertEqual(self.add(draft).status_code, 404)
        self.assertEqual(self.add(999999).status_code, 404)
        self.add()
        self.act(self.pid, "hide")
        r = self.call("get", CART, self.me)
        line = r.json()["items"][0]
        self.assertEqual(line, {"product_id": self.pid, "quantity": 1, "issues": ["not_available"]})
        self.assertNotIn("Blue bowl", r.content.decode())
        self.assertEqual((r.json()["subtotal_iqd"], r.json()["ready"]), (0, False))
        self.assertEqual(self.call("put", f"{ITEMS}{self.pid}/", self.me, {"quantity": 2}).status_code, 404)
        self.assertEqual(self.call("delete", f"{ITEMS}{self.pid}/", self.me).json()["items"], [])

    def test_restricted_closed_and_unavailable(self):
        self.add()
        self.call("patch", "/api/artisans/shop/", self.artisan, {"availability": "closed"})
        body = self.cart()
        self.assertEqual((body["shop"]["accepting_orders"], body["ready"], body["items"][0]["issues"]), (False, False, []))
        self.call("patch", "/api/artisans/shop/", self.artisan, {"availability": "open"})
        self.call("patch", f"{PRODUCTS}{self.pid}/", self.artisan, {"is_available": False})
        self.assertEqual(self.cart()["items"][0]["issues"], ["unavailable"])
        self.assertCode(self.add(), "unavailable", "product")
        profile = BusinessProfile.objects.get(user=self.artisan)
        self.call("post", f"/api/admin/artisans/profiles/{profile.pk}/restriction/", self.reviewer, {"reason": "x"})
        body = self.cart()
        self.assertEqual((body["shop"], body["items"][0]["issues"]), (None, ["not_available"]))

    def test_carts_are_private_and_can_be_cleared(self):
        self.add()
        other = account("customer")
        self.assertEqual(self.cart(other)["items"], [])
        self.assertEqual(self.call("delete", f"{ITEMS}{self.pid}/", other).status_code, 200)
        self.assertEqual(len(self.cart()["items"]), 1)
        self.assertEqual(self.call("put", f"{ITEMS}{self.pid}/", other, {"quantity": 1}).status_code, 404)
        self.assertEqual(self.call("delete", CART, self.me).json()["items"], [])


class CartRaceTests(TransactionTestCase):
    """Separate PostgreSQL connections; the shop fixture of the product concurrency tests."""

    setUp = tp.ProductConcurrencyTests.setUp
    run_threads = tp.ProductConcurrencyTests.run_threads

    def product(self, **fields):
        from django.utils import timezone

        return Product.objects.create(
            profile=self.profile, subcategory=self.sub, title="T", description="D", price_iqd=100, stock_quantity=5,
            status="published", published_at=timezone.now(), **fields,
        )  # fmt: skip

    def test_simultaneous_adds_make_one_line_and_respect_stock(self):
        from . import services

        me, pid = account("customer"), self.product().pk
        results = self.run_threads(*[lambda: services.add_item(me, pid, 2) for _ in range(4)])
        self.assertEqual(list(CartItem.objects.values_list("quantity", flat=True)), [4])  # 2 + 2, the rest refused
        self.assertEqual(sum(isinstance(r, Exception) for r in results), 2, results)
        self.assertEqual(Cart.objects.filter(user=me).count(), 1)

    def test_simultaneous_addresses_stay_within_five_with_one_default(self):
        from . import services

        me = account("customer")
        for _ in range(4):
            services.create_address(me, dict(ADDRESS))
        self.run_threads(*[lambda: services.create_address(me, {**ADDRESS, "is_default": True}) for _ in range(3)])
        self.assertEqual(Address.objects.filter(user=me).count(), 5)
        self.assertEqual(Address.objects.filter(user=me, is_default=True).count(), 1)
