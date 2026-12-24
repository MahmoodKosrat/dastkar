"""Simulated payment, deadlines, the pending-unit cap and recovery of unanswered checkouts."""

from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models import Sum
from django.test import TransactionTestCase
from django.utils.dateparse import parse_datetime

from accounts.test_rbac import account
from artisans.models import Product
from artisans.test_products import PRODUCTS

from . import checkout, services
from . import test_checkout as tc  # a module import, so its tests are not collected again
from .models import AbandonedCheckout, Order, OrderEvent, OrderItem

LOOKUP, ABANDON = tc.ORDERS + "lookup/", tc.ORDERS + "abandon/"


def later(order_id, **delta):
    """The clock at a moment counted from the order's creation (which cannot be backdated)."""
    moment = Order.objects.get(pk=order_id).created_at + timedelta(**delta)
    return mock.patch("django.utils.timezone.now", return_value=moment)


def assert_stock_matches_orders(case):
    for p in Product.objects.all():
        held = OrderItem.objects.filter(product=p, production_mode="ready_made", order__stock_state="held").aggregate(n=Sum("quantity"))["n"]
        case.assertEqual(p.reserved_quantity, held or 0, f"product {p.pk}")


class Case(tc.CheckoutCase):
    def order(self, method="simulated", key=tc.KEY, user=None):
        user = user or self.me
        quote = self.preview("pickup", user=user, payment_method=method)
        self.assertEqual(quote.status_code, 200, quote.content)
        r = self.place({**self.choice("pickup", payment_method=method), **tc.reviewed(quote.json())}, key=key, user=user)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()["id"]

    def pay(self, pk, outcome="success", user=None, **extra):
        return self.call("post", f"{tc.ORDERS}{pk}/pay/", user or self.me, {"outcome": outcome, **extra})

    def get(self, pk, user=None):
        return self.call("get", f"{tc.ORDERS}{pk}/", user or self.me)

    def keyed(self, method, url, key=tc.KEY, user=None):
        return self.call(method, url, user or self.me, HTTP_IDEMPOTENCY_KEY=key)


class PaymentTests(Case):
    def test_success_decline_and_retry(self):
        pk = self.order()
        body = self.get(pk).json()
        self.assertEqual((body["payment_status"], body["status"]), ("unpaid", "pending"))
        self.assertIsNotNone(body["expires_at"])
        for _ in range(2):
            self.assertEqual(self.pay(pk, "decline").json()["payment_status"], "failed")
        for _ in range(2):
            r = self.pay(pk).json()
            self.assertEqual((r["payment_status"], r["status"]), ("paid", "pending"))
        self.assertError(self.pay(pk, "decline"), 409, "invalid_transition")
        self.assertEqual(
            list(OrderEvent.objects.values_list("from_payment", "to_payment")),
            [("", "unpaid"), ("unpaid", "failed"), ("failed", "paid")],
        )

    def test_only_the_owner_pays_and_no_card_data_is_accepted(self):
        pk = self.order()
        for who, code in [(None, 401), (account("customer"), 404), (self.artisan, 404), (self.boss, 403)]:
            self.assertEqual(self.call("post", f"{tc.ORDERS}{pk}/pay/", who, {"outcome": "success"}).status_code, code)
        self.assertEqual(self.get(pk, account("customer")).status_code, 404)
        for body in ({"card_number": "4111"}, {"amount": 1}, {"outcome": "maybe"}):
            self.assertEqual(self.pay(pk, **body).status_code, 400, body)
        self.assertEqual(Order.objects.get().payment_status, "unpaid")

    def test_cash_orders_are_not_paid_here_and_cancelled_ones_not_at_all(self):
        pk = self.order("cod")
        self.assertError(self.pay(pk), 409, "invalid_transition")
        self.cancel(pk)
        self.add(self.pid)
        pk = self.order(key="key-0000000000000002")
        self.cancel(pk)
        self.assertError(self.pay(pk), 409, "invalid_transition")
        self.assertEqual(self.get(pk).json()["cancel_reason"], "customer")

    def test_cancelling_a_paid_order_records_a_simulated_refund(self):
        pk = self.order()
        self.pay(pk)
        for _ in range(2):
            self.assertEqual(self.cancel(pk).json()["payment_status"], "refunded")
        self.assertEqual(self.reserved(), 0)
        self.assertEqual(OrderEvent.objects.filter(to_payment="refunded").count(), 1)

    def test_the_database_refuses_confirming_an_unpaid_order(self):
        pk = self.order()
        self.assertTrue(checkout.can_confirm(Order(status="pending", payment_method="cod", created_at=Order.objects.get().created_at)))
        self.assertFalse(checkout.can_confirm(Order.objects.get()))
        with self.assertRaises(IntegrityError), transaction.atomic():
            Order.objects.filter(pk=pk).update(status="confirmed")
        self.pay(pk)
        self.assertTrue(checkout.can_confirm(Order.objects.get()))
        Order.objects.filter(pk=pk).update(status="confirmed")


