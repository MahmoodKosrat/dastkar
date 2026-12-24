"""The Artisan's side: ownership, every transition, money, stock, privacy and races."""

from datetime import timedelta
from unittest import mock

from django.db import connection
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.exceptions import APIException

from accounts.models import User
from accounts.test_rbac import account
from artisans import products
from artisans import services as artisan_services
from artisans.models import BusinessProfile, Product

from . import checkout, fulfillment
from . import test_checkout as tc  # module imports, so their tests are not collected again
from . import test_payments as tp
from .models import Order, OrderEvent

SHOP_ORDERS = "/api/artisans/orders/"


class FulfillmentTests(tp.Case):
    def order_for(self, how="delivery", method="cod", key=tc.KEY):
        quote = self.preview(how, payment_method=method).json()
        r = self.place({**self.choice(how, payment_method=method), **tc.reviewed(quote)}, key=key)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()["id"]

    def act(self, pk, action, user=None, **body):
        return self.call("post", f"{SHOP_ORDERS}{pk}/{action}/", user or self.artisan, body)

    def see(self, pk, user=None):
        return self.call("get", f"{SHOP_ORDERS}{pk}/", user or self.artisan)

    def to(self, pk, *actions):
        for action in actions:
            r = self.act(pk, action, **({"reason": "Out of clay"} if action in ("reject", "cancel") else {}))
            self.assertEqual(r.status_code, 200, f"{action}: {r.content}")
        return r.json()

    def stock(self):
        p = Product.objects.get(pk=self.pid)
        return p.stock_quantity, p.reserved_quantity

    def test_only_the_owning_artisan(self):
        pk = self.order_for()
        for who, code in [(None, 401), (self.me, 403), (self.boss, 403)]:
            self.assertEqual(self.call("get", SHOP_ORDERS, who).status_code, code)
            self.assertEqual(self.call("post", f"{SHOP_ORDERS}{pk}/confirm/", who).status_code, code)
        bare = account("artisan")  # the role without an approved shop
        self.assertEqual(self.call("get", SHOP_ORDERS, bare).status_code, 403)
        other = BusinessProfile.objects.get(user=self.artisan)
        stranger = self.other_artisan()
        self.assertNotEqual(BusinessProfile.objects.get(user=stranger).pk, other.pk)
        self.assertEqual(self.call("get", SHOP_ORDERS, stranger).json()["count"], 0)
        self.assertEqual(self.see(pk, stranger).status_code, 404)
        for action in fulfillment.TARGET:
            self.assertEqual(self.call("post", f"{SHOP_ORDERS}{pk}/{action}/", stranger, {}).status_code, 404, action)
        self.assertEqual(self.act(pk, "teleport").status_code, 404)
        self.assertEqual(Order.objects.get(pk=pk).status, "pending")

    def test_cash_delivery_from_confirmation_to_payment(self):
        pk = self.order_for()
        self.assertEqual(self.see(pk).json()["actions"], ["confirm", "reject"])
        self.assertEqual(self.to(pk, "confirm")["actions"], ["prepare", "cancel"])
        self.assertEqual(self.to(pk, "prepare")["actions"], ["dispatch", "cancel"])
        self.assertError(self.act(pk, "ready"), 409, "invalid_transition")  # it is a delivery
        self.assertEqual(self.to(pk, "dispatch")["actions"], ["complete", "cancel"])
        self.assertEqual((self.stock(), Order.objects.get(pk=pk).payment_status), ((5, 2), "unpaid"))
        done = self.to(pk, "complete")
        self.assertEqual((done["status"], done["payment_status"], done["actions"]), ("delivered", "paid", []))
        self.assertEqual(self.stock(), (3, 0))
        self.to(pk, "complete")  # again: nothing changes
        self.assertEqual((self.stock(), OrderEvent.objects.filter(order=pk).count()), ((3, 0), 5))
        mine = self.get(pk).json()
        self.assertEqual((mine["status"], mine["payment_status"], mine["can_cancel"]), ("delivered", "paid", False))
        self.assertEqual([e["by"] for e in mine["timeline"]], ["customer", "shop", "shop", "shop", "shop"])
        for action in ("confirm", "reject", "prepare", "dispatch", "ready", "cancel"):
            self.assertError(self.act(pk, action, **({"reason": "x"} if action in ("reject", "cancel") else {})), 409, "invalid_transition")

    def test_pickup_and_what_the_customer_then_sees(self):
        pk = self.order_for("pickup")
        self.assertIsNone(self.get(pk).json()["pickup"])
        self.to(pk, "confirm")
        self.assertEqual(self.get(pk).json()["pickup"]["instructions"], "Ring twice")
        self.to(pk, "prepare")
        self.assertError(self.act(pk, "dispatch"), 409, "invalid_transition")
        self.assertEqual(self.to(pk, "ready", "complete")["status"], "delivered")

    def test_every_wrong_step_is_refused(self):
        pk = self.order_for()
        allowed = {
            "pending": {"confirm", "reject"}, "confirmed": {"prepare", "cancel"}, "preparing": {"dispatch", "cancel"},
            "out_for_delivery": {"complete", "cancel"},
        }  # fmt: skip
        for step in ("confirm", "prepare", "dispatch", None):
            now = Order.objects.get(pk=pk).status
            for action in fulfillment.TARGET:
                if action in allowed[now] or fulfillment.TARGET[action] == now:
                    continue
                r = self.act(pk, action, **({"reason": "x"} if action in ("reject", "cancel") else {}))
                self.assertError(r, 409, "invalid_transition")
            self.assertEqual(Order.objects.get(pk=pk).status, now)
            if step:
                self.to(pk, step)

    def test_a_reason_is_required_and_reaches_the_customer(self):
        pk = self.order_for(method="simulated")
        self.pay(pk)
        for body in ({}, {"reason": "   "}):
            self.assertCode(self.act(pk, "reject", **body), "required", "reason")
        self.assertEqual(self.act(pk, "reject", reason="x" * 501).status_code, 400)
        self.assertEqual(self.act(pk, "confirm", status="delivered").status_code, 400)  # no fields
        r = self.act(pk, "reject", reason="Sold out_expired")
        self.assertEqual((r.json()["status"], r.json()["payment_status"], self.stock()), ("rejected", "refunded", (5, 0)))
        self.assertEqual(self.act(pk, "reject", reason="again").status_code, 200)
        mine = self.get(pk).json()
        self.assertEqual((mine["cancel_reason"], mine["timeline"][-1]["by"]), ("Sold out_expired", "shop"))
        self.assertEqual(OrderEvent.objects.filter(order=pk, to_status="rejected").count(), 1)
        self.assertError(self.pay(pk), 409, "invalid_transition")  # not "expired", whatever the text says
        self.assertError(self.cancel(pk), 409, "invalid_transition")

    def test_cancelling_after_confirmation_releases_and_refunds(self):
        pk = self.order_for(method="simulated")
        self.pay(pk)
        self.to(pk, "confirm", "prepare")
        done = self.to(pk, "cancel")
        self.assertEqual((done["status"], done["payment_status"], self.stock()), ("cancelled", "refunded", (5, 0)))
        self.to(pk, "cancel")
        self.assertEqual(self.stock(), (5, 0))
        tp.assert_stock_matches_orders(self)

    def test_unpaid_expired_and_customer_cancelled_orders_cannot_be_confirmed(self):
        pk = self.order_for(method="simulated")
        self.assertEqual(self.see(pk).json()["actions"], ["reject"])
        self.assertError(self.act(pk, "confirm"), 409, "payment_required")
        self.pay(pk, "decline")
        self.assertError(self.act(pk, "confirm"), 409, "payment_required")
        with tp.later(pk, minutes=31):
            self.assertError(self.act(pk, "confirm"), 409, "order_expired")
        self.assertEqual((Order.objects.get(pk=pk).status, self.stock()), ("cancelled", (5, 0)))
        self.assertError(self.act(pk, "confirm"), 409, "invalid_transition")  # never revived
        self.add(self.pid, 1)
        other = self.order_for(key="key-0000000000000002")
        self.cancel(other)
        self.assertError(self.act(other, "confirm"), 409, "invalid_transition")
        self.assertError(self.act(other, "cancel", reason="x"), 409, "invalid_transition")  # not the shop's cancellation

    def test_listing_expires_first_and_confirmed_orders_never_expire(self):
        pk = self.order_for()
        self.add(self.pid, 1)
        kept = self.order_for(key="key-0000000000000002")
        self.to(kept, "confirm")
        with tp.later(pk, hours=25):
            rows = self.call("get", SHOP_ORDERS, self.artisan).json()["results"]
        self.assertEqual({o["id"]: o["status"] for o in rows}, {pk: "cancelled", kept: "confirmed"})

    def test_closed_and_vacation_shops_take_no_new_orders_but_confirm_existing_ones(self):
        self.assertEqual(self.call("patch", f"/api/artisans/products/{self.pid}/", self.artisan, {"stock_quantity": 20, "expected_stock_quantity": 5}).status_code, 200)
        first = self.order_for()
        self.add(self.pid, 1)
        second = self.order_for(key="key-0000000000000002")
        self.add(self.pid, 1)
        body = {**self.choice(), **tc.reviewed(self.preview().json())}  # reviewed while the shop was open
        for availability, pk in (("closed", first), ("vacation", second)):
            self.shop(availability=availability)
            self.assertError(self.place(body, key="key-0000000000000009"), 409, "shop_cannot_accept_orders")
            self.assertEqual(self.see(pk).json()["actions"], ["confirm", "reject"])
            self.assertEqual(self.to(pk, "confirm")["status"], "confirmed")
        self.assertEqual(self.to(first, "prepare", "dispatch", "complete")["status"], "delivered")
        self.assertEqual(Order.objects.count(), 2)

    def test_a_restricted_artisan_cannot_confirm_but_can_reject_and_finish(self):
        confirmed = self.order_for()
        self.to(confirmed, "confirm")
        self.add(self.pid, 1)
        pending = self.order_for(key="key-0000000000000002")
        profile = BusinessProfile.objects.get(user=self.artisan)
        self.call("post", f"/api/admin/artisans/profiles/{profile.pk}/restriction/", self.reviewer, {"reason": "x"})
        self.assertEqual(self.see(pending).json()["actions"], ["reject"])
        self.assertError(self.act(pending, "confirm"), 409, "selling_restricted")
        self.assertEqual(self.to(confirmed, "prepare", "dispatch", "complete")["status"], "delivered")
        self.assertEqual(self.to(pending, "reject")["status"], "rejected")
        tp.assert_stock_matches_orders(self)

    def test_made_to_order_lines_hold_and_consume_nothing(self):
        made = self.live(title="Made", price_iqd=4000, stock_quantity=None, production_mode="made_to_order", prep_time_value=2, prep_time_unit="days")
        self.add(made, 3)
        pk = self.order_for()
        self.to(pk, "confirm", "prepare", "dispatch", "complete")
        p = Product.objects.get(pk=made)
        self.assertEqual((p.stock_quantity, p.reserved_quantity, self.stock()), (None, 0, (3, 0)))

    def test_customer_details_before_and_after_confirmation(self):
        pk = self.order_for()
        private = ("House 4", self.address_phone(), self.me.email, self.me.phone_number, "idempotency", "fingerprint")
        for body in (self.see(pk).content.decode(), self.call("get", SHOP_ORDERS, self.artisan).content.decode()):
            for secret in private:
                self.assertNotIn(secret, body)
        before = self.see(pk).json()
        self.assertEqual((before["address"], sorted(before["area"])), (None, ["city", "district"]))
        after = self.to(pk, "confirm")
        self.assertEqual((after["address"]["details"], after["address"]["phone"]), ("House 4", self.address_phone()))
        for secret in (self.me.email, self.me.phone_number):
            self.assertNotIn(secret, self.see(pk).content.decode())
        self.assertIsNone(self.to(pk, "cancel")["address"])  # hidden again

    def address_phone(self):
        return Order.objects.exclude(phone="").first().phone

    def other_artisan(self):
        me = account("artisan")
        mine = BusinessProfile.objects.get(user=self.artisan)
        fields = {f.attname: getattr(mine, f.attname) for f in BusinessProfile._meta.concrete_fields if f.name not in ("id", "user", "slug", "application")}
        application = mine.application
        application.pk, application.user, application.slug = None, me, "another-shop"
        application.save()
        BusinessProfile.objects.create(user=me, slug="another-shop", application=application, **fields)
        return me

    def test_filters_and_constant_queries(self):
        self.assertEqual(self.call("patch", f"/api/artisans/products/{self.pid}/", self.artisan, {"stock_quantity": 20, "expected_stock_quantity": 5}).status_code, 200)
        first = self.order_for()
        self.add(self.pid, 1)
        second = self.order_for("pickup", key="key-0000000000000002")
        self.to(second, "confirm")

        def ids(query):
            return [o["id"] for o in self.call("get", SHOP_ORDERS + query, self.artisan).json()["results"]]

        self.assertEqual((ids(""), ids("?state=new"), ids("?state=active"), ids("?state=past")), ([second, first], [first], [second], []))
        self.assertEqual(ids("?status=confirmed"), [second])
        for query, field in (("?state=all", "state"), ("?status=nope", "status")):
            self.assertCode(self.call("get", SHOP_ORDERS + query, self.artisan), "invalid", field)

        def queries():
            with CaptureQueriesContext(connection) as seen:
                ids("")
            return len(seen)

        two = queries()
        for n in range(3, 6):
            self.add(self.pid, 1)
            self.order_for(key=f"key-000000000000000{n}")
        self.assertEqual(queries(), two)

    # --- an edit made from an old figure (N1) ---

    def edit(self, **data):
        """A change as the service takes it: the refusal's code, or None."""
        try:
            products.update_product(User.objects.get(pk=self.artisan.pk), self.pid, data)
        except APIException as e:
            codes = e.get_codes()
            return codes if isinstance(codes, str) else next(iter(codes.values()))[0]

    def patch_product(self, **data):
        return self.call("patch", f"/api/artisans/products/{self.pid}/", self.artisan, data)

    def test_a_figure_seen_before_a_delivery_cannot_bring_sold_stock_back(self):
        pk = self.order_for()
        self.to(pk, "confirm", "prepare", "dispatch", "complete")  # two of the five leave the shop
        self.assertEqual((self.edit(stock_quantity=5, expected_stock_quantity=5), self.stock()), ("stock_changed", (3, 0)))
        self.assertEqual((self.edit(stock_quantity=7, expected_stock_quantity=3), self.stock()), (None, (7, 0)))

    def test_new_reservations_are_not_a_change_of_stock(self):
        self.order_for()
        self.assertEqual((self.edit(stock_quantity=6, expected_stock_quantity=5), self.stock()), (None, (6, 2)))
        self.assertEqual((self.edit(stock_quantity=1, expected_stock_quantity=6), self.stock()), ("below_reserved", (6, 2)))

    def test_a_refused_figure_saves_nothing_at_all(self):
        self.assertEqual(self.patch_product(title="New name").status_code, 200)  # no stock, so no figure to send
        pk = self.order_for()
        self.to(pk, "confirm", "prepare", "dispatch", "complete")
        r = self.patch_product(title="Other", price_iqd=11000, stock_quantity=9, expected_stock_quantity=5)
        self.assertError(r, 409, "stock_changed")
        p = Product.objects.get(pk=self.pid)
        self.assertEqual((p.title, p.price_iqd, p.stock_quantity), ("New name", 10000, 3))

    def test_a_change_of_stock_must_say_which_figure_was_seen(self):
        self.assertCode(self.patch_product(stock_quantity=8), "required", "expected_stock_quantity")
        self.assertCode(self.patch_product(title="x", expected_stock_quantity=5), "not_applicable", "expected_stock_quantity")
        for bad in (5.0, True, "many", -1):
            self.assertCode(self.patch_product(stock_quantity=8, expected_stock_quantity=bad), "invalid" if bad != -1 else "min_value", "expected_stock_quantity")
        new = {"subcategory": Product.objects.get(pk=self.pid).subcategory_id, "title": "T", "expected_stock_quantity": 1}
        self.assertCode(self.call("post", "/api/artisans/products/", self.artisan, new), "unknown_field", "expected_stock_quantity")
        self.assertEqual(self.stock(), (5, 0))

    def test_switching_to_made_to_order_clears_stock_only_from_the_figure_seen(self):
        made = {"production_mode": "made_to_order", "prep_time_value": 2, "prep_time_unit": "days"}
        self.assertCode(self.patch_product(**made), "required", "expected_stock_quantity")  # it would clear five units
        self.assertError(self.patch_product(**made, stock_quantity=None, expected_stock_quantity=4), 409, "stock_changed")
        self.assertEqual(self.stock(), (5, 0))
        self.assertEqual(self.patch_product(**made, stock_quantity=None, expected_stock_quantity=5).status_code, 200)
        self.assertEqual(self.patch_product(**made, stock_quantity=None, expected_stock_quantity=None).status_code, 200)
        back = {"production_mode": "ready_made", "stock_quantity": 4, "expected_stock_quantity": None}
        self.assertEqual(self.patch_product(**back).status_code, 200)
        # An editor opened while it was made to order may not clear the stock it never showed.
        self.assertError(self.patch_product(**made, stock_quantity=None, expected_stock_quantity=None), 409, "stock_changed")
        self.assertEqual(self.stock(), (4, 0))

    def everything(self):
        product = Product.objects.get(pk=self.pid)
        return Product.objects.filter(pk=self.pid).values().get(), list(product.values.values_list("definition_id", "text_value"))

    def test_a_refused_figure_leaves_every_field_and_attribute_as_it_was(self):
        self.define()
        self.assertEqual(self.patch_product(attributes={"materials": "Clay"}).status_code, 200)
        common = {"title": "Other", "price_iqd": 11000, "discount_price_iqd": 9000, "subcategory": self.candles.pk,
                  "is_available": False, "is_customizable": True, "attributes": {"materials": "Wax"}}  # fmt: skip
        made = {"production_mode": "made_to_order", "prep_time_value": 2, "prep_time_unit": "days", "stock_quantity": None}
        before = self.everything()
        for change in ({"stock_quantity": 9}, made):
            self.assertError(self.patch_product(**common, **change, expected_stock_quantity=4), 409, "stock_changed")
            self.assertEqual(self.everything(), before, change)
        r = self.patch_product(**common, **made, expected_stock_quantity=5)  # the same, from the figure that is true
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotEqual(self.everything(), before)

    def test_a_change_refused_for_another_reason_leaves_the_stock(self):
        before = self.everything()
        r = self.patch_product(stock_quantity=9, expected_stock_quantity=5, attributes={"unknown": "x"})
        self.assertEqual((r.status_code, self.everything()), (400, before))


