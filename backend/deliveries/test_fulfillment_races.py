"""Deterministic races once a delivery is accepted: the first transaction is held open until the second is seen
waiting on a lock (or, for two changes that need not wait, until both have written). A deadlock or a server error
would surface as the result."""

import threading
from unittest import mock

from rest_framework.test import APIClient
from accounts.tokens import AccessToken

from django.db import connection, transaction

from accounts import services as accounts
from accounts.models import AuditLog, User
from artisans.models import Notification, Product
from orders import fulfillment
from orders.models import Order

from . import custody
from .models import Delivery
from .test_assignment_races import AssignmentRace
from .tests import accept, collect, offer


class Carrying(AssignmentRace):
    """A collected, failed-once cash delivery; `stage` stops earlier."""

    stage = "failed"

    def setUp(self):
        super().setUp()
        self.offering()()
        self.driving("accept")()
        custody.ready(self.shop_of(self.pk), self.pk, 1)
        if self.stage in ("collected", "failed"):
            self.driving("collect")()
        if self.stage == "failed":
            self.driving("fail", data={"failure": 1, "reason": "refused"})()

    def total(self):
        return Order.objects.get(pk=self.pk).total_iqd

    def stock(self):
        p = Product.objects.get(pk=self.product.pk)
        return p.stock_quantity, p.reserved_quantity

    def order_state(self):
        o = Order.objects.get(pk=self.pk)
        return o.status, o.payment_status, o.stock_state

    def outcome(self):
        return Delivery.objects.get(order_id=self.pk, attempt_no=1).outcome

    def delivering(self):
        return self.driving("deliver", data={"cash_iqd": self.total()})

    def writing_off(self):
        return lambda: custody.write_off(User.objects.get(pk=self.boss.pk), self.pk, 1, "gone")

    def recording(self):
        total = self.total()
        return lambda: custody.record_delivery(User.objects.get(pk=self.boss.pk), self.pk, 1, "seen", total)

    def returning(self):
        return lambda: custody.returned(self.shop_of(self.pk).user, self.pk, 1, "", shop=self.shop_of(self.pk))

    def suspending_the_shop(self):
        return lambda: accounts.change_account(
            User.objects.get(pk=self.boss.pk), self.user.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "suspended"}
        )


class CollectionRaces(Carrying):
    stage = "ready"

    def test_collection_first_stops_the_cancellation(self):
        first, second = self.interleave(self.driving("collect"), self.cancelling())
        self.assertOk(first)
        self.assertRefused(second, "goods_with_driver")
        self.assertEqual((self.order_state(), self.stock()), (("out_for_delivery", "unpaid", "held"), (20, 1)))

    def test_cancellation_first_stops_the_collection(self):
        first, second = self.interleave(self.cancelling(), self.driving("collect"))
        self.assertOk(first)
        self.assertRefused(second, "delivery_closed")
        self.assertEqual((self.order_state(), self.stock()), (("cancelled", "voided", "released"), (20, 0)))

    def test_collection_first_then_revocation_freezes_it(self):
        first, second = self.interleave(self.driving("collect"), self.revoke())
        self.assertOk(first, second)
        self.assertEqual(Delivery.objects.unresolved().count(), 1)

    def test_revocation_first_stops_the_collection(self):
        first, second = self.interleave(self.revoke(), self.driving("collect"))
        self.assertOk(first)
        self.assertIsInstance(second, Exception)
        self.assertEqual((self.outcome(), self.order_state()[0]), ("revoked", "preparing"))

    def test_suspending_the_shop_first_stops_the_collection(self):
        first, second = self.interleave(self.suspending_the_shop(), self.driving("collect"))
        self.assertOk(first)
        self.assertRefused(second, "shop_unavailable")


