"""Readiness, collection, delivery, failure, return and the Super Admin's two exceptional resolutions."""

import json
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.db import connection

from accounts import services as accounts
from accounts.models import AuditLog, User
from accounts.test_rbac import account
from artisans.models import BusinessProfile, Notification, Product
from customorders import test_conversion as cc  # a module import, so its tests are not collected again
from orders import checkout
from orders import test_checkout as tc
from orders.models import Order, OrderEvent

from .models import Delivery, DriverProfile, PickupPoint
from .test_assignment import MINE, PHONE, AssignCase

SHOP = "/api/artisans/orders/"
RECIPIENT = ("recipient_name", "phone", "details")


class FulfillCase(AssignCase):
    def settled(self):
        """What a commit would check."""
        connection.check_constraints()

    def step(self, pk, end, body, admin=False, user=None):
        return self.call("post", self.url(pk, f"/{end}", admin), user or (self.boss if admin else self.artisan), body)

    def mark_ready(self, pk, n=1, **kwargs):
        return self.step(pk, "ready", {"attempt": n}, **kwargs)

    def drive(self, attempt, action, body=None, user=None):
        return self.call("post", f"{MINE}{attempt}/{action}/", user or self.driver, body or {})

    def ok(self, r, status=200):
        self.assertEqual(r.status_code, status, r.content)
        self.settled()
        return r.json()

    def shop_act(self, pk, action, **body):
        return self.call("post", f"{SHOP}{pk}/{action}/", self.artisan, body)

    def accepted(self, ref=None, driver=None, attempt=1, pk=None):
        if pk is None:
            pk = self.order("confirm", "prepare")
        self.ok(self.offer(pk, ref, attempt), 201)
        row = Delivery.objects.get(order_id=pk, attempt_no=attempt).pk
        self.ok(self.do(row, "accept", driver))
        return pk, row

    def collected(self, **kwargs):
        pk, row = self.accepted(**kwargs)
        self.ok(self.mark_ready(pk, kwargs.get("attempt", 1)))
        self.ok(self.drive(row, "collect", user=kwargs.get("driver")))
        return pk, row

    def failed(self, **kwargs):
        pk, row = self.collected(**kwargs)
        self.ok(self.drive(row, "fail", {"failure": 1, "reason": "unreachable"}, kwargs.get("driver")))
        return pk, row

    def paid_order(self):
        """A simulated order, paid, confirmed and being prepared."""
        self.made += 1
        self.call("delete", "/api/cart/", self.me)
        self.add(self.pid, 1)
        quote = self.preview("delivery", payment_method="simulated").json()
        body = {**self.choice("delivery", payment_method="simulated"), **tc.reviewed(quote), "driver_disclosure": "v1"}
        pk = self.place(body, key=f"key-paid-{self.made:013d}").json()["id"]
        self.ok(self.call("post", f"{tc.ORDERS}{pk}/pay/", self.me, {"outcome": "success"}))
        for action in ("confirm", "prepare"):
            self.ok(self.shop_act(pk, action))
        return pk

    def the(self, pk):
        return Order.objects.get(pk=pk)

    def kinds(self, user):
        return [n.kind for n in Notification.objects.filter(user=user).order_by("id")]

    def count(self, kind):
        return Notification.objects.filter(kind=kind).count()


class ReadinessAndCollectionTests(FulfillCase):
    def test_only_the_owning_artisan_confirms_an_accepted_delivery_of_an_order_being_prepared(self):
        pk = self.order("confirm")
        self.ok(self.offer(pk), 201)
        row = Delivery.objects.get().pk
        self.assertError(self.mark_ready(pk), 409, "invalid_transition")  # not accepted
        self.ok(self.do(row, "accept"))
        self.assertError(self.mark_ready(pk), 409, "invalid_transition")  # not being prepared
        self.ok(self.shop_act(pk, "prepare"))
        for who, code in [(None, 401), (self.me, 403), (self.driver, 403), (self.boss, 403), (self.other_artisan(), 404)]:
            self.assertEqual(self.call("post", self.url(pk, "/ready"), who, {"attempt": 1}).status_code, code)
        self.assertEqual(self.call("post", self.url(pk, "/ready", True), self.boss, {"attempt": 1}).status_code, 404)
        self.assertEqual(self.attempts(pk)["results"][0]["actions"], ["ready", "withdraw"])
        for _ in range(2):
            self.assertIsNotNone(self.ok(self.mark_ready(pk))["ready_at"])
        self.assertEqual(self.count("delivery_ready"), 1)

    def test_collection_needs_readiness_and_moves_the_order_once(self):
        pk, row = self.accepted()
        self.assertEqual(self.see(row).json()["actions"], ["release"])
        self.assertError(self.drive(row, "collect"), 409, "not_ready")
        self.ok(self.mark_ready(pk))
        self.assertEqual(self.see(row).json()["actions"], ["collect", "release"])
        for _ in range(2):
            body = self.ok(self.drive(row, "collect"))
            self.assertEqual((body["state"], body["actions"]), ("collected", ["deliver", "fail"]))
        self.assertEqual(self.the(pk).status, "out_for_delivery")
        event = OrderEvent.objects.get(order_id=pk, to_status="out_for_delivery")
        self.assertEqual((event.actor_id, event.actor_role), (self.driver.pk, "driver"))
        self.assertEqual((self.count("order_out"), self.count("shop_order_collected")), (1, 1))
        self.assertError(self.drive(row, "release"), 409, "goods_with_driver")
        self.assertError(self.withdraw(pk), 409, "goods_with_driver")

    def test_a_new_attempt_starts_without_readiness(self):
        pk, _ = self.accepted()
        self.ok(self.mark_ready(pk))
        self.ok(self.withdraw(pk))
        ref = self.another()
        _, second = self.accepted(ref=ref[1], driver=ref[0], attempt=2, pk=pk)
        self.assertIsNone(Delivery.objects.get(pk=second).ready_at)
        self.assertError(self.drive(second, "collect", user=ref[0]), 409, "not_ready")

    def test_a_closed_or_restricted_shop_still_hands_over_but_an_unavailable_one_does_not(self):
        pk, row = self.accepted()
        BusinessProfile.objects.filter(user=self.artisan).update(availability="closed", restricted_at="2026-12-14T00:00:00Z")
        self.ok(self.mark_ready(pk))
        User.objects.filter(pk=self.artisan.pk).update(is_artisan=False)
        self.assertError(self.drive(row, "collect"), 409, "shop_unavailable")
        User.objects.filter(pk=self.artisan.pk).update(is_artisan=True)
        self.ok(self.drive(row, "collect"))


