"""Orders that have a delivery attempt, the delivery disclosure, and database refusals as API errors."""

import hashlib
import json
from unittest import mock

from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext

from accounts.models import User
from artisans.models import Notification
from customorders import services as custom
from customorders import test_conversion as cc  # a module import, so its tests are not collected again
from messaging.test_lock_audit import row_locks
from dastkar.errors import guard_code
from orders import checkout, fulfillment
from orders import test_checkout as tc
from orders.models import Order

from . import assignment, driver
from .models import Delivery, DriverProfile
from .test_assignment import AssignCase
from .tests import collect

SHOP = "/api/artisans/orders/"


class OrderIntegrationTests(AssignCase):
    def see_order(self, pk):
        return self.call("get", f"{SHOP}{pk}/", self.artisan).json()

    def act(self, pk, action, **body):
        return self.call("post", f"{SHOP}{pk}/{action}/", self.artisan, body)

    def test_the_shop_cannot_dispatch_or_complete_over_an_open_attempt(self):
        pk, attempt = self.offered("confirm", "prepare")
        self.assertEqual(self.see_order(pk)["actions"], ["cancel"])
        for stage in ("offered", "accepted"):
            if stage == "accepted":
                self.do(attempt, "accept")
            for action in ("dispatch", "complete"):
                with self.subTest(stage=stage, action=action):
                    self.assertError(self.act(pk, action), 409, "driver_assigned")
        listed = self.call("get", SHOP, self.artisan).json()["results"]
        self.assertEqual(listed[0]["actions"], ["cancel"])
        self.withdraw(pk)
        self.assertEqual(self.see_order(pk)["actions"], ["dispatch", "cancel"])
        self.assertEqual(self.act(pk, "dispatch").status_code, 200)  # the Artisan delivers it, as before
        self.assertEqual(self.act(pk, "complete").status_code, 200)

    def test_pickup_and_artisan_delivery_are_unchanged(self):
        pickup, mine = self.order("confirm", "prepare", how="pickup"), self.order("confirm", "prepare")
        self.assertEqual(self.see_order(pickup)["actions"], ["ready", "cancel"])
        self.assertEqual(self.see_order(mine)["actions"], ["dispatch", "cancel"])
        for pk, steps in [(pickup, ("ready", "complete")), (mine, ("dispatch", "complete"))]:
            for action in steps:
                self.assertEqual(self.act(pk, action).status_code, 200)
        connection.check_constraints()

    def test_every_cancellation_takes_the_open_attempt_with_it(self):
        before = self.stock()
        for who, stage in [("shop", "offered"), ("shop", "accepted"), ("admin", "offered"), ("admin", "accepted")]:
            with self.subTest(who=who, stage=stage):
                pk, attempt = self.offered()
                if stage == "accepted":
                    self.do(attempt, "accept")
                url = f"{SHOP}{pk}/cancel/" if who == "shop" else f"/api/admin/orders/{pk}/cancel/"
                user = self.artisan if who == "shop" else self.boss
                for _ in range(2):
                    self.assertEqual(self.call("post", url, user, {"reason": "No clay"}).status_code, 200)
                connection.check_constraints()  # what a commit would check
                row = Delivery.objects.get(pk=attempt)
                self.assertEqual((row.outcome, row.closed_at is not None), ("order_cancelled", True))
                notice = Notification.objects.get(kind="delivery_cancelled", target_id=attempt)
                self.assertEqual((notice.user_id, notice.target_type, notice.message), (self.driver.pk, "delivery", Order.objects.get(pk=pk).number))
                self.assertError(self.do(attempt, "accept"), 409, "delivery_closed")
        self.assertEqual(self.stock(), before)

    def test_cancellation_and_its_notices_happen_together_or_not_at_all(self):
        pk, attempt = self.offered()
        create = Notification.objects.create

        def fail_the_driver_notice(**fields):
            if fields["kind"] == "delivery_cancelled":
                raise RuntimeError("no notice")
            return create(**fields)

        with mock.patch.object(Notification.objects, "create", side_effect=fail_the_driver_notice):
            with self.assertRaises(RuntimeError):
                self.act(pk, "cancel", reason="x")
        self.assertEqual((Order.objects.get(pk=pk).status, Delivery.objects.get(pk=attempt).closed_at), ("confirmed", None))
        self.assertFalse(Notification.objects.filter(kind__in=["order_cancelled", "delivery_cancelled"]).exists())

    def test_goods_a_driver_holds_cannot_be_cancelled(self):
        pk, attempt = self.offered("confirm", "prepare")
        collect(Delivery.objects.get(pk=attempt))
        before = self.stock()
        self.assertEqual(self.see_order(pk)["actions"], [])
        self.assertError(self.act(pk, "cancel", reason="x"), 409, "goods_with_driver")
        self.assertError(self.act(pk, "complete"), 409, "driver_assigned")
        self.assertError(self.call("post", f"/api/admin/orders/{pk}/cancel/", self.boss, {"reason": "x"}), 409, "goods_with_driver")
        self.assertEqual((Order.objects.get(pk=pk).status, self.stock()), ("out_for_delivery", before))
        connection.check_constraints()