class EndingRaces(Carrying):
    def assertEndedOnce(self, status, payment, stock_state, stock):
        self.assertEqual((self.order_state(), self.stock()), ((status, payment, stock_state), stock))

    def test_two_completions_consume_once(self):
        first, second = self.interleave(self.delivering(), self.delivering())
        self.assertOk(first, second)
        self.assertEndedOnce("delivered", "paid", "consumed", (19, 0))

    def test_delivery_first_refuses_the_write_off(self):
        first, second = self.interleave(self.delivering(), self.writing_off())
        self.assertOk(first)
        self.assertRefused(second, "delivery_closed")
        self.assertEndedOnce("delivered", "paid", "consumed", (19, 0))

    def test_write_off_first_refuses_the_delivery(self):
        first, second = self.interleave(self.writing_off(), self.delivering())
        self.assertOk(first)
        self.assertRefused(second, "delivery_closed")
        self.assertEndedOnce("cancelled", "voided", "lost", (19, 0))

    def test_delivery_first_refuses_the_return(self):
        first, second = self.interleave(self.delivering(), self.returning())
        self.assertOk(first)
        self.assertRefused(second, "delivery_closed")

    def test_return_first_refuses_the_delivery(self):
        first, second = self.interleave(self.returning(), self.delivering())
        self.assertOk(first)
        self.assertRefused(second, "delivery_closed")
        self.assertEndedOnce("out_for_delivery", "unpaid", "held", (20, 1))

    def test_the_super_admin_and_the_driver_complete_once(self):
        first, second = self.interleave(self.recording(), self.delivering())
        self.assertOk(first, second)
        self.assertEndedOnce("delivered", "paid", "consumed", (19, 0))
        self.assertEqual(AuditLog.objects.filter(action="delivery_recorded").count(), 1)

    def test_write_off_first_refuses_the_cancellation_quietly(self):
        first, second = self.interleave(self.writing_off(), self.cancelling())
        self.assertOk(first)
        self.assertRefused(second, "invalid_transition")
        self.assertEndedOnce("cancelled", "voided", "lost", (19, 0))

    def test_suspending_the_shop_does_not_stop_the_delivery(self):
        first, second = self.interleave(self.suspending_the_shop(), self.delivering())
        self.assertOk(first, second)
        self.assertEndedOnce("delivered", "paid", "consumed", (19, 0))


class RevocationAgainstResolutionRaces(Carrying):
    """An account change holds the Driver's row and wants the attempt; every delivery write takes the accounts first."""

    def final(self):
        row = Delivery.objects.get(order_id=self.pk)
        return row.outcome, row.revoked_at is not None, self.order_state()[0]

    def check(self, job, outcome, status):
        first, second = self.interleave(job(), self.revoke())
        self.assertOk(first, second)
        self.assertEqual(self.final(), (outcome, False, status))

    def test_delivery_first(self):
        self.check(self.delivering, "delivered", "delivered")

    def test_write_off_first(self):
        self.check(self.writing_off, "lost", "cancelled")

    def test_recorded_delivery_first(self):
        self.check(self.recording, "delivered", "delivered")

    def test_return_first(self):
        self.check(self.returning, "returned", "out_for_delivery")

    def test_failure_report_first_is_then_frozen(self):
        report = self.driving("fail", data={"failure": 2, "reason": "other"})
        first, second = self.interleave(report, self.revoke())
        self.assertOk(first, second)
        self.assertEqual((self.final(), Delivery.objects.get().failure_count), (("", True, "out_for_delivery"), 2))

    def test_revocation_first_then_write_off(self):
        first, second = self.interleave(self.revoke(), self.writing_off())
        self.assertOk(first, second)
        self.assertEqual(self.final(), ("lost", True, "cancelled"))

    def test_revocation_first_refuses_the_delivery(self):
        first, second = self.interleave(self.revoke(), self.delivering())
        self.assertOk(first)
        self.assertIsInstance(second, Exception)
        self.assertEqual(self.final(), ("", True, "out_for_delivery"))


class FailureReportRaces(Carrying):
    """The count is read under the attempt's lock, so two reports of one try make one."""

    def test_two_reports_of_the_same_try_make_one(self):
        for n in range(2, 20):
            self.driving("fail", data={"failure": n, "reason": "other"})()
        first, second = self.interleave(
            self.driving("fail", data={"failure": 20, "reason": "refused"}),
            self.driving("fail", data={"failure": 20, "reason": "damaged"}),
        )
        self.assertOk(first)
        self.assertRefused(second, "delivery_changed")
        row = Delivery.objects.get()
        self.assertEqual((row.failure_count, row.failure_reason), (20, "refused"))


