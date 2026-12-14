"""The Driver's work profile and the shop's private pickup point."""

import json

from accounts.models import AuditLog, User
from accounts.test_rbac import account
from artisans.models import BusinessProfile, Notification

from .models import DriverProfile, PickupPoint
from .tests import Base, collect, offer

PROFILE = "/api/driver/profile/"
POINT = "/api/artisans/pickup-point/"
ADDRESS = {"city": "Erbil", "district": "Ankawa", "address": "Workshop 12, Secret Street", "directions": "Blue door"}


class DriverProfileApiTests(Base):
    def patch(self, body, user=None):
        return self.call("patch", PROFILE, user or self.driver, body)

    def test_only_an_eligible_driver(self):
        cases = [(None, 401), (self.me, 403), (self.artisan, 403), (self.boss, 403), (account("admin"), 403)]
        cases.append((account("driver", is_active=False), 401))
        for who, code in cases:
            for method in ("get", "patch"):
                with self.subTest(who=who, method=method):
                    self.assertEqual(self.call(method, PROFILE, who).status_code, code)
        self.assertEqual(DriverProfile.objects.count(), 0)

    def test_it_starts_off_and_reading_writes_nothing(self):
        r = self.call("get", PROFILE, self.driver)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(
            r.json(),
            {"available": False, "work_phone": "", "consent_version": "driver-phone-v1", "consent_at": None, "blocked": None},
        )
        self.assertEqual(DriverProfile.objects.count(), 0)

    def test_the_work_phone_needs_consent_and_availability_needs_the_phone(self):
        self.assertCode(self.patch({"available": True}), "required", "work_phone")
        self.assertCode(self.patch({"work_phone": "07501112222"}), "consent_required", "accept_work_phone")
        r = self.patch({"work_phone": "0750 111 2222", "accept_work_phone": True})
        self.assertEqual((r.status_code, r.json()["work_phone"], r.json()["available"]), (200, "+9647501112222", False))
        self.assertIsNotNone(r.json()["consent_at"])
        self.assertTrue(self.patch({"available": True}).json()["available"])
        self.assertEqual(self.patch({"work_phone": "07501112222"}).status_code, 200)  # unchanged: nothing to accept
        self.assertCode(self.patch({"work_phone": "07503334444"}), "consent_required", "accept_work_phone")
        self.assertCode(self.patch({"work_phone": ""}), "required", "work_phone")
        r = self.patch({"work_phone": "", "available": False}).json()
        self.assertEqual((r["work_phone"], r["consent_at"], r["available"]), ("", None, False))

    def test_bad_input_changes_nothing(self):
        for body in ({"work_phone": "12", "accept_work_phone": True}, {"available": "maybe"}, {"user": self.me.pk}, {"ref": "x"}):
            with self.subTest(body=body):
                self.assertEqual(self.patch(body).status_code, 400)
        self.assertEqual(DriverProfile.objects.count(), 0)

    def test_each_driver_sees_only_their_own(self):
        self.patch({"work_phone": "07501112222", "accept_work_phone": True, "available": True})
        other = account("driver")
        self.assertEqual(self.call("get", PROFILE, other).json()["work_phone"], "")
        self.assertNotIn("ref", self.call("get", PROFILE, self.driver).json())

    def test_unresolved_custody_blocks_availability(self):
        self.patch({"work_phone": "07501112222", "accept_work_phone": True})
        collect(offer(self.order_for("confirm", "prepare"), self.driver))
        for flag in (False, True):
            User.objects.filter(pk=self.driver.pk).update(is_driver=flag)
        self.assertEqual(self.call("get", PROFILE, self.driver).json()["blocked"], "unresolved_delivery")
        self.assertError(self.patch({"available": True}), 409, "unresolved_delivery")


class PickupPointApiTests(Base):
    def put(self, body=ADDRESS, user=None):
        return self.call("put", POINT, user or self.artisan, body)

    def test_only_the_owning_artisan(self):
        cases = [(None, 401), (self.me, 403), (self.driver, 403), (self.boss, 403), (account("admin"), 403)]
        cases.append((account("artisan"), 403))  # the role without an approved shop
        for who, code in cases:
            for method in ("get", "put"):
                with self.subTest(who=who, method=method):
                    self.assertEqual(self.call(method, POINT, who, ADDRESS).status_code, code)
        self.assertEqual(PickupPoint.objects.count(), 0)

    def test_set_read_and_replace_only_your_own(self):
        self.assertEqual(self.call("get", POINT, self.artisan).json(), {"pickup_point": None})
        first = self.put().json()["pickup_point"]
        self.assertEqual({k: first[k] for k in ADDRESS}, ADDRESS)
        self.assertEqual(set(first), {*ADDRESS, "updated_at"})
        second = self.put({**ADDRESS, "address": "New place", "directions": ""}).json()["pickup_point"]
        self.assertEqual((second["address"], second["directions"], PickupPoint.objects.count()), ("New place", "", 1))
        stranger = self.other_artisan()
        self.assertEqual(self.call("get", POINT, stranger).json(), {"pickup_point": None})

    def test_city_district_and_address_are_required(self):
        for field in ("city", "district", "address"):
            for value in ("", "   ", None):
                with self.subTest(field=field, value=value):
                    body = {**ADDRESS, field: value}
                    if value is None:
                        del body[field]
                    self.assertEqual(self.put(body).status_code, 400)
        for extra in ({"shop": 1}, {"address": "x" * 256}, {"directions": "x" * 301}):
            self.assertEqual(self.put({**ADDRESS, **extra}).status_code, 400)
        self.assertEqual(PickupPoint.objects.count(), 0)

    def test_it_appears_nowhere_else(self):
        self.put()
        shop = BusinessProfile.objects.get(user=self.artisan)
        self.order_for("confirm")
        answers = [
            self.call("get", "/api/shops/", None), self.call("get", f"/api/shops/{shop.slug}/", None),
            self.call("get", "/api/artisans/shop/", self.artisan), self.call("get", "/api/artisans/me/", self.artisan),
            self.call("get", "/api/admin/artisans/profiles/", self.boss), self.call("get", f"/api/admin/artisans/profiles/{shop.pk}/", self.boss),
            self.call("get", "/api/admin/orders/", self.boss), self.call("get", "/api/admin/audit-logs/", self.boss),
            self.call("get", "/api/admin/overview/", self.boss),
        ]  # fmt: skip
        for r in answers:
            with self.subTest(path=r.request["PATH_INFO"]):
                self.assertEqual(r.status_code, 200)
                self.assertNotIn("Secret Street", json.dumps(r.json()))
        stored = [n.message for n in Notification.objects.all()] + [json.dumps(a.changes) for a in AuditLog.objects.all()]
        self.assertNotIn("Secret Street", " ".join(stored))
