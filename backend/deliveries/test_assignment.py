"""The directory, offers, withdrawal and reassignment, and the Driver's own actions."""

from datetime import timedelta
from unittest import mock

from dastkar.throttling import prune
from django.utils import timezone

from accounts import services as accounts
from accounts.models import AuditLog, User
from accounts.test_rbac import account
from artisans.models import BusinessProfile, Notification
from orders.models import Order

from .models import Delivery, DriverProfile, PickupPoint
from .tests import Base, accept, offer

PROFILE, POINT, MINE = "/api/driver/profile/", "/api/artisans/pickup-point/", "/api/driver/deliveries/"
PICKUP = {"city": "Erbil", "district": "Iskan", "address": "Workshop 12, Secret Street", "directions": "Blue door"}
PHONE = "+9647509998877"


class AssignCase(Base):
    def setUp(self):
        super().setUp()
        prune(everything=True)  # throttle counters outlive a test
        self.assertEqual(self.call("patch", f"/api/artisans/products/{self.pid}/", self.artisan, {"stock_quantity": 40, "expected_stock_quantity": 5}).status_code, 200)
        self.assertEqual(self.call("put", POINT, self.artisan, PICKUP).status_code, 200)
        # A recipient whose name appears nowhere else, so a leak cannot hide behind the shop's name.
        r = self.call("patch", f"/api/addresses/{self.address}/", self.me, {"recipient_name": "Zhiyan Recipient"})
        self.assertEqual(r.status_code, 200, r.content)
        self.ref = self.ready(self.driver)
        self.made = 0

    def ready(self, driver, available=True):
        r = self.call("patch", PROFILE, driver, {"work_phone": PHONE, "accept_work_phone": True, "available": available})
        self.assertEqual(r.status_code, 200, r.content)
        return DriverProfile.objects.get(user=driver).ref

    def another(self, **kwargs):
        driver = account("driver", **kwargs)
        return driver, self.ready(driver)

    def order(self, *actions, **kwargs):
        self.made += 1
        return self.order_for(*actions, key=f"key-assign-{self.made:011d}", **kwargs)

    def url(self, pk, end="", admin=False):
        return f"/api/{'admin' if admin else 'artisans'}/orders/{pk}/driver{end}/"

    def offer(self, pk, ref=None, attempt=1, admin=False, user=None):
        user = user or (self.boss if admin else self.artisan)
        return self.call("post", self.url(pk, admin=admin), user, {"driver": ref or self.ref, "attempt": attempt})

    def withdraw(self, pk, attempt=1, admin=False, user=None):
        user = user or (self.boss if admin else self.artisan)
        return self.call("post", self.url(pk, "/withdraw", admin), user, {"attempt": attempt})

    def directory(self, pk, query="", admin=False, user=None):
        user = user or (self.boss if admin else self.artisan)
        return self.call("get", self.url(pk, "s", admin) + query, user)

    def attempts(self, pk, admin=False):
        r = self.call("get", self.url(pk, admin=admin), self.boss if admin else self.artisan)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def do(self, attempt_id, action, user=None):
        return self.call("post", f"{MINE}{attempt_id}/{action}/", user or self.driver, {})

    def see(self, attempt_id, user=None):
        return self.call("get", f"{MINE}{attempt_id}/", user or self.driver)

    def offered(self, *actions, ref=None, attempt=1):
        """An order of this shop with an offer: (order id, attempt id)."""
        pk = self.order(*(actions or ("confirm",)))
        r = self.offer(pk, ref, attempt)
        self.assertEqual(r.status_code, 201, r.content)
        return pk, Delivery.objects.get(order_id=pk, attempt_no=attempt).pk

    def other_shop_order(self, pk):
        """A copy of an order that belongs to a second shop."""
        if not hasattr(self, "second_shop"):
            self.second_shop = BusinessProfile.objects.get(user=self.other_artisan())
        order = Order.objects.get(pk=pk)
        self.made += 1
        order.pk, order.shop, order._state.adding = None, self.second_shop, True
        order.idempotency_key = f"key-clone-{self.made:012d}"
        order.save()
        return order.pk


