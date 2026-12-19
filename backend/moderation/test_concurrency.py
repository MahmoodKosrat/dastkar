"""Simultaneous transactions on separate PostgreSQL connections, in the style of `messaging/test_concurrency.py` and
`reviews/test_concurrency.py`: a transaction is held inside its locks (`Pause`), the competing real service is started,
and the test waits until PostgreSQL itself reports it blocked before letting go. No sleeps decide anything. Each pair
runs in both arrival orders where the order matters. These are tests of the sequences in `locking.SEQUENCES`, not a
proof of freedom from deadlocks."""

import time
from contextlib import contextmanager
from django.db import connection, transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied

from accounts import services as accounts
from accounts.models import AuditLog, User
from artisans import products as product_services
from artisans import services as artisan_services
from artisans.models import Notification, Product
from artisans.notices import MODERATION_KINDS, REPORT_CLOSED
from messaging import test_concurrency as mc
from messaging.helpers import key
from reviews import services as review_services
from reviews.models import Review

from . import inputs, reports, resolution, reviewmod
from .helpers import DAY, Moderated
from .models import ACTION_TAKEN, DAILY_LIMIT, DISMISSED, OPEN, WITHDRAWN, Report

Pause = mc.Pause
WAIT = mc.WAIT
A = AuditLog.Action
SUSPEND = {"status": "suspended"}


class ModRace(Moderated, mc.RaceCase):
    def setUp(self):
        mc.RaceCase.setUp(self)  # the shop, its owner, a Customer `me`, the Super Admin `boss_user`
        self.author = self.customer()
        self.base = timezone.now() - 3 * DAY
        self.review = self.reviewed(self.author)

    def refused_code(self, out):
        error = out.get("error")
        return getattr(error, "code", None) or (error.get_codes() if error is not None else None)

    def resolve_data(self, **over):
        return inputs.resolution({"outcome": "dismissed", "note": "Nothing wrong here", **over})

    def closer(self, report, **over):
        return lambda: resolution.resolve(self.boss_user, report.pk, self.resolve_data(**over))

    @contextmanager
    def holding(self, report):
        """The report row locked by this thread's own transaction: whoever needs it queues behind."""
        with transaction.atomic():
            Report.objects.select_for_update().get(pk=report.pk)
            yield

    def blocked(self, n):
        """As the shared helper, but the statistics snapshot is cleared on every look: PostgreSQL caches
        `pg_stat_activity` for the rest of a transaction, and `holding` keeps this thread inside one."""
        end = time.time() + WAIT
        while time.time() < end:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_stat_clear_snapshot()")
                cursor.execute(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock' AND pid <> pg_backend_pid()"
                )
                if cursor.fetchone()[0] >= n:
                    return
            time.sleep(0.01)
        self.fail(f"expected {n} blocked backends")

    def filed_report(self, kind="product", who=None):
        return self.filed(who or self.me, kind)

    def notices(self):
        return Notification.objects.filter(kind__in=MODERATION_KINDS).count()