class MultipleRoleTests(FulfillCase):
    def test_a_driver_who_is_also_an_artisan_is_recorded_as_the_driver(self):
        driver = self.other_artisan()  # an Artisan with a shop of their own
        User.objects.filter(pk=driver.pk).update(is_driver=True)
        driver = User.objects.get(pk=driver.pk)
        pk, row = self.collected(ref=self.ready(driver), driver=driver)
        self.ok(self.drive(row, "deliver", {"cash_iqd": self.the(pk).total_iqd}, driver))
        for url, user in [(f"{tc.ORDERS}{pk}/", self.me), (f"{SHOP}{pk}/", self.artisan)]:
            by = {e["status"]: e["by"] for e in self.call("get", url, user).json()["timeline"]}
            self.assertEqual((by["out_for_delivery"], by["delivered"], by["preparing"]), ("driver", "driver", "shop"), url)


class ContactPrivacyTests(FulfillCase):
    def customer(self, pk, user=None):
        return self.call("get", f"{tc.ORDERS}{pk}/delivery/", user or self.me)

    def test_contacts_appear_at_collection_and_end_at_closure(self):
        pk, row = self.accepted()
        self.ok(self.mark_ready(pk))
        order = self.the(pk)
        secrets = [order.recipient_name, order.phone, order.details]
        for body in (self.see(row).json(), self.customer(pk).json()):
            self.assertFalse([s for s in secrets + [PHONE] if s in json.dumps(body)])
        self.assertEqual(self.customer(pk).json(), {"delivery": None})
        held = self.ok(self.drive(row, "collect"))
        self.assertEqual(held["recipient"], {"name": order.recipient_name, "phone": order.phone, "city": order.city,
                                             "district": order.district, "details": order.details})  # fmt: skip
        self.assertEqual(self.customer(pk).json(),
                         {"delivery": {"state": "on_the_way", "driver": {"name": self.driver.full_name, "work_phone": PHONE}}})  # fmt: skip
        for who, code in [(None, 401), (account("customer"), 404), (self.artisan, 404), (self.boss, 403)]:
            self.assertEqual(self.call("get", f"{tc.ORDERS}{pk}/delivery/", who).status_code, code)
        done = self.ok(self.drive(row, "deliver", {"cash_iqd": order.total_iqd}))
        self.assertNotIn("recipient", done)
        self.assertEqual(self.customer(pk).json(), {"delivery": None})

    def test_revocation_ends_the_contacts_at_once(self):
        pk, row = self.collected()
        boss = User.objects.get(pk=self.boss.pk)
        accounts.change_account(boss, self.driver.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "suspended"})
        self.settled()
        self.assertEqual(self.see(row).status_code, 401)
        self.assertEqual(self.customer(pk).json(), {"delivery": {"state": "interrupted", "driver": None}})
        self.assertEqual(self.attempts(pk)["results"][0]["driver"]["work_phone"], PHONE)  # the shop must get its goods back
        accounts.change_account(boss, self.driver.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "active"})
        self.assertError(self.see(row), 401, "token_not_valid")  # the session from before the suspension stays dead
        self.driver = User.objects.get(pk=self.driver.pk)  # signs in again
        self.assertEqual(self.see(row).status_code, 404)  # and still not the revoked attempt
        for action, body in [("deliver", {"cash_iqd": self.the(pk).total_iqd}), ("fail", {"failure": 1, "reason": "lost"}), ("collect", {})]:
            self.assertEqual(self.drive(row, action, body).status_code, 404, action)