class DirectoryTests(AssignCase):
    def test_only_drivers_who_could_be_offered_now_and_only_a_name_and_reference(self):
        pk = self.order("confirm")
        away, _ = self.another(full_name="Away Driver")
        self.ready(away, available=False)
        account("driver", full_name="No Profile")
        gone, _ = self.another(full_name="Gone Driver")
        User.objects.filter(pk=gone.pk).update(is_active=False)
        for person in (self.me, self.artisan):  # the Customer and the shop's owner, both Drivers
            User.objects.filter(pk=person.pk).update(is_driver=True)
            self.ready(User.objects.get(pk=person.pk))
        _, declined = self.another(full_name="Declined Driver")
        self.assertEqual(self.offer(pk, declined).status_code, 201)
        self.assertEqual(self.do(Delivery.objects.get().pk, "decline", Delivery.objects.get().driver).status_code, 200)
        r = self.directory(pk)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json(), {"results": [{"driver": self.ref, "name": self.driver.full_name}]})
        self.assertEqual(self.directory(pk, "?search=nobody").json(), {"results": []})
        self.assertEqual(len(self.directory(pk, f"?search={self.driver.full_name}").json()["results"]), 1)
        self.assertEqual(self.directory(pk, admin=True).json(), r.json())

    def test_at_most_twenty_without_a_total(self):
        pk = self.order("confirm")
        for n in range(22):
            DriverProfile.objects.create(
                user=account("driver"), available=True, work_phone=PHONE, consent_version="driver-phone-v1", consent_at=timezone.now()
            )
        body = self.directory(pk).json()
        self.assertEqual((len(body["results"]), set(body)), (20, {"results"}))

    def test_only_for_an_order_that_can_be_offered(self):
        pickup = self.order("confirm", how="pickup")
        undisclosed = self.order("confirm", disclose=False)
        pending = self.order()
        good = self.order("confirm")
        for why, pk in [("pickup", pickup), ("undisclosed", undisclosed), ("pending", pending)]:
            with self.subTest(why):
                self.assertError(self.directory(pk), 409, "order_not_assignable")
                self.assertError(self.offer(pk), 409, "order_not_assignable")
        PickupPoint.objects.all().delete()
        self.assertError(self.directory(good), 409, "pickup_point_required")
        self.assertError(self.offer(good), 409, "pickup_point_required")
        self.assertEqual(Delivery.objects.count(), 0)

    def test_permissions_and_ownership(self):
        pk = self.order("confirm")
        stranger = self.other_artisan()
        for url in (self.url(pk, "s"), self.url(pk)):
            for who, code in [(None, 401), (self.me, 403), (self.driver, 403), (self.boss, 403), (stranger, 404)]:
                with self.subTest(url=url, who=who):
                    self.assertEqual(self.call("get", url, who).status_code, code)
        self.assertEqual(self.offer(pk, user=stranger).status_code, 404)
        self.assertEqual(self.offer(pk, user=self.driver).status_code, 403)
        for who, code in [(None, 401), (self.artisan, 403), (account("admin"), 403)]:
            self.assertEqual(self.call("get", self.url(pk, "s", admin=True), who).status_code, code)
            self.assertEqual(self.call("post", self.url(pk, admin=True), who, {"driver": self.ref, "attempt": 1}).status_code, code)
        self.assertEqual(Delivery.objects.count(), 0)

    def test_searches_and_offers_are_rate_limited(self):
        pk = self.order("confirm")
        self.assertEqual([self.directory(pk).status_code for _ in range(31)], [200] * 30 + [429])
        codes = [self.offer(pk).status_code for _ in range(21)]
        self.assertEqual(codes, [201] + [200] * 19 + [429])
        self.assertEqual(self.attempts(pk)["next_attempt"], 2)  # reading is not limited


