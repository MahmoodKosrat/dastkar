"""The database rules of delivery attempts, and how orders and attempts must agree."""

from contextlib import contextmanager

from django.db import IntegrityError, connection, transaction
from django.db.models.signals import pre_save
from django.utils import timezone

from accounts.test_rbac import account
from orders import test_checkout as tc  # module imports, so their tests are not collected again
from orders import test_fulfillment as ft
from orders import test_payments as tp
from orders import checkout
from orders.models import Order, OrderEvent
from orders.services import Conflict

from .models import MAX_ACTIVE, MAX_OFFERS_PER_DRIVER, MAX_OFFERS_PER_ORDER_PER_DAY, MAX_OFFERS_PER_SHOP_AND_DRIVER
from .models import Delivery, DriverProfile

SHOP_ORDERS = "/api/artisans/orders/"
PICKUP = {"pickup_city": "Erbil", "pickup_district": "Ankawa", "pickup_address": "Workshop 12, Secret Street"}


@contextmanager
def disclosed():
    """Orders placed inside recorded the delivery notice. Checkout itself records it from Stage 11.3."""

    def mark(sender, instance, **kwargs):
        if instance._state.adding and instance.fulfillment == "delivery":
            instance.driver_disclosure = "v1"

    pre_save.connect(mark, sender=Order)
    try:
        yield
    finally:
        pre_save.disconnect(mark, sender=Order)


def offer(order_id, driver, attempt=1, **fields):
    shop_owner = Order.objects.get(pk=order_id).shop.user
    return Delivery.objects.create(
        order_id=order_id, attempt_no=attempt, driver=driver, offered_by=shop_owner, **{**PICKUP, **fields}
    )


def step(attempt, **fields):
    """A transition as the later services will write it: one update of the attempt."""
    Delivery.objects.filter(pk=attempt.pk).update(**fields)
    attempt.refresh_from_db()
    return attempt


def accept(attempt):
    return step(attempt, accepted_at=timezone.now())


def collect(attempt):
    """Accepted, confirmed ready, collected: the attempt first, then the order."""
    step(attempt, accepted_at=attempt.accepted_at or timezone.now(), ready_at=timezone.now())
    step(attempt, collected_at=timezone.now())
    Order.objects.filter(pk=attempt.order_id).update(status="out_for_delivery")
    return attempt


def close(attempt, outcome, **fields):
    return step(attempt, closed_at=timezone.now(), outcome=outcome, **fields)


class Base(tp.Case):
    stock, other_artisan = ft.FulfillmentTests.stock, ft.FulfillmentTests.other_artisan

    def setUp(self):
        super().setUp()
        self.driver = account("driver")

    def order_for(self, *actions, how="delivery", disclose=True, key=tc.KEY):
        self.call("delete", "/api/cart/", self.me)
        self.add(self.pid, 1)
        quote = self.preview(how).json()
        body = {**self.choice(how), **tc.reviewed(quote)}
        if disclose:
            with disclosed():
                r = self.place(body, key=key)
        else:
            r = self.place(body, key=key)
        self.assertEqual(r.status_code, 201, r.content)
        pk = r.json()["id"]
        for action in actions:
            r = self.call("post", f"{SHOP_ORDERS}{pk}/{action}/", self.artisan, {})
            self.assertEqual(r.status_code, 200, r.content)
        return pk

    @contextmanager
    def refused(self, message=""):
        """The database refuses it, at once or when the transaction would commit."""
        with self.assertRaisesMessage(IntegrityError, message), transaction.atomic():
            yield
            connection.check_constraints()


