"""Stage 11.3 corrections: the Super Admin's offers and withdrawals are audited and told to the shop, a Driver keeps a
work phone while holding accepted work, and a shop that takes no new orders still hands over its confirmed ones."""

import json
from unittest import mock

from django.utils import timezone

from accounts.models import AuditLog, User
from accounts.test_rbac import account
from artisans.models import BusinessProfile, Notification
from orders.models import Order

from . import services
from .models import Delivery, DriverProfile
from .test_assignment import PHONE, PROFILE, AssignCase
from .test_assignment_races import AssignmentRace
from .tests import collect

ADMIN_KINDS = ("shop_order_admin_offer", "shop_order_admin_withdraw")


class AdminAccountabilityTests(AssignCase):
    def entries(self):
        return list(AuditLog.objects.filter(action__in=["delivery_offered", "delivery_withdrawn"]).order_by("id"))

    def told(self):
        return list(Notification.objects.filter(kind__in=ADMIN_KINDS).order_by("id").values_list("user_id", "kind", "target_type", "target_id", "message"))

    def test_offers_and_withdrawals_by_the_super_admin_are_audited_and_told_to_the_shop(self):
        pk = self.order("confirm")
        number = Order.objects.get(pk=pk).number
        self.assertEqual(self.offer(pk, admin=True).status_code, 201)
        self.assertEqual(self.withdraw(pk, admin=True).status_code, 200)
        offered, withdrawn = self.entries()
        for entry, action in ((offered, "delivery_offered"), (withdrawn, "delivery_withdrawn")):
            self.assertEqual((entry.actor_id, entry.action, entry.object_type, entry.object_id, entry.target_id),
                             (self.boss.pk, action, "order", pk, None))  # fmt: skip
            self.assertEqual(entry.changes, {"attempt": 1, "driver": self.driver.pk})
        self.assertEqual(self.told(), [(self.artisan.pk, kind, "order", pk, number) for kind in ADMIN_KINDS])
        shown = self.call("get", "/api/admin/audit-logs/?action=delivery_offered", self.boss).json()["results"]
        self.assertEqual([e["changes"] for e in shown], [{"attempt": 1, "driver": self.driver.pk}])
        rows = self.call("get", "/api/notifications/?audience=shop", self.artisan).json()["results"]
        row = next(r for r in rows if r["kind"] == "shop_order_admin_offer")
        self.assertEqual((row["target"], row["number"]), ({"type": "order", "id": pk}, number))
        stored = json.dumps([e.changes for e in self.entries()]) + json.dumps(self.told())
        order = Order.objects.get(pk=pk)
        for secret in ("Secret Street", PHONE, order.recipient_name, order.phone, order.details, self.driver.email):
            self.assertNotIn(secret, stored)

    def test_repeats_conflicts_and_the_shops_own_actions_write_nothing(self):
        pk = self.order("confirm")
        self.assertEqual(self.offer(pk).status_code, 201)
        self.assertEqual(self.offer(pk, admin=True).status_code, 200)  # a repeat of the shop's offer
        self.assertEqual(self.withdraw(pk).status_code, 200)
        self.assertEqual(self.withdraw(pk, admin=True).status_code, 200)  # already withdrawn
        self.assertEqual((self.entries(), self.told()), ([], []))
        self.assertEqual(self.offer(pk, attempt=2, admin=True).status_code, 201)
        for _ in range(3):
            self.assertEqual(self.offer(pk, attempt=2, admin=True).status_code, 200)
        self.assertEqual((len(self.entries()), len(self.told())), (1, 1))
        for _ in range(3):
            self.assertEqual(self.withdraw(pk, 2, admin=True).status_code, 200)
        self.assertEqual((len(self.entries()), len(self.told())), (2, 2))
        _, other = self.another()
        self.assertError(self.offer(pk, other, attempt=2, admin=True), 409, "delivery_changed")
        self.assertEqual(self.offer(pk, attempt=3, user=account("admin"), admin=True).status_code, 403)
        self.assertEqual((len(self.entries()), len(self.told())), (2, 2))

    def test_the_change_its_audit_entry_and_its_notice_happen_together(self):
        pk = self.order("confirm")
        create = Notification.objects.create

        def no_shop_notice(**fields):
            if fields["kind"] in ADMIN_KINDS:
                raise RuntimeError("no notice")
            return create(**fields)

        for name, broken in [
            ("audit", mock.patch.object(AuditLog.objects, "create", side_effect=RuntimeError("no audit"))),
            ("notice", mock.patch.object(Notification.objects, "create", side_effect=no_shop_notice)),
        ]:
            with self.subTest(offer=name), broken, self.assertRaises(RuntimeError):
                self.offer(pk, admin=True)
            self.assertEqual((Delivery.objects.count(), self.entries(), self.told()), (0, [], []))
            self.assertFalse(Notification.objects.filter(kind="delivery_offered").exists())
        self.assertEqual(self.offer(pk).status_code, 201)
        for name, broken in [
            ("audit", mock.patch.object(AuditLog.objects, "create", side_effect=RuntimeError("no audit"))),
            ("notice", mock.patch.object(Notification.objects, "create", side_effect=no_shop_notice)),
        ]:
            with self.subTest(withdraw=name), broken, self.assertRaises(RuntimeError):
                self.withdraw(pk, admin=True)
            self.assertEqual((Delivery.objects.get().closed_at, self.entries(), self.told()), (None, [], []))
            self.assertFalse(Notification.objects.filter(kind="delivery_withdrawn").exists())