class OfferTests(AssignCase):
    def test_an_offer_and_its_replay(self):
        pk = self.order("confirm")
        r = self.offer(pk)
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual(
            set(body),
            {"attempt", "state", "outcome", "driver", "offered_at", "accepted_at", "ready_at", "collected_at", "closed_at",
             "failures", "revoked", "actions"},
        )
        self.assertEqual((body["attempt"], body["state"], body["driver"], body["actions"]),
                         (1, "offered", {"name": self.driver.full_name}, ["withdraw"]))  # fmt: skip
        again = self.offer(pk)
        self.assertEqual((again.status_code, again.json()), (200, body))
        row = Delivery.objects.get()
        self.assertEqual((row.pickup_address, row.pickup_district, row.offered_by_id), (PICKUP["address"], "Iskan", self.artisan.pk))
        self.assertEqual(Notification.objects.filter(kind="delivery_offered").count(), 1)

    def test_a_delayed_replay_never_creates_another_attempt(self):
        pk = self.order("confirm")
        self.offer(pk)
        self.assertEqual(self.withdraw(pk).status_code, 200)
        _, second = self.another()
        late = self.offer(pk)  # the first request, arriving again after its attempt closed
        self.assertEqual((late.status_code, late.json()["outcome"]), (200, "withdrawn"))
        self.assertError(self.offer(pk, second, attempt=1), 409, "delivery_changed")
        self.assertError(self.offer(pk, second, attempt=3), 409, "delivery_changed")
        self.assertEqual(Delivery.objects.count(), 1)
        self.assertEqual(self.offer(pk, second, attempt=2).status_code, 201)  # reassignment: a new attempt
        self.assertEqual([a["outcome"] for a in self.attempts(pk)["results"]], ["withdrawn", ""])

    def test_one_open_attempt_per_order(self):
        pk, _ = self.offered()
        _, second = self.another()
        self.assertError(self.offer(pk, second, attempt=2), 409, "driver_assigned")
        self.assertError(self.directory(pk), 409, "driver_assigned")
        self.assertEqual(self.attempts(pk)["blocked"], "driver_assigned")

    def test_no_second_offer_to_a_driver_who_declined_or_released(self):
        for action in ("decline", "release"):
            driver, ref = self.another()
            pk, attempt = self.offered(ref=ref)
            if action == "release":
                self.assertEqual(self.do(attempt, "accept", driver).status_code, 200)
            self.assertEqual(self.do(attempt, action, driver).status_code, 200)
            with self.subTest(action):
                self.assertError(self.offer(pk, ref, attempt=2), 409, "driver_unavailable")
        pk, _ = self.offered()
        self.withdraw(pk)
        self.assertEqual(self.offer(pk, attempt=2).status_code, 201)  # a withdrawn one may be asked again

    def test_five_offers_per_order_in_a_day(self):
        pk = self.order("confirm")
        for n in range(1, 6):
            self.assertEqual(self.offer(pk, attempt=n).status_code, 201)
            self.withdraw(pk, n)
        self.assertError(self.offer(pk, attempt=6), 409, "offer_limit")
        with mock.patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(hours=25)):
            self.assertEqual(self.offer(pk, attempt=6).status_code, 201)

    def test_one_answer_for_every_driver_who_cannot_be_offered(self):
        pk = self.order("confirm")
        away, away_ref = self.another()
        self.ready(away, available=False)
        gone, gone_ref = self.another()
        accounts.change_account(self.boss, gone.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "suspended"})
        User.objects.filter(pk=self.me.pk).update(is_driver=True)
        own = self.ready(User.objects.get(pk=self.me.pk))
        for why, ref in [("unknown", "nobody"), ("unavailable", away_ref), ("suspended", gone_ref), ("own purchase", own)]:
            with self.subTest(why):
                self.assertError(self.offer(pk, ref), 409, "driver_unavailable")
        User.objects.filter(pk=self.artisan.pk).update(is_driver=True)
        self.assertError(self.offer(pk, self.ready(User.objects.get(pk=self.artisan.pk))), 409, "driver_unavailable")
        self.assertEqual(Delivery.objects.count(), 0)

    def test_one_outstanding_offer_per_shop_and_five_per_driver(self):
        first, _ = self.offered()
        second = self.order("confirm")
        self.assertError(self.offer(second), 409, "driver_unavailable")  # this shop already has one waiting
        self.withdraw(first)
        for _ in range(5):
            offer(self.other_shop_order(second), self.driver)
        self.assertEqual(self.directory(second).json(), {"results": []})
        self.assertError(self.offer(second), 409, "driver_unavailable")

    def test_a_driver_with_five_deliveries_takes_no_more(self):
        for _ in range(5):
            pk = self.order("confirm")
            accept(offer(pk, self.driver))
        sixth = self.order("confirm")
        self.assertEqual(self.directory(sixth).json(), {"results": []})
        self.assertError(self.offer(sixth), 409, "driver_unavailable")

    def test_an_unavailable_shop_offers_nothing(self):
        pk = self.order("confirm")
        User.objects.filter(pk=self.artisan.pk).update(is_artisan=False)
        self.assertError(self.offer(pk, admin=True), 409, "shop_unavailable")
        self.assertEqual(self.offer(pk).status_code, 403)

    def test_the_super_admin_may_offer_and_withdraw_but_never_sees_phones(self):
        pk = self.order("confirm")
        r = self.offer(pk, admin=True)
        self.assertEqual(r.status_code, 201, r.content)
        attempt = Delivery.objects.get()
        self.assertEqual(attempt.offered_by_id, self.boss.pk)
        self.assertEqual(self.do(attempt.pk, "accept").status_code, 200)
        self.assertEqual(self.attempts(pk)["results"][0]["driver"], {"name": self.driver.full_name, "work_phone": PHONE})
        seen = self.attempts(pk, admin=True)
        self.assertEqual(seen["results"][0]["driver"], {"name": self.driver.full_name})
        self.assertNotIn("Secret Street", str(seen))
        self.assertEqual(self.withdraw(pk, admin=True).status_code, 200)
        self.assertEqual(self.attempts(pk)["results"][0]["driver"], {"name": self.driver.full_name})  # access ended

    def test_withdrawal(self):
        pk, attempt = self.offered()
        self.assertEqual(self.withdraw(pk, user=self.other_artisan()).status_code, 404)
        self.assertEqual(self.withdraw(pk, 2).status_code, 404)
        self.assertEqual(self.call("post", self.url(pk, "/withdraw"), self.artisan, {}).status_code, 400)
        self.assertEqual(self.call("post", self.url(pk), self.artisan, {"driver": self.ref}).status_code, 400)
        self.do(attempt, "accept")
        for _ in range(2):
            self.assertEqual(self.withdraw(pk).json()["outcome"], "withdrawn")
        self.assertEqual(Notification.objects.filter(kind="delivery_withdrawn").count(), 1)
        other, second = self.offered()
        self.do(second, "decline")
        self.assertError(self.withdraw(other), 409, "delivery_closed")