class AfterReturnRaces(Carrying):
    def setUp(self):
        super().setUp()
        self.returning()()

    def completing(self):
        return lambda: fulfillment.act(User.objects.get(pk=self.user.pk), self.pk, "complete")

    def test_a_new_offer_first_stops_the_shop_completing(self):
        first, second = self.interleave(self.offering(attempt=2), self.completing())
        self.assertOk(first)
        self.assertRefused(second, "driver_assigned")

    def test_completion_first_refuses_the_new_offer(self):
        first, second = self.interleave(self.completing(), self.offering(attempt=2))
        self.assertOk(first)
        self.assertRefused(second, "order_not_assignable")
        self.assertEqual(self.order_state(), ("delivered", "paid", "consumed"))
        self.assertEqual(Delivery.objects.count(), 1)


class CrossRevocationRaces(AssignmentRace):
    """Two Artisan-Drivers, each carrying a parcel of the other's shop, lose their eligibility at the same moment.
    Each change tells the other person, whose account row the other change holds."""

    def setUp(self):
        super().setUp()
        other_shop = self.new_shop()
        self.a, self.b = self.user, other_shop.user
        User.objects.filter(pk__in=[self.a.pk, self.b.pk]).update(is_driver=True)
        self.of_b = self.copy(other_shop)  # self.pk is A's order, self.of_b is B's
        for order, carrier in [(self.pk, self.b), (self.of_b, self.a)]:
            with transaction.atomic():  # as the service does: the attempt and the order together
                collect(accept(offer(order, carrier)))

    def changing(self, user, changes=None):
        def job():
            boss = User.objects.get(pk=self.boss.pk)
            if changes is None:
                accounts.delete_account(boss, user.pk)
            else:
                accounts.change_account(boss, user.pk, AuditLog.Action.ACCOUNT_UPDATED, changes)
            return "changed"

        return job

    def assertBothRevokedOnce(self):
        for driver_, shop_owner, order in [(self.a, self.b, self.of_b), (self.b, self.a, self.pk)]:
            attempt = Delivery.objects.get(order_id=order)
            self.assertEqual((attempt.closed_at, attempt.revoked_at is not None, attempt.collected_at is not None), (None, True, True))
            self.assertEqual(Order.objects.filter(pk=order, status="out_for_delivery", stock_state="held").count(), 1)
            told = Notification.objects.filter(kind="shop_order_driver_revoked", user=shop_owner, target_id=order)
            self.assertEqual(told.count(), 1)
            customer = Order.objects.get(pk=order).customer_id
            self.assertEqual(Notification.objects.filter(kind="order_delivery_interrupted", user_id=customer, target_id=order).count(), 1)
        self.assertEqual(Notification.objects.filter(kind="shop_order_driver_revoked").count(), 2)
        self.assertEqual(self.state()[2], 1)  # the goods are still reserved

    def together(self, *jobs):
        """Each change is made in its own transaction; only when all have written do they commit."""
        written, results = threading.Barrier(len(jobs)), [None] * len(jobs)

        def run(n, job):
            try:
                with transaction.atomic():
                    job()
                    written.wait(20)
                results[n] = "changed"
            except Exception as e:  # noqa: BLE001
                results[n] = e
            finally:
                connection.close()

        threads = [threading.Thread(target=run, args=(n, job)) for n, job in enumerate(jobs)]
        [t.start() for t in threads]
        [t.join(30) for t in threads]
        self.assertFalse(any(t.is_alive() for t in threads), "stuck")
        return results

    def test_two_suspensions(self):
        first, second = self.together(self.changing(self.a, {"status": "suspended"}), self.changing(self.b, {"status": "suspended"}))
        self.assertOk(first, second)
        self.assertBothRevokedOnce()
        self.assertFalse(User.objects.filter(pk__in=[self.a.pk, self.b.pk], is_active=True).exists())

    def test_role_removal_and_deletion(self):
        first, second = self.together(self.changing(self.b, {"is_driver": False}), self.changing(self.a))
        self.assertOk(first, second)
        self.assertBothRevokedOnce()
        self.assertFalse(User.objects.filter(pk__in=[self.a.pk, self.b.pk], is_driver=True).exists())
        self.assertEqual(AuditLog.objects.filter(target_id__in=[self.a.pk, self.b.pk]).count(), 2)

    def test_with_an_email_change_it_can_still_deadlock_and_leaves_nothing_half_done(self):
        """Email is unique, so changing it locks the row fully again: the one remaining case. PostgreSQL aborts
        one change entirely; the API answers 503 and it can be sent again."""
        results = self.together(
            self.changing(self.a, {"status": "suspended", "email": "a.new@example.com"}),
            self.changing(self.b, {"status": "suspended", "email": "b.new@example.com"}),
        )
        failed = [r for r in results if r != "changed"]
        self.assertEqual(len(failed), 1, results)
        self.assertIn("deadlock detected", str(failed[0]))
        self.assertEqual(User.objects.filter(pk__in=[self.a.pk, self.b.pk], is_active=False).count(), 1)
        self.assertEqual(Delivery.objects.unresolved().count(), 1)
        self.assertEqual(Notification.objects.filter(kind="shop_order_driver_revoked").count(), 1)
        self.assertEqual(Notification.objects.filter(kind="order_delivery_interrupted").count(), 1)
        self.assertEqual(AuditLog.objects.filter(target_id__in=[self.a.pk, self.b.pk]).count(), 1)

    def test_the_api_answers_that_deadlock_with_503_leaves_nothing_behind_and_can_be_sent_again(self):
        bodies = {
            self.a.pk: {"status": "suspended", "email": "a.moved@example.com"},
            self.b.pk: {"status": "suspended", "phone_number": "+9647509990001"},
        }
        before = {u.pk: (u.email, u.phone_number) for u in User.objects.filter(pk__in=bodies)}
        both, create, answers = threading.Barrier(2), AuditLog.objects.create, {}

        def written(**fields):  # the last write of an account change: both are made before either commits
            row = create(**fields)
            both.wait(20)
            return row

        def send(pk):
            client = APIClient()
            client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(self.boss)}")
            return client.patch(f"/api/admin/users/{pk}/", bodies[pk], format="json")

        def run(pk):
            try:
                answers[pk] = send(pk)
            finally:
                connection.close()

        with mock.patch.object(AuditLog.objects, "create", written), self.assertLogs("dastkar.errors", "ERROR") as logs:
            threads = [threading.Thread(target=run, args=(pk,)) for pk in bodies]
            [x.start() for x in threads]
            [x.join(30) for x in threads]
        self.assertEqual(sorted(r.status_code for r in answers.values()), [200, 503])
        lost = next(pk for pk, r in answers.items() if r.status_code == 503)
        self.assertEqual(answers[lost].json()["error"]["code"], "service_unavailable")
        self.assertIn("deadlock detected", "".join(logs.output))
        for text in ("moved@example.com", "+9647509990001", "pbkdf2"):
            self.assertNotIn(text, "".join(logs.output) + answers[lost].content.decode())
        loser = User.objects.get(pk=lost)  # nothing of the refused change is left
        self.assertEqual((loser.is_active, loser.email, loser.phone_number), (True, *before[lost]))
        self.assertEqual(AuditLog.objects.filter(target_id=lost).count(), 0)
        self.assertEqual(Delivery.objects.filter(driver_id=lost, revoked_at=None).count(), 1)
        self.assertEqual(Notification.objects.filter(kind="shop_order_driver_revoked").count(), 1)

        self.assertEqual(send(lost).status_code, 200)  # the same request again
        self.assertEqual(send(lost).status_code, 200)  # and once more: nothing new happens
        self.assertBothRevokedOnce()
        self.assertEqual(AuditLog.objects.filter(target_id__in=bodies).count(), 2)
