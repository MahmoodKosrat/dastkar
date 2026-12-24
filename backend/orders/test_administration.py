"""The Super Admin's orders and exceptional cancellation, order notices, and the overview statistics."""

from unittest import mock

from django.db import connection
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext

from accounts import services as accounts
from accounts.models import AuditLog, User
from accounts.test_rbac import account
from artisans.models import Notification, Product

from . import administration, checkout
from . import test_checkout as tc  # module imports, so their tests are not collected again
from . import test_fulfillment as ft
from . import test_payments as tp
from .models import Order, OrderEvent

ADMIN_ORDERS = "/api/admin/orders/"
OVERVIEW = "/api/admin/overview/"
ME = object()  # "the Super Admin", so that None can mean a guest


def kinds(user):
    return sorted(Notification.objects.filter(user=user).values_list("kind", flat=True))


class AdminOrderTests(tp.Case):
    order_for, act, to, stock = ft.FulfillmentTests.order_for, ft.FulfillmentTests.act, ft.FulfillmentTests.to, ft.FulfillmentTests.stock

    def admin_get(self, query="", who=ME):
        return self.call("get", ADMIN_ORDERS + query, self.boss if who is ME else who)

    def admin_cancel(self, pk, who=ME, reason="Artisan unreachable"):
        return self.call("post", f"{ADMIN_ORDERS}{pk}/cancel/", self.boss if who is ME else who, {"reason": reason})

    def suspend(self):
        boss = User.objects.get(pk=self.boss.pk)
        accounts.change_account(boss, self.artisan.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "suspended"})

    def test_only_the_super_admin(self):
        pk = self.order_for()
        everything = account("admin", grants=["manage_users", "manage_artisans", "manage_categories", "manage_drivers"])
        for who, code in [(None, 401), (self.me, 403), (self.artisan, 403), (self.reviewer, 403), (everything, 403)]:
            self.assertEqual(self.admin_get(who=who).status_code, code, who)
            self.assertEqual(self.call("get", f"{ADMIN_ORDERS}{pk}/", who).status_code, code)
            self.assertEqual(self.admin_cancel(pk, who).status_code, code)
        self.assertEqual(self.call("get", OVERVIEW, everything).status_code, 403)
        self.assertEqual((self.admin_get().status_code, Order.objects.get(pk=pk).status), (200, "pending"))
        self.assertEqual(self.call("get", f"{ADMIN_ORDERS}999999/", self.boss).status_code, 404)
        self.assertEqual(self.admin_cancel(999999).status_code, 404)

    def test_no_phone_or_street_address_in_any_response(self):
        pk = self.order_for(method="simulated")
        self.pay(pk)
        self.to(pk, "confirm")
        phone = Order.objects.get(pk=pk).phone
        bodies = [self.admin_get().content, self.call("get", f"{ADMIN_ORDERS}{pk}/", self.boss).content]
        for body in map(bytes.decode, bodies):
            for secret in (phone, "House 4", self.me.email, self.me.phone_number, self.artisan.email, "idempotency", "fingerprint", "pickup"):
                self.assertNotIn(secret, body)
        row = self.admin_get().json()["results"][0]
        self.assertEqual((row["customer_name"], row["area"]), (self.me.full_name, {"city": "Erbil", "district": "Ankawa"}))

    def test_search_and_filters(self):
        self.assertEqual(self.call("patch", f"/api/artisans/products/{self.pid}/", self.artisan, {"stock_quantity": 20, "expected_stock_quantity": 5}).status_code, 200)
        first = self.order_for()
        self.add(self.pid, 1)
        second = self.order_for("pickup", "simulated", key="key-0000000000000002")
        self.to(first, "confirm")

        def ids(query):
            r = self.admin_get(query)
            self.assertEqual(r.status_code, 200, r.content)
            return [o["id"] for o in r.json()["results"]]

        shop = self.admin_get().json()["results"][0]["shop"]["id"]
        self.assertEqual(ids(""), [second, first])
        for text in (f"DK-{first:06d}", f"dk-{first}", str(first), f" {first} "):
            self.assertEqual(ids(f"?search={text}"), [first], text)
        self.assertEqual((ids("?search=Hawler"), ids("?search=DK-999999")), ([], []))
        self.assertEqual((ids("?status=confirmed"), ids("?payment_status=unpaid"), ids("?payment_status=paid")), ([first], [second, first], []))
        self.assertEqual((ids(f"?shop={shop}"), ids("?shop=99999")), ([second, first], []))
        today = Order.objects.get(pk=first).created_at.astimezone(administration.BAGHDAD).date().isoformat()
        self.assertEqual((ids(f"?from={today}&to={today}"), ids("?from=2999-01-01"), ids("?to=2000-01-01")), ([second, first], [], []))
        self.assertEqual(ids("?attention=1"), [])
        for query in ("?status=nope", "?payment_status=x", "?shop=abc", "?from=yesterday", "?to=2026-13-01"):
            self.assertEqual(self.admin_get(query).status_code, 400, query)
        page = self.admin_get("?page_size=1").json()
        self.assertEqual((page["count"], len(page["results"]), page["next"] is not None), (2, 1, True))

    def test_suspended_artisan_leaves_a_confirmed_order_stuck_until_cancelled(self):
        pk = self.order_for(method="simulated")
        self.pay(pk)
        self.to(pk, "confirm", "prepare")
        self.assertFalse(self.admin_get().json()["results"][0]["stuck"])
        self.suspend()
        self.assertEqual(self.act(pk, "dispatch").status_code, 401)  # the Artisan can no longer act
        row = self.admin_get("?attention=1").json()["results"][0]
        self.assertEqual((row["id"], row["stuck"], row["stuck_reason"], row["actions"]), (pk, True, "account_suspended", ["cancel"]))
        self.assertEqual(self.call("get", OVERVIEW, self.boss).json()["orders"]["needs_attention"], 1)
        r = self.admin_cancel(pk)
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual((body["status"], body["payment_status"], body["stuck"], body["actions"]), ("cancelled", "refunded", False, []))
        self.assertEqual((self.stock(), body["timeline"][-1]["by"], body["cancel_reason"]), ((5, 0), "admin", "Artisan unreachable"))
        tp.assert_stock_matches_orders(self)
        mine = self.get(pk).json()
        self.assertEqual((mine["status"], mine["timeline"][-1]["by"], mine["cancel_reason"]), ("cancelled", "admin", "Artisan unreachable"))

    def test_an_artisan_who_lost_the_role_leaves_it_stuck_too(self):
        pk = self.order_for()
        self.to(pk, "confirm")
        boss = User.objects.get(pk=self.boss.pk)
        accounts.change_account(boss, self.artisan.pk, AuditLog.Action.ACCOUNT_UPDATED, {"is_artisan": False})
        row = self.admin_get("?attention=1").json()["results"][0]
        self.assertEqual((row["id"], row["stuck_reason"]), (pk, "role_removed"))
        self.assertEqual(self.admin_cancel(pk).json()["status"], "cancelled")
        self.assertEqual((self.stock(), self.admin_get("?attention=1").json()["count"]), ((5, 0), 0))

    def test_pending_and_restricted_orders_are_not_stuck(self):
        self.order_for()  # pending
        self.add(self.pid, 1)
        confirmed = self.order_for(key="key-0000000000000002")
        self.to(confirmed, "confirm")
        profile = self.artisan.business_profile
        self.call("post", f"/api/admin/artisans/profiles/{profile.pk}/restriction/", self.reviewer, {"reason": "x"})
        self.assertEqual(self.admin_get("?attention=1").json()["count"], 0)

    def test_cancellation_rules_audit_and_repeats(self):
        pending, done = self.order_for(), None
        self.assertCode(self.admin_cancel(pending, reason="   "), "required", "reason")
        self.assertEqual(self.call("post", f"{ADMIN_ORDERS}{pending}/cancel/", self.boss, {"reason": "x", "status": "delivered"}).status_code, 400)
        first = self.admin_cancel(pending)
        self.assertEqual((first.status_code, first.json()["status"], self.stock()), (200, "cancelled", (5, 0)))
        again = self.admin_cancel(pending, reason="another reason")
        self.assertEqual((again.status_code, again.json()["cancel_reason"]), (200, "Artisan unreachable"))
        self.assertEqual(OrderEvent.objects.filter(order=pending, to_status="cancelled").count(), 1)
        entries = AuditLog.objects.filter(action="order_cancelled")
        self.assertEqual(entries.count(), 1)
        entry = entries.get()
        self.assertEqual((entry.actor_id, entry.object_type, entry.object_id, entry.target_id), (self.boss.pk, "order", pending, None))
        self.assertEqual(entry.changes, {"status": ["pending", "cancelled"], "payment_status": ["unpaid", "voided"], "reason": "Artisan unreachable"})
        shown = self.call("get", "/api/admin/audit-logs/", self.boss).json()["results"][0]
        self.assertEqual((shown["action"], shown["changes"]["payment_status"]), ("order_cancelled", ["unpaid", "voided"]))
        self.add(self.pid, 1)
        done = self.order_for(key="key-0000000000000002")
        self.to(done, "confirm", "prepare", "dispatch", "complete")
        for pk in (done,):
            self.assertError(self.admin_cancel(pk), 409, "invalid_transition")
        self.add(self.pid, 1)
        rejected = self.order_for(key="key-0000000000000003")
        self.to(rejected, "reject")
        self.assertError(self.admin_cancel(rejected), 409, "invalid_transition")
        self.assertEqual(AuditLog.objects.filter(action="order_cancelled").count(), 1)
        self.assertEqual((Order.objects.get(pk=done).status, Order.objects.get(pk=rejected).status), ("delivered", "rejected"))

    def test_an_overdue_order_is_expired_not_cancelled_by_the_admin(self):
        pk = self.order_for(method="simulated")
        with tp.later(pk, minutes=31):
            self.assertEqual(self.admin_get("?status=cancelled").json()["results"][0]["cancel_reason"], "payment_expired")
            self.assertEqual(self.admin_cancel(pk).status_code, 200)  # already expired: nothing left to cancel
        self.assertEqual(AuditLog.objects.filter(action="order_cancelled").count(), 0)

    def test_a_failed_audit_rolls_everything_back(self):
        pk = self.order_for(method="simulated")
        self.pay(pk)
        self.to(pk, "confirm")
        before = (Notification.objects.count(), OrderEvent.objects.count())
        with mock.patch.object(AuditLog.objects, "create", side_effect=RuntimeError("audit down")):
            with self.assertRaises(RuntimeError):
                administration.cancel(User.objects.get(pk=self.boss.pk), pk, "x")
        order = Order.objects.get(pk=pk)
        self.assertEqual((order.status, order.payment_status, order.stock_state, self.stock()), ("confirmed", "paid", "held", (5, 2)))
        self.assertEqual((Notification.objects.count(), OrderEvent.objects.count()), before)

    def test_statistics_count_delivered_value_only_for_delivered_orders(self):
        self.assertEqual(self.call("patch", f"/api/artisans/products/{self.pid}/", self.artisan, {"stock_quantity": 20, "expected_stock_quantity": 5}).status_code, 200)
        delivered = self.order_for()
        self.to(delivered, "confirm", "prepare", "dispatch", "complete")
        for key, steps in (("key-0000000000000002", ("reject",)), ("key-0000000000000003", ("confirm", "cancel")), ("key-0000000000000004", ())):
            self.add(self.pid, 1)
            pk = self.order_for(key=key)
            if steps:
                self.to(pk, *steps)
        orders = self.call("get", OVERVIEW, self.boss).json()["orders"]
        self.assertEqual(orders["total"], 4)
        self.assertEqual((orders["pending"], orders["active"], orders["delivered"], orders["cancelled"], orders["rejected"]), (1, 0, 1, 1, 1))
        self.assertEqual((orders["delivered_value_iqd"], orders["needs_attention"]), (Order.objects.get(pk=delivered).total_iqd, 0))
        self.assertNotIn("revenue", orders)

    def test_queries_do_not_grow_with_the_orders(self):
        self.assertEqual(self.call("patch", f"/api/artisans/products/{self.pid}/", self.artisan, {"stock_quantity": 50, "expected_stock_quantity": 5}).status_code, 200)
        first = self.order_for()
        self.to(first, "confirm")

        def count(url):
            with CaptureQueriesContext(connection) as seen:
                self.assertEqual(self.call("get", url, self.boss).status_code, 200)
            return len(seen)

        before = (count(ADMIN_ORDERS), count(OVERVIEW))
        for n in range(2, 6):
            self.add(self.pid, 1)
            pk = self.order_for(key=f"key-000000000000000{n}", method="simulated" if n % 2 else "cod")
            if n % 2:
                self.pay(pk)
        self.suspend()
        self.assertEqual((count(ADMIN_ORDERS), count(OVERVIEW)), before)


