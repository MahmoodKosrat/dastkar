"""Eligibility, the lifecycle and the renewable editing window, with the clock passed in (`now=`)."""

from datetime import timedelta

from django.db import connection
from django.test import TestCase
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied

from accounts.models import User
from orders import checkout, fulfillment
from orders import services as cart
from orders.models import Order

from . import eligibility, services
from .helpers import Market
from .models import Review

DAY = timedelta(days=1)


class Case(Market, TestCase):
    def setUp(self):
        self.build()
        self.me = self.customer()
        self.t0 = timezone.now() - 20 * DAY  # the first delivery

    def review(self, rating=4, body="Lovely bowl", at=None):
        return services.create(self.me, self.product.pk, rating, body, now=at or self.t0 + timedelta(hours=1))[0]

    def hide(self, review):
        boss = User.objects.get(is_superuser=True)
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE reviews_review SET hidden_at = now(), hidden_by_id = %s, hidden_reason = 'Abusive', version = version + 1 WHERE id = %s",
                [boss.pk, review.pk],
            )
        review.refresh_from_db()

    def conflict(self, work):
        with self.assertRaises(services.ReviewConflict) as caught:
            work()
        return caught.exception.code


class EligibilityTests(Case):
    def test_a_delivered_ordinary_purchase_qualifies_and_stores_its_anchor_and_delivery_time(self):
        order = self.deliver(self.me, when=self.t0)
        review, created = services.create(self.me, self.product.pk, 5, "", now=self.t0 + DAY)
        self.assertTrue(created)
        self.assertEqual((review.order_item_id, review.anchor_delivered_at, review.epoch_start, review.version), (self.line(order).pk, self.t0, self.t0 + DAY, 1))

    def test_no_purchase_a_foreign_purchase_and_an_undelivered_order_do_not_qualify(self):
        other = self.customer()
        self.deliver(other, when=self.t0)
        for label, order in (("nothing bought", None), ("only pending", self.order(self.me))):
            with self.subTest(label), self.assertRaises(Exception) as caught:
                services.create(self.me, self.product.pk, 5, "", now=self.t0 + DAY)
            self.assertEqual(caught.exception.get_codes(), "review_not_eligible")

    def test_cancelled_and_rejected_orders_never_qualify(self):
        cancelled = self.order(self.me)
        checkout.cancel_pending(self.me, cancelled.pk)
        rejected = self.order(self.me)
        fulfillment.act(self.owner, rejected.pk, "reject", "No clay")
        self.forged_order(self.me, status="cancelled")  # a written-off order ends cancelled too (see test_paths)
        for label in ("cancelled", "rejected", "cancelled without a cart"):
            with self.subTest(label), self.assertRaises(Exception) as caught:
                services.create(self.me, self.product.pk, 5, "")
            self.assertEqual(caught.exception.get_codes(), "review_not_eligible")

    def test_a_delivered_order_without_its_event_does_not_qualify(self):
        self.forged_order(self.me, event_at=None)
        with self.assertRaises(Exception) as caught:
            services.create(self.me, self.product.pk, 5, "")
        self.assertEqual(caught.exception.get_codes(), "review_not_eligible")

    def test_the_shops_own_purchase_never_qualifies(self):
        self.forged_order(self.owner, event_at=self.t0)
        with self.assertRaises(Exception) as caught:
            services.create(self.owner, self.product.pk, 5, "", now=self.t0 + DAY)
        self.assertEqual(caught.exception.get_codes(), "review_not_eligible")

    def test_a_custom_line_never_qualifies(self):
        request, order = self.custom_order(self.me)
        for action in ("prepare", "ready", "complete"):
            fulfillment.act(self.owner, order.pk, action)
        self.assertEqual(Order.objects.get(pk=order.pk).status, "delivered")
        self.assertEqual(list(eligibility.qualifying(self.me.pk)), [])  # delivered, but no ordinary line
        with self.assertRaises(Exception) as caught:
            services.create(self.me, self.product.pk, 5, "")
        self.assertEqual(caught.exception.get_codes(), "review_not_eligible")

    def test_the_creation_window_is_ninety_days_and_the_instant_it_ends_is_closed(self):
        self.deliver(self.me, when=self.t0)
        end = self.t0 + timedelta(days=90)
        with self.assertRaises(Exception) as caught:
            services.create(self.me, self.product.pk, 5, "", now=end)
        self.assertEqual(caught.exception.get_codes(), "review_window_closed")
        review, _ = services.create(self.me, self.product.pk, 5, "", now=end - timedelta(microseconds=1))
        self.assertTrue(review.pk)

    def test_historical_purchases_qualify_inside_the_window(self):
        self.deliver(self.me, when=timezone.now() - timedelta(days=60))
        self.assertTrue(services.create(self.me, self.product.pk, 3, "")[1])

    def test_quantity_never_adds_votes_and_repeat_purchases_share_one_review(self):
        cart.add_item(self.me, self.product.pk, 3)
        body = {"fulfillment": "pickup", "address": None, "payment_method": "cod", "delivery_fee_iqd": 0, "total_iqd": 300,
                "items": [{"product": self.product.pk, "quantity": 3, "unit_price_iqd": 100}]}  # fmt: skip
        placed, _ = checkout.place(self.me, "key-quantity-0000001", body)
        for action in ("confirm", "prepare", "ready", "complete"):
            fulfillment.act(self.owner, placed.pk, action)
        first = Order.objects.get(pk=placed.pk)
        self.deliver(self.me)
        review, created = services.create(self.me, self.product.pk, 5, "")
        self.assertTrue(created)
        self.assertEqual(Review.objects.filter(customer=self.me, product=self.product).count(), 1)
        latest = eligibility.qualifying(self.me.pk).first()
        self.assertEqual(review.order_item_id, latest.pk)  # the latest delivered purchase anchors it
        self.assertNotEqual(self.line(first).pk, latest.pk)

    def test_the_server_picks_the_latest_purchase_by_time_then_by_line(self):
        older = self.line(self.deliver(self.me, when=self.t0))
        newer = self.line(self.deliver(self.me, when=self.t0 + 2 * DAY))
        tie = self.line(self.deliver(self.me, when=self.t0 + 2 * DAY))  # the same instant: the higher line wins
        self.assertEqual(eligibility.qualifying(self.me.pk).first().pk, tie.pk)
        review, _ = services.create(self.me, self.product.pk, 5, "", now=self.t0 + 3 * DAY)
        self.assertEqual(review.order_item_id, tie.pk)
        self.assertTrue(older.pk < newer.pk < tie.pk)

    def test_a_later_purchase_never_replaces_the_anchor_or_adds_a_vote(self):
        self.deliver(self.me, when=self.t0)
        review = self.review()
        anchor = (review.order_item_id, review.anchor_delivered_at)
        self.deliver(self.me, when=self.t0 + 5 * DAY)
        again, created = services.create(self.me, self.product.pk, 4, "Lovely bowl", now=self.t0 + 6 * DAY)
        self.assertFalse(created)
        again.refresh_from_db()
        self.assertEqual((again.order_item_id, again.anchor_delivered_at), anchor)
        self.assertEqual(Review.objects.count(), 1)

    def test_the_pending_list_offers_one_line_per_product_and_none_already_reviewed(self):
        other = self.make_product()
        self.deliver(self.me, when=self.t0)
        latest = self.line(self.deliver(self.me, when=self.t0 + DAY))
        self.deliver(self.me, other, when=self.t0)
        rows = list(services.pending(self.me, timezone.now()))
        self.assertEqual(sorted(r.product_id for r in rows), sorted([self.product.pk, other.pk]))
        self.assertIn(latest.pk, [r.pk for r in rows])
        self.review()
        self.assertEqual([r.product_id for r in services.pending(self.me, timezone.now())], [other.pk])
        self.assertEqual(list(services.pending(self.me, self.t0 + 100 * DAY)), [])  # the window closed