class FilingRaces(ModRace):
    def test_two_filings_at_quota_nine_make_exactly_one_report(self):
        products = [self.titled(f"P{n}") for n in range(DAILY_LIMIT + 1)]
        for p in products[: DAILY_LIMIT - 1]:
            self.file(self.me, "product", p.pk, "unsafe")
        first = lambda: self.file(self.me, "product", products[-2].pk, "unsafe")  # noqa: E731
        second = lambda: self.file(self.me, "shop")  # noqa: E731 - another target: only the quota can decide
        with Pause(reports.locking, "lock_cart", after=True) as held:
            a = self.spawn(first)
            self.reached(held)  # the first filing holds the reporter's cart row
            b = self.spawn(second)
            self.blocked(1)  # the second waits for it
            held.release.set()
        outs = self.finish(a, b)
        self.assertTrue(self.value(outs[0])[1])
        self.assertEqual(self.refused_code(outs[1]), "report_limit")
        self.assertEqual(Report.objects.filter(reporter=self.me).count(), DAILY_LIMIT)

    def test_six_simultaneous_filings_at_nine_leave_ten(self):
        products = [self.titled(f"Q{n}") for n in range(DAILY_LIMIT + 5)]
        for p in products[: DAILY_LIMIT - 1]:
            self.file(self.me, "product", p.pk, "unsafe")
        results = self.run_threads(*[lambda p=p: self.file(self.me, "product", p.pk, "unsafe") for p in products[DAILY_LIMIT - 1 :]])
        self.assertEqual(sum(1 for r in results if isinstance(r, tuple)), 1, results)
        self.assertTrue(all(getattr(e, "code", "") == "report_limit" for e in self.failures(results)))
        self.assertEqual(Report.objects.filter(reporter=self.me).count(), DAILY_LIMIT)

    def test_simultaneous_identical_filings_make_one_report_and_replays(self):
        k = key()
        results = self.run_threads(*[lambda: self.file(self.me, "product", key_=k) for _ in range(6)])
        self.assertEqual(self.failures(results), [], results)
        self.assertEqual(sorted(created for _, created in results), [False] * 5 + [True])
        self.assertEqual(len({r.pk for r, _ in results}), 1)
        self.assertEqual(Report.objects.count(), 1)

    def test_simultaneous_filings_under_one_key_with_different_content_make_one_report_and_conflicts(self):
        k = key()
        reasons = ("unsafe", "misleading", "inappropriate", "other", "not_handmade")
        results = self.run_threads(*[lambda r=r: self.file(self.me, "product", reason=r, details="Because it is wrong", key_=k) for r in reasons])
        made = [r for r in results if isinstance(r, tuple)]
        self.assertEqual(len(made), 1, results)
        self.assertTrue(all(getattr(e, "code", "") == "idempotency_conflict" for e in self.failures(results)))
        self.assertEqual(Report.objects.get().reason, made[0][0].reason)  # the stored one is the winner's, never overwritten

    def test_simultaneous_filings_on_one_target_with_different_keys_make_one_open_report(self):
        results = self.run_threads(*[lambda: self.file(self.me, "product") for _ in range(6)])
        self.assertEqual(sum(1 for r in results if isinstance(r, tuple)), 1, results)
        self.assertTrue(all(getattr(e, "code", "") == "already_reported" for e in self.failures(results)))
        self.assertEqual(Report.objects.filter(status=OPEN).count(), 1)

    def test_different_reporters_do_not_wait_for_each_other(self):
        others = [self.customer() for _ in range(4)]
        results = self.run_threads(*[lambda w=w: self.file(w, "product") for w in others])
        self.assertEqual(self.failures(results), [], results)
        self.assertEqual(Report.objects.count(), 4)