class OfferRuleTests(Base):
    def test_a_disclosed_confirmed_delivery_order_can_be_offered(self):
        pk = self.order_for("confirm")
        attempt = offer(pk, self.driver)
        connection.check_constraints()
        self.assertEqual((attempt.attempt_no, attempt.outcome, attempt.closed_at), (1, "", None))

    def test_the_database_refuses_other_offers(self):
        pending = self.order_for(key="key-rule-000000000001")
        pickup = self.order_for("confirm", how="pickup", key="key-rule-000000000002")
        old = self.order_for("confirm", disclose=False, key="key-rule-000000000003")
        good = self.order_for("confirm", key="key-rule-000000000004")
        for why, pk, driver, extra in [
            ("pending", pending, self.driver, {}),
            ("pickup", pickup, self.driver, {}),
            ("no disclosure", old, self.driver, {}),
            ("no role", good, account("customer"), {}),
            ("suspended", good, account("driver", is_active=False), {}),
            ("own order", good, self.me, {}),
            ("own shop", good, self.artisan, {}),
            ("born accepted", good, self.driver, {"accepted_at": timezone.now()}),
            ("born closed", good, self.driver, {"closed_at": timezone.now(), "outcome": "declined"}),
            ("blank pickup", good, self.driver, {"pickup_address": "  "}),
            ("attempt zero", good, self.driver, {"attempt": 0}),
        ]:
            if why in ("own order", "own shop"):
                type(driver).objects.filter(pk=driver.pk).update(is_driver=True)
            with self.subTest(why), self.refused():
                offer(pk, driver, **extra)
        self.assertEqual(Delivery.objects.count(), 0)

    def test_one_open_attempt_and_unique_numbers(self):
        pk = self.order_for("confirm")
        first = offer(pk, self.driver)
        with self.refused("delivery_one_open_per_order"):
            offer(pk, account("driver"), attempt=2)
        close(first, "declined")
        with self.refused("delivery_attempt_unique"):
            offer(pk, account("driver"), attempt=1)
        offer(pk, account("driver"), attempt=2)


class ProfileRuleTests(Base):
    def test_only_an_eligible_account_gets_a_profile(self):
        for who in (account("customer"), account("driver", is_active=False), account("admin"), self.boss):
            with self.subTest(who=who), self.refused("eligible Driver"):
                DriverProfile.objects.create(user=who)
        DriverProfile.objects.create(user=self.driver)


class AttemptRuleTests(Base):
    def setUp(self):
        super().setUp()
        self.pk = self.order_for("confirm", "prepare")
        self.attempt = offer(self.pk, self.driver)

    def test_identity_and_pickup_copy_are_frozen_and_attempts_are_kept(self):
        other = account("driver")
        for field, value in [
            ("driver", other), ("offered_by", other), ("attempt_no", 2), ("offered_at", timezone.now()),
            ("pickup_city", "Duhok"), ("pickup_address", "Elsewhere"), ("pickup_directions", "New"),
        ]:  # fmt: skip
            with self.subTest(field), self.refused("cannot be changed"):
                step(self.attempt, **{field: value})
        with self.refused("history"):
            self.attempt.delete()

    def test_recorded_steps_cannot_be_cleared_and_closed_attempts_are_frozen(self):
        collect(self.attempt)
        for field in ("accepted_at", "ready_at", "collected_at"):
            for value in (None, timezone.now()):
                with self.subTest(field), self.refused("cannot be changed"):
                    step(self.attempt, **{field: value})
        step(self.attempt, failed_at=timezone.now(), failure_reason="unreachable", failure_count=1)
        with self.refused("cannot be changed"):
            step(self.attempt, failure_count=0, failed_at=None, failure_reason="")
        close(self.attempt, "returned")
        for field, value in [("outcome", "delivered"), ("closed_at", None), ("failure_reason", "x")]:
            with self.subTest(field), self.refused("frozen"):
                step(self.attempt, **{field: value})

    def test_timestamps_and_outcomes_agree(self):
        now = timezone.now()
        for why, fields in [
            ("outcome without closing", {"outcome": "declined"}),
            ("closing without outcome", {"closed_at": now}),
            ("ready before accepting", {"ready_at": now}),
            ("collected without ready", {"accepted_at": now, "collected_at": now}),
            ("delivered without collecting", {"closed_at": now, "outcome": "delivered"}),
            ("lost without collecting", {"closed_at": now, "outcome": "lost"}),
            ("unknown outcome", {"closed_at": now, "outcome": "teleported"}),
            ("failure without collecting", {"failed_at": now, "failure_reason": "x", "failure_count": 1}),
            ("failure without a reason", {"failure_count": 1}),
            ("cash on an open attempt", {"cash_confirmed_iqd": 5}),
            ("revoked outcome without revocation", {"closed_at": now, "outcome": "revoked"}),
        ]:
            with self.subTest(why), self.refused():
                step(self.attempt, **fields)
        collect(self.attempt)
        for why, outcome in [("declined after collecting", "declined"), ("cancelled while held", "order_cancelled")]:
            with self.subTest(why), self.refused():
                close(self.attempt, outcome)

    def test_the_workload_numbers(self):
        self.assertEqual((MAX_ACTIVE, MAX_OFFERS_PER_DRIVER, MAX_OFFERS_PER_ORDER_PER_DAY, MAX_OFFERS_PER_SHOP_AND_DRIVER), (5, 5, 5, 1))
        mine = Delivery.objects.filter(driver=self.driver)
        self.assertEqual((mine.offers().count(), mine.load().count()), (1, 0))
        accept(self.attempt)
        self.assertEqual((mine.offers().count(), mine.load().count()), (0, 1))
        close(self.attempt, "released")
        self.assertEqual((mine.open().count(), mine.load().count()), (0, 0))


