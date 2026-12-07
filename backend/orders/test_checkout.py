import threading
import time
from unittest import mock

from django.db import IntegrityError, connection, transaction
from django.test import TransactionTestCase
from rest_framework.exceptions import APIException

from accounts import services as accounts
from accounts.models import AuditLog, User
from accounts.test_rbac import account
from artisans import products
from artisans import services as artisan_services
from artisans.models import BusinessProfile, Product, ProductImage
from artisans import test_products as tp  # a module import, so its tests are not collected again
from artisans.test_products import PRODUCTS, ProductCase
from catalog import services as catalog
from catalog.models import Category, Subcategory

from . import checkout, services
from .models import Address, CartItem, Order, OrderEvent, OrderItem
from .tests import ADDR, ADDRESS, CART, ITEMS

PREVIEW = "/api/orders/preview/"
ORDERS = "/api/orders/"
KEY = "key-0000000000000001"
SHOP = {"offers_delivery": True, "offers_pickup": True, "pickup_instructions": "Ring twice", "delivery_fee_iqd": 2500}


def reviewed(quote, **changes):
    """The body that places exactly what a preview showed."""
    return {
        "items": [{k: i[k] for k in ("product", "quantity", "unit_price_iqd")} for i in quote["items"]],
        "delivery_fee_iqd": quote["delivery_fee_iqd"], "total_iqd": quote["total_iqd"], **changes,
    }  # fmt: skip


class CheckoutCase(ProductCase):
    def setUp(self):
        super().setUp()
        self.me = account("customer")
        self.pid = self.live(price_iqd=10000, stock_quantity=5)
        self.shop(**SHOP)
        self.address = self.call("post", ADDR, self.me, ADDRESS).json()["id"]
        self.add(self.pid, 2)

    def shop(self, **fields):
        r = self.call("patch", "/api/artisans/shop/", self.artisan, fields)
        self.assertEqual(r.status_code, 200, r.content)

    def add(self, pid, quantity=1, user=None):
        r = self.call("post", ITEMS, user or self.me, {"product": pid, "quantity": quantity})
        self.assertEqual(r.status_code, 200, r.content)

    def choice(self, fulfillment="delivery", **fields):
        base = {"fulfillment": fulfillment, "address": self.address if fulfillment == "delivery" else None}
        return {**base, **fields}

    def preview(self, fulfillment="delivery", user=None, **fields):
        return self.call("post", PREVIEW, user or self.me, self.choice(fulfillment, **fields))

    def body(self, fulfillment="delivery"):
        r = self.preview(fulfillment)
        self.assertEqual(r.status_code, 200, r.content)
        return {**self.choice(fulfillment), **reviewed(r.json())}

    def place(self, body, key=KEY, user=None):
        return self.call("post", ORDERS, user or self.me, body, HTTP_IDEMPOTENCY_KEY=key)

    def cancel(self, pk, user=None):
        return self.call("post", f"{ORDERS}{pk}/cancel/", user or self.me)

    def reserved(self, pid=None):
        return Product.objects.get(pk=pid or self.pid).reserved_quantity

    def assertError(self, r, status, code):
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (status, code), r.content)

    def assertNothingPlaced(self):
        self.assertEqual((Order.objects.count(), self.reserved()), (0, 0))
        self.assertTrue(CartItem.objects.filter(cart__user=self.me).exists())