class ExpiryTests(Case):
    def test_unpaid_simulated_orders_expire_at_thirty_minutes(self):
        pk = self.order()
        self.pay(pk, "decline")  # a retry gets no more time
        with later(pk, minutes=29, seconds=59):
            self.assertEqual(checkout.expire_overdue(), 0)
        with later(pk, minutes=30):
            self.assertError(self.pay(pk), 409, "order_expired")
            self.assertError(self.pay(pk), 409, "order_expired")
        body = self.get(pk).json()
        self.assertEqual((body["status"], body["payment_status"], body["cancel_reason"]), ("cancelled", "voided", "payment_expired"))
        self.assertEqual(self.reserved(), 0)
        event = OrderEvent.objects.get(to_status="cancelled")
        self.assertEqual((event.actor, event.reason), (None, "payment_expired"))

    def test_cash_orders_expire_at_twenty_four_hours_and_confirmed_ones_never(self):
        pk = self.order("cod")
        with later(pk, hours=23, minutes=59, seconds=59):
            self.assertEqual(checkout.expire_overdue(), 0)
        out = StringIO()
        with later(pk, hours=24):
            call_command("expire_orders", stdout=out)
            call_command("expire_orders", stdout=out)
        self.assertEqual(out.getvalue().split("\n")[:2], ["Expired 1 order(s).", "Expired 0 order(s)."])
        self.assertEqual((Order.objects.get().status, self.reserved()), ("cancelled", 0))
        self.add(self.pid)
        pk = self.order("cod", key="key-0000000000000002")
        Order.objects.filter(pk=pk).update(status="confirmed")
        with later(pk, days=30):
            self.assertEqual(checkout.expire_overdue(), 0)

    def test_a_paid_order_expires_a_day_after_the_payment_with_a_refund(self):
        pk = self.order()
        with later(pk, minutes=20):
            body = self.pay(pk).json()  # the day counts from here, not from the order
        paid_at = OrderEvent.objects.get(to_payment="paid").created_at
        self.assertEqual(parse_datetime(body["expires_at"]), paid_at + timedelta(hours=24))
        with later(pk, hours=24, minutes=19, seconds=59):
            self.assertEqual(checkout.expire_overdue(), 0)
        with later(pk, hours=24, minutes=20):
            self.assertError(self.pay(pk), 409, "order_expired")
            self.assertEqual(checkout.expire_overdue(), 0)
        body = self.get(pk).json()
        self.assertEqual((body["status"], body["payment_status"], body["cancel_reason"]), ("cancelled", "refunded", "confirmation_expired"))
        self.assertEqual((self.reserved(), OrderEvent.objects.filter(to_payment="refunded").count()), (0, 1))

    def test_a_confirmed_paid_order_never_expires(self):
        pk = self.order()
        self.pay(pk)
        Order.objects.filter(pk=pk).update(status="confirmed")
        with later(pk, days=30):
            self.assertEqual(checkout.expire_overdue(), 0)
        self.assertEqual((self.reserved(), self.get(pk).json()["expires_at"]), (2, None))

    def test_expired_holds_do_not_block_other_customers(self):
        self.call("delete", tc.CART, self.me)
        self.add(self.pid, 5)  # everything there is
        pk = self.order()
        other = account("customer")
        self.assertEqual(self.call("get", f"/api/products/{self.pid}/").json()["in_stock"], False)
        with later(pk, minutes=31):
            self.assertTrue(self.call("get", f"/api/products/{self.pid}/").json()["in_stock"])
        self.assertEqual(Order.objects.get().status, "cancelled")

    def test_checkout_by_another_customer_releases_the_expired_hold_first(self):
        other = account("customer")
        self.add(self.pid, 5, user=other)  # in the cart before the stock was taken
        self.call("delete", tc.CART, self.me)
        self.add(self.pid, 5)
        pk = self.order()
        with later(pk, minutes=31):
            self.order("cod", key="key-0000000000000002", user=other)
        self.assertEqual(self.reserved(), 5)
        assert_stock_matches_orders(self)

    def test_the_owner_can_lower_stock_once_the_hold_expired(self):
        pk = self.order()
        with later(pk, minutes=31):
            r = self.call("patch", f"{PRODUCTS}{self.pid}/", self.artisan, {"stock_quantity": 0, "expected_stock_quantity": 5})
        self.assertEqual(r.status_code, 200, r.content)