class FailureLimitTests(FulfillCase):
    """At most twenty failed tries are reported for one attempt; nothing else about the delivery is limited."""

    REASONS = ("unreachable", "wrong_address", "refused", "damaged", "other")

    def at_the_limit(self, **kwargs):
        pk, row = self.collected(**kwargs)
        for n in range(1, 21):
            self.ok(self.drive(row, "fail", {"failure": n, "reason": self.REASONS[n % 5]}, kwargs.get("driver")))
        return pk, row

    def trace(self, pk, row):
        return (Delivery.objects.get(pk=row).failure_count, OrderEvent.objects.filter(order_id=pk).count(),
                Notification.objects.count(), self.the(pk).status, self.stock())  # fmt: skip

    def test_the_twenty_first_report_is_refused_and_leaves_no_trace(self):
        pk, row = self.at_the_limit()
        before = self.trace(pk, row)
        self.assertEqual(before[0], 20)
        self.assertError(self.drive(row, "fail", {"failure": 21, "reason": "other"}), 409, "failure_limit")
        self.assertEqual(self.trace(pk, row), before)  # no event, no notice, no change
        held = self.ok(self.call("get", f"{MINE}{row}/", self.driver))
        self.assertNotIn("fail", held["actions"])
        self.assertIn("deliver", held["actions"])

    def test_a_repeat_of_the_last_report_still_changes_nothing_and_is_not_refused(self):
        pk, row = self.at_the_limit()
        before = self.trace(pk, row)
        last = {"failure": 20, "reason": self.REASONS[20 % 5]}
        for _ in range(2):
            self.ok(self.drive(row, "fail", last))
        self.assertEqual(self.trace(pk, row), before)

    def test_the_limit_does_not_stop_the_delivery(self):
        pk, row = self.at_the_limit()
        self.ok(self.drive(row, "deliver", {"cash_iqd": self.the(pk).total_iqd}))
        self.assertEqual(self.the(pk).status, "delivered")

    def test_the_limit_does_not_stop_a_verified_return_and_the_next_attempt_starts_again(self):
        pk, row = self.at_the_limit()
        self.ok(self.step(pk, "returned", {"attempt": 1, "confirm": True}))
        driver, ref = self.another()
        pk, second = self.collected(ref=ref, driver=driver, attempt=2, pk=pk)
        self.ok(self.drive(second, "fail", {"failure": 1, "reason": "refused"}, driver))  # a new attempt, a new count

    def test_the_limit_does_not_stop_the_super_admin(self):
        pk, row = self.at_the_limit()
        total = self.the(pk).total_iqd
        self.ok(self.step(pk, "delivered", {"attempt": 1, "confirm": True, "reason": "seen", "cash_iqd": total}, admin=True))
        self.assertEqual(self.the(pk).status, "delivered")
        other, ref = self.another()
        pk, row = self.at_the_limit(ref=ref, driver=other)
        self.ok(self.step(pk, "write-off", {"attempt": 1, "confirm": True, "reason": "gone"}, admin=True))
        self.assertEqual((self.the(pk).status, self.the(pk).stock_state), ("cancelled", "lost"))