class PlacingTests(CheckoutCase):
    def test_delivery_order_copies_everything_reserves_stock_and_empties_the_cart(self):
        made = self.live(title="Made", price_iqd=4000, stock_quantity=None, production_mode="made_to_order", prep_time_value=2, prep_time_unit="days")
        self.add(made, 3)
        r = self.place(self.body())
        self.assertEqual(r.status_code, 201, r.content)
        o = r.json()
        self.assertEqual((o["subtotal_iqd"], o["delivery_fee_iqd"], o["total_iqd"]), (32000, 2500, 34500))
        self.assertEqual((o["status"], o["payment_method"], o["payment_status"]), ("pending", "cod", "unpaid"))
        self.assertEqual(o["number"], f"DK-{o['id']:06d}")
        self.assertEqual(o["address"]["details"], "House 4")
        self.assertEqual((self.reserved(), self.reserved(made)), (2, 0))  # made to order holds nothing
        self.assertEqual(self.call("get", CART, self.me).json()["items"], [])
        self.assertEqual(list(OrderEvent.objects.values_list("from_status", "to_status", "actor")), [("", "pending", self.me.pk)])
        # Later edits change nothing on the order.
        self.call("patch", f"{PRODUCTS}{self.pid}/", self.artisan, {"price_iqd": 99000, "title": "Renamed"})
        Address.objects.filter(pk=self.address).delete()
        item = OrderItem.objects.get(product_id=self.pid)
        self.assertEqual((item.title, item.unit_price_iqd, Order.objects.get().details), ("Blue bowl", 10000, "House 4"))

    def test_pickup_has_no_fee_no_address_and_keeps_its_details_private(self):
        r = self.place(self.body("pickup"))
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual((r.json()["total_iqd"], r.json()["delivery_fee_iqd"], r.json()["address"]), (20000, 0, None))
        self.assertNotIn("Ring twice", r.content.decode())
        self.assertEqual(Order.objects.get().pickup_instructions, "Ring twice")

    def test_the_database_refuses_to_rewrite_an_order(self):
        self.place(self.body())
        for rows, change in [
            (Order.objects, {"total_iqd": 1, "subtotal_iqd": 1, "delivery_fee_iqd": 0}),
            (Order.objects, {"details": "elsewhere"}),
            (Order.objects, {"status": "cancelled"}),  # without releasing the stock
            (OrderItem.objects, {"title": "x"}),
            (OrderEvent.objects, {"to_status": "delivered"}),
        ]:
            with self.assertRaises(IntegrityError, msg=change), transaction.atomic():
                rows.update(**change)

    def test_who_may_check_out_and_whose_address(self):
        body = self.body()
        for who, code in [(None, 401), (self.boss, 403)]:
            self.assertEqual(self.call("post", PREVIEW, who, self.choice()).status_code, code)
            self.assertEqual(self.call("post", ORDERS, who, body).status_code, code)
        theirs = self.call("post", ADDR, account("customer"), ADDRESS).json()["id"]
        self.assertCode(self.preview(address=theirs), "unknown_address", "address")
        self.assertCode(self.place({**body, "address": theirs}), "unknown_address", "address")
        self.assertCode(self.preview(address=None), "required", "address")
        self.assertCode(self.preview("pickup", address=self.address), "not_allowed", "address")
        self.assertNothingPlaced()
        # Another account's cart is its own: it cannot place mine.
        self.assertError(self.place(body, user=account("customer")), 409, "cart_empty")

    def test_forged_numbers_are_refused(self):
        body = self.body()
        line = body["items"][0]
        for change, code in [
            ({"items": [{**line, "unit_price_iqd": 1}]}, "price_changed"),
            ({"items": [{**line, "quantity": 1}]}, "cart_changed"),
            ({"items": [{**line, "product": 999999}]}, "cart_changed"),
            ({"items": [line, line]}, "cart_changed"),
            ({"delivery_fee_iqd": 0}, "price_changed"),
            ({"total_iqd": 1}, "price_changed"),
        ]:
            self.assertError(self.place({**body, **change}), 409, code)
        for extra in ({"status": "delivered"}, {"payment_status": "paid"}, {"shop": 1}, {"items": []}, {"total_iqd": -1}):
            self.assertEqual(self.place({**body, **extra}).status_code, 400, extra)
        self.assertCode(self.place({**body, "payment_method": "simulated"}), "unavailable", "payment_method")
        for key in ("", "short", "x" * 65, "has spaces in the key!"):
            self.assertCode(self.place(body, key=key), "invalid", "idempotency_key")
        self.assertNothingPlaced()

    def test_changed_prices_are_caught_even_when_the_total_is_the_same(self):
        other = self.live(title="Other", price_iqd=10000, stock_quantity=5)
        self.add(other, 2)
        body = self.body()
        self.call("patch", f"{PRODUCTS}{self.pid}/", self.artisan, {"price_iqd": 11000})
        self.call("patch", f"{PRODUCTS}{other}/", self.artisan, {"price_iqd": 9000})
        self.assertEqual(self.body()["total_iqd"], body["total_iqd"])
        self.assertError(self.place(body), 409, "price_changed")
        self.shop(delivery_fee_iqd=3000)
        self.assertError(self.place(body), 409, "price_changed")
        self.assertNothingPlaced()

    def test_a_quantity_changed_after_the_review_is_refused(self):
        body = self.body()
        self.add(self.pid)  # from another device: 3 now, 2 reviewed
        self.assertError(self.place(body), 409, "cart_changed")
        self.assertNothingPlaced()

    def test_lines_that_cannot_be_ordered(self):
        body = self.body()
        line = f"items.{self.pid}"
        url = f"{PRODUCTS}{self.pid}/"
        self.call("patch", url, self.artisan, {"is_available": False})
        r = self.place(body)
        self.assertError(r, 400, "checkout_blocked")
        self.assertCode(r, "unavailable", line)
        self.call("patch", url, self.artisan, {"is_available": True, "stock_quantity": 1})
        self.assertCode(self.place(body), "insufficient_stock", line)
        self.call("patch", url, self.artisan, {"stock_quantity": 5})
        self.act(self.pid, "hide")
        self.assertCode(self.place(body), "not_available", line)
        self.assertCode(self.preview(), "not_available", line)
        self.assertNothingPlaced()

    def test_a_product_that_lost_eligibility_while_the_shop_stays_open(self):
        body = self.body()
        Subcategory.objects.filter(pk=self.pottery.pk).update(is_active=False)  # candles stays approved
        r = self.place(body)
        self.assertError(r, 400, "checkout_blocked")
        self.assertCode(r, "not_available", f"items.{self.pid}")
        self.assertNothingPlaced()

    def test_closed_restricted_and_unsupported_fulfillment(self):
        body = self.body()
        self.shop(offers_delivery=False)
        self.assertCode(self.place(body), "delivery_unavailable", "fulfillment")
        self.shop(pickup_instructions="")
        self.assertCode(self.preview("pickup"), "pickup_unavailable", "fulfillment")
        self.assertIsNone(self.call("get", CART, self.me).json()["totals"]["pickup"])
        self.shop(offers_delivery=True, availability="closed")
        self.assertError(self.place(body), 409, "shop_cannot_accept_orders")
        self.shop(availability="open")
        profile = BusinessProfile.objects.get(user=self.artisan)
        self.call("post", f"/api/admin/artisans/profiles/{profile.pk}/restriction/", self.reviewer, {"reason": "x"})
        self.assertError(self.place(body), 409, "shop_cannot_accept_orders")
        self.assertNothingPlaced()

    def test_own_shop_is_refused_even_with_a_line_already_in_the_cart(self):
        from .models import Cart

        CartItem.objects.create(cart=Cart.objects.create(user=self.artisan), product_id=self.pid, quantity=1)
        self.assertCode(self.preview("pickup", user=self.artisan), "own_product", f"items.{self.pid}")

    def test_a_failure_part_way_leaves_nothing(self):
        body = {**self.body(), "payment_method": "cod"}
        with mock.patch.object(OrderEvent.objects, "create", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                checkout.place(self.me, KEY, body)
        self.assertNothingPlaced()
        self.assertEqual(OrderItem.objects.count(), 0)


class IdempotencyAndLimitTests(CheckoutCase):
    def test_a_repeat_returns_the_first_order_and_another_payload_conflicts(self):
        body = self.body()
        first = self.place(body)
        again = self.place(body)  # the cart is empty by now
        self.assertEqual((first.status_code, again.status_code, again.json()["id"]), (201, 200, first.json()["id"]))
        self.assertError(self.place({**body, "total_iqd": 1}), 409, "idempotency_conflict")
        self.assertEqual((Order.objects.count(), self.reserved()), (1, 2))
        self.assertError(self.place(body, key="key-0000000000000002"), 409, "cart_empty")
        other = account("customer")  # a key belongs to its account
        self.assertError(self.place(body, user=other), 409, "cart_empty")

    def test_ten_orders_in_progress_at_most(self):
        with mock.patch.object(checkout, "MAX_ACTIVE", 1):
            pk = self.place(self.body()).json()["id"]
            self.add(self.pid)
            body = self.body()
            self.assertError(self.place(body, key="key-0000000000000002"), 409, "order_limit")
            self.cancel(pk)
            self.assertEqual(self.place(body, key="key-0000000000000002").status_code, 201)
        self.assertEqual(checkout.MAX_ACTIVE, 10)

    def test_three_unpaid_simulated_orders_at_most(self):
        self.assertFalse(checkout.SIMULATED_PAYMENTS)
        with mock.patch.object(checkout, "SIMULATED_PAYMENTS", True):
            for n in range(4):
                if n:
                    self.add(self.pid)
                body = {**self.choice(payment_method="simulated"), **reviewed(self.preview(payment_method="simulated").json())}
                r = self.place(body, key=f"key-simulated-00000{n}")
                if n < 3:
                    self.assertEqual(r.status_code, 201, r.content)
            self.assertError(r, 409, "unpaid_limit")


class ReservationTests(CheckoutCase):
    def test_cancelling_releases_once_and_only_the_owner_may(self):
        pk = self.place(self.body()).json()["id"]
        self.assertEqual(self.cancel(pk, account("customer")).status_code, 404)
        self.assertEqual(self.cancel(pk, self.artisan).status_code, 404)
        self.assertEqual(self.reserved(), 2)
        self.act(self.pid, "hide")  # a hidden product still gives its units back
        for _ in range(2):
            r = self.cancel(pk)
            self.assertEqual((r.status_code, r.json()["status"], r.json()["payment_status"]), (200, "cancelled", "voided"))
        self.assertEqual((self.reserved(), Product.objects.get(pk=self.pid).stock_quantity), (0, 5))
        self.assertEqual(OrderEvent.objects.count(), 2)

    def test_only_a_pending_order_is_cancelled(self):
        pk = self.place(self.body()).json()["id"]
        Order.objects.filter(pk=pk).update(status="confirmed")
        self.assertError(self.cancel(pk), 409, "invalid_transition")
        self.assertEqual(self.reserved(), 2)

    def test_consuming_takes_the_units_and_cannot_happen_twice(self):
        pk = self.place(self.body()).json()["id"]
        with transaction.atomic():
            order = Order.objects.select_for_update().get(pk=pk)
            checkout.consume_stock(order)
            order.status = "delivered"
            order.save()
            for again in (checkout.consume_stock, checkout.release_stock):
                with self.assertRaises(services.Conflict):
                    again(order)
        p = Product.objects.get(pk=self.pid)
        self.assertEqual((p.stock_quantity, p.reserved_quantity), (3, 0))


class CheckoutRaceTests(TransactionTestCase):
    """Separate PostgreSQL connections."""

    run_threads = tp.ProductConcurrencyTests.run_threads

    def setUp(self):
        from django.utils import timezone

        tp.ProductConcurrencyTests.setUp(self)
        BusinessProfile.objects.filter(pk=self.profile.pk).update(offers_pickup=True, pickup_instructions="Ring")
        self.product = Product.objects.create(
            profile=self.profile, subcategory=self.sub, title="T", description="D", price_iqd=100, stock_quantity=1,
            status="published", published_at=timezone.now(),
        )  # fmt: skip
        ProductImage.objects.create(product=self.product, image="x.jpg", is_cover=True)

    def buyer(self):
        me = account("customer")
        services.add_item(me, self.product.pk, 1)
        return me

    def body(self):
        return {
            "fulfillment": "pickup", "address": None, "payment_method": "cod", "delivery_fee_iqd": 0, "total_iqd": 100,
            "items": [{"product": self.product.pk, "quantity": 1, "unit_price_iqd": 100}],
        }  # fmt: skip

    def job(self, user, key=KEY):
        return lambda: checkout.place(user, key, self.body())

    def state(self):
        p = Product.objects.get(pk=self.product.pk)
        return Order.objects.count(), p.stock_quantity, p.reserved_quantity

    def test_the_last_unit_goes_to_one_buyer(self):
        results = self.run_threads(*[self.job(self.buyer()) for _ in range(4)])
        self.assertEqual(self.state(), (1, 1, 1), results)
        self.assertEqual(sum(isinstance(r, checkout.Blocked) for r in results), 3, results)

    def test_simultaneous_duplicates_make_one_order(self):
        me = self.buyer()
        results = self.run_threads(*[self.job(me) for _ in range(4)])
        self.assertEqual(self.state(), (1, 1, 1), results)
        self.assertEqual(sorted(created for _, created in results), [False, False, False, True])
        self.assertEqual(len({order.pk for order, _ in results}), 1)

    def test_two_keys_for_one_cart_make_one_order(self):
        me = self.buyer()
        results = self.run_threads(self.job(me), self.job(me, "key-0000000000000002"))
        self.assertEqual(self.state(), (1, 1, 1), results)

    def test_against_a_stock_edit(self):
        results = self.run_threads(self.job(self.buyer()), lambda: products.update_product(self.user, self.product.pk, {"stock_quantity": 0}))
        self.assertIn(self.state(), [(1, 1, 1), (0, 0, 0)], results)  # either the order or the edit
        self.assertEqual(sum(isinstance(r, Exception) for r in results), 1, results)

    def test_against_a_selling_restriction(self):
        boss = User.objects.get(pk=self.boss.pk)
        results = self.run_threads(self.job(self.buyer()), lambda: artisan_services.set_restriction(boss, self.profile.pk, "x"))
        self.assertIn(self.state(), [(1, 1, 1), (0, 1, 0)], results)  # placed before it, or refused
        self.assertIsNotNone(BusinessProfile.objects.get(pk=self.profile.pk).restricted_at)

    def test_cancelling_twice_at_once_releases_once(self):
        me = self.buyer()
        order, _ = checkout.place(me, KEY, self.body())
        results = self.run_threads(*[lambda: checkout.cancel_pending(me, order.pk) for _ in range(4)])
        self.assertEqual(self.state(), (1, 1, 0), results)
        self.assertFalse([r for r in results if isinstance(r, Exception)], results)
        self.assertEqual(OrderEvent.objects.filter(to_status="cancelled").count(), 1)


class CheckoutOrderingTests(TransactionTestCase):
    """Deterministic interleavings on separate PostgreSQL connections: the first transaction is
    held open, the second must be seen waiting on a lock, then both finish."""

    setUp = CheckoutRaceTests.setUp
    buyer, body, job, state = CheckoutRaceTests.buyer, CheckoutRaceTests.body, CheckoutRaceTests.job, CheckoutRaceTests.state

    def interleave(self, first, second):
        held, release, results = threading.Event(), threading.Event(), {}

        def holder():
            try:
                with transaction.atomic():
                    results["first"] = first()
                    held.set()
                    release.wait(30)
            except Exception as e:  # noqa: BLE001
                results["first"] = e
            finally:
                held.set()
                connection.close()

        def waiter():
            try:
                results["second"] = second()
            except Exception as e:  # noqa: BLE001
                results["second"] = e
            finally:
                connection.close()

        a, b = threading.Thread(target=holder), threading.Thread(target=waiter)
        a.start()
        self.assertTrue(held.wait(30))
        b.start()
        blocked = False
        for _ in range(200):
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'")
                blocked = cursor.fetchone()[0] > 0
            if blocked or not b.is_alive():
                break
            time.sleep(0.05)
        release.set()
        a.join(30)
        b.join(30)
        self.assertTrue(blocked, f"the second transaction did not wait: {results}")
        return results["first"], results["second"]

    def writers(self, me):
        """Each change that can end a buyer's or a shop's right to this order."""
        boss, action = User.objects.get(pk=self.boss.pk), AuditLog.Action.ACCOUNT_UPDATED
        closed = "shop_cannot_accept_orders"
        return {
            "category": (lambda: catalog.update(boss, Category, self.sub.category_id, {"is_active": False}), closed),
            "subcategory": (lambda: catalog.update(boss, Subcategory, self.sub.pk, {"is_active": False}), closed),
            "archive": (lambda: catalog.set_archived(boss, Subcategory, self.sub.pk, True), closed),
            "customer": (lambda: accounts.change_account(boss, me.pk, action, {"status": "suspended"}), "permission_denied"),
            "artisan": (lambda: accounts.change_account(boss, self.user.pk, action, {"status": "suspended"}), closed),
            "role": (lambda: accounts.change_account(boss, self.user.pk, action, {"is_artisan": False}), closed),
        }

    def change_first(self, name):
        me = self.buyer()
        write, code = self.writers(me)[name]
        changed, placed = self.interleave(write, self.job(me))
        self.assertNotIsInstance(changed, Exception)
        self.assertIsInstance(placed, APIException, placed)
        self.assertEqual(placed.get_codes(), code, placed)
        self.assertEqual(self.state(), (0, 1, 0))

    def checkout_first(self, name):
        me = self.buyer()
        write, _ = self.writers(me)[name]
        placed, changed = self.interleave(self.job(me), write)
        self.assertNotIsInstance(placed, Exception)
        self.assertNotIsInstance(changed, Exception)
        self.assertEqual(self.state(), (1, 1, 1))

    def test_reorder_waits_for_checkout(self):
        me = self.buyer()
        boss = User.objects.get(pk=self.boss.pk)
        other = Category.objects.create(slug="d", name_en="D", name_ckb="d", name_ar="d", display_order=0)
        Category.objects.filter(pk=self.sub.category_id).update(display_order=1)
        placed, moved = self.interleave(self.job(me), lambda: catalog.reorder(boss, Category, [self.sub.category_id, other.pk]))
        self.assertNotIsInstance(moved, Exception)
        self.assertEqual(moved.changes["order"], [[other.pk, self.sub.category_id], [self.sub.category_id, other.pk]])

    def test_the_tenth_order_is_the_last_even_when_two_arrive_together(self):
        Product.objects.filter(pk=self.product.pk).update(stock_quantity=20)
        me = self.buyer()
        for n in range(9):
            checkout.place(me, f"key-limit-00000000{n}", self.body())
            services.add_item(me, self.product.pk, 1)

        def another():
            services.add_item(me, self.product.pk, 1)  # waits for the cart, which the order empties
            return checkout.place(me, "key-limit-eleventh1", self.body())

        placed, refused = self.interleave(self.job(me, "key-limit-tenth0001"), another)
        self.assertNotIsInstance(placed, Exception)
        self.assertEqual(refused.get_codes(), "order_limit", refused)
        self.assertEqual(Order.objects.count(), 10)


for _name in ("category", "subcategory", "archive", "customer", "artisan", "role"):
    setattr(CheckoutOrderingTests, f"test_{_name}_change_first_refuses_the_order", lambda self, n=_name: self.change_first(n))
    setattr(CheckoutOrderingTests, f"test_{_name}_change_waits_for_a_checkout", lambda self, n=_name: self.checkout_first(n))