class NoticeTests(tp.Case):
    order_for, act, to, stock = ft.FulfillmentTests.order_for, ft.FulfillmentTests.act, ft.FulfillmentTests.to, ft.FulfillmentTests.stock

    def new(self, kind_of):
        before = {u: Notification.objects.filter(user=u).count() for u in (self.me, self.artisan)}
        result = kind_of()
        return result, {u: kinds_after for u, kinds_after in ((u, sorted(Notification.objects.filter(user=u).order_by("id").values_list("kind", flat=True)[before[u]:])) for u in (self.me, self.artisan))}

    def test_who_hears_about_what(self):
        (pk, got) = self.new(lambda: self.order_for(method="simulated"))
        self.assertEqual(got, {self.me: [], self.artisan: ["shop_order_placed"]})
        _, got = self.new(lambda: self.pay(pk, "decline"))
        self.assertEqual(got, {self.me: [], self.artisan: []})
        _, got = self.new(lambda: self.pay(pk))
        self.assertEqual(got, {self.me: [], self.artisan: ["shop_order_paid"]})
        for step, kind in (("confirm", "order_confirmed"), ("prepare", "order_preparing"), ("dispatch", "order_out"), ("complete", "order_delivered")):
            _, got = self.new(lambda: self.to(pk, step))
            self.assertEqual(got, {self.me: [kind], self.artisan: []}, step)
        self.add(self.pid, 1)
        ready = self.order_for("pickup", key="key-0000000000000002")
        self.to(ready, "confirm", "prepare")
        _, got = self.new(lambda: self.to(ready, "ready"))
        self.assertEqual(got, {self.me: ["order_ready"], self.artisan: []})

    def test_refusals_cancellations_expiry_and_refunds(self):
        paid = self.order_for(method="simulated")
        self.pay(paid)
        _, got = self.new(lambda: self.to(paid, "reject"))
        self.assertEqual(got, {self.me: ["order_refunded", "order_rejected"], self.artisan: []})
        self.add(self.pid, 1)
        mine = self.order_for(key="key-0000000000000002")
        _, got = self.new(lambda: self.cancel(mine))
        self.assertEqual(got, {self.me: [], self.artisan: ["shop_order_cancelled"]})
        self.add(self.pid, 1)
        theirs = self.order_for(key="key-0000000000000003")
        self.to(theirs, "confirm")
        _, got = self.new(lambda: self.to(theirs, "cancel"))
        self.assertEqual(got, {self.me: ["order_cancelled"], self.artisan: []})
        self.add(self.pid, 1)
        stuck = self.order_for(key="key-0000000000000004", method="simulated")
        self.pay(stuck)
        self.to(stuck, "confirm")
        _, got = self.new(lambda: self.call("post", f"{ADMIN_ORDERS}{stuck}/cancel/", self.boss, {"reason": "x"}))
        self.assertEqual(got, {self.me: ["order_admin_cancelled", "order_refunded"], self.artisan: ["shop_order_admin"]})
        self.add(self.pid, 1)
        late = self.order_for(key="key-0000000000000005")
        with tp.later(late, hours=25):
            _, got = self.new(lambda: self.get(late))
        self.assertEqual(got, {self.me: ["order_expired"], self.artisan: ["shop_order_expired"]})

    def test_repeats_make_no_notice_and_notices_hold_only_the_number(self):
        pk = self.order_for(method="simulated")
        self.pay(pk)
        self.to(pk, "confirm")
        total = Notification.objects.count()
        for _ in range(2):
            self.pay(pk)
            self.act(pk, "confirm")
            self.keyed("get", tp.LOOKUP)
        self.assertEqual(Notification.objects.count(), total)
        self.act(pk, "cancel", reason="call me on 07501234567")
        for note in Notification.objects.filter(kind__regex="^(shop_)?order_"):
            self.assertEqual(note.message, f"DK-{pk:06d}")
        self.assertEqual(Notification.objects.filter(user=self.me, kind="order_cancelled").count(), 1)

    def test_application_notices_stay_apart_from_order_notices(self):
        pk = self.order_for()
        self.to(pk, "confirm")
        me = self.call("get", "/api/artisans/me/", self.me).json()
        shop = self.call("get", "/api/artisans/me/", self.artisan).json()
        decisions = Notification.objects.filter(user=self.artisan).exclude(kind__regex="^(shop_)?order_").count()
        self.assertEqual((me["unread_notifications"], me["unread_order_notices"], me["unread_shop_order_notices"]), (0, 1, 0))
        self.assertEqual((shop["unread_notifications"], shop["unread_order_notices"], shop["unread_shop_order_notices"]), (decisions, 0, 1))
        self.assertEqual(self.call("post", "/api/artisans/notifications/", self.me).status_code, 204)  # decisions only
        self.assertEqual(self.call("get", "/api/artisans/me/", self.me).json()["unread_order_notices"], 1)
        self.call("post", "/api/artisans/notifications/?scope=orders", self.me)
        self.assertEqual(self.call("get", "/api/artisans/me/", self.me).json()["unread_order_notices"], 0)
        self.assertEqual(self.call("get", "/api/artisans/me/", self.artisan).json()["unread_shop_order_notices"], 1)  # not the shop's