class CrossAccountAndStaleAttemptTests(FulfillCase):
    def test_another_driver_gets_nothing_from_a_collected_delivery(self):
        pk, row = self.collected()
        other, _ = self.another()
        before = (self.the(pk).status, self.stock(), OrderEvent.objects.count(), Notification.objects.count())
        self.assertEqual(self.call("get", f"{MINE}{row}/", other).status_code, 404)
        for action, body in [("collect", {}), ("deliver", {"cash_iqd": self.the(pk).total_iqd}), ("fail", {"failure": 1, "reason": "lost"})]:
            self.assertEqual(self.drive(row, action, body, other).status_code, 404, action)
        self.assertEqual((self.the(pk).status, self.stock(), OrderEvent.objects.count(), Notification.objects.count()), before)

    def test_a_step_for_an_earlier_attempt_does_not_touch_the_live_one(self):
        pk, _ = self.failed()
        self.ok(self.step(pk, "returned", {"attempt": 1, "confirm": True}))
        driver, ref = self.another()
        pk, row = self.collected(ref=ref, driver=driver, attempt=2, pk=pk)
        live = Delivery.objects.filter(pk=row).values().get()
        before = (self.the(pk).status, self.stock(), OrderEvent.objects.count(), AuditLog.objects.count())
        self.assertError(self.mark_ready(pk, 1), 409, "delivery_closed")
        self.ok(self.step(pk, "returned", {"attempt": 1, "confirm": True}))  # attempt 1 did return: a repeat
        ending = {"attempt": 1, "confirm": True, "reason": "late"}
        self.assertError(self.step(pk, "delivered", {**ending, "cash_iqd": self.the(pk).total_iqd}, admin=True), 409, "delivery_closed")
        self.assertError(self.step(pk, "write-off", ending, admin=True), 409, "delivery_closed")
        self.assertEqual(Delivery.objects.filter(pk=row).values().get(), live)
        self.assertEqual((self.the(pk).status, self.stock(), OrderEvent.objects.count(), AuditLog.objects.count()), before)

    def test_returns_and_recorded_deliveries_keep_their_boundaries(self):
        pk, _ = self.failed()
        rival = account("artisan")
        self.assertIn(self.step(pk, "returned", {"attempt": 1, "confirm": True}, user=rival).status_code, (403, 404))
        for who in (account("admin"), self.artisan, self.driver):
            for end in ("returned", "delivered"):
                r = self.step(pk, end, {"attempt": 1, "confirm": True, "reason": "x"}, admin=True, user=who)
                self.assertEqual(r.status_code, 403, end)
        User.objects.filter(pk=self.artisan.pk).update(is_artisan=False)  # the shop cannot confirm for itself
        for _ in range(2):
            self.ok(self.step(pk, "returned", {"attempt": 1, "confirm": True, "reason": "Shop closed"}, admin=True))
        self.assertEqual(AuditLog.objects.filter(action="delivery_returned", object_id=pk).count(), 1)
        before = self.stock()
        for _ in range(2):
            self.call("post", f"/api/admin/orders/{pk}/cancel/", self.boss, {"reason": "Shop closed"})
        self.assertEqual((self.the(pk).stock_state, self.stock()), ("released", (before[0], before[1] - 1)))

    def test_a_prepaid_order_takes_no_cash_from_the_super_admin_either(self):
        pk, row = self.collected(pk=self.paid_order())
        self.ok(self.drive(row, "fail", {"failure": 1, "reason": "other"}))
        r = self.step(pk, "delivered", {"attempt": 1, "confirm": True, "reason": "x", "cash_iqd": 0}, admin=True)
        self.assertCode(r, "not_allowed", "cash_iqd")
        self.assertEqual(self.the(pk).status, "out_for_delivery")

    def test_the_shop_is_told_which_attempt_lost_its_driver(self):
        pk, row = self.failed()
        self.assertFalse(self.attempts(pk)["results"][0]["revoked"])
        boss = User.objects.get(pk=self.boss.pk)
        accounts.change_account(boss, self.driver.pk, AuditLog.Action.ACCOUNT_UPDATED, {"is_driver": False})
        self.settled()
        self.assertTrue(self.attempts(pk)["results"][0]["revoked"])
        self.ok(self.step(pk, "returned", {"attempt": 1, "confirm": True}))
        self.assertFalse(self.attempts(pk)["results"][0]["revoked"])  # resolved: nothing is held any more

    def test_a_nul_in_the_directory_search_is_refused_not_crashed(self):
        pk = self.order("confirm", "prepare")
        self.assertCode(self.call("get", f"{SHOP}{pk}/drivers/?search=%00", self.artisan), "invalid_characters", "search")
        self.assertCode(self.call("get", "/api/products/?search=a%00b", self.me), "invalid_characters", "search")


class DeliveryAndPaymentTests(FulfillCase):
    def test_cash_on_delivery_needs_the_exact_total_and_happens_once(self):
        pk, row = self.collected()
        total, before = self.the(pk).total_iqd, self.stock()
        for body, status in [({}, 400), ({"cash_iqd": total - 1}, 409), ({"cash_iqd": total + 1}, 409), ({"cash_iqd": -1}, 400), ({"cash": total}, 400)]:
            self.assertEqual(self.drive(row, "deliver", body).status_code, status, body)
        self.assertEqual((self.the(pk).status, self.stock()), ("out_for_delivery", before))
        for _ in range(3):
            body = self.ok(self.drive(row, "deliver", {"cash_iqd": total}))
        self.assertError(self.drive(row, "deliver", {"cash_iqd": total - 1}), 409, "amount_mismatch")
        order = self.the(pk)
        self.assertEqual((order.status, order.payment_status, order.stock_state), ("delivered", "paid", "consumed"))
        self.assertEqual((body["outcome"], body["cash_confirmed_iqd"]), ("delivered", total))
        self.assertEqual(self.stock(), (before[0] - 1, before[1] - 1))
        self.assertEqual(OrderEvent.objects.get(order_id=pk, to_status="delivered").actor_role, "driver")
        self.assertEqual((self.count("order_delivered"), self.count("shop_order_delivered")), (1, 1))

    def test_a_prepaid_order_collects_no_cash(self):
        pk, row = self.collected(pk=self.paid_order())
        self.assertEqual(self.see(row).json()["cash_to_collect_iqd"], 0)
        self.assertCode(self.drive(row, "deliver", {"cash_iqd": self.the(pk).total_iqd}), "not_allowed", "cash_iqd")
        self.ok(self.drive(row, "deliver"))
        self.assertEqual((self.the(pk).status, self.the(pk).payment_status), ("delivered", "paid"))

    def test_the_driver_may_finish_after_the_artisan_becomes_unavailable(self):
        pk, row = self.collected()
        User.objects.filter(pk=self.artisan.pk).update(is_artisan=False)
        self.ok(self.drive(row, "deliver", {"cash_iqd": self.the(pk).total_iqd}))