class LockOrderTests(AssignCase):
    """The row locks the delivery services really send, in order: S is FOR SHARE, X is FOR UPDATE."""

    ORDER, USERS, SHOP_ROW = ("orders_order", "X"), ("accounts_user", "S"), ("artisans_businessprofile", "S")
    PROFILE, ATTEMPT = ("deliveries_driverprofile", "X"), ("deliveries_delivery", "X")

    def locks(self, do):
        with CaptureQueriesContext(connection) as queries:
            do()
        return row_locks(queries.captured_queries)

    def test_order_first_then_accounts_shop_profile_attempt(self):
        pk = self.order("confirm")
        shop = self.shop_row = Order.objects.get(pk=pk).shop
        offered = self.locks(lambda: assignment.offer(self.artisan, pk, self.ref, 1, shop=shop))
        # The attempt's own locks come from the insert trigger, inside the database.
        self.assertEqual(offered, [self.ORDER, self.USERS, self.SHOP_ROW, self.PROFILE])
        attempt = Delivery.objects.get().pk
        accepted = self.locks(lambda: driver.act(User.objects.get(pk=self.driver.pk), attempt, "accept"))
        self.assertEqual(accepted, [self.ORDER, self.USERS, self.SHOP_ROW, self.PROFILE, self.ATTEMPT])
        cancelled = self.locks(lambda: fulfillment.act(User.objects.get(pk=self.artisan.pk), pk, "cancel", "x"))
        self.assertEqual(cancelled[:3], [self.ORDER, self.USERS, self.ATTEMPT])
        self.assertEqual({table for table, _ in cancelled[3:]}, {"orders_order", "artisans_product"})  # stock, after


class GuardErrorTests(AssignCase):
    def raised(self, do):
        try:
            with transaction.atomic():
                do()
                connection.check_constraints()
        except IntegrityError as error:
            return error
        self.fail("the database accepted it")

    def test_expected_refusals_have_codes_and_others_stay_server_errors(self):
        pk, attempt = self.offered("confirm", "prepare")
        row = Delivery.objects.get(pk=attempt)
        orders = Order.objects.filter(pk=pk)
        cases = [
            ("driver_assigned", lambda: orders.update(status="out_for_delivery")),
            ("driver_assigned", lambda: orders.update(status="cancelled", stock_state="released", payment_status="voided")),
            ("driver_assigned", lambda: Delivery.objects.create(order_id=pk, attempt_no=2, driver=account_driver(), offered_by=self.artisan,
                                                               pickup_city="E", pickup_district="D", pickup_address="A")),
            (None, lambda: Delivery.objects.filter(pk=attempt).update(attempt_no=9)),  # a bug, not a conflict
            (None, lambda: User.objects.filter(pk=self.driver.pk).update(email=self.me.email)),
            (None, lambda: orders.update(total_iqd=1)),
        ]  # fmt: skip
        for code, do in cases:
            with self.subTest(code=code):
                self.assertEqual(guard_code(self.raised(do)), code)
        self.assertEqual(row.attempt_no, 1)
        self.assertIsNone(guard_code(ValueError()))

    def test_a_refusal_that_reaches_the_database_answers_409(self):
        pk = self.order("confirm")
        User.objects.filter(pk=self.me.pk).update(is_driver=True)
        own = self.ready(User.objects.get(pk=self.me.pk))
        # As if a service check were missing: the trigger still refuses, and the answer is a normal conflict.
        with mock.patch.object(assignment, "candidates", lambda order: DriverProfile.objects.all()):
            self.assertError(self.offer(pk, own), 409, "driver_unavailable")
        self.assertEqual(Delivery.objects.count(), 0)


