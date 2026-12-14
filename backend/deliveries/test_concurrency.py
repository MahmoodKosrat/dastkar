"""Deterministic races between delivery writes and account changes, on separate connections. The first
transaction is held open until the second is seen waiting on a lock. A deadlock would surface as an error."""

import threading
import time

from django.db import IntegrityError, connection, transaction
from django.test import TransactionTestCase
from django.utils import timezone

from accounts import services as accounts
from accounts.models import AuditLog, User
from accounts.test_rbac import account
from artisans.models import BusinessProfile
from orders import checkout, fulfillment
from orders import services as cart
from orders import test_checkout as tc
from orders.models import Address, Order

from . import services
from .models import Delivery, DriverProfile
from .tests import disclosed, offer


class Race(TransactionTestCase):
    state = tc.CheckoutRaceTests.state

    def setUp(self):
        tc.CheckoutRaceTests.setUp(self)
        BusinessProfile.objects.filter(pk=self.profile.pk).update(offers_delivery=True)
        me = account("customer")
        cart.add_item(me, self.product.pk, 1)
        where = Address.objects.create(user=me, recipient_name="S", phone="+9647501112233", city="E", district="D", details="4")
        with disclosed():
            order, _ = checkout.place(me, tc.KEY, {
                "fulfillment": "delivery", "address": where.pk, "payment_method": "cod", "delivery_fee_iqd": 0, "total_iqd": 100,
                "items": [{"product": self.product.pk, "quantity": 1, "unit_price_iqd": 100}],
            })  # fmt: skip
        fulfillment.act(self.user, order.pk, "confirm")
        fulfillment.act(self.user, order.pk, "prepare")
        self.pk, self.driver = order.pk, account("driver")

    def interleave(self, first, second):
        """`first` runs and holds its transaction open; `second` must wait for it."""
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
        self.assertFalse(a.is_alive() or b.is_alive(), "stuck")
        self.assertTrue(blocked, f"the second writer did not wait: {results}")
        return results["first"], results["second"]

    def revoke(self, **changes):
        def job():
            boss = User.objects.get(pk=self.boss.pk)
            accounts.change_account(boss, self.driver.pk, AuditLog.Action.ACCOUNT_UPDATED, changes or {"status": "suspended"})
            return "revoked"

        return job

    def locked(self, do):
        """The lock order of every delivery write: the order, the accounts, then delivery rows."""

        def job():
            with transaction.atomic():
                Order.objects.select_for_update().get(pk=self.pk)
                checkout._share(User, {self.user.pk, self.driver.pk})
                return do()

        return job

    def the_offer(self):
        return offer(self.pk, self.driver)

    def the_step(self, **fields):
        def do():
            Delivery.objects.select_for_update().get(order_id=self.pk)
            return Delivery.objects.filter(order_id=self.pk).update(**fields)

        return do

    def attempt(self):
        return Delivery.objects.get(order_id=self.pk)