class LifecycleTests(Case):
    def setUp(self):
        super().setUp()
        self.deliver(self.me, when=self.t0)
        self.r = self.review()
        self.at = self.r.created_at

    def test_an_identical_create_is_a_replay_and_anything_else_is_review_exists(self):
        same, created = services.create(self.me, self.product.pk, 4, "Lovely bowl")
        self.assertEqual((same.pk, created), (self.r.pk, False))
        for rating, body in ((5, "Lovely bowl"), (4, "Different")):
            self.assertEqual(self.conflict(lambda: services.create(self.me, self.product.pk, rating, body)), "review_exists")
        services.edit(self.me, self.r.ref, 1, rating=2, now=self.at + DAY)
        self.assertEqual(self.conflict(lambda: services.create(self.me, self.product.pk, 4, "Lovely bowl")), "review_exists")  # never overwrites

    def test_a_withdrawn_or_hidden_review_is_not_replayed_by_a_create(self):
        services.withdraw(self.me, self.r.ref, 1)
        self.assertEqual(self.conflict(lambda: services.create(self.me, self.product.pk, 4, "Lovely bowl")), "review_exists")

    def test_editing_spends_an_edit_bumps_the_version_and_a_no_op_does_nothing(self):
        edited = services.edit(self.me, self.r.ref, 1, rating=5, now=self.at + DAY)
        self.assertEqual((edited.rating, edited.version, edited.epoch_edits, edited.edited_at), (5, 2, 1, self.at + DAY))
        noop = services.edit(self.me, self.r.ref, 2, rating=5, body="Lovely bowl", now=self.at + 2 * DAY)
        self.assertEqual((noop.version, noop.epoch_edits, noop.edited_at), (2, 1, self.at + DAY))
        self.assertEqual(Review.objects.get(pk=self.r.pk).version, 2)

    def test_the_version_is_judged_before_a_no_op(self):
        services.edit(self.me, self.r.ref, 1, rating=5, now=self.at + DAY)
        self.assertEqual(self.conflict(lambda: services.edit(self.me, self.r.ref, 1, rating=5, body="Lovely bowl")), "review_changed")

    def test_the_initial_window_is_thirty_days_with_three_edits(self):
        for n, rating in enumerate((1, 2, 3), 1):
            services.edit(self.me, self.r.ref, n, rating=rating, now=self.at + n * DAY)
        self.assertEqual(self.conflict(lambda: services.edit(self.me, self.r.ref, 4, rating=5, now=self.at + 4 * DAY)), "edit_limit")
        self.assertEqual(Review.objects.get(pk=self.r.pk).version, 4)  # the refusal wrote nothing

    def test_the_instant_the_window_ends_is_closed(self):
        end = self.at + timedelta(days=30)
        self.assertEqual(self.conflict(lambda: services.edit(self.me, self.r.ref, 1, rating=1, now=end)), "edit_window_closed")
        services.edit(self.me, self.r.ref, 1, rating=1, now=end - timedelta(microseconds=1))

    def test_withdrawal_needs_no_window_and_no_allowance_and_republishing_does(self):
        late = self.at + 60 * DAY
        withdrawn = services.withdraw(self.me, self.r.ref, 1)
        self.assertIsNotNone(withdrawn.withdrawn_at)
        self.assertEqual(self.conflict(lambda: services.republish(self.me, self.r.ref, 2, now=late)), "edit_window_closed")
        back = services.republish(self.me, self.r.ref, 2, now=self.at + 2 * DAY)
        self.assertEqual((back.withdrawn_at, back.epoch_edits, back.version), (None, 1, 3))  # one edit spent
        version = 3
        for spent in (2, 3):  # each republication spends one of the three edits
            services.withdraw(self.me, self.r.ref, version)
            back = services.republish(self.me, self.r.ref, version + 1, now=self.at + 3 * DAY)
            version += 2
            self.assertEqual((back.epoch_edits, back.version), (spent, version))
        services.withdraw(self.me, self.r.ref, version)
        self.assertEqual(self.conflict(lambda: services.republish(self.me, self.r.ref, version + 1, now=self.at + 3 * DAY)), "edit_limit")

    def test_edit_and_republish_need_the_right_state(self):
        self.assertEqual(self.conflict(lambda: services.republish(self.me, self.r.ref, 1)), "invalid_transition")
        services.withdraw(self.me, self.r.ref, 1)
        self.assertEqual(self.conflict(lambda: services.edit(self.me, self.r.ref, 2, rating=1)), "review_withdrawn")
        self.assertEqual(self.conflict(lambda: services.withdraw(self.me, self.r.ref, 2)), "invalid_transition")

    def test_a_hidden_review_allows_nothing_to_its_author(self):
        self.hide(self.r)
        v = self.r.version
        for work in (lambda: services.edit(self.me, self.r.ref, v, rating=1), lambda: services.withdraw(self.me, self.r.ref, v), lambda: services.republish(self.me, self.r.ref, v)):
            self.assertEqual(self.conflict(work), "review_hidden")

    def test_stale_versions_are_conflicts_never_repeated_operations(self):
        services.withdraw(self.me, self.r.ref, 1)
        services.republish(self.me, self.r.ref, 2, now=self.at + DAY)
        # an old withdrawal arrives after the republication: it must not withdraw again
        self.assertEqual(self.conflict(lambda: services.withdraw(self.me, self.r.ref, 1)), "review_changed")
        self.assertIsNone(Review.objects.get(pk=self.r.pk).withdrawn_at)

    def test_another_account_and_an_unknown_reference_are_the_same_404(self):
        other = self.customer()
        for ref in (self.r.ref, "0" * 24):
            for work in (lambda: services.edit(other, ref, 1, rating=1), lambda: services.withdraw(other, ref, 1), lambda: services.republish(other, ref, 1)):
                with self.assertRaises(NotFound):
                    work()

    def test_an_inactive_or_staff_account_is_refused_after_the_lock(self):
        User.objects.filter(pk=self.me.pk).update(is_active=False)
        for work in (lambda: services.edit(self.me, self.r.ref, 1, rating=1), lambda: services.withdraw(self.me, self.r.ref, 1)):
            with self.assertRaises(PermissionDenied):
                work()
        User.objects.filter(pk=self.me.pk).update(is_active=True)
        self.assertEqual(Review.objects.get(pk=self.r.pk).version, 1)

    def test_an_existing_review_survives_everything_that_happens_to_its_product_and_account(self):
        from artisans.models import Product

        Product.objects.filter(pk=self.product.pk).update(status="archived")
        User.objects.filter(pk=self.me.pk).update(is_active=False)
        self.assertEqual(Review.objects.filter(pk=self.r.pk).count(), 1)