class OrderAgreementTests(Base):
    """Orders and attempts must agree whoever writes them. The order services learn to close attempts in
    Stages 11.3 and 11.4; until then the database refuses the change."""

    def setUp(self):
        super().setUp()
        self.pk = self.order_for("confirm", "prepare")
        self.attempt = offer(self.pk, self.driver)

    def orders(self, **fields):
        Order.objects.filter(pk=self.pk).update(**fields)

    def cancelled(self, **fields):
        return {"status": "cancelled", "payment_status": "voided", "stock_state": "released", **fields}

    def test_an_open_offer_blocks_cancelling_and_the_shop_dispatch(self):
        with self.refused("only the Driver's collection"):
            self.orders(status="out_for_delivery")
        with self.refused("delivery attempt"):
            self.orders(**self.cancelled())
        close(self.attempt, "order_cancelled")  # the order of writes the services will use
        self.orders(**self.cancelled())
        connection.check_constraints()

    def test_goods_with_a_driver_cannot_be_cancelled_or_returned_to_stock(self):
        collect(self.attempt)
        connection.check_constraints()
        for status in ("cancelled", "rejected"):
            with self.subTest(status), self.refused("delivery attempt"):
                self.orders(**self.cancelled(status=status))
        with self.refused("delivery attempt"):
            self.orders(status="preparing")
        close(self.attempt, "returned")
        self.orders(**self.cancelled())
        connection.check_constraints()

    def test_an_attempt_cannot_claim_goods_or_delivery_the_order_does_not_show(self):
        with self.refused("out for delivery"):
            step(self.attempt, accepted_at=timezone.now(), ready_at=timezone.now())
            step(self.attempt, collected_at=timezone.now())
        collect(self.attempt)
        with self.refused("not delivered"):  # with the right cash, so only the order disagrees
            close(self.attempt, "delivered", cash_confirmed_iqd=Order.objects.get(pk=self.attempt.order_id).total_iqd)

    def test_lost_stock_needs_a_written_off_attempt(self):
        collect(self.attempt)
        lost = self.cancelled(stock_state="lost")
        with self.refused("lost"):
            close(self.attempt, "returned")
            self.orders(**lost)
        with self.refused("lost"):
            close(self.attempt, "lost")
            self.orders(**self.cancelled())
        with self.refused("order_status_matches_stock"):
            self.orders(stock_state="lost")
        with transaction.atomic():
            close(self.attempt, "lost")
            self.orders(**lost)
            connection.check_constraints()

    def test_only_returned_goods_are_offered_again(self):
        collect(self.attempt)
        close(self.attempt, "returned")
        second = offer(self.pk, account("driver"), attempt=2)
        close(second, "declined")
        offer(self.pk, account("driver"), attempt=3)  # the latest collected attempt still came back
        connection.check_constraints()

    def test_an_order_the_shop_is_delivering_itself_cannot_be_offered(self):
        close(self.attempt, "withdrawn")
        self.assertEqual(self.call("post", f"{SHOP_ORDERS}{self.pk}/dispatch/", self.artisan, {}).status_code, 200)
        with self.refused("cannot be given"):
            offer(self.pk, self.driver, attempt=2)