def account_driver():
    from accounts.test_rbac import account

    return account("driver")


class CheckoutDisclosureTests(AssignCase):
    def body_for(self, how="delivery", **extra):
        self.call("delete", "/api/cart/", self.me)
        self.add(self.pid, 1)
        return {**self.choice(how), **tc.reviewed(self.preview(how).json()), **extra}

    def test_recorded_only_when_the_supported_version_is_sent(self):
        r = self.place(self.body_for(driver_disclosure="v1"), key="key-disclose-00000001")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(Order.objects.get(pk=r.json()["id"]).driver_disclosure, "v1")
        r = self.place(self.body_for(), key="key-disclose-00000002")
        self.assertEqual(Order.objects.get(pk=r.json()["id"]).driver_disclosure, "")
        before = Order.objects.count()
        for how, value in [("delivery", "v2"), ("delivery", ""), ("delivery", None), ("delivery", ["v1"]), ("pickup", "v1")]:
            with self.subTest(how=how, value=value):
                r = self.place(self.body_for(how, driver_disclosure=value), key="key-disclose-00000003")
                self.assertEqual(r.status_code, 400, r.content)
                self.assertIn("driver_disclosure", r.json()["error"]["fields"])
        self.assertEqual(Order.objects.count(), before)
        r = self.call("post", tc.PREVIEW, self.me, self.choice(driver_disclosure="v1"))  # the preview is unchanged
        self.assertEqual(r.status_code, 400)

    def test_replays_keep_their_fingerprints(self):
        plain = self.body_for()
        with_notice = {**plain, "driver_disclosure": "v1"}
        first = self.place(plain, key="key-disclose-00000004")
        order = Order.objects.get(pk=first.json()["id"])
        # Byte for byte what an order placed before this stage stored.
        address = {f: getattr(order, f) for f in checkout.ADDRESS_FIELDS}
        items = sorted((i["product"], i["quantity"], i["unit_price_iqd"]) for i in plain["items"])
        parts = ["delivery", plain["address"], "cod", items, plain["delivery_fee_iqd"], plain["total_iqd"]]
        self.assertEqual(order.fingerprint, hashlib.sha256(json.dumps(parts).encode()).hexdigest(), address)
        self.assertEqual(self.place(plain, key="key-disclose-00000004").status_code, 200)
        self.assertError(self.place(with_notice, key="key-disclose-00000004"), 409, "idempotency_conflict")
        second = {**self.body_for(), "driver_disclosure": "v1"}
        self.assertEqual(self.place(second, key="key-disclose-00000005").status_code, 201)
        self.assertEqual(self.place(second, key="key-disclose-00000005").status_code, 200)
        del second["driver_disclosure"]
        self.assertError(self.place(second, key="key-disclose-00000005"), 409, "idempotency_conflict")


class CustomDisclosureTests(cc.ConversionCase):
    def test_recorded_only_when_sent_and_replays_stay_compatible(self):
        plain = self.body()
        for how, value in [("delivery", "v2"), ("delivery", None), ("pickup", "v1")]:
            body = self.body(fulfillment=how) if how == "pickup" else dict(plain)
            r = self.accept({**body, "driver_disclosure": value})
            self.assertEqual(r.status_code, 400, r.content)
        self.assertUnchanged()
        self.assertEqual(self.preview(driver_disclosure="v1").status_code, 400)
        r = self.accept({**plain, "driver_disclosure": "v1"})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(Order.objects.get().driver_disclosure, "v1")
        self.assertEqual(self.accept({**plain, "driver_disclosure": "v1"}).status_code, 200)
        self.assertError(self.accept(plain), 409, "idempotency_conflict")

    def test_without_it_the_stored_fingerprint_is_what_it_always_was(self):
        plain = self.body()
        self.assertEqual(self.accept(plain).status_code, 201)
        order = Order.objects.get()
        names = sorted(custom.ACCEPT_FIELDS | custom.REVIEWED_FIELDS)
        choice = {**plain, "payment_method": plain.get("payment_method", "cod")}
        parts = [self.quote.pk, *(choice[k] for k in names)]
        self.assertEqual(order.fingerprint, hashlib.sha256(json.dumps(parts).encode()).hexdigest())
        self.assertEqual(order.driver_disclosure, "")
        self.assertError(self.accept({**plain, "driver_disclosure": "v1"}), 409, "idempotency_conflict")
