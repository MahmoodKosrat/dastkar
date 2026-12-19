"""Hiding and restoring reviews (Super Admin only): the independent withdrawal and moderation facts, strict versions,
aggregates, the author's restrictions, the audit entry and notice of every success, and atomic rollback."""

from datetime import timedelta
from unittest import mock

from django.test import TestCase
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from accounts.models import AuditLog
from accounts.test_rbac import account
from artisans import products as product_services
from artisans.models import Notification, Product
from artisans.notices import REVIEW_HIDDEN, REVIEW_RESTORED
from orders.models import Order
from reviews import ratings
from reviews import services as review_services
from reviews.models import Review

from . import reviewmod
from .helpers import DAY, Moderated


class Moderation(Moderated, TestCase):
    def setUp(self):
        self.world()

    def current(self):
        return Review.objects.get(pk=self.review.pk)

    def hide(self, version=None, reason="Abusive language"):
        return reviewmod.hide(self.boss_user, self.review.pk, version or self.current().version, reason)

    def restore(self, version=None):
        return reviewmod.restore(self.boss_user, self.review.pk, version or self.current().version)

    def test_hiding_a_published_review_changes_only_the_moderation_fields_and_the_version(self):
        before = self.current()
        hidden = self.hide()
        self.assertEqual((hidden.hidden_by_id, hidden.hidden_reason, hidden.version), (self.boss_user.pk, "Abusive language", 2))
        self.assertIsNotNone(hidden.hidden_at)
        for field in ("rating", "body", "withdrawn_at", "edited_at", "epoch_start", "epoch_edits", "order_item_id", "anchor_delivered_at", "created_at"):
            self.assertEqual(getattr(hidden, field), getattr(before, field), field)

    def test_the_hide_writes_an_audit_entry_and_the_authors_notice_without_the_reason_in_the_notice(self):
        self.hide(reason="Personal details of another person")
        entry = AuditLog.objects.get(action=AuditLog.Action.REVIEW_HIDDEN)
        self.assertEqual((entry.actor_id, entry.target_id, entry.object_type, entry.object_id), (self.boss_user.pk, self.author.pk, "review", self.review.pk))
        self.assertEqual(entry.changes, {"status": ["published", "hidden"], "reason": "Personal details of another person", "version": [1, 2]})
        notice = Notification.objects.get(kind=REVIEW_HIDDEN)
        self.assertEqual((notice.user_id, notice.message, notice.target_type, notice.target_id), (self.author.pk, "", "review", self.review.pk))
        self.assertEqual(Notification.objects.filter(kind=REVIEW_HIDDEN).count(), 1)

    def test_hiding_removes_the_review_from_public_aggregates_and_restoring_brings_it_back(self):
        self.assertEqual(ratings.distribution(self.product.pk)["count"], 1)
        self.hide()
        self.assertEqual(ratings.distribution(self.product.pk), {"average": None, "count": 0, "distribution": {str(n): 0 for n in range(1, 6)}})
        self.assertFalse(ratings.public_reviews().filter(pk=self.review.pk).exists())
        restored = self.restore()
        self.assertEqual((restored.hidden_at, restored.hidden_by_id, restored.hidden_reason, restored.version), (None, None, "", 3))
        self.assertEqual(ratings.distribution(self.product.pk)["count"], 1)

    def test_a_withdrawn_review_can_be_hidden_and_restoring_never_clears_the_withdrawal(self):
        review_services.withdraw(self.author, self.review.ref, 1)
        withdrawn_at = self.current().withdrawn_at
        self.hide(version=2)
        restored = self.restore()
        self.assertEqual(restored.withdrawn_at, withdrawn_at)  # the author's withdrawal survives the moderator's restoration
        self.assertFalse(ratings.public_reviews().filter(pk=self.review.pk).exists())
        entry = AuditLog.objects.get(action=AuditLog.Action.REVIEW_RESTORED)
        self.assertEqual(entry.changes["status"], ["hidden", "withdrawn"])
        self.assertEqual(Notification.objects.filter(kind=REVIEW_RESTORED, user=self.author).count(), 1)

    def test_a_hidden_review_gives_the_author_nothing_to_do(self):
        self.hide()
        for call in (
            lambda: review_services.edit(self.author, self.review.ref, 2, rating=1),
            lambda: review_services.withdraw(self.author, self.review.ref, 2),
            lambda: review_services.republish(self.author, self.review.ref, 2),
        ):
            with self.assertRaises(review_services.ReviewConflict) as refused:
                call()
            self.assertEqual(refused.exception.code, "review_hidden")
        self.assertEqual(self.current().version, 2)

    def test_stale_and_repeated_requests_are_conflicts_and_never_repeat_an_old_hide(self):
        self.hide(version=1)
        for call in (lambda: self.hide(version=1), lambda: self.hide(version=2), lambda: self.restore(version=1)):
            with self.assertRaises(reviewmod.ReviewConflict) as refused:
                call()
            self.assertIn(refused.exception.code, ("review_changed", "invalid_transition"))
        self.restore(version=2)
        # an old hide, sent again after the restoration, cannot hide the review again
        with self.assertRaises(reviewmod.ReviewConflict) as refused:
            self.hide(version=1)
        self.assertEqual(refused.exception.code, "review_changed")
        self.assertIsNone(self.current().hidden_at)
        with self.assertRaises(reviewmod.ReviewConflict) as refused:
            self.restore(version=3)  # not hidden: nothing to restore
        self.assertEqual(refused.exception.code, "invalid_transition")
        self.assertEqual(self.current().version, 3)

    def test_restoring_a_review_that_is_not_hidden_and_hiding_a_hidden_one_are_invalid(self):
        with self.assertRaises(reviewmod.ReviewConflict) as refused:
            self.restore(version=1)
        self.assertEqual(refused.exception.code, "invalid_transition")
        self.hide()
        with self.assertRaises(reviewmod.ReviewConflict) as refused:
            self.hide(version=2)
        self.assertEqual(refused.exception.code, "invalid_transition")

    def test_only_the_super_admin_moderates(self):
        for who in (account("admin"), self.author, self.me, account("artisan")):
            with self.assertRaises(PermissionDenied):
                reviewmod.hide(who, self.review.pk, 1, "Abusive")
        self.assertIsNone(self.current().hidden_at)

    def test_the_super_admin_cannot_moderate_their_own_historical_review(self):
        when = timezone.now() - 2 * DAY
        order = self.forged_order(self.boss_user, event_at=when)
        own = Review.objects.create(
            customer=self.boss_user, product=self.product, order_item=self.line(order), anchor_delivered_at=when, rating=3,
            body="My own", created_at=when + timedelta(hours=1), epoch_start=when + timedelta(hours=1),
        )  # fmt: skip
        for call in (lambda: reviewmod.hide(self.boss_user, own.pk, 1, "x" * 5), lambda: reviewmod.restore(self.boss_user, own.pk, 1)):
            with self.assertRaises(PermissionDenied):
                call()
        self.assertIsNone(Review.objects.get(pk=own.pk).hidden_at)

    def test_a_missing_review_is_a_404(self):
        from rest_framework.exceptions import NotFound

        with self.assertRaises(NotFound):
            reviewmod.hide(self.boss_user, self.review.pk + 999, 1, "Abusive")

    def test_product_visibility_cannot_bypass_withdrawal_or_moderation(self):
        self.hide()
        product_services.remove_product(self.boss_user, self.product.pk, "Not allowed")
        product_services.restore_product(self.boss_user, self.product.pk)
        Product.objects.filter(pk=self.product.pk).update(status="published")
        self.assertFalse(ratings.public_reviews().filter(pk=self.review.pk).exists())
        other = self.customer()
        review = self.reviewed(other, product=self.titled("Cup"))
        review_services.withdraw(other, review.ref, 1)
        Product.objects.filter(pk=review.product_id).update(status="published")
        self.assertFalse(ratings.public_reviews().filter(pk=review.pk).exists())

    def test_moderation_leaves_orders_payments_and_stock_alone(self):
        def state():
            return (
                list(Order.objects.order_by("pk").values_list("status", "payment_status", "stock_state", "total_iqd")),
                Product.objects.filter(pk=self.product.pk).values_list("stock_quantity", "reserved_quantity", "status").get(),
            )

        before = state()
        self.hide()
        self.restore()
        self.assertEqual(state(), before)

    def test_a_failed_notice_or_audit_entry_rolls_the_whole_action_back(self):
        for target in ("artisans.models.Notification.objects", "accounts.models.AuditLog.objects"):
            with mock.patch(f"{target}.create", side_effect=RuntimeError("boom")):
                with self.assertRaises(RuntimeError):
                    self.hide()
            self.assertEqual(self.current().version, 1)
            self.assertIsNone(self.current().hidden_at)
        self.hide()
        with mock.patch("artisans.models.Notification.objects.create", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.restore()
        self.assertIsNotNone(self.current().hidden_at)
        self.assertEqual(AuditLog.objects.filter(action=AuditLog.Action.REVIEW_RESTORED).count(), 0)
