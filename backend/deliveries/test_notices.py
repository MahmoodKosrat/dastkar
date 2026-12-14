"""The Driver audience of the notification centre, and what the older counters must not see."""

from accounts import services as accounts
from accounts.models import AuditLog, User
from artisans.models import Notification

from .models import Delivery
from .test_assignment import AssignCase

CENTRE, LEGACY = "/api/notifications/", "/api/artisans/notifications/"


class DriverNoticeTests(AssignCase):
    def rows(self, user, audience):
        r = self.call("get", f"{CENTRE}?audience={audience}&limit=50", user)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["results"]

    def summary(self, user):
        return self.call("get", f"{CENTRE}summary/", user).json()

    def legacy(self, user):
        me = self.call("get", "/api/artisans/me/", user).json()
        return {k: v for k, v in me.items() if k.startswith("unread_")}

    def delivery_kinds(self, user, audience):
        return sorted(r["kind"] for r in self.rows(user, audience) if r["kind"].startswith("delivery_"))

    def test_driver_notices_stay_in_the_driver_audience(self):
        before = self.legacy(self.driver)
        pk, attempt = self.offered()
        self.withdraw(pk)
        pk2, second = self.offered()
        self.call("post", f"/api/artisans/orders/{pk2}/cancel/", self.artisan, {"reason": "x"})
        rows = self.rows(self.driver, "driver")
        self.assertEqual(sorted(r["kind"] for r in rows),
                         ["delivery_cancelled", "delivery_offered", "delivery_offered", "delivery_withdrawn"])  # fmt: skip
        for row in rows:
            self.assertIn(row["target"], ({"type": "delivery", "id": attempt}, {"type": "delivery", "id": second}))
            self.assertRegex(row["number"], r"^DK-\d{6}$")
        for side in ("customer", "shop"):
            self.assertEqual(self.delivery_kinds(self.driver, side), [])
        self.assertEqual(self.summary(self.driver)["driver"], {"unread": 4, "unread_messages": 0})
        self.assertEqual(self.summary(self.driver)["shop"]["unread"], 0)
        # The five legacy scopes: counters, lists and bulk mark-read.
        self.assertEqual(self.legacy(self.driver), before)
        for scope in ("", "orders", "shop_orders", "custom", "shop_custom", "deliveries"):
            url = f"{LEGACY}?scope={scope}" if scope else LEGACY
            self.assertEqual([r for r in self.call("get", url, self.driver).json() if r["kind"].startswith("delivery_")], [], scope)
            self.assertEqual(self.call("post", url, self.driver).status_code, 204)
        self.assertEqual(Notification.objects.filter(user=self.driver, read_at=None).count(), 4)
        r = self.call("post", f"{CENTRE}read/", self.driver, {"audience": "driver"})
        self.assertEqual(r.json()["driver"]["unread"], 0)

    def test_the_stored_notices_carry_only_the_order_number(self):
        pk, attempt = self.offered()
        self.do(attempt, "accept")
        self.do(attempt, "release")
        for note in Notification.objects.filter(kind__contains="driver") | Notification.objects.filter(kind__startswith="delivery_"):
            self.assertRegex(note.message, r"^DK-\d{6}$")
            self.assertIn(note.target_type, ("order", "delivery"))

    def test_the_shop_hears_of_acceptance_decline_and_release(self):
        before = self.legacy(self.artisan)["unread_shop_order_notices"]
        pk, attempt = self.offered()
        self.do(attempt, "accept")
        self.do(attempt, "release")
        _, second = self.offered(ref=self.another_ref())
        self.do(second, "decline", Delivery.objects.get(pk=second).driver)
        kinds = [r["kind"] for r in self.rows(self.artisan, "shop") if r["kind"].startswith("shop_order_driver_")]
        self.assertEqual(sorted(kinds), ["shop_order_driver_accepted", "shop_order_driver_declined", "shop_order_driver_released"])
        row = next(r for r in self.rows(self.artisan, "shop") if r["kind"] == "shop_order_driver_released")
        self.assertEqual((row["target"], row["number"][:3]), ({"type": "order", "id": pk}, "DK-"))
        self.assertEqual(self.legacy(self.artisan)["unread_shop_order_notices"] - before, 3 + 2)  # plus the two orders placed
        self.assertNotIn("driver", self.summary(self.artisan))

    def another_ref(self):
        return self.another()[1]

    def test_role_loss_hides_the_audience_and_a_revoked_attempt_is_no_target(self):
        _, attempt = self.offered()
        boss = User.objects.get(pk=self.boss.pk)
        accounts.change_account(boss, self.driver.pk, AuditLog.Action.ACCOUNT_UPDATED, {"is_driver": False})
        self.assertEqual(self.rows(self.driver, "driver"), [])
        self.assertNotIn("driver", self.summary(self.driver))
        note = Notification.objects.get(user=self.driver, kind="delivery_offered")
        self.assertEqual(self.call("post", f"{CENTRE}{note.pk}/read/", self.driver).status_code, 404)
        for side in ("customer", "shop"):
            self.assertEqual(self.delivery_kinds(self.driver, side), [])
        accounts.change_account(boss, self.driver.pk, AuditLog.Action.ACCOUNT_UPDATED, {"is_driver": True})
        self.assertEqual([(r["kind"], r["target"]) for r in self.rows(self.driver, "driver")], [("delivery_offered", None)])

    def test_a_target_is_only_ever_the_readers_own_attempt(self):
        _, attempt = self.offered()
        other, _ = self.another()
        Notification.objects.create(user=other, kind="delivery_offered", message="DK-000001", target_type="delivery", target_id=attempt)
        self.assertEqual([r["target"] for r in self.rows(other, "driver")], [None])

    def test_a_driver_who_is_an_artisan_sees_no_messages_in_the_driver_audience(self):
        User.objects.filter(pk=self.driver.pk).update(is_artisan=True)
        Notification.objects.create(user=self.driver, kind="shop_message_new", target_type="conversation", target_id=1)
        self.assertEqual(self.rows(self.driver, "driver"), [])
        self.assertEqual(self.summary(self.driver)["driver"], {"unread": 0, "unread_messages": 0})