class PendingUnitTests(Case):
    def test_fifty_pending_units_of_one_product_at_most(self):
        self.assertEqual(self.call("patch", f"{PRODUCTS}{self.pid}/", self.artisan, {"stock_quantity": 200, "expected_stock_quantity": 5}).status_code, 200)
        self.add(self.pid, 28)  # 30
        pk = self.order("cod")
        self.add(self.pid, 21)
        line = f"items.{self.pid}"
        self.assertCode(self.preview("pickup"), "pending_limit", line)
        self.call("put", f"{tc.ITEMS}{self.pid}/", self.me, {"quantity": 20})
        self.order("cod", key="key-0000000000000002")  # exactly 50
        self.add(self.pid)
        self.assertCode(self.preview("pickup"), "pending_limit", line)
        self.add(self.pid, user=(other := account("customer")))
        self.order("cod", key="key-0000000000000003", user=other)  # another account has its own 50
        self.cancel(pk)
        self.assertEqual(self.preview("pickup").status_code, 200)

    def test_made_to_order_units_do_not_count(self):
        made = self.live(title="Made", stock_quantity=None, production_mode="made_to_order", prep_time_value=2, prep_time_unit="days")
        self.call("delete", tc.CART, self.me)
        for n in range(2):
            self.add(made, 40)
            self.order("cod", key=f"key-made-000000000{n}")


class RecoveryTests(Case):
    def test_lookup_creates_nothing(self):
        for _ in range(2):
            self.assertEqual(self.keyed("get", LOOKUP).status_code, 404)
        self.assertNothingPlaced()
        pk = self.order()
        self.assertEqual(self.keyed("get", LOOKUP).json()["id"], pk)
        self.assertEqual(self.keyed("get", LOOKUP, user=account("customer")).status_code, 404)
        self.assertEqual(self.keyed("get", LOOKUP, key="short").status_code, 400)
        self.assertEqual(self.call("get", LOOKUP, None).status_code, 401)
        self.assertEqual(Order.objects.count(), 1)

    def test_an_abandoned_key_can_never_place_an_order(self):
        body = self.body("pickup")
        self.assertEqual(self.keyed("post", ABANDON).status_code, 204)
        self.assertEqual(self.keyed("post", ABANDON).status_code, 204)
        self.assertError(self.place(body), 409, "attempt_abandoned")  # the delayed request
        self.assertNothingPlaced()
        self.assertEqual(self.place(body, key="key-0000000000000002").status_code, 201)

    def test_abandoning_a_key_that_made_an_order_returns_it(self):
        pk = self.order()
        self.assertEqual(self.keyed("post", ABANDON).json()["id"], pk)
        self.assertEqual(AbandonedCheckout.objects.count(), 0)
        self.assertEqual(Order.objects.get().status, "pending")


