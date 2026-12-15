"""Simultaneous transactions on separate PostgreSQL connections, in the style of `messaging/test_concurrency.py`: a
transaction is held inside its locks (`Pause`), the competing real service is started, and the test waits until
PostgreSQL itself reports it blocked before letting go. No sleeps decide anything. Each scenario runs in each arrival
order. These are tests of the sequences in `services.LOCKS`, not a proof of freedom from deadlocks."""

from datetime import timedelta

from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from accounts import services as accounts
from accounts.models import AuditLog, User
from messaging import test_concurrency as mc

from . import services
from .models import Review

DAY = timedelta(days=1)
Pause = mc.Pause
SUSPEND = {"status": "suspended"}


class ReviewRace(mc.RaceCase):
    def setUp(self):
        super().setUp()
        self.base = timezone.now() - 2 * DAY

    def stocked(self, **kwargs):
        """A Customer with a delivered purchase and a review written `base` (two days ago)."""
        who = self.customer()
        self.deliver(who, when=self.base - DAY)
        review, _ = services.create(who, self.product.pk, 4, "Lovely bowl", now=self.base)
        return who, review

    def deliver(self, customer, product=None, when=None):
        from reviews.helpers import Market

        return Market.deliver(self, customer, product, when)

    def line(self, order):
        from orders.models import OrderItem

        return OrderItem.objects.get(order=order)

    def suspend(self, who):
        return lambda: accounts.change_account(self.boss_user, who.pk, AuditLog.Action.ACCOUNT_UPDATED, SUSPEND)

    def reset(self, who):
        User.objects.filter(pk=who.pk).update(is_active=True, suspended_at=None)

    def error_code(self, out):
        error = out.get("error")
        return getattr(error, "code", None) or (error.get_codes() if error is not None else None)


class CreationRaces(ReviewRace):
    def test_simultaneous_identical_creations_make_one_review_and_replays(self):
        who = self.customer()
        self.deliver(who, when=self.base)
        results = self.run_threads(*[lambda: services.create(who, self.product.pk, 4, "Nice bowl") for _ in range(6)])
        self.assertEqual(self.failures(results), [], results)
        self.assertEqual(sorted(created for _, created in results), [False] * 5 + [True])
        self.assertEqual(Review.objects.filter(customer=who).count(), 1)
        self.assertEqual(len({r.pk for r, _ in results}), 1)

    def test_simultaneous_different_creations_make_one_review_and_conflicts_never_overwrite(self):
        who = self.customer()
        self.deliver(who, when=self.base)
        results = self.run_threads(*[lambda n=n: services.create(who, self.product.pk, 1 + n % 5, f"Text {n}") for n in range(5)])
        made = [r for r in results if isinstance(r, tuple)]
        self.assertEqual(len(made), 1, results)
        self.assertTrue(all(isinstance(e, services.ReviewConflict) and e.code == "review_exists" for e in self.failures(results)))
        stored = Review.objects.get(customer=who)
        self.assertEqual((stored.rating, stored.body, stored.version), (made[0][0].rating, made[0][0].body, 1))

    def test_a_creation_and_a_suspension_in_both_lock_orders(self):
        for first in ("creation", "suspension"):
            who = self.customer()
            self.deliver(who, when=self.base)
            create = lambda: services.create(who, self.product.pk, 5, "")  # noqa: E731
            if first == "creation":
                with Pause(services, "_lock_account", after=True) as held:
                    maker = self.spawn(create)
                    self.reached(held)  # the creation holds the account share lock
                    suspender = self.spawn(self.suspend(who))
                    self.blocked(1)  # the suspension (FOR NO KEY UPDATE) waits for it
                    held.release.set()
                made, suspended = self.finish(maker, suspender)
                self.assertTrue(self.value(made)[1])  # the creation was first: it committed
                self.assertEqual(Review.objects.filter(customer=who).count(), 1)
            else:
                with Pause(accounts, "_check_rank") as held:
                    suspender = self.spawn(self.suspend(who))
                    self.reached(held)  # the suspension holds the row
                    maker = self.spawn(create)
                    self.blocked(1)
                    held.release.set()
                made, suspended = self.finish(suspender, maker)[::-1]
                self.assertIsInstance(made["error"], PermissionDenied)  # judged again after the lock
                self.assertEqual(Review.objects.filter(customer=who).count(), 0)
            self.assertFalse(User.objects.get(pk=who.pk).is_active)