class FailureAndReturnTests(FulfillCase):
    def test_a_failure_keeps_the_goods_reserved_and_counts_each_attempt_at_the_door_once(self):
        pk, row = self.collected()
        before = self.stock()
        for _ in range(2):
            body = self.ok(self.drive(row, "fail", {"failure": 1, "reason": "unreachable"}))
        self.assertEqual((body["failures"], body["state"]), ({"count": 1, "reason": "unreachable"}, "collected"))
        self.assertEqual((self.the(pk).status, self.stock()), ("out_for_delivery", before))
        self.assertEqual((self.count("order_delivery_failed"), self.count("shop_order_delivery_failed")), (1, 1))
        event = OrderEvent.objects.filter(order_id=pk).last()
        self.assertEqual((event.reason, event.actor_role, event.from_status, event.to_status),
                         ("delivery_failed:unreachable", "driver", "out_for_delivery", "out_for_delivery"))  # fmt: skip
        for body, status in [({"failure": 1, "reason": "refused"}, 409), ({"failure": 3, "reason": "refused"}, 409),
                             ({"failure": 2, "reason": "because"}, 400), ({"reason": "other"}, 400)]:  # fmt: skip
            self.assertEqual(self.drive(row, "fail", body).status_code, status, body)
        for n, reason in enumerate(["wrong_address", "refused", "damaged", "lost", "other"], start=2):
            self.ok(self.drive(row, "fail", {"failure": n, "reason": reason}))
        self.ok(self.drive(row, "deliver", {"cash_iqd": self.the(pk).total_iqd}))  # the same Driver tried again

    def test_only_a_failed_or_revoked_delivery_can_be_returned_and_only_by_the_right_person(self):
        pk, row = self.collected()
        body = {"attempt": 1, "confirm": True}
        self.assertError(self.step(pk, "returned", body), 409, "resolution_not_allowed")
        self.ok(self.drive(row, "fail", {"failure": 1, "reason": "refused"}))
        self.assertEqual(self.attempts(pk)["results"][0]["actions"], ["returned"])
        self.assertCode(self.step(pk, "returned", {"attempt": 1}), "required", "confirm")
        self.assertCode(self.step(pk, "returned", {"attempt": 1, "confirm": False}), "confirmation_required", "confirm")
        self.assertError(self.step(pk, "returned", {**body, "reason": "x"}, admin=True), 409, "shop_must_confirm")
        for who in (self.driver, self.me, account("admin")):
            self.assertEqual(self.step(pk, "returned", body, user=who).status_code, 403)
        for _ in range(2):
            self.assertEqual(self.ok(self.step(pk, "returned", body))["outcome"], "returned")
        self.assertEqual((self.the(pk).status, self.the(pk).stock_state), ("out_for_delivery", "held"))
        self.assertEqual((self.count("order_delivery_returned"), self.count("delivery_returned")), (1, 1))
        self.assertEqual(self.see(row).json()["state"], "closed")
        self.assertError(self.drive(row, "deliver", {"cash_iqd": self.the(pk).total_iqd}), 409, "delivery_closed")
        self.assertFalse(AuditLog.objects.filter(action="delivery_returned").exists())

    def test_the_super_admin_confirms_a_return_when_the_shop_cannot(self):
        pk, _ = self.failed()
        User.objects.filter(pk=self.artisan.pk).update(is_active=False)
        self.assertEqual(self.attempts(pk, admin=True)["results"][0]["actions"], ["delivered", "write_off", "returned"])
        self.assertCode(self.step(pk, "returned", {"attempt": 1, "confirm": True}, admin=True), "required", "reason")
        self.ok(self.step(pk, "returned", {"attempt": 1, "confirm": True, "reason": "Shop account closed"}, admin=True))
        self.assertEqual(Notification.objects.filter(kind="order_delivery_returned", user=self.me).count(), 1)
        entry = AuditLog.objects.get(action="delivery_returned")
        self.assertEqual(entry.changes, {"attempt": 1, "driver": self.driver.pk, "reason": "Shop account closed"})
        self.assertEqual(self.count("shop_order_admin_return"), 1)

    def test_after_a_return_the_order_is_offered_again_finished_by_the_shop_or_cancelled(self):
        def returned():
            driver, ref = self.another()
            pk, _ = self.failed(ref=ref, driver=driver)
            self.ok(self.step(pk, "returned", {"attempt": 1, "confirm": True}))
            self.assertEqual(self.call("get", f"{SHOP}{pk}/", self.artisan).json()["actions"], ["complete", "cancel"])
            return pk

        again = returned()
        self.assertEqual(self.call("get", f"{tc.ORDERS}{again}/delivery/", self.me).json()["delivery"], {"state": "returned", "driver": None})
        pk, row = self.accepted(attempt=2, pk=again)
        self.assertIsNone(Delivery.objects.get(pk=row).ready_at)
        self.assertError(self.shop_act(pk, "complete"), 409, "driver_assigned")
        self.ok(self.mark_ready(pk, 2))
        events = OrderEvent.objects.filter(order_id=pk).count()
        self.ok(self.drive(row, "collect"))
        self.assertEqual((self.the(pk).status, OrderEvent.objects.filter(order_id=pk).count()), ("out_for_delivery", events + 1))
        self.assertEqual(OrderEvent.objects.filter(order_id=pk).last().reason, "delivery_recollected")
        told = Notification.objects.filter(user=self.me, target_id=pk, kind__in=["order_out", "order_delivery_returned"])
        self.assertEqual(list(told.order_by("id").values_list("kind", flat=True)), ["order_out", "order_delivery_returned", "order_out"])
        self.ok(self.drive(row, "collect"))  # a repeat says nothing
        self.assertEqual(told.count(), 3)

        own, cancelled = returned(), returned()
        before = self.stock()
        self.ok(self.shop_act(own, "complete"))
        self.assertEqual((self.the(own).status, self.the(own).payment_status), ("delivered", "paid"))
        self.ok(self.shop_act(cancelled, "cancel", reason="Customer gave up"))
        self.assertEqual((self.the(cancelled).stock_state, self.stock()), ("released", (before[0] - 1, before[1] - 2)))

    def test_no_path_cancels_goods_a_driver_holds(self):
        pk, row = self.collected()
        before = self.stock()
        self.assertError(self.shop_act(pk, "cancel", reason="x"), 409, "goods_with_driver")
        self.assertError(self.call("post", f"/api/admin/orders/{pk}/cancel/", self.boss, {"reason": "x"}), 409, "goods_with_driver")
        self.assertError(self.cancel(pk), 409, "invalid_transition")
        self.assertEqual((self.the(pk).status, self.stock()), ("out_for_delivery", before))