class DeadlineRaceTests(TransactionTestCase):
    """Deterministic interleavings: the first transaction is held open, the second must wait."""

    run_threads = tc.CheckoutRaceTests.run_threads
    buyer, body, job, state = tc.CheckoutRaceTests.buyer, tc.CheckoutRaceTests.body, tc.CheckoutRaceTests.job, tc.CheckoutRaceTests.state
    interleave = tc.CheckoutOrderingTests.interleave
    setUp = tc.CheckoutRaceTests.setUp

    def placed(self, method="simulated"):
        me = self.buyer()
        order, _ = checkout.place(me, tc.KEY, {**self.body(), "payment_method": method})
        return me, order.pk

    def overdue(self, pk):
        return later(pk, minutes=31)

    def end(self, status, payment, reserved):
        order = Order.objects.get()
        self.assertEqual((order.status, order.payment_status, self.state()[2]), (status, payment, reserved))
        assert_stock_matches_orders(self)

    def test_payment_first_then_expiry_leaves_it_paid(self):
        me, pk = self.placed()
        due = Order.objects.get(pk=pk).created_at + timedelta(minutes=31)
        clock = {"now": Order.objects.get(pk=pk).created_at + timedelta(minutes=29)}
        with mock.patch("django.utils.timezone.now", side_effect=lambda: clock["now"]):
            def expire():
                clock["now"] = due  # the deadline passes while the payment is still committing
                return checkout.expire_overdue()

            paid, expired = self.interleave(lambda: checkout.pay(me, pk, "success"), expire)
        self.assertEqual((paid.payment_status, expired), ("paid", 0))
        self.end("pending", "paid", 1)

    def test_expiry_first_then_payment_is_refused(self):
        me, pk = self.placed()
        with self.overdue(pk):
            expired, paid = self.interleave(lambda: checkout.expire_overdue(), lambda: checkout.pay(me, pk, "success"))
        self.assertEqual((expired, paid.get_codes()), (1, "order_expired"))
        self.end("cancelled", "voided", 0)

    def test_expiry_and_cancellation_release_once_in_either_order(self):
        me, pk = self.placed()
        with self.overdue(pk):
            expired, cancelled = self.interleave(lambda: checkout.expire_overdue(), lambda: checkout.cancel_pending(me, pk))
        self.assertEqual((expired, cancelled.status), (1, "cancelled"))
        self.end("cancelled", "voided", 0)

    def test_cancellation_first_then_expiry(self):
        me, pk = self.placed()
        with self.overdue(pk):
            cancelled, expired = self.interleave(lambda: checkout.cancel_pending(me, pk), lambda: checkout.expire_overdue())
        self.assertEqual(cancelled.status, "cancelled")
        self.assertEqual(expired, 0)
        self.end("cancelled", "voided", 0)

    def test_many_callers_release_once(self):
        me, pk = self.placed("cod")
        Product.objects.filter(pk=self.product.pk).update(stock_quantity=3, reserved_quantity=1)
        with later(pk, hours=25):
            results = self.run_threads(
                lambda: checkout.expire_overdue(), lambda: checkout.expire_overdue(product_ids=[self.product.pk]),
                lambda: checkout.expire_overdue(customer=me), lambda: checkout.cancel_pending(me, pk),
            )  # fmt: skip
        self.assertFalse([r for r in results if isinstance(r, Exception)], results)
        self.assertEqual(OrderEvent.objects.filter(to_status="cancelled").count(), 1)
        self.end("cancelled", "voided", 0)

    def paid(self):
        me, pk = self.placed()
        checkout.pay(me, pk, "success")
        return me, pk

    def test_paid_expiry_and_a_repeated_payment_refund_once(self):
        me, pk = self.paid()
        with later(pk, hours=25):
            expired, repeat = self.interleave(lambda: checkout.expire_overdue(), lambda: checkout.pay(me, pk, "success"))
        self.assertEqual((expired, repeat.get_codes()), (1, "order_expired"))
        self.assertEqual(OrderEvent.objects.filter(to_payment="refunded").count(), 1)
        self.end("cancelled", "refunded", 0)

    def test_paid_expiry_and_cancellation_refund_once_in_either_order(self):
        me, pk = self.paid()
        with later(pk, hours=25):
            cancelled, expired = self.interleave(lambda: checkout.cancel_pending(me, pk), lambda: checkout.expire_overdue())
        self.assertEqual((cancelled.status, expired), ("cancelled", 0))
        self.assertEqual(OrderEvent.objects.filter(to_payment="refunded").count(), 1)
        self.end("cancelled", "refunded", 0)

    def test_paid_expiry_first_then_cancellation(self):
        me, pk = self.paid()
        with later(pk, hours=25):
            expired, cancelled = self.interleave(lambda: checkout.expire_overdue(), lambda: checkout.cancel_pending(me, pk))
        self.assertEqual((expired, cancelled.status), (1, "cancelled"))
        self.assertEqual(OrderEvent.objects.filter(to_payment="refunded").count(), 1)
        self.end("cancelled", "refunded", 0)

    def test_many_callers_refund_a_paid_order_once(self):
        me, pk = self.paid()
        with later(pk, hours=25):
            results = self.run_threads(
                lambda: checkout.expire_overdue(), lambda: checkout.expire_overdue(product_ids=[self.product.pk]),
                lambda: checkout.expire_overdue(customer=me), lambda: checkout.cancel_pending(me, pk),
            )  # fmt: skip
        self.assertFalse([r for r in results if isinstance(r, Exception)], results)
        self.assertEqual(OrderEvent.objects.filter(to_status="cancelled").count(), 1)
        self.end("cancelled", "refunded", 0)

    def test_reversing_the_payment_migration_keeps_the_history(self):
        """0004 sets aside what 0003 cannot keep, and brings it back."""
        me, pk = self.paid()
        with later(pk, hours=25):
            checkout.expire_overdue()
        checkout.abandon(me, "key-given-up-000001")
        events = list(OrderEvent.objects.order_by("id").values())
        abandoned = list(AbandonedCheckout.objects.values())

        def migrate(*target):
            executor = MigrationExecutor(connection)
            executor.migrate(list(target) or executor.loader.graph.leaf_nodes())

        self.addCleanup(migrate)
        for _ in range(2):
            migrate(("orders", "0002_order_orderevent_orderitem_and_more"))
            self.assertEqual(Order.objects.values_list("status", flat=True).get(), "cancelled")
            migrate()
            self.assertEqual(list(OrderEvent.objects.order_by("id").values()), events)
            self.assertEqual(list(AbandonedCheckout.objects.values()), abandoned)

    def test_the_pending_cap_holds_for_two_checkouts_at_once(self):
        Product.objects.filter(pk=self.product.pk).update(stock_quantity=200)
        me = account("customer")
        services.add_item(me, self.product.pk, 30)
        body = {**self.body(), "total_iqd": 3000, "items": [{"product": self.product.pk, "quantity": 30, "unit_price_iqd": 100}]}

        def another():
            services.add_item(me, self.product.pk, 30)  # waits for the cart
            return checkout.place(me, "key-0000000000000002", body)

        first, second = self.interleave(lambda: checkout.place(me, tc.KEY, body), another)
        self.assertNotIsInstance(first, Exception)
        self.assertEqual(second.get_codes(), {f"items.{self.product.pk}": ["pending_limit"]})
        self.assertEqual(self.state()[2], 30)

    def test_lookup_waits_for_a_placement_still_in_progress(self):
        me = self.buyer()
        placed, found = self.interleave(self.job(me), lambda: checkout.lookup(me, tc.KEY))
        self.assertEqual(found.pk, placed[0].pk)

    def test_abandoning_waits_for_a_placement_still_in_progress(self):
        me = self.buyer()
        placed, found = self.interleave(self.job(me), lambda: checkout.abandon(me, tc.KEY))
        self.assertEqual(found.pk, placed[0].pk)
        self.assertEqual(AbandonedCheckout.objects.count(), 0)

    def test_an_abandon_committed_first_stops_the_late_placement(self):
        me = self.buyer()
        _, placed = self.interleave(lambda: checkout.abandon(me, tc.KEY), self.job(me))
        self.assertEqual(placed.get_codes(), "attempt_abandoned")
        self.assertEqual(self.state(), (0, 1, 0))