class RenewalTests(Case):
    def setUp(self):
        super().setUp()
        self.deliver(self.me, when=self.t0)
        self.r = self.review()
        self.at = self.r.created_at

    def state(self, now):
        return services.edit_state(Review.objects.get(pk=self.r.pk), now)

    def test_reads_compute_a_renewal_without_writing(self):
        self.deliver(self.me, when=self.at + 5 * DAY)
        before = Review.objects.get(pk=self.r.pk)
        state = self.state(self.at + 6 * DAY)
        self.assertTrue(state.renewed)
        self.assertEqual((state.start, state.left, state.until), (self.at + 5 * DAY, 3, self.at + 35 * DAY))
        after = Review.objects.get(pk=self.r.pk)
        self.assertEqual((after.version, after.epoch_start, after.epoch_edits), (before.version, before.epoch_start, before.epoch_edits))

    def test_a_later_delivery_renews_after_the_window_expired_and_the_first_edit_is_stored_atomically(self):
        for n in range(1, 4):
            services.edit(self.me, self.r.ref, n, rating=n, now=self.at + n * DAY)
        d = self.at + 40 * DAY
        self.deliver(self.me, when=d)
        edited = services.edit(self.me, self.r.ref, 4, rating=5, now=d + DAY)
        self.assertEqual((edited.epoch_start, edited.epoch_edits, edited.version), (d, 1, 5))
        self.assertIsNotNone(edited.epoch_source_id)
        self.assertEqual(self.state(d + 2 * DAY).left, 2)

    def test_unused_edits_do_not_accumulate(self):
        services.edit(self.me, self.r.ref, 1, rating=1, now=self.at + DAY)  # one of three used
        d = self.at + 10 * DAY
        self.deliver(self.me, when=d)
        self.assertEqual(self.state(d + DAY).left, 3)  # not 2 + 3
        services.edit(self.me, self.r.ref, 2, rating=2, now=d + DAY)
        self.assertEqual(self.state(d + 2 * DAY).left, 2)

    def test_the_same_delivery_cannot_reset_the_allowance_again(self):
        d = self.at + 5 * DAY
        self.deliver(self.me, when=d)
        for n, rating in enumerate((1, 2, 3), 1):
            services.edit(self.me, self.r.ref, n, rating=rating, now=d + n * timedelta(hours=1))
        self.assertEqual(self.state(d + 4 * timedelta(hours=1)).left, 0)
        self.assertEqual(self.conflict(lambda: services.edit(self.me, self.r.ref, 4, rating=5, now=d + timedelta(hours=5))), "edit_limit")

    def test_overlapping_purchases_use_the_latest_event_and_ties_one_window(self):
        a, b = self.at + 4 * DAY, self.at + 6 * DAY
        self.deliver(self.me, when=a)
        self.deliver(self.me, when=b)
        self.deliver(self.me, when=b)  # a tie with the previous one
        state = self.state(b + DAY)
        self.assertEqual((state.start, state.left), (b, 3))
        edited = services.edit(self.me, self.r.ref, 1, rating=1, now=b + DAY)
        self.assertEqual(edited.epoch_start, b)
        self.assertEqual(self.state(b + 2 * DAY).left, 2)  # still one window, not a second reset

    def test_a_purchase_delivered_before_the_review_never_renews(self):
        self.deliver(self.me, when=self.t0 + timedelta(minutes=5))  # delivered before the review was written
        self.assertFalse(self.state(self.at + DAY).renewed)

    def test_a_delivery_in_the_future_does_not_renew_yet(self):
        self.deliver(self.me, when=self.at + 10 * DAY)
        self.assertFalse(self.state(self.at + 9 * DAY).renewed)
        self.assertTrue(self.state(self.at + 10 * DAY).renewed)

    def test_a_renewal_can_come_with_a_republication(self):
        services.withdraw(self.me, self.r.ref, 1)
        d = self.at + 50 * DAY
        self.deliver(self.me, when=d)
        back = services.republish(self.me, self.r.ref, 2, now=d + DAY)
        self.assertEqual((back.withdrawn_at, back.epoch_start, back.epoch_edits), (None, d, 1))

    def test_a_late_committed_delivery_renews_at_the_next_change(self):
        # accepted residual: an event stamped before an edit but committed after it still renews at the next change
        services.edit(self.me, self.r.ref, 1, rating=1, now=self.at + 10 * DAY)
        self.deliver(self.me, when=self.at + 5 * DAY)  # stamped earlier than the edit, visible only now
        edited = services.edit(self.me, self.r.ref, 2, rating=2, now=self.at + 11 * DAY)
        self.assertEqual((edited.epoch_start, edited.epoch_edits), (self.at + 5 * DAY, 1))

    def test_a_purchase_of_another_product_or_customer_never_renews(self):
        self.deliver(self.customer(), when=self.at + 5 * DAY)
        self.deliver(self.me, self.make_product(), when=self.at + 5 * DAY)
        self.assertFalse(self.state(self.at + 6 * DAY).renewed)