class RevocationRaceTests(Race):
    def test_an_offer_first_is_then_closed(self):
        offered, revoked = self.interleave(self.locked(self.the_offer), self.revoke())
        self.assertEqual((type(offered), revoked), (Delivery, "revoked"))
        self.assertEqual(self.attempt().outcome, "revoked")

    def test_a_revocation_first_refuses_the_offer(self):
        revoked, offered = self.interleave(self.revoke(), self.locked(self.the_offer))
        self.assertEqual(revoked, "revoked")
        self.assertIsInstance(offered, IntegrityError)
        self.assertEqual(Delivery.objects.count(), 0)

    def test_an_offer_from_raw_sql_cannot_slip_past_a_revocation(self):
        """Without the service's locks the insert trigger's own shared locks still serialise it."""
        offered, revoked = self.interleave(self.the_offer, self.revoke(is_driver=False))
        self.assertEqual((type(offered), revoked), (Delivery, "revoked"))
        self.assertEqual(self.attempt().outcome, "revoked")

    def test_an_acceptance_first_is_then_closed(self):
        self.the_offer()
        accepted, revoked = self.interleave(self.locked(self.the_step(accepted_at=timezone.now())), self.revoke())
        self.assertEqual((accepted, revoked), (1, "revoked"))
        self.assertEqual((self.attempt().outcome, self.attempt().accepted_at is not None), ("revoked", True))

    def test_a_revocation_first_refuses_the_acceptance(self):
        self.the_offer()
        revoked, accepted = self.interleave(self.revoke(), self.locked(self.the_step(accepted_at=timezone.now())))
        self.assertEqual(revoked, "revoked")
        self.assertIsInstance(accepted, IntegrityError)
        self.assertIsNone(self.attempt().accepted_at)

    def test_a_collection_first_leaves_the_goods_on_record(self):
        self.the_offer()
        now = timezone.now()
        self.locked(self.the_step(accepted_at=now, ready_at=now))()

        def collect():
            self.the_step(collected_at=timezone.now())()
            Order.objects.filter(pk=self.pk).update(status="out_for_delivery")
            return "collected"

        collected, revoked = self.interleave(self.locked(collect), self.revoke())
        self.assertEqual((collected, revoked), ("collected", "revoked"))
        attempt = self.attempt()
        self.assertEqual((attempt.closed_at, attempt.revoked_at is not None), (None, True))
        self.assertEqual(self.state()[2], 1)  # still reserved


class CollectionRaceTests(Race):
    """A revocation that commits first: the collection waiting behind it must find nothing to collect."""

    def setUp(self):
        super().setUp()
        self.the_offer()
        now = timezone.now()
        self.locked(self.the_step(accepted_at=now, ready_at=now))()

    def collect(self):
        self.the_step(collected_at=timezone.now())()
        Order.objects.filter(pk=self.pk).update(status="out_for_delivery")

    def assertNothingCollected(self):
        attempt, order = self.attempt(), Order.objects.get(pk=self.pk)
        self.assertEqual((attempt.outcome, attempt.collected_at, attempt.revoked_at is not None), ("revoked", None, True))
        self.assertEqual((order.status, order.stock_state, self.state()[2]), ("preparing", "held", 1))

    def test_with_the_service_locks(self):
        revoked, collected = self.interleave(self.revoke(), self.locked(self.collect))
        self.assertEqual(revoked, "revoked")
        self.assertIsInstance(collected, IntegrityError)
        self.assertNothingCollected()

    def test_even_a_write_without_the_service_locks(self):
        write = lambda: Delivery.objects.filter(order_id=self.pk).update(collected_at=timezone.now())  # noqa: E731
        revoked, collected = self.interleave(self.revoke(), write)
        self.assertEqual(revoked, "revoked")
        self.assertIsInstance(collected, IntegrityError)
        self.assertNothingCollected()

    def test_a_restored_driver_cannot_collect_it_either(self):
        self.revoke()()
        self.revoke(status="active")()
        with self.assertRaises(IntegrityError):
            self.locked(self.collect)()
        self.assertNothingCollected()


class ProfileRaceTests(Race):
    BODY = {"work_phone": "+9647501112222", "accept_work_phone": True, "available": True}

    def save(self):
        services.update_profile(User.objects.get(pk=self.driver.pk), dict(self.BODY))
        return "saved"

    def test_availability_first_is_switched_off_by_the_revocation(self):
        saved, revoked = self.interleave(self.save, self.revoke(is_driver=False))
        self.assertEqual((saved, revoked), ("saved", "revoked"))
        self.assertFalse(DriverProfile.objects.get(user=self.driver).available)

    def test_a_revocation_first_refuses_availability(self):
        revoked, saved = self.interleave(self.revoke(is_driver=False), self.save)
        self.assertEqual(revoked, "revoked")
        self.assertIsInstance(saved, Exception)
        self.assertNotEqual(saved, "saved")
        self.assertFalse(DriverProfile.objects.filter(user=self.driver, available=True).exists())