class ExceptionalResolutionTests(FulfillCase):
    def resolve(self, pk, end, user=None, **body):
        return self.step(pk, end, {"attempt": 1, "confirm": True, "reason": "Parcel lost in traffic", **body}, admin=True, user=user)

    def test_only_the_super_admin_after_a_failure_or_revocation_with_confirmation_and_a_reason(self):
        pk, row = self.collected()
        for end in ("delivered", "write-off"):
            self.assertError(self.resolve(pk, end, cash_iqd=self.the(pk).total_iqd) if end == "delivered" else self.resolve(pk, end),
                             409, "resolution_not_allowed")  # fmt: skip
        self.ok(self.drive(row, "fail", {"failure": 1, "reason": "lost"}))
        for who in (self.artisan, self.driver, account("admin")):
            self.assertEqual(self.resolve(pk, "write-off", user=who).status_code, 403)
        for body, field, code in [({"confirm": False}, "confirm", "confirmation_required"), ({"reason": "  "}, "reason", "blank")]:
            self.assertCode(self.resolve(pk, "write-off", **body), code, field)
        self.assertCode(self.resolve(pk, "delivered"), "required", "cash_iqd")
        self.assertError(self.resolve(pk, "delivered", cash_iqd=1), 409, "amount_mismatch")
        self.assertEqual((self.the(pk).status, self.the(pk).payment_status), ("out_for_delivery", "unpaid"))
        self.assertEqual(AuditLog.objects.filter(action__startswith="delivery_").count(), 0)

    def test_a_recorded_delivery_completes_the_order_once_and_is_audited(self):
        pk, _ = self.failed()
        total, before = self.the(pk).total_iqd, self.stock()
        for _ in range(3):
            self.ok(self.resolve(pk, "delivered", cash_iqd=total))
        order = self.the(pk)
        self.assertEqual((order.status, order.payment_status, order.stock_state), ("delivered", "paid", "consumed"))
        self.assertEqual(self.stock(), (before[0] - 1, before[1] - 1))
        entry = AuditLog.objects.get(action="delivery_recorded")
        self.assertEqual(entry.changes, {
            "attempt": 1, "driver": self.driver.pk, "order_status": ["out_for_delivery", "delivered"],
            "payment_status": ["unpaid", "paid"], "cash_iqd": total, "reason": "Parcel lost in traffic",
        })  # fmt: skip
        event = OrderEvent.objects.filter(order_id=pk).last()
        self.assertEqual((event.actor_role, event.reason), ("admin", "delivery_recorded"))
        self.assertEqual((self.count("delivery_recorded"), self.count("shop_order_delivered"), self.count("order_delivered")), (1, 1, 1))

    def test_a_write_off_takes_the_units_out_once_and_never_back(self):
        pk, _ = self.failed()
        before = self.stock()
        for _ in range(3):
            self.assertEqual(self.ok(self.resolve(pk, "write-off"))["outcome"], "lost")
        order = self.the(pk)
        self.assertEqual((order.status, order.payment_status, order.stock_state), ("cancelled", "voided", "lost"))
        self.assertEqual(self.stock(), (before[0] - 1, before[1] - 1))  # physical and reserved, once
        entry = AuditLog.objects.get(action="delivery_written_off")
        self.assertEqual(entry.changes["stock_state"], ["held", "lost"])
        self.assertEqual(entry.changes["payment_status"], ["unpaid", "voided"])
        mine = self.call("get", f"{tc.ORDERS}{pk}/", self.me)
        self.assertEqual(mine.json()["cancel_reason"], "goods_written_off")
        self.assertNotIn("traffic", mine.content.decode())  # the Super Admin's words stay in the audit log
        self.assertNotIn("traffic", self.call("get", f"{SHOP}{pk}/", self.artisan).content.decode())
        for kind in ("delivery_written_off", "order_admin_cancelled", "shop_order_admin"):
            self.assertEqual(self.count(kind), 1, kind)
        self.ok(self.call("post", f"/api/admin/orders/{pk}/cancel/", self.boss, {"reason": "again"}))
        self.assertEqual(self.stock(), (before[0] - 1, before[1] - 1))

    def test_a_written_off_prepaid_order_is_refunded_and_a_made_one_moves_no_stock(self):
        pk, _ = self.failed(pk=self.paid_order())
        self.ok(self.resolve(pk, "write-off"))
        self.assertEqual(self.the(pk).payment_status, "refunded")
        self.assertEqual(self.count("order_refunded"), 1)
        made = self.live(title="Made", price_iqd=4000, stock_quantity=None, production_mode="made_to_order", prep_time_value=1, prep_time_unit="days")
        self.pid, shelf = made, self.pid
        driver, ref = self.another()
        pk, _ = self.failed(ref=ref, driver=driver)
        self.ok(self.resolve(pk, "write-off"))
        product = Product.objects.get(pk=made)
        self.assertEqual((product.stock_quantity, product.reserved_quantity, self.the(pk).stock_state), (None, 0, "lost"))
        self.pid = shelf

    def test_the_resolution_its_audit_entry_and_its_notices_happen_together(self):
        pk, _ = self.failed()
        before = (self.stock(), self.count("shop_order_admin"))
        for end, extra in [("write-off", {}), ("delivered", {"cash_iqd": self.the(pk).total_iqd})]:
            with mock.patch.object(AuditLog.objects, "create", side_effect=RuntimeError("no audit")):
                with self.subTest(end), self.assertRaises(RuntimeError):
                    self.resolve(pk, end, **extra)
            order = self.the(pk)
            self.assertEqual((order.status, order.stock_state, order.payment_status), ("out_for_delivery", "held", "unpaid"))
            self.assertEqual((self.stock(), self.count("shop_order_admin")), before)
            self.assertIsNone(Delivery.objects.get().closed_at)