class AdminRaceTests(TransactionTestCase):
    """Deterministic interleavings: the first transaction is held open, the second must wait."""

    run_threads = tc.CheckoutRaceTests.run_threads
    buyer, body, job, state = tc.CheckoutRaceTests.buyer, tc.CheckoutRaceTests.body, tc.CheckoutRaceTests.job, tc.CheckoutRaceTests.state
    interleave = tc.CheckoutOrderingTests.interleave
    setUp = tc.CheckoutRaceTests.setUp
    placed, end = tp.DeadlineRaceTests.placed, tp.DeadlineRaceTests.end

    def cancel(self, pk):
        return lambda: administration.cancel(User.objects.get(pk=self.boss.pk), pk, "stuck")

    def artisan_step(self, pk, action):
        return lambda: __import__("orders.fulfillment", fromlist=["act"]).act(User.objects.get(pk=self.user.pk), pk, action)

    def test_cancel_before_a_completion(self):
        _, pk = self.placed("cod")
        for action in ("confirm", "prepare", "ready"):
            self.artisan_step(pk, action)()
        cancelled, done = self.interleave(self.cancel(pk), self.artisan_step(pk, "complete"))
        self.assertEqual((cancelled.status, done.get_codes()), ("cancelled", "invalid_transition"))
        self.end("cancelled", "voided", 0)

    def test_completion_before_a_cancel(self):
        _, pk = self.placed("cod")
        for action in ("confirm", "prepare", "ready"):
            self.artisan_step(pk, action)()
        done, cancelled = self.interleave(self.artisan_step(pk, "complete"), self.cancel(pk))
        self.assertEqual((done.status, cancelled.get_codes()), ("delivered", "invalid_transition"))
        self.assertEqual(self.state(), (1, 0, 0))  # the unit left the shop, once

    def test_cancel_before_and_after_a_payment(self):
        me, pk = self.placed()
        cancelled, paid = self.interleave(self.cancel(pk), lambda: checkout.pay(me, pk, "success"))
        self.assertEqual((cancelled.status, paid.get_codes()), ("cancelled", "invalid_transition"))
        self.end("cancelled", "voided", 0)

    def test_payment_before_a_cancel_is_refunded(self):
        me, pk = self.placed()
        paid, cancelled = self.interleave(lambda: checkout.pay(me, pk, "success"), self.cancel(pk))
        self.assertEqual((paid.payment_status, cancelled.payment_status), ("paid", "refunded"))
        self.end("cancelled", "refunded", 0)

    def test_expiry_and_customer_cancellation_against_the_admin(self):
        me, pk = self.placed("cod")
        with tp.later(pk, hours=25):
            expired, cancelled = self.interleave(lambda: checkout.expire_overdue(), self.cancel(pk))
        self.assertEqual(expired, 1)
        self.assertEqual(cancelled.status, "cancelled")
        self.end("cancelled", "voided", 0)

    def test_customer_cancellation_before_the_admin(self):
        me, pk = self.placed("cod")
        first, second = self.interleave(lambda: checkout.cancel_pending(me, pk), self.cancel(pk))
        self.assertEqual((first.status, second.status), ("cancelled", "cancelled"))
        self.end("cancelled", "voided", 0)
        self.assertEqual(AuditLog.objects.filter(action="order_cancelled").count(), 0)

    def test_four_admin_cancels_at_once_do_everything_once(self):
        _, pk = self.placed("cod")
        results = self.run_threads(*[self.cancel(pk) for _ in range(4)])
        self.assertFalse([r for r in results if isinstance(r, Exception)], results)
        self.end("cancelled", "voided", 0)
        self.assertEqual(OrderEvent.objects.filter(to_status="cancelled").count(), 1)
        self.assertEqual(AuditLog.objects.filter(action="order_cancelled").count(), 1)
        self.assertEqual(sorted(Notification.objects.values_list("kind", flat=True)), ["order_admin_cancelled", "shop_order_admin", "shop_order_placed"])


class ExpiryLimitTests(tp.Case):
    def test_a_request_expires_at_most_its_limit_oldest_first(self):
        self.assertEqual(self.call("patch", f"/api/artisans/products/{self.pid}/", self.artisan, {"stock_quantity": 20, "expected_stock_quantity": 5}).status_code, 200)
        made = []
        for n in range(3):
            self.add(self.pid, 1)
            quote = self.preview("pickup").json()
            body = {**self.choice("pickup"), **tc.reviewed(quote)}
            made.append(self.place(body, key=f"key-000000000000000{n}").json()["id"])
        with tp.later(made[-1], hours=25):
            self.assertEqual(checkout.expire_overdue(limit=2), 2)
            self.assertEqual(list(Order.objects.filter(status="cancelled").order_by("pk").values_list("pk", flat=True)), made[:2])
            self.assertEqual(checkout.expire_overdue(limit=2), 1)
            self.assertEqual(checkout.expire_overdue(), 0)
        tp.assert_stock_matches_orders(self)