class FulfillmentRaceTests(TransactionTestCase):
    """Deterministic interleavings: the first transaction is held open, the second must wait."""

    run_threads = tc.CheckoutRaceTests.run_threads
    buyer, body, job, state = tc.CheckoutRaceTests.buyer, tc.CheckoutRaceTests.body, tc.CheckoutRaceTests.job, tc.CheckoutRaceTests.state
    interleave = tc.CheckoutOrderingTests.interleave
    setUp = tc.CheckoutRaceTests.setUp
    placed, end = tp.DeadlineRaceTests.placed, tp.DeadlineRaceTests.end

    def confirm(self, pk):
        return lambda: fulfillment.act(User.objects.get(pk=self.user.pk), pk, "confirm")

    def test_confirmation_before_a_customer_cancellation(self):
        me, pk = self.placed("cod")
        confirmed, cancelled = self.interleave(self.confirm(pk), lambda: checkout.cancel_pending(me, pk))
        self.assertEqual((confirmed.status, cancelled.get_codes()), ("confirmed", "invalid_transition"))
        self.end("confirmed", "unpaid", 1)

    def test_customer_cancellation_before_a_confirmation(self):
        me, pk = self.placed("cod")
        _, confirmed = self.interleave(lambda: checkout.cancel_pending(me, pk), self.confirm(pk))
        self.assertEqual(confirmed.get_codes(), "invalid_transition")
        self.end("cancelled", "voided", 0)

    def test_expiry_before_a_confirmation(self):
        _, pk = self.placed("cod")
        with tp.later(pk, hours=25):
            expired, confirmed = self.interleave(lambda: checkout.expire_overdue(), self.confirm(pk))
        self.assertEqual((expired, confirmed.get_codes()), (1, "invalid_transition"))
        self.end("cancelled", "voided", 0)

    def test_confirmation_before_the_deadline_passes(self):
        _, pk = self.placed("cod")
        created = Order.objects.get(pk=pk).created_at
        clock = {"now": created + timedelta(hours=23)}
        with mock.patch("django.utils.timezone.now", side_effect=lambda: clock["now"]):
            def expire():
                clock["now"] = created + timedelta(hours=25)
                return checkout.expire_overdue()

            confirmed, expired = self.interleave(self.confirm(pk), expire)
        self.assertEqual((confirmed.status, expired), ("confirmed", 0))
        self.end("confirmed", "unpaid", 1)

    def test_confirmation_waits_for_a_payment(self):
        me, pk = self.placed()
        _, confirmed = self.interleave(lambda: checkout.pay(me, pk, "success"), self.confirm(pk))
        self.assertEqual(confirmed.status, "confirmed")
        self.end("confirmed", "paid", 1)

    def test_a_restriction_committing_first_stops_the_confirmation(self):
        _, pk = self.placed("cod")
        boss = User.objects.get(pk=self.boss.pk)
        _, confirmed = self.interleave(lambda: artisan_services.set_restriction(boss, self.profile.pk, "x"), self.confirm(pk))
        self.assertEqual(confirmed.get_codes(), "selling_restricted")
        self.end("pending", "unpaid", 1)

    def test_completing_four_times_at_once_consumes_once(self):
        _, pk = self.placed("cod")
        artisan = User.objects.get(pk=self.user.pk)
        for action in ("confirm", "prepare", "ready"):
            fulfillment.act(artisan, pk, action)
        results = self.run_threads(*[lambda: fulfillment.act(artisan, pk, "complete") for _ in range(4)])
        self.assertFalse([r for r in results if isinstance(r, Exception)], results)
        self.assertEqual(self.state(), (1, 0, 0))  # the one unit left the shop
        self.assertEqual(OrderEvent.objects.filter(to_status="delivered").count(), 1)

    def ready_order(self):
        """One unit of five is reserved for a pickup order the shop has made ready."""
        Product.objects.filter(pk=self.product.pk).update(stock_quantity=5)
        _, pk = self.placed("cod")
        artisan = User.objects.get(pk=self.user.pk)
        for action in ("confirm", "prepare", "ready"):
            fulfillment.act(artisan, pk, action)
        return pk, lambda: fulfillment.act(artisan, pk, "complete")

    def stock_edit(self, stock, seen):
        data = {"stock_quantity": stock, "expected_stock_quantity": seen}
        return lambda: products.update_product(User.objects.get(pk=self.user.pk), self.product.pk, data)

    def test_a_completion_committing_first_refuses_the_old_figure(self):
        _, complete = self.ready_order()
        done, edit = self.interleave(complete, self.stock_edit(9, 5))
        self.assertEqual(self.state(), (1, 4, 0), edit)
        self.assertEqual((done.status, edit.get_codes()), ("delivered", "stock_changed"))

    def test_an_edit_committing_first_loses_nothing_to_the_completion(self):
        _, complete = self.ready_order()
        _, done = self.interleave(self.stock_edit(9, 5), complete)
        self.assertEqual((done.status, self.state()), ("delivered", (1, 8, 0)))

    def five(self):
        Product.objects.filter(pk=self.product.pk).update(stock_quantity=5)

    def switch(self, seen):
        data = {"production_mode": "made_to_order", "prep_time_value": 2, "prep_time_unit": "days",
                "stock_quantity": None, "expected_stock_quantity": seen}  # fmt: skip
        return lambda: products.update_product(User.objects.get(pk=self.user.pk), self.product.pk, data)

    def row(self):
        p = Product.objects.get(pk=self.product.pk)
        return p.production_mode, p.stock_quantity, p.reserved_quantity

    def test_two_editors_with_one_figure_change_it_once(self):
        self.five()
        _, second = self.interleave(self.stock_edit(9, 5), self.stock_edit(8, 5))
        self.assertEqual((second.get_codes(), self.row()), ("stock_changed", ("ready_made", 9, 0)))

    def test_edits_sent_at_once_from_one_figure_have_one_winner(self):
        self.five()
        results = self.run_threads(*[self.stock_edit(n, 5) for n in (6, 7, 8, 9)])
        refused = [r.get_codes() for r in results if isinstance(r, Exception)]
        won = [r.stock_quantity for r in results if not isinstance(r, Exception)]
        self.assertEqual((refused, len(won)), (["stock_changed"] * 3, 1), results)
        self.assertEqual(self.row(), ("ready_made", won[0], 0))

    def test_an_order_committing_first_keeps_its_unit_from_an_edit(self):
        _, edit = self.interleave(self.job(self.buyer()), self.stock_edit(0, 1))
        self.assertEqual((edit.get_codes(), self.row()), ({"stock_quantity": ["below_reserved"]}, ("ready_made", 1, 1)))

    def test_an_edit_committing_first_leaves_a_new_order_nothing_to_take(self):
        buyer = self.buyer()
        _, order = self.interleave(self.stock_edit(0, 1), self.job(buyer))
        self.assertIsInstance(order, checkout.Blocked)
        self.assertEqual((self.state(), self.row()), ((0, 0, 0), ("ready_made", 0, 0)))

    def test_a_cancellation_committing_first_frees_the_unit_for_an_edit(self):
        self.five()
        me, pk = self.placed("cod")
        self.interleave(lambda: checkout.cancel_pending(me, pk), self.stock_edit(0, 5))
        self.assertEqual(self.row(), ("ready_made", 0, 0))

    def test_an_edit_committing_first_loses_nothing_to_a_cancellation(self):
        self.five()
        me, pk = self.placed("cod")
        self.interleave(self.stock_edit(1, 5), lambda: checkout.cancel_pending(me, pk))
        self.assertEqual(self.row(), ("ready_made", 1, 0))

    def test_an_order_committing_first_stops_the_switch_to_made_to_order(self):
        _, switch = self.interleave(self.job(self.buyer()), self.switch(1))
        self.assertEqual((switch.get_codes(), self.row()), ({"production_mode": ["has_reservations"]}, ("ready_made", 1, 1)))

    def test_an_order_waiting_for_the_switch_reserves_nothing(self):
        buyer = self.buyer()
        _, placed = self.interleave(self.switch(1), self.job(buyer))
        self.assertEqual(self.row(), ("made_to_order", None, 0), placed)
        order, created = placed  # it is still placed, as what the product is by then: made to order
        self.assertEqual((created, order.items.get().production_mode), (True, "made_to_order"))

    def test_goods_leaving_first_refuse_a_switch_made_from_the_old_figure(self):
        _, complete = self.ready_order()
        _, switch = self.interleave(complete, self.switch(5))
        self.assertEqual((switch.get_codes(), self.row()), ("stock_changed", ("ready_made", 4, 0)))