class RevocationNoticeTests(FulfillCase):
    def change(self, user, changes):
        accounts.change_account(User.objects.get(pk=self.boss.pk), user.pk, AuditLog.Action.ACCOUNT_UPDATED, changes)
        self.settled()

    def test_the_shop_is_told_once_for_each_attempt_a_revocation_closes_or_freezes(self):
        first, _ = self.collected()
        self.ok(self.offer(self.order("confirm")), 201)
        self.change(self.driver, {"full_name": "Renamed"})
        self.assertEqual(self.count("shop_order_driver_revoked"), 0)
        self.change(self.driver, {"status": "suspended"})
        self.change(self.driver, {"status": "active"})
        self.change(self.driver, {"is_driver": False})
        self.assertEqual(self.count("shop_order_driver_revoked"), 2)
        self.assertEqual(set(Notification.objects.filter(kind="shop_order_driver_revoked").values_list("user_id", flat=True)), {self.artisan.pk})
        told = Notification.objects.get(kind="order_delivery_interrupted")  # only for the collected one, only once
        self.assertEqual((told.user_id, told.target_type, told.target_id, told.message), (self.me.pk, "order", first, self.the(first).number))
        rows = self.call("get", "/api/notifications/?audience=customer&limit=50", self.me).json()["results"]
        row = next(r for r in rows if r["kind"] == "order_delivery_interrupted")
        self.assertEqual((row["target"], row["number"]), ({"type": "order", "id": first}, self.the(first).number))
        self.assertGreater(self.call("get", "/api/artisans/me/", self.me).json()["unread_order_notices"], 0)
        self.assertEqual(Delivery.objects.unresolved().count(), 1)

    def test_deleting_the_account_tells_the_shop_and_a_failed_change_tells_nobody(self):
        self.collected()
        with mock.patch.object(AuditLog.objects, "create", side_effect=RuntimeError("no audit")), self.assertRaises(RuntimeError):
            self.change(self.driver, {"status": "suspended"})
        self.assertEqual(self.count("shop_order_driver_revoked"), 0)
        self.assertEqual(Delivery.objects.unresolved().count(), 0)
        accounts.delete_account(User.objects.get(pk=self.boss.pk), self.driver.pk)
        self.settled()
        self.assertEqual(self.count("shop_order_driver_revoked"), 1)

    def test_fulfilment_notices_keep_to_their_audiences_and_name_only_the_order(self):
        pk, row = self.collected()
        self.ok(self.drive(row, "fail", {"failure": 1, "reason": "refused"}))
        self.ok(self.step(pk, "returned", {"attempt": 1, "confirm": True}))

        def rows(user, audience):
            return self.call("get", f"/api/notifications/?audience={audience}&limit=50", user).json()["results"]

        self.assertEqual(sorted(r["kind"] for r in rows(self.driver, "driver")), ["delivery_offered", "delivery_ready", "delivery_returned"])
        for audience in ("customer", "shop"):
            self.assertFalse([r for r in rows(self.driver, audience) if r["kind"].startswith("delivery_")])
        mine = {r["kind"] for r in rows(self.me, "customer")}
        self.assertLessEqual({"order_out", "order_delivery_failed", "order_delivery_returned"}, mine)
        self.assertLessEqual({"shop_order_collected", "shop_order_delivery_failed"}, {r["kind"] for r in rows(self.artisan, "shop")})
        for note in Notification.objects.all():
            if note.kind.startswith(("delivery_", "order_", "shop_order_")):
                self.assertRegex(note.message, r"^DK-\d{6}$")