class MutationRaces(ReviewRace):
    def test_a_mutation_and_a_suspension_in_both_lock_orders(self):
        for first in ("mutation", "suspension"):
            who, review = self.stocked()
            edit = lambda: services.edit(who, review.ref, 1, rating=2)  # noqa: E731
            if first == "mutation":
                with Pause(services, "_owned", after=True) as held:
                    editor = self.spawn(edit)
                    self.reached(held)
                    suspender = self.spawn(self.suspend(who))
                    self.blocked(1)
                    held.release.set()
                outs = self.finish(editor, suspender)
                self.assertEqual(self.value(outs[0]).rating, 2)
                self.assertEqual(Review.objects.get(pk=review.pk).version, 2)
            else:
                with Pause(accounts, "_check_rank") as held:
                    suspender = self.spawn(self.suspend(who))
                    self.reached(held)
                    editor = self.spawn(edit)
                    self.blocked(1)
                    held.release.set()
                outs = self.finish(suspender, editor)
                self.assertIsInstance(outs[1]["error"], PermissionDenied)
                self.assertEqual(Review.objects.get(pk=review.pk).version, 1)

    def test_two_edits_with_one_version_one_wins_and_the_other_sees_the_conflict(self):
        who, review = self.stocked()
        with Pause(services, "_owned", after=True) as held:
            first = self.spawn(lambda: services.edit(who, review.ref, 1, rating=1))
            self.reached(held)
            second = self.spawn(lambda: services.edit(who, review.ref, 1, rating=2))
            self.blocked(1)
            held.release.set()
        outs = self.finish(first, second)
        self.assertEqual(self.value(outs[0]).rating, 1)
        self.assertEqual(self.error_code(outs[1]), "review_changed")
        stored = Review.objects.get(pk=review.pk)
        self.assertEqual((stored.rating, stored.version, stored.epoch_edits), (1, 2, 1))  # no lost update, one edit spent
        self.assertEqual(Review.objects.count(), 1)

    def test_an_edit_and_a_withdrawal_in_both_lock_orders(self):
        for first in ("edit", "withdrawal"):
            who, review = self.stocked()
            edit = lambda: services.edit(who, review.ref, 1, rating=2)  # noqa: E731
            withdraw = lambda: services.withdraw(who, review.ref, 1)  # noqa: E731
            holder, other = (edit, withdraw) if first == "edit" else (withdraw, edit)
            with Pause(services, "_owned", after=True) as held:
                a = self.spawn(holder)
                self.reached(held)
                b = self.spawn(other)
                self.blocked(1)
                held.release.set()
            outs = self.finish(a, b)
            self.assertIn("value", outs[0])
            self.assertEqual(self.error_code(outs[1]), "review_changed")  # the stale version is never repeated
            stored = Review.objects.get(pk=review.pk)
            self.assertEqual(stored.version, 2)
            self.assertEqual((stored.withdrawn_at is not None, stored.rating), (first == "withdrawal", 4 if first == "withdrawal" else 2))

    def test_a_delivery_completing_before_the_window_is_read_renews_it(self):
        who, review = self.stocked()
        d = self.base + DAY
        with Pause(services, "_owned", after=True) as held:
            editor = self.spawn(lambda: services.edit(who, review.ref, 1, rating=1))
            self.reached(held)  # the review is locked; the window is not read yet
            deliverer = self.spawn(lambda: self.deliver(who, when=d))
            self.finish(deliverer)  # the delivery needs none of the review's locks and commits
            held.release.set()
        edited = self.value(self.finish(editor)[0])
        self.assertEqual((edited.epoch_start, edited.epoch_edits, edited.version), (d, 1, 2))
        self.assertIsNotNone(edited.epoch_source_id)

    def test_a_delivery_completing_after_the_window_is_read_renews_at_the_next_change(self):
        who, review = self.stocked()
        d = self.base + DAY
        with Pause(services, "edit_state", after=True) as held:
            editor = self.spawn(lambda: services.edit(who, review.ref, 1, rating=1))
            self.reached(held)  # the window was read: no renewal yet
            self.finish(self.spawn(lambda: self.deliver(who, when=d)))
            held.release.set()
        first = self.value(self.finish(editor)[0])
        self.assertEqual((first.epoch_start, first.epoch_edits), (review.created_at, 1))  # accepted: spent in the old window
        second = services.edit(who, review.ref, 2, rating=2)
        self.assertEqual((second.epoch_start, second.epoch_edits, second.version), (d, 1, 3))
        self.assertEqual(Review.objects.filter(customer=who).count(), 1)  # never an extra row or vote

    def test_the_same_delivery_cannot_reset_the_allowance_from_two_requests_at_once(self):
        who, review = self.stocked()
        self.deliver(who, when=self.base + DAY)
        results = self.run_threads(*[lambda n=n: services.edit(who, review.ref, 1, rating=(1, 2, 3, 5)[n]) for n in range(4)])
        made = [r for r in results if isinstance(r, Review)]
        self.assertEqual(len(made), 1, results)
        stored = Review.objects.get(pk=review.pk)
        self.assertEqual((stored.version, stored.epoch_edits), (2, 1))
        self.assertTrue(all(e.code == "review_changed" for e in self.failures(results)))