class WorkPhoneTests(AssignCase):
    CLEAR = {"work_phone": "", "available": False}

    def patch(self, body):
        return self.call("patch", PROFILE, self.driver, body)

    def phone(self):
        return DriverProfile.objects.get(user=self.driver).work_phone

    def test_it_stays_while_a_delivery_is_accepted_or_collected(self):
        _, attempt = self.offered("confirm", "prepare")
        self.assertEqual(self.patch(self.CLEAR).status_code, 200)  # an unanswered offer holds nothing
        self.ready(self.driver)
        self.assertEqual(self.do(attempt, "accept").status_code, 200)
        self.assertError(self.patch(self.CLEAR), 409, "work_phone_in_use")
        self.assertError(self.patch({"work_phone": ""}), 409, "work_phone_in_use")
        self.assertEqual(self.patch({"available": False}).status_code, 200)  # availability is another matter
        collect(Delivery.objects.get(pk=attempt))
        self.assertError(self.patch(self.CLEAR), 409, "work_phone_in_use")
        profile = DriverProfile.objects.get(user=self.driver)
        self.assertEqual((profile.work_phone, profile.consent_version != "", profile.consent_at is not None), (PHONE, True, True))

    def test_a_new_number_needs_new_consent(self):
        _, attempt = self.offered()
        self.do(attempt, "accept")
        before = DriverProfile.objects.get(user=self.driver).consent_at
        self.assertCode(self.patch({"work_phone": "07503334444"}), "consent_required", "accept_work_phone")
        self.assertEqual(self.phone(), PHONE)
        r = self.patch({"work_phone": "07503334444", "accept_work_phone": True})
        self.assertEqual((r.status_code, r.json()["work_phone"]), (200, "+9647503334444"))
        self.assertGreater(DriverProfile.objects.get(user=self.driver).consent_at, before)

    def test_it_goes_once_nothing_is_held(self):
        _, attempt = self.offered()
        self.do(attempt, "accept")
        self.do(attempt, "release")
        self.assertEqual(self.patch(self.CLEAR).status_code, 200)
        self.assertEqual(self.phone(), "")

    def test_revoked_custody_keeps_it_after_the_role_returns(self):
        _, attempt = self.offered("confirm", "prepare")
        self.do(attempt, "accept")
        collect(Delivery.objects.get(pk=attempt))
        for flag in (False, True):
            User.objects.filter(pk=self.driver.pk).update(is_driver=flag)
        self.assertEqual(Delivery.objects.unresolved().count(), 1)
        self.assertError(self.patch(self.CLEAR), 409, "work_phone_in_use")
        self.assertEqual(self.phone(), PHONE)


class ShopStillHandsOverTests(AssignCase):
    def test_closed_on_vacation_or_restricted_shops_offer_and_hand_over_confirmed_orders(self):
        today = timezone.localdate()
        for name, fields in [
            ("closed", {"availability": "closed"}),
            ("vacation", {"availability": "vacation", "vacation_start": today, "vacation_end": today}),
            ("restricted", {"restricted_at": timezone.now()}),
        ]:
            with self.subTest(name):
                driver_, ref = self.another()
                pk = self.order("confirm")
                BusinessProfile.objects.filter(user=self.artisan).update(**fields)
                self.assertEqual(self.offer(pk, ref).status_code, 201)
                attempt = Delivery.objects.get(order_id=pk)
                self.assertEqual(self.do(attempt.pk, "accept", driver_).status_code, 200)
                BusinessProfile.objects.filter(user=self.artisan).update(availability="open", restricted_at=None)


class PhoneAgainstAcceptanceRaceTests(AssignmentRace):
    def setUp(self):
        super().setUp()
        self.offering()()

    def clearing(self):
        return lambda: services.update_profile(User.objects.get(pk=self.driver.pk), {"work_phone": "", "available": False})

    def phone(self):
        return DriverProfile.objects.get(user=self.driver).work_phone

    def test_acceptance_first_keeps_the_phone(self):
        accepted, cleared = self.interleave(self.driving("accept"), self.clearing())
        self.assertOk(accepted)
        self.assertRefused(cleared, "work_phone_in_use")
        self.assertEqual(self.phone(), "+9647501112222")

    def test_clearing_first_refuses_the_acceptance(self):
        cleared, accepted = self.interleave(self.clearing(), self.driving("accept"))
        self.assertOk(cleared)
        self.assertRefused(accepted, "work_phone_required")
        self.assertIsNone(Delivery.objects.get().accepted_at)
