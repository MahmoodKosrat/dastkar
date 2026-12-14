"""A Driver who stops being eligible loses their attempts for good; goods stay on record."""

from django.db import connection

from accounts import services as accounts
from accounts.models import AuditLog, User
from accounts.test_rbac import account
from orders.models import Order

from .models import Delivery, DriverProfile
from .tests import Base, accept, close, collect, offer, step

LOSSES = {
    "role removed": {"is_driver": False},
    "suspended": {"status": "suspended"},
    "deactivated": {"status": "inactive"},
}


class RevocationTests(Base):
    def change(self, user, changes):
        accounts.change_account(User.objects.get(pk=self.boss.pk), user.pk, AuditLog.Action.ACCOUNT_UPDATED, changes)
        connection.check_constraints()

    def available(self, driver):
        return DriverProfile.objects.create(
            user=driver, available=True, work_phone="+9647501112222", consent_version="driver-phone-v1", consent_at="2026-12-14T00:00:00Z"
        )

    def test_every_loss_closes_offers_and_accepted_attempts(self):
        ways = [*LOSSES.items(), ("deleted", None)]
        for n, (name, changes) in enumerate(ways):
            with self.subTest(name):
                driver = account("driver")
                profile = self.available(driver)
                pk = self.order_for("confirm", key=f"key-revoke-000000000{n}")
                attempt = offer(pk, driver)
                if n % 2:
                    accept(attempt)
                if changes is None:
                    accounts.delete_account(User.objects.get(pk=self.boss.pk), driver.pk)
                else:
                    self.change(driver, changes)
                attempt.refresh_from_db()
                profile.refresh_from_db()
                self.assertEqual((attempt.outcome, attempt.revoked_at is not None, attempt.closed_at is not None), ("revoked", True, True))
                self.assertFalse(profile.available)
                self.assertEqual(Order.objects.get(pk=pk).status, "confirmed")

    def test_collected_goods_stay_open_and_keep_their_stock(self):
        profile = self.available(self.driver)
        pk = self.order_for("confirm", "prepare")
        attempt = collect(offer(pk, self.driver))
        before = self.stock()
        self.change(self.driver, {"status": "suspended"})
        attempt.refresh_from_db()
        self.assertEqual((attempt.closed_at, attempt.outcome, attempt.revoked_at is not None), (None, "", True))
        order = Order.objects.get(pk=pk)
        self.assertEqual((order.status, order.stock_state, self.stock()), ("out_for_delivery", "held", before))
        self.assertEqual(list(Delivery.objects.unresolved()), [attempt])
        profile.refresh_from_db()
        self.assertFalse(profile.available)

    def test_the_super_admin_sees_goods_a_revoked_driver_holds(self):
        pk = self.order_for("confirm", "prepare")
        collect(offer(pk, self.driver))
        url = "/api/admin/orders/"
        self.assertEqual(self.call("get", url + "?attention=1", self.boss).json()["count"], 0)
        self.change(self.driver, {"status": "suspended"})
        found = self.call("get", url + "?attention=1", self.boss).json()
        self.assertEqual(found["count"], 1)
        row = found["results"][0]
        self.assertEqual((row["id"], row["stuck"], row["stuck_reason"], row["actions"]), (pk, True, "driver_revoked", []))
        self.assertEqual(self.call("get", f"{url}{pk}/", self.boss).json()["stuck_reason"], "driver_revoked")
        overview = self.call("get", "/api/admin/overview/", self.boss).json()
        self.assertEqual(overview["orders"]["needs_attention"], 1)

    def test_a_restored_driver_regains_nothing_and_takes_no_new_work(self):
        profile = self.available(self.driver)
        pk = self.order_for("confirm", "prepare", key="key-restore-0000000001")
        attempt = collect(offer(pk, self.driver))
        other = self.order_for("confirm", key="key-restore-0000000002")
        self.change(self.driver, {"is_driver": False})
        self.change(self.driver, {"is_driver": True})
        attempt.refresh_from_db()
        self.assertIsNotNone(attempt.revoked_at)
        profile.refresh_from_db()
        self.assertFalse(profile.available)
        for why, do in [
            ("offer", lambda: offer(other, self.driver)),
            ("available", lambda: DriverProfile.objects.filter(pk=profile.pk).update(available=True)),
            ("revocation cleared", lambda: step(attempt, revoked_at=None)),
            ("new failure", lambda: step(attempt, failed_at="2026-12-14T00:00:00Z", failure_reason="x", failure_count=1)),
        ]:
            with self.subTest(why), self.refused():
                do()
        close(attempt, "returned")  # the shop verifies the goods came back
        offer(other, self.driver)
        DriverProfile.objects.filter(pk=profile.pk).update(available=True)
        connection.check_constraints()

    def test_accepting_is_refused_while_custody_is_unresolved(self):
        pk = self.order_for("confirm", "prepare", key="key-restore-0000000003")
        other = self.order_for("confirm", key="key-restore-0000000004")
        second = offer(other, self.driver)
        held = collect(offer(pk, self.driver))
        step(held, revoked_at="2026-12-14T00:00:00Z")  # as if revoked while this offer arrived
        with self.refused("may not take"):
            accept(second)

    def test_other_account_changes_revoke_nothing(self):
        profile = self.available(self.driver)
        attempt = offer(self.order_for("confirm"), self.driver)
        self.change(self.driver, {"full_name": "New Name"})
        self.change(self.driver, {"is_artisan": True})
        self.change(self.driver, {"is_artisan": False})
        self.driver.save(update_fields=["last_login"])
        User.objects.get(pk=self.driver.pk).save()  # every column written, none of them a loss
        attempt.refresh_from_db()
        profile.refresh_from_db()
        self.assertEqual((attempt.revoked_at, attempt.closed_at, profile.available), (None, None, True))

    def test_the_super_admin_protection_still_holds(self):
        with self.refused("Super Admin"):
            User.objects.filter(pk=self.boss.pk).update(is_superuser=False)