class OrderingRaces(ModRace):
    def test_a_closure_and_a_new_filing_by_the_same_reporter_in_both_arrival_orders(self):
        report = self.filed_report("product")
        # closure first, held inside its locks and the report lock: the filing sees the report still open
        with Pause(reviewmod, "authorize") as held:
            closing = self.spawn(self.closer(report))
            self.reached(held)
            filing = self.spawn(lambda: self.file(self.me, "product"))
            self.finish(filing)  # takes no lock the closure holds exclusively, so it is not blocked
            held.release.set()
        self.finish(closing)
        self.assertEqual(self.refused_code(filing[1]), "already_reported")
        self.assertEqual(Report.objects.get(pk=report.pk).status, DISMISSED)
        # filing first, held after its locks: the closure commits meanwhile and the filing meets the cooldown
        report2 = self.filed_report("shop")
        with Pause(reports, "_public") as held:
            filing = self.spawn(lambda: self.file(self.me, "shop"))
            self.reached(held)
            closing = self.spawn(self.closer(report2))
            self.finish(closing)
            held.release.set()
        self.finish(filing)
        self.assertEqual(self.refused_code(filing[1]), "report_cooldown")
        self.assertEqual(Report.objects.filter(reporter=self.me, status=OPEN).count(), 0)

    def test_a_withdrawal_and_a_new_filing_by_the_reporter_are_ordered(self):
        report = self.filed_report("product")
        with Pause(reports.locking, "lock_cart", after=True) as held:
            withdrawing = self.spawn(lambda: reports.withdraw(self.me, report.ref))
            self.reached(held)
            filing = self.spawn(lambda: self.file(self.me, "product"))
            self.blocked(1)  # both serialise on the reporter's cart
            held.release.set()
        self.finish(withdrawing, filing)
        self.assertEqual(self.refused_code(filing[1]), "report_cooldown")  # the withdrawal came first and starts the cooldown
        self.assertEqual(Report.objects.count(), 1)

    def test_a_filing_and_the_reporters_suspension_in_both_lock_orders(self):
        for first in ("filing", "suspension"):
            who = self.customer()
            target = self.titled(f"T{first}")
            filing = lambda: self.file(who, "product", target.pk)  # noqa: E731
            suspend = lambda: accounts.change_account(self.boss_user, who.pk, A.ACCOUNT_UPDATED, SUSPEND)  # noqa: E731
            if first == "filing":
                with Pause(reports.locking, "lock_users", after=True) as held:
                    a = self.spawn(filing)
                    self.reached(held)  # the filing holds the reporter's account share lock
                    b = self.spawn(suspend)
                    self.blocked(1)  # the suspension waits
                    held.release.set()
                outs = self.finish(a, b)
                self.assertTrue(self.value(outs[0])[1])  # ordered before the suspension: it committed
                self.assertEqual(Report.objects.filter(reporter=who).count(), 1)
            else:
                with Pause(accounts, "_check_rank") as held:
                    b = self.spawn(suspend)
                    self.reached(held)
                    a = self.spawn(filing)
                    self.blocked(1)
                    held.release.set()
                outs = self.finish(a, b)
                self.assertIsInstance(outs[0]["error"], PermissionDenied)  # judged again after the lock
                self.assertEqual(Report.objects.filter(reporter=who).count(), 0)
            self.assertFalse(User.objects.get(pk=who.pk).is_active)

    def test_a_filing_on_a_review_and_the_authors_withdrawal_in_both_orders(self):
        who = self.customer()
        with Pause(reports, "_public") as held:  # the filing holds the review's share lock
            filing = self.spawn(lambda: self.file(who, "review"))
            self.reached(held)
            withdrawing = self.spawn(lambda: review_services.withdraw(self.author, self.review.ref, 1))
            self.blocked(1)
            held.release.set()
        outs = self.finish(filing, withdrawing)
        self.assertTrue(self.value(outs[0])[1])
        self.assertIsNotNone(Review.objects.get(pk=self.review.pk).withdrawn_at)  # both happened, the filing first
        with self.assertRaises(review_services.ReviewConflict) as refused:
            review_services.republish(self.author, self.review.ref, 2)
        self.assertEqual(refused.exception.code, "review_under_report")
        # the other way round: the withdrawal commits first, and the review is no longer a public target
        other = self.reviewed(self.customer(), product=self.titled("Cup"))
        with Pause(review_services, "_guard") as held:
            withdrawing = self.spawn(lambda: review_services.withdraw(other.customer, other.ref, 1))
            self.reached(held)
            filing = self.spawn(lambda: self.file(self.customer(), "review", other.ref))
            self.blocked(1)
            held.release.set()
        self.finish(withdrawing, filing)
        self.assertIsInstance(filing[1]["error"], NotFound)
        self.assertEqual(Report.objects.filter(review=other).count(), 0)

    def test_a_filing_and_a_hide_or_restore_in_both_orders(self):
        who = self.customer()
        with Pause(reports, "_public") as held:
            filing = self.spawn(lambda: self.file(who, "review"))
            self.reached(held)
            hiding = self.spawn(lambda: reviewmod.hide(self.boss_user, self.review.pk, 1, "Abusive"))
            self.blocked(1)
            held.release.set()
        outs = self.finish(filing, hiding)
        self.assertTrue(self.value(outs[0])[1])  # filed first, against the public review
        self.assertEqual(self.value(outs[1]).version, 2)  # then hidden, with the report still open
        self.assertEqual(Report.objects.get().status, OPEN)
        # restoring first, then a filing by another account
        other = self.customer()
        with Pause(reviewmod, "restore_locked") as held:
            restoring = self.spawn(lambda: reviewmod.restore(self.boss_user, self.review.pk, 2))
            self.reached(held)
            filing = self.spawn(lambda: self.file(other, "review"))
            self.blocked(1)
            held.release.set()
        self.finish(restoring, filing)
        self.assertTrue(self.value(filing[1])[1])  # the review was public again by the time it looked
        self.assertEqual(Report.objects.filter(review=self.review).count(), 2)

    def test_a_filing_and_a_republication_never_leave_a_withdrawn_review_with_an_open_report_published(self):
        review_services.withdraw(self.author, self.review.ref, 1)
        with Pause(review_services, "_guard") as held:
            republishing = self.spawn(lambda: review_services.republish(self.author, self.review.ref, 2))
            self.reached(held)
            filing = self.spawn(lambda: self.file(self.customer(), "review"))
            self.blocked(1)  # the filing waits for the review's lock (it would be refused: it is withdrawn now)
            held.release.set()
        self.finish(republishing, filing)
        self.assertTrue(self.value(filing[1])[1])  # republished first: it is public, so the report is accepted
        # a report now exists and the review is public: withdrawing again and republishing is refused
        review_services.withdraw(self.author, self.review.ref, 3)
        with self.assertRaises(review_services.ReviewConflict) as refused:
            review_services.republish(self.author, self.review.ref, 4)
        self.assertEqual(refused.exception.code, "review_under_report")

    def test_a_filing_and_a_product_removal_or_restoration_in_both_orders(self):
        who = self.customer()
        with Pause(reports, "_public") as held:
            filing = self.spawn(lambda: self.file(who, "product"))
            self.reached(held)
            removal = self.spawn(lambda: product_services.remove_product(self.boss_user, self.product.pk, "Not allowed"))
            self.blocked(1)
            held.release.set()
        outs = self.finish(filing, removal)
        self.assertTrue(self.value(outs[0])[1])
        self.assertEqual(Product.objects.get(pk=self.product.pk).status, "removed")
        product_services.restore_product(self.boss_user, self.product.pk)
        Product.objects.filter(pk=self.product.pk).update(status="published")
        other = self.customer()
        with Pause(AuditLog.objects, "create") as held:  # the removal holds the product row and has written its change
            removal = self.spawn(lambda: product_services.remove_product(self.boss_user, self.product.pk, "Not allowed again"))
            self.reached(held)
            filing = self.spawn(lambda: self.file(other, "product"))
            self.blocked(1)
            held.release.set()
        self.finish(removal, filing)
        self.assertIsInstance(filing[1]["error"], NotFound)
        self.assertEqual(Report.objects.filter(reporter=other).count(), 0)

    def test_a_filing_and_a_shop_restriction_or_the_owners_suspension_in_both_orders(self):
        who = self.customer()
        with Pause(reports, "_public") as held:
            filing = self.spawn(lambda: self.file(who, "shop"))
            self.reached(held)
            restricting = self.spawn(lambda: artisan_services.set_restriction(self.boss_user, self.shop.pk, "Misleading"))
            self.blocked(1)
            held.release.set()
        self.finish(filing, restricting)
        self.assertTrue(self.value(filing[1])[1])
        self.reset_shop()
        other = self.customer()
        with Pause(AuditLog.objects, "create") as held:
            restricting = self.spawn(lambda: artisan_services.set_restriction(self.boss_user, self.shop.pk, "Misleading"))
            self.reached(held)
            filing = self.spawn(lambda: self.file(other, "shop"))
            self.blocked(1)
            held.release.set()
        self.finish(restricting, filing)
        self.assertIsInstance(filing[1]["error"], NotFound)
        self.reset_shop()
        # the owner's suspension, the reporter first
        third = self.customer()
        with Pause(reports, "_public") as held:
            filing = self.spawn(lambda: self.file(third, "product"))
            self.reached(held)
            suspending = self.spawn(lambda: accounts.change_account(self.boss_user, self.owner.pk, A.ACCOUNT_UPDATED, SUSPEND))
            self.blocked(1)
            held.release.set()
        self.finish(filing, suspending)
        self.assertTrue(self.value(filing[1])[1])
        User.objects.filter(pk=self.owner.pk).update(is_active=True, suspended_at=None)
        fourth = self.customer()
        with Pause(accounts, "_check_rank") as held:
            suspending = self.spawn(lambda: accounts.change_account(self.boss_user, self.owner.pk, A.ACCOUNT_UPDATED, SUSPEND))
            self.reached(held)
            filing = self.spawn(lambda: self.file(fourth, "product"))
            self.blocked(1)
            held.release.set()
        self.finish(suspending, filing)
        self.assertIsInstance(filing[1]["error"], NotFound)  # the shop is not public with a suspended owner