class CustomOriginTests(cc.ConversionCase):
    def test_a_custom_order_lost_with_the_driver_moves_no_stock(self):
        driver = account("driver")
        DriverProfile.objects.create(user=driver, available=True, work_phone=PHONE, consent_version="driver-phone-v1", consent_at="2026-12-14T00:00:00Z")
        PickupPoint.objects.create(shop=BusinessProfile.objects.get(user=self.artisan), city="E", district="D", address="A")
        pk = self.accept({**self.body(), "driver_disclosure": "v1"}).json()["id"]
        stock = list(Product.objects.values_list("stock_quantity", "reserved_quantity"))

        def post(url, user, body):
            r = self.call("post", url, user, body)
            self.assertIn(r.status_code, (200, 201), r.content)
            connection.check_constraints()
            return r.json()

        post(f"{SHOP}{pk}/prepare/", self.artisan, {})
        post(f"{SHOP}{pk}/driver/", self.artisan, {"driver": DriverProfile.objects.get(user=driver).ref, "attempt": 1})
        row = Delivery.objects.get(order_id=pk).pk
        post(f"{MINE}{row}/accept/", driver, {})
        post(f"{SHOP}{pk}/driver/ready/", self.artisan, {"attempt": 1})
        post(f"{MINE}{row}/collect/", driver, {})
        post(f"{MINE}{row}/fail/", driver, {"failure": 1, "reason": "lost"})
        post(f"/api/admin/orders/{pk}/driver/write-off/", self.boss, {"attempt": 1, "confirm": True, "reason": "Lost"})
        order = Order.objects.get(pk=pk)
        self.assertEqual((order.status, order.stock_state, order.payment_status), ("cancelled", "lost", "voided"))
        self.assertEqual(list(Product.objects.values_list("stock_quantity", "reserved_quantity")), stock)

    def test_a_custom_order_is_delivered_without_moving_stock(self):
        driver = account("driver")
        DriverProfile.objects.create(user=driver, available=True, work_phone=PHONE, consent_version="driver-phone-v1", consent_at="2026-12-14T00:00:00Z")
        PickupPoint.objects.create(shop=BusinessProfile.objects.get(user=self.artisan), city="E", district="D", address="A")
        pk = self.accept({**self.body(), "driver_disclosure": "v1"}).json()["id"]
        stock = list(Product.objects.values_list("stock_quantity", "reserved_quantity"))

        def post(url, user, body):
            r = self.call("post", url, user, body)
            self.assertIn(r.status_code, (200, 201), r.content)
            connection.check_constraints()
            return r.json()

        post(f"{SHOP}{pk}/prepare/", self.artisan, {})
        ref = DriverProfile.objects.get(user=driver).ref
        post(f"{SHOP}{pk}/driver/", self.artisan, {"driver": ref, "attempt": 1})
        row = Delivery.objects.get().pk
        post(f"{MINE}{row}/accept/", driver, {})
        post(f"{SHOP}{pk}/driver/ready/", self.artisan, {"attempt": 1})
        held = post(f"{MINE}{row}/collect/", driver, {})
        self.assertEqual(held["items"], [{"custom": True, "title": None, "quantity": 2}])
        post(f"{MINE}{row}/deliver/", driver, {"cash_iqd": Order.objects.get(pk=pk).total_iqd})
        order = Order.objects.get(pk=pk)
        self.assertEqual((order.status, order.payment_status, order.stock_state), ("delivered", "paid", "consumed"))
        self.assertEqual(list(Product.objects.values_list("stock_quantity", "reserved_quantity")), stock)


class IntegrityScriptTests(FulfillCase):
    def checks(self):
        """The script's own SELECT, without its probes."""
        sql = (Path(settings.BASE_DIR) / "e2e/integrity.sql").read_text(encoding="utf-8")
        start, end = sql.index("SELECT check_name"), sql.index(") checks;") + len(") checks;")
        with connection.cursor() as cursor:
            cursor.execute(sql[start:end])
            return {name: result for name, found, expected, result in cursor.fetchall()}

    def test_the_checks_pass_after_every_kind_of_ending_and_catch_planted_faults(self):
        pk, row = self.collected()
        self.ok(self.drive(row, "deliver", {"cash_iqd": self.the(pk).total_iqd}))
        lost, _ = self.failed()
        self.ok(self.step(lost, "write-off", {"attempt": 1, "confirm": True, "reason": "x"}, admin=True))
        self.ok(self.offer(self.order("confirm")), 201)
        AuditLog.objects.get_or_create(actor=self.boss, target=self.me, action="account_updated", changes={})
        results = self.checks()
        self.assertEqual({k: v for k, v in results.items() if v != "PASS"}, {})
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute("SET LOCAL session_replication_role = replica")  # this disposable database only
            cursor.execute("UPDATE deliveries_delivery SET outcome = 'returned' WHERE outcome = 'lost'")
            cursor.execute("UPDATE deliveries_delivery SET cash_confirmed_iqd = cash_confirmed_iqd + 1 WHERE outcome = 'delivered'")
            cursor.execute("SET LOCAL session_replication_role = origin")
        failing = [k for k, v in self.checks().items() if v == "FAIL"]
        self.assertEqual(sorted(failing), ["confirmed cash differs from the order total", "lost stock without a written-off delivery, or the reverse"])