class DriverActionTests(AssignCase):
    def test_what_each_stage_shows(self):
        pk, attempt = self.offered("confirm", "prepare")
        order = Order.objects.get(pk=pk)
        offered = self.see(attempt).json()
        self.assertEqual(
            set(offered),
            {"id", "state", "outcome", "order_number", "shop_name", "dropoff", "pickup", "item_count", "cash_to_collect_iqd",
             "offered_at", "closed_at", "actions"},
        )  # fmt: skip
        self.assertEqual((offered["pickup"], offered["dropoff"]), ({"city": "Erbil", "district": "Iskan"}, {"city": "Erbil", "district": "Ankawa"}))
        self.assertEqual((offered["item_count"], offered["cash_to_collect_iqd"], offered["actions"]), (1, order.total_iqd, ["accept", "decline"]))
        self.assertEqual(self.do(attempt, "accept").status_code, 200)
        held = self.see(attempt).json()
        self.assertEqual(held["pickup"], PICKUP)
        self.assertEqual((held["shop_phone"], held["actions"]), (order.shop_phone, ["release"]))
        self.assertEqual(held["items"], [{"custom": False, "title": order.items.get().title, "quantity": 1}])
        for body in (offered, held):
            for secret in (order.recipient_name, order.phone, order.details, self.me.email, self.me.phone_number):
                self.assertNotIn(secret, str(body))
        self.assertEqual(self.do(attempt, "release").status_code, 200)
        closed = self.see(attempt).json()
        self.assertEqual(
            set(closed), {"id", "state", "outcome", "order_number", "shop_name", "dropoff", "offered_at", "closed_at", "actions"}
        )
        self.assertNotIn("Secret Street", str(closed))

    def test_lists_hold_only_the_callers_own(self):
        _, first = self.offered()
        other, ref = self.another()
        _, second = self.offered(ref=ref)

        def ids(state, user=None):
            r = self.call("get", f"{MINE}?state={state}", user or self.driver)
            self.assertEqual(r.status_code, 200, r.content)
            return [a["id"] for a in r.json()["results"]]

        self.assertEqual((ids("offers"), ids("active"), ids("history")), ([first], [], []))
        self.assertEqual(ids("offers", other), [second])
        self.do(first, "accept")
        self.assertEqual((ids("offers"), ids("active")), ([], [first]))
        self.do(first, "release")
        self.assertEqual((ids("active"), ids("history")), ([], [first]))
        self.assertEqual(self.call("get", f"{MINE}?state=x", self.driver).status_code, 400)
        for path in (MINE, f"{MINE}{second}/"):
            for who, code in [(None, 401), (self.me, 403), (self.artisan, 403), (self.boss, 403)]:
                self.assertEqual(self.call("get", path, who).status_code, code)
        self.assertEqual(self.see(second).status_code, 404)
        for action in ("accept", "decline", "release"):
            self.assertEqual(self.do(second, action).status_code, 404, action)
        self.assertEqual(self.do(first, "teleport").status_code, 404)

    def test_repeats_change_nothing_and_conflicts_are_refused(self):
        _, attempt = self.offered()
        self.assertError(self.do(attempt, "release"), 409, "invalid_transition")
        for _ in range(2):
            self.assertEqual(self.do(attempt, "accept").json()["state"], "accepted")
        self.assertError(self.do(attempt, "decline"), 409, "invalid_transition")
        for _ in range(2):
            self.assertEqual(self.do(attempt, "release").json()["outcome"], "released")
        for action in ("accept", "decline"):
            self.assertError(self.do(attempt, action), 409, "delivery_closed")
        _, second = self.offered()
        for _ in range(2):
            self.assertEqual(self.do(second, "decline").json()["outcome"], "declined")
        self.assertError(self.do(second, "accept"), 409, "delivery_closed")
        for kind in ("accepted", "released", "declined"):
            expected = {"accepted": 1, "released": 1, "declined": 1}[kind]
            self.assertEqual(Notification.objects.filter(kind=f"shop_order_driver_{kind}").count(), expected, kind)

    def test_accepting_reads_the_limit_the_phone_and_the_shop_but_not_availability(self):
        pk, attempt = self.offered()
        self.ready(self.driver, available=False)  # availability affects new offers only
        User.objects.filter(pk=self.artisan.pk).update(is_artisan=False)
        self.assertError(self.do(attempt, "accept"), 409, "shop_unavailable")
        User.objects.filter(pk=self.artisan.pk).update(is_artisan=True)
        self.call("patch", PROFILE, self.driver, {"work_phone": "", "available": False})
        self.assertError(self.do(attempt, "accept"), 409, "work_phone_required")
        self.ready(self.driver, available=False)
        for _ in range(5):
            accept(offer(self.other_shop_order(pk), self.driver))
        self.assertError(self.do(attempt, "accept"), 409, "delivery_limit")
        self.assertIsNone(Delivery.objects.get(pk=attempt).accepted_at)

    def test_revocation_ends_access_including_replays(self):
        _, attempt = self.offered()
        self.do(attempt, "accept")
        boss = User.objects.get(pk=self.boss.pk)
        accounts.change_account(boss, self.driver.pk, AuditLog.Action.ACCOUNT_UPDATED, {"is_driver": False})
        self.assertEqual((self.see(attempt).status_code, self.do(attempt, "accept").status_code), (403, 403))
        accounts.change_account(boss, self.driver.pk, AuditLog.Action.ACCOUNT_UPDATED, {"is_driver": True})
        self.assertEqual((self.see(attempt).status_code, self.do(attempt, "accept").status_code), (404, 404))
        self.assertEqual(self.do(attempt, "release").status_code, 404)
        for state in ("offers", "active", "history"):
            self.assertEqual(self.call("get", f"{MINE}?state={state}", self.driver).json()["count"], 0)