class ResolutionRaces(ModRace):
    def test_two_identical_resolutions_close_the_report_once_with_one_audit_entry_and_one_notice(self):
        report = self.filed_report("product")
        results = self.run_threads(*[self.closer(report) for _ in range(5)])
        self.assertEqual(self.failures(results), [], results)
        self.assertEqual(sorted(replayed for _, replayed in results), [False] + [True] * 4)
        self.assertEqual(AuditLog.objects.filter(action=A.REPORT_RESOLVED).count(), 1)
        self.assertEqual(Notification.objects.filter(kind=REPORT_CLOSED).count(), 1)

    def test_two_different_resolutions_one_wins_and_the_other_is_a_conflict(self):
        report = self.filed_report("product")
        with Pause(reviewmod, "authorize") as held:
            first = self.spawn(self.closer(report, note="The first note"))
            self.reached(held)
            second = self.spawn(self.closer(report, note="Another note"))
            self.blocked(1)  # queued on the report row
            held.release.set()
        self.finish(first, second)
        self.assertEqual(self.refused_code(second[1]), "report_closed")
        self.assertEqual(Report.objects.get(pk=report.pk).resolution_note, "The first note")
        self.assertEqual(AuditLog.objects.filter(action=A.REPORT_RESOLVED).count(), 1)

    def test_a_resolution_and_the_reporters_withdrawal_in_both_orders(self):
        report = self.filed_report("product")
        with Pause(reviewmod, "authorize") as held:
            closing = self.spawn(self.closer(report))
            self.reached(held)
            withdrawing = self.spawn(lambda: reports.withdraw(self.me, report.ref))
            self.blocked(1)
            held.release.set()
        self.finish(closing, withdrawing)
        self.assertEqual(self.refused_code(withdrawing[1]), "report_closed")
        self.assertEqual(Report.objects.get(pk=report.pk).status, DISMISSED)
        second = self.filed_report("shop")
        with self.holding(second):  # the report row is held: the withdrawal arrives first and the resolution queues behind it
            withdrawing = self.spawn(lambda: reports.withdraw(self.me, second.ref))
            self.blocked(1)
            closing = self.spawn(self.closer(second))
            self.blocked(2)
        self.finish(withdrawing, closing)
        self.assertEqual(self.refused_code(closing[1]), "report_closed")
        self.assertEqual(Report.objects.get(pk=second.pk).status, WITHDRAWN)
        self.assertEqual(Notification.objects.filter(kind=REPORT_CLOSED, user=self.me).count(), 1)  # only the first closure

    def test_an_inline_hide_and_the_authors_mutation_in_both_orders(self):
        report = self.filed_report("review")
        hide = {"outcome": "action_taken", "action": "hide_review", "note": "Hidden", "expected_version": 1, "hide_reason": "Abusive"}
        with Pause(reviewmod, "authorize") as held:
            hiding = self.spawn(self.closer(report, **hide))
            self.reached(held)  # holds the review (X) and the report (X)
            withdrawing = self.spawn(lambda: review_services.withdraw(self.author, self.review.ref, 1))
            self.blocked(1)
            held.release.set()
        self.finish(hiding, withdrawing)
        self.assertIsInstance(withdrawing[1]["error"], review_services.ReviewConflict)
        self.assertEqual(withdrawing[1]["error"].code, "review_hidden")
        self.assertEqual(Review.objects.get(pk=self.review.pk).withdrawn_at, None)
        # the author first: the inline hide meets a changed version and hides nothing
        other = self.reviewed(self.customer(), product=self.titled("Cup"))
        report2 = self.filed(self.customer(), "review", other.ref)
        data = {**hide, "expected_version": 1}
        with Pause(review_services, "_guard") as held:
            withdrawing = self.spawn(lambda: review_services.withdraw(other.customer, other.ref, 1))
            self.reached(held)
            hiding = self.spawn(self.closer(report2, **data))
            self.blocked(1)
            held.release.set()
        self.finish(withdrawing, hiding)
        self.assertIsInstance(hiding[1]["error"], resolution.Refusal)
        self.assertEqual(hiding[1]["error"].code, "review_changed")
        stored = Review.objects.get(pk=other.pk)
        self.assertEqual((stored.hidden_at, stored.withdrawn_at is not None, Report.objects.get(pk=report2.pk).status), (None, True, OPEN))

    def test_evidence_resolution_and_a_concurrent_restoration_in_both_orders(self):
        report = self.filed_report("product")
        product_services.remove_product(self.boss_user, self.product.pk, "Not handmade")
        removal = AuditLog.objects.filter(action=A.PRODUCT_REMOVED).latest("id")
        evidence = {"outcome": "action_taken", "action": "remove_product", "evidence": removal.pk}
        with Pause(reviewmod, "authorize") as held:
            closing = self.spawn(self.closer(report, **evidence))
            self.reached(held)  # holds the product share lock: the restoration waits
            restoring = self.spawn(lambda: product_services.restore_product(self.boss_user, self.product.pk))
            self.blocked(1)
            held.release.set()
        outs = self.finish(closing, restoring)
        self.assertEqual(self.value(outs[0])[0].status, ACTION_TAKEN)
        self.assertEqual(Product.objects.get(pk=self.product.pk).status, "hidden")
        self.assertEqual(Report.objects.get(pk=report.pk).evidence_id, removal.pk)  # history is not rewritten
        # restoration first: the evidence is no longer the current state
        Product.objects.filter(pk=self.product.pk).update(status="published")  # public again, so it can be reported
        report2 = self.filed(self.customer(), "product")
        product_services.remove_product(self.boss_user, self.product.pk, "Again")
        again = AuditLog.objects.filter(action=A.PRODUCT_REMOVED).latest("id")
        with Pause(AuditLog.objects, "create") as held:
            restoring = self.spawn(lambda: product_services.restore_product(self.boss_user, self.product.pk))
            self.reached(held)
            closing = self.spawn(self.closer(report2, **{**evidence, "evidence": again.pk}))
            self.blocked(1)
            held.release.set()
        self.finish(restoring, closing)
        self.assertIsInstance(closing[1]["error"], resolution.Refusal)
        self.assertEqual(closing[1]["error"].code, "evidence_invalid")
        self.assertEqual(Report.objects.get(pk=report2.pk).status, OPEN)

    def test_a_restriction_lifted_while_a_resolution_waits_is_judged_after_the_lock(self):
        report = self.filed_report("shop")
        artisan_services.set_restriction(self.boss_user, self.shop.pk, "Misleading")
        restriction = AuditLog.objects.filter(action=A.SELLING_RESTRICTED).latest("id")
        evidence = {"outcome": "action_taken", "action": "restrict_shop", "evidence": restriction.pk}
        with Pause(AuditLog.objects, "create") as held:
            lifting = self.spawn(lambda: artisan_services.set_restriction(self.boss_user, self.shop.pk, ""))
            self.reached(held)
            closing = self.spawn(self.closer(report, **evidence))
            self.blocked(1)
            held.release.set()
        self.finish(lifting, closing)
        self.assertEqual(closing[1]["error"].code, "evidence_invalid")
        self.assertEqual(Report.objects.get(pk=report.pk).status, OPEN)

    def test_concurrent_identical_inline_hides_hide_once_and_write_one_entry_each(self):
        report = self.filed_report("review")
        hide = {"outcome": "action_taken", "action": "hide_review", "note": "Hidden", "expected_version": 1, "hide_reason": "Abusive"}
        results = self.run_threads(*[self.closer(report, **hide) for _ in range(5)])
        self.assertEqual(self.failures(results), [], results)
        self.assertEqual(AuditLog.objects.filter(action=A.REVIEW_HIDDEN).count(), 1)
        self.assertEqual(AuditLog.objects.filter(action=A.REPORT_RESOLVED).count(), 1)
        self.assertEqual(self.notices(), 2)  # the author's and the reporter's
        self.assertEqual(Review.objects.get(pk=self.review.pk).version, 2)

    def test_a_direct_hide_blocks_the_authors_withdrawal_and_a_restoration_never_clears_one(self):
        with Pause(reviewmod, "hide_locked") as held:
            hiding = self.spawn(lambda: reviewmod.hide(self.boss_user, self.review.pk, 1, "Abusive"))
            self.reached(held)
            withdrawing = self.spawn(lambda: review_services.withdraw(self.author, self.review.ref, 1))
            self.blocked(1)
            held.release.set()
        self.finish(hiding, withdrawing)
        self.assertEqual(withdrawing[1]["error"].code, "review_hidden")
        reviewmod.restore(self.boss_user, self.review.pk, 2)
        review_services.withdraw(self.author, self.review.ref, 3)  # the author withdraws after the restoration
        reviewmod.hide(self.boss_user, self.review.pk, 4, "Abusive again")
        restored = reviewmod.restore(self.boss_user, self.review.pk, 5)
        self.assertIsNotNone(restored.withdrawn_at)  # a restoration never clears a withdrawal