class LostStockTests(Base):
    """`lost` widens what an order may hold. Only a written-off attempt opens it, and nothing leads back."""

    LOST = {"status": "cancelled", "stock_state": "lost", "payment_status": "voided"}

    def test_no_order_becomes_lost_without_a_written_off_attempt(self):
        held = self.order_for("confirm", key="key-lost-000000000001")
        released = self.order_for(key="key-lost-000000000002")
        self.assertEqual(self.cancel(released).status_code, 200)
        consumed = self.order_for("confirm", "prepare", "dispatch", "complete", key="key-lost-000000000003")
        before = self.stock()
        # A delivered order is refused earlier still, by the delivered guard of reviews 0001 (Stage 12.2).
        for why, pk, message in [("still held", held, "lost"), ("already released", released, "lost"), ("already consumed", consumed, "stays delivered")]:
            with self.subTest(why), self.refused(message):
                Order.objects.filter(pk=pk).update(**self.LOST)
        order = Order.objects.get(pk=held)
        order.pk, order.idempotency_key, order._state.adding = None, "key-lost-000000000004", True
        for name, value in self.LOST.items():
            setattr(order, name, value)
        with self.subTest("born lost"), self.refused("lost"):
            order.save()
        self.assertEqual(self.stock(), before)

    def test_a_written_off_order_is_never_settled_again_or_cancelled_back_into_stock(self):
        pk = self.order_for("confirm", "prepare")
        close(collect(offer(pk, self.driver)), "lost")
        Order.objects.filter(pk=pk).update(**self.LOST)  # as the Stage 11.4 service will, after moving the units
        connection.check_constraints()
        before = self.stock()
        for why, fields in [
            ("released", {"stock_state": "released"}),
            ("consumed", {"status": "delivered", "stock_state": "consumed", "payment_status": "paid"}),
            ("held", {"status": "confirmed", "stock_state": "held", "payment_status": "unpaid"}),
        ]:  # fmt: skip
            with self.subTest(why), self.refused("lost"):
                Order.objects.filter(pk=pk).update(**fields)
        for settle in (checkout.release_stock, checkout.consume_stock):
            with self.assertRaises(Conflict), transaction.atomic():
                settle(Order.objects.get(pk=pk))
        self.assertEqual(self.cancel(pk).status_code, 200)  # the Customer's repeat changes nothing
        r = self.call("post", f"/api/admin/orders/{pk}/cancel/", self.boss, {"reason": "again"})
        self.assertEqual((r.status_code, r.json()["actions"]), (200, []))
        r = self.call("post", f"{SHOP_ORDERS}{pk}/cancel/", self.artisan, {"reason": "again"})
        self.assertError(r, 409, "invalid_transition")
        self.assertEqual((Order.objects.get(pk=pk).stock_state, self.stock()), ("lost", before))


class OrderFoundationTests(Base):
    def test_disclosure_is_never_added_later(self):
        old = self.order_for(disclose=False)
        self.assertEqual(Order.objects.get(pk=old).driver_disclosure, "")
        with self.refused("immutable"):
            Order.objects.filter(pk=old).update(driver_disclosure="v1")
        new = self.order_for(key="key-rule-000000000005")
        with self.refused("immutable"):
            Order.objects.filter(pk=new).update(driver_disclosure="")

    def test_only_a_supported_disclosure_is_recorded(self):
        def mark(sender, instance, **kwargs):
            instance.driver_disclosure = "v9"

        pre_save.connect(mark, sender=Order)
        self.addCleanup(pre_save.disconnect, mark, sender=Order)
        with self.assertRaisesMessage(IntegrityError, "order_disclosure"), transaction.atomic():
            self.order_for(disclose=False)

    def test_only_delivery_orders_carry_a_disclosure(self):
        def mark(sender, instance, **kwargs):
            instance.driver_disclosure = "v1"

        pre_save.connect(mark, sender=Order)
        self.addCleanup(pre_save.disconnect, mark, sender=Order)
        with self.assertRaisesMessage(IntegrityError, "order_disclosure_delivery_only"), transaction.atomic():
            self.order_for(how="pickup", disclose=False)

    def test_the_timeline_prefers_the_stored_actor_role(self):
        pk = self.order_for("confirm")
        url = f"{tc.ORDERS}{pk}/"
        self.assertEqual([e["by"] for e in self.call("get", url, self.me).json()["timeline"]], ["customer", "shop"])
        OrderEvent.objects.create(order_id=pk, actor=self.driver, from_status="confirmed", to_status="confirmed", actor_role="driver")
        self.assertEqual(self.call("get", url, self.me).json()["timeline"][-1]["by"], "driver")
        with self.refused("event_actor_role_known"):
            OrderEvent.objects.create(order_id=pk, actor=self.driver, to_status="confirmed", actor_role="pilot")
