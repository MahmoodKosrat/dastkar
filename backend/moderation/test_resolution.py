"""Closing a report as the Super Admin: dismissal, inline hiding, and `action_taken` with evidence for every target and
action; which audit entries do not count (another object, another kind, a lifted sanction, an earlier sanction since
reversed, a rename that is not a sanction, an account sanction for a review); one entry for several reports;
restoration afterwards; exact replays and conflicting retries; atomic rollback; what the audit entry and the notice
leave out."""

from unittest import mock

from django.test import TestCase
from rest_framework.exceptions import PermissionDenied, ValidationError

from accounts import services as accounts
from accounts.audit_safe import safe_changes
from accounts.models import AuditLog
from artisans import products as product_services
from artisans import services as artisan_services
from artisans.models import Notification
from artisans.notices import MODERATION_KINDS, REPORT_CLOSED, REVIEW_HIDDEN
from reviews.models import Review

from . import evidence, inputs, output, resolution, reviewmod
from .helpers import Moderated
from .models import ACTION_TAKEN, DISMISSED, OPEN, WITHDRAWN

A = AuditLog.Action


class Closing(Moderated, TestCase):
    def setUp(self):
        self.world()

    def audit(self, action):
        return AuditLog.objects.filter(action=action).order_by("-id").first()

    def count(self, action):
        return AuditLog.objects.filter(action=action).count()

    def notices(self):
        """The review moderation and report notices only: delivering the purchases wrote other kinds."""
        return Notification.objects.filter(kind__in=MODERATION_KINDS).count()

    def suspend_owner(self):
        accounts.change_account(self.boss_user, self.owner.pk, A.ACCOUNT_UPDATED, {"status": "suspended"})
        return self.audit(A.ACCOUNT_UPDATED)

    def reinstate_owner(self):
        accounts.change_account(self.boss_user, self.owner.pk, A.ACCOUNT_UPDATED, {"status": "active"})

    def restrict(self):
        artisan_services.set_restriction(self.boss_user, self.shop.pk, "Misleading goods")
        return self.audit(A.SELLING_RESTRICTED)

    def unrestrict(self):
        artisan_services.set_restriction(self.boss_user, self.shop.pk, "")

    def remove(self):
        product_services.remove_product(self.boss_user, self.product.pk, "Not handmade")
        return self.audit(A.PRODUCT_REMOVED)

    def restore(self):
        product_services.restore_product(self.boss_user, self.product.pk)

    def invalid(self, report, action, entry):
        with self.assertRaises(resolution.Refusal) as refused:
            self.with_evidence(report, action, entry.pk)
        self.assertEqual(refused.exception.code, "evidence_invalid")
        self.assertEqual(self.reload(report).status, OPEN)  # nothing was closed

    # -- dismissal
    def test_dismissing_closes_the_report_with_the_private_note_and_tells_the_reporter_generically(self):
        report = self.filed(self.me, "product")
        done, replayed = self.dismiss(report, note="Looks fine to me; seller is known")
        self.assertEqual((done.status, replayed, done.resolver_id, done.action, done.evidence_id), (DISMISSED, False, self.boss_user.pk, "", None))
        self.assertEqual((done.resolution_note, done.closed_at is not None), ("Looks fine to me; seller is known", True))
        notice = Notification.objects.get(kind=REPORT_CLOSED)
        self.assertEqual((notice.user_id, notice.message, notice.target_type, notice.target_id), (self.me.pk, "", "report", report.pk))
        entry = self.audit(A.REPORT_RESOLVED)
        self.assertEqual((entry.actor_id, entry.object_type, entry.object_id), (self.boss_user.pk, "report", report.pk))
        shown = safe_changes(entry.changes)
        self.assertEqual(shown["status"], ["open", "dismissed"])
        self.assertNotIn("Looks fine", str(entry.changes) + str(shown))
        self.assertEqual(output.mine(done)["status"], "closed")

    def test_the_reporters_view_never_says_what_the_outcome_was(self):
        a, b = self.filed(self.customer(), "product"), self.filed(self.customer(), "review")
        self.dismiss(a)
        self.hide_now(b)
        keys = {"ref", "target", "label", "reason", "created_at", "status", "can_withdraw"}
        for report in (self.reload(a), self.reload(b)):
            mine = output.mine(report)
            self.assertEqual(set(mine), keys)
            self.assertEqual((mine["status"], mine["can_withdraw"]), ("closed", False))

    # -- inline hide
    def test_hiding_the_review_inline_closes_the_report_with_the_new_audit_entry_as_evidence(self):
        report = self.filed(self.me, "review")
        done, _ = self.hide_now(report, reason="Abusive language")
        review = Review.objects.get(pk=self.review.pk)
        self.assertEqual((review.hidden_reason, review.version), ("Abusive language", 2))
        hide = self.audit(A.REVIEW_HIDDEN)
        self.assertEqual((done.status, done.action, done.evidence_id), (ACTION_TAKEN, "hide_review", hide.pk))
        self.assertEqual(Notification.objects.filter(kind=REVIEW_HIDDEN, user=self.author).count(), 1)
        self.assertEqual(Notification.objects.filter(kind=REPORT_CLOSED, user=self.me).count(), 1)
        self.assertEqual(self.count(A.REPORT_RESOLVED), 1)
        # the reporter's notice names nobody and says nothing; the author's names no reporter
        for notice in Notification.objects.filter(kind__in=(REVIEW_HIDDEN, REPORT_CLOSED)):
            self.assertEqual(notice.message, "")
        # Exactly these: the entry says nothing of the report or who filed it.
        self.assertEqual(hide.changes, {"status": ["published", "hidden"], "reason": "Abusive language", "version": [1, 2]})

    def test_a_stale_inline_hide_changes_nothing(self):
        report = self.filed(self.me, "review")
        data = {"outcome": "action_taken", "action": "hide_review", "note": "Hidden", "expected_version": 7, "hide_reason": "Abusive"}
        with self.assertRaises(resolution.Refusal) as refused:
            resolution.resolve(self.boss_user, report.pk, inputs.resolution(data))
        self.assertEqual(refused.exception.code, "review_changed")
        self.assertEqual(refused.exception.review.pk, self.review.pk)
        self.assertEqual((self.reload(report).status, Review.objects.get(pk=self.review.pk).version), (OPEN, 1))
        self.assertEqual((self.count(A.REVIEW_HIDDEN), self.count(A.REPORT_RESOLVED), self.notices()), (0, 0, 0))

    def test_hiding_inline_an_already_hidden_review_is_invalid_and_the_hide_can_be_named_as_evidence_instead(self):
        first, second = self.filed(self.me, "review"), self.filed(self.customer(), "review")
        self.hide_now(first)
        with self.assertRaises(resolution.Refusal) as refused:
            self.hide_now(second)
        self.assertIn(refused.exception.code, ("review_changed", "invalid_transition"))
        self.assertEqual(self.reload(second).status, OPEN)
        done, _ = self.with_evidence(second, "hide_review", self.audit(A.REVIEW_HIDDEN).pk)
        self.assertEqual((done.status, done.evidence_id), (ACTION_TAKEN, self.audit(A.REVIEW_HIDDEN).pk))
        self.assertEqual(self.reload(first).evidence_id, done.evidence_id)  # several reports, one action
        self.assertEqual(self.count(A.REVIEW_HIDDEN), 1)

    def test_a_failure_of_any_write_rolls_back_the_hide_and_the_closure(self):
        report = self.filed(self.me, "review")
        real = Notification.objects.create

        def fail_on_closure(*args, **kwargs):
            if kwargs.get("kind") == REPORT_CLOSED:
                raise RuntimeError("boom")
            return real(*args, **kwargs)

        with mock.patch.object(Notification.objects, "create", side_effect=fail_on_closure):
            with self.assertRaises(RuntimeError):
                self.hide_now(report)
        self.assertEqual((self.reload(report).status, Review.objects.get(pk=self.review.pk).hidden_at), (OPEN, None))
        self.assertEqual((self.count(A.REVIEW_HIDDEN), self.count(A.REPORT_RESOLVED), self.notices()), (0, 0, 0))

    def test_the_resolver_may_not_hide_their_own_historical_review(self):
        from datetime import timedelta

        from django.utils import timezone

        when = timezone.now() - 2 * timedelta(days=1)
        cup = self.titled("Cup")
        own = Review.objects.create(
            customer=self.boss_user, product=cup, order_item=self.line(self.forged_order(self.boss_user, event_at=when, product=cup)),
            anchor_delivered_at=when, rating=3, body="Mine", created_at=when + timedelta(hours=1), epoch_start=when + timedelta(hours=1),
        )  # fmt: skip
        report = self.filed(self.me, "review", own.ref)
        data = {"outcome": "action_taken", "action": "hide_review", "note": "Hidden", "expected_version": 1, "hide_reason": "Abusive"}
        with self.assertRaises(PermissionDenied):
            resolution.resolve(self.boss_user, report.pk, inputs.resolution(data))
        self.assertEqual(self.reload(report).status, OPEN)

    # -- evidence
    def test_a_review_report_accepts_only_a_current_hide_of_that_review(self):
        report = self.filed(self.me, "review")
        other_author = self.customer()
        other = self.reviewed(other_author, product=self.titled("Cup"))
        reviewmod.hide(self.boss_user, other.pk, 1, "Abusive")
        elsewhere = self.audit(A.REVIEW_HIDDEN)
        self.invalid(report, "hide_review", elsewhere)  # a hide of another review
        self.invalid(report, "hide_review", self.audit(A.REVIEW_HIDDEN))
        unrelated = AuditLog.objects.create(actor=self.boss_user, target=self.me, action=A.ACCOUNT_UPDATED, changes={"full_name": ["a", "b"]})
        self.invalid(report, "hide_review", unrelated)
        with self.assertRaises(resolution.Refusal):
            self.with_evidence(report, "hide_review", 10**9)  # no such entry
        reviewmod.hide(self.boss_user, self.review.pk, 1, "Abusive")
        done, _ = self.with_evidence(report, "hide_review", self.audit(A.REVIEW_HIDDEN).pk)
        self.assertEqual(done.status, ACTION_TAKEN)

    def test_an_earlier_hide_that_was_restored_never_counts_even_after_a_second_hide(self):
        report = self.filed(self.me, "review")
        reviewmod.hide(self.boss_user, self.review.pk, 1, "First reason")
        old = self.audit(A.REVIEW_HIDDEN)
        reviewmod.restore(self.boss_user, self.review.pk, 2)
        self.invalid(report, "hide_review", old)  # restored: the review is not hidden
        reviewmod.hide(self.boss_user, self.review.pk, 3, "Second reason")
        new = self.audit(A.REVIEW_HIDDEN)
        self.invalid(report, "hide_review", old)  # hidden again, but by another entry (version 3 to 4, not 1 to 2)
        done, _ = self.with_evidence(report, "hide_review", new.pk)
        self.assertEqual(done.evidence_id, new.pk)

    def test_an_account_sanction_alone_never_resolves_a_review_report(self):
        report = self.filed(self.me, "review")
        accounts.change_account(self.boss_user, self.author.pk, A.ACCOUNT_UPDATED, {"status": "suspended"})
        suspension = self.audit(A.ACCOUNT_UPDATED)
        with self.assertRaises(ValidationError):
            self.with_evidence(report, "sanction_owner", suspension.pk)  # not an action for a review
        self.invalid(report, "hide_review", suspension)
        self.assertEqual(self.reload(report).status, OPEN)

    def test_a_product_report_accepts_the_removal_that_produced_the_current_state(self):
        report = self.filed(self.me, "product")
        removal = self.remove()
        done, _ = self.with_evidence(report, "remove_product", removal.pk)
        self.assertEqual((done.status, done.action, done.evidence_id), (ACTION_TAKEN, "remove_product", removal.pk))

    def test_a_removal_that_was_restored_or_replaced_counts_only_while_it_is_the_current_one(self):
        report = self.filed(self.me, "product")
        old = self.remove()
        self.restore()
        self.invalid(report, "remove_product", old)  # restored
        new = self.remove()
        self.invalid(report, "remove_product", old)  # removed again, but by another entry
        done, _ = self.with_evidence(report, "remove_product", new.pk)
        self.assertEqual(done.evidence_id, new.pk)

    def test_a_removal_of_another_product_or_an_unrelated_entry_does_not_count(self):
        report = self.filed(self.me, "product")
        cup = self.titled("Cup")
        product_services.remove_product(self.boss_user, cup.pk, "Other reason")
        self.invalid(report, "remove_product", self.audit(A.PRODUCT_REMOVED))
        self.invalid(report, "remove_product", AuditLog.objects.create(actor=self.boss_user, object_type="product", object_id=self.product.pk, action=A.PRODUCT_RESTORED, changes={}))
        self.assertEqual(self.reload(report).status, OPEN)  # the product is not even removed

    def test_an_unavailable_target_is_not_evidence_by_itself(self):
        report = self.filed(self.me, "product")
        self.suspend_owner()  # the product is no longer public, but nothing was done to the product
        self.invalid(report, "remove_product", self.audit(A.ACCOUNT_UPDATED))
        self.restrict()
        self.invalid(report, "remove_product", self.audit(A.SELLING_RESTRICTED))

    def test_an_owner_suspension_counts_for_a_product_or_shop_report_until_it_is_reversed(self):
        product_report, shop_report = self.filed(self.me, "product"), self.filed(self.me, "shop")
        suspension = self.suspend_owner()
        for report in (product_report, shop_report):
            self.assertIn(suspension.pk, [e.pk for _, e in evidence.candidates(report)])
        rename = accounts.change_account(self.boss_user, self.owner.pk, A.ACCOUNT_UPDATED, {"full_name": "Renamed"})
        rename = self.audit(A.ACCOUNT_UPDATED)
        self.invalid(product_report, "sanction_owner", rename)  # not a change of status
        done, _ = self.with_evidence(product_report, "sanction_owner", suspension.pk)  # a later unrelated update does not hide it
        self.assertEqual(done.status, ACTION_TAKEN)
        self.reinstate_owner()
        self.invalid(shop_report, "sanction_owner", suspension)  # reversed
        self.suspend_owner()
        self.invalid(shop_report, "sanction_owner", suspension)  # an earlier suspension, since reversed
        done, _ = self.with_evidence(shop_report, "sanction_owner", self.audit(A.ACCOUNT_UPDATED).pk)
        self.assertEqual(done.status, ACTION_TAKEN)

    def test_a_deleted_owner_counts_and_another_accounts_suspension_does_not(self):
        report = self.filed(self.me, "shop")
        accounts.change_account(self.boss_user, self.me.pk, A.ACCOUNT_UPDATED, {"status": "suspended"})
        self.invalid(report, "sanction_owner", self.audit(A.ACCOUNT_UPDATED))  # the reporter's, not the owner's
        accounts.delete_account(self.boss_user, self.owner.pk)
        deletion = self.audit(A.ACCOUNT_DELETED)
        done, _ = self.with_evidence(report, "sanction_owner", deletion.pk)
        self.assertEqual(done.evidence_id, deletion.pk)

    def test_a_shop_report_accepts_the_restriction_that_produced_the_current_state(self):
        report = self.filed(self.me, "shop")
        old = self.restrict()
        self.unrestrict()
        self.invalid(report, "restrict_shop", old)  # lifted
        new = self.restrict()
        self.invalid(report, "restrict_shop", old)  # restricted again by another entry
        done, _ = self.with_evidence(report, "restrict_shop", new.pk)
        self.assertEqual((done.status, done.action), (ACTION_TAKEN, "restrict_shop"))
        self.assertEqual(evidence.candidates(self.reload(report))[0][1].pk, new.pk)

    def test_an_action_of_another_kind_of_target_is_refused_before_any_evidence_is_read(self):
        shop_report = self.filed(self.me, "shop")
        product_report = self.filed(self.me, "product")
        for report, action in ((shop_report, "remove_product"), (product_report, "restrict_shop"), (product_report, "hide_review")):
            with self.assertRaises(ValidationError):
                self.with_evidence(report, action, 1)

    def test_several_reports_may_share_one_action_and_restoring_later_rewrites_nothing(self):
        first, second = self.filed(self.me, "product"), self.filed(self.customer(), "product")
        removal = self.remove()
        self.with_evidence(first, "remove_product", removal.pk)
        self.with_evidence(second, "remove_product", removal.pk, note="Same action")
        self.restore()  # the product is back to hidden: history stays
        for report in (first, second):
            stored = self.reload(report)
            self.assertEqual((stored.status, stored.evidence_id, stored.action), (ACTION_TAKEN, removal.pk, "remove_product"))
        self.assertEqual(self.count(A.PRODUCT_RESTORED), 1)

    def test_the_candidate_list_is_advisory_and_lists_only_what_would_be_accepted(self):
        report = self.filed(self.me, "product")
        self.assertEqual(evidence.candidates(report), [])
        old = self.remove()
        self.restore()
        self.assertEqual(evidence.candidates(report), [])
        new = self.remove()
        self.assertEqual([(a, e.pk) for a, e in evidence.candidates(report)], [("remove_product", new.pk)])
        item = output.evidence_item("remove_product", new)
        self.assertEqual(set(item), {"id", "action", "audit_action", "created_at", "changes"})
        self.assertNotEqual(old.pk, new.pk)

    # -- retries
    def test_the_exact_request_again_returns_the_stored_result_and_writes_nothing(self):
        report = self.filed(self.me, "review")
        data = {"outcome": "action_taken", "action": "hide_review", "note": "Hidden", "expected_version": 1, "hide_reason": "Abusive"}
        first, replayed = resolution.resolve(self.boss_user, report.pk, inputs.resolution(data))
        counts = (self.notices(), AuditLog.objects.count(), Review.objects.get(pk=self.review.pk).version)
        again, replayed_again = resolution.resolve(self.boss_user, report.pk, inputs.resolution(data))
        self.assertEqual((replayed, replayed_again, again.pk, again.evidence_id), (False, True, first.pk, first.evidence_id))
        self.assertEqual((self.notices(), AuditLog.objects.count(), Review.objects.get(pk=self.review.pk).version), counts)

    def test_an_old_inline_hide_never_hides_the_review_again_after_its_restoration(self):
        report = self.filed(self.me, "review")
        data = {"outcome": "action_taken", "action": "hide_review", "note": "Hidden", "expected_version": 1, "hide_reason": "Abusive"}
        resolution.resolve(self.boss_user, report.pk, inputs.resolution(data))
        reviewmod.restore(self.boss_user, self.review.pk, 2)
        again, replayed = resolution.resolve(self.boss_user, report.pk, inputs.resolution(data))
        self.assertTrue(replayed)
        self.assertIsNone(Review.objects.get(pk=self.review.pk).hidden_at)
        self.assertEqual(self.count(A.REVIEW_HIDDEN), 1)

    def test_a_different_request_against_a_closed_report_is_a_conflict_whatever_changed(self):
        report = self.filed(self.me, "review")
        base = {"outcome": "action_taken", "action": "hide_review", "note": "Hidden", "expected_version": 1, "hide_reason": "Abusive"}
        resolution.resolve(self.boss_user, report.pk, inputs.resolution(base))
        for change in ({"note": "Another note"}, {"hide_reason": "Another reason"}, {"expected_version": 2}):
            with self.assertRaises(resolution.Refusal) as refused:
                resolution.resolve(self.boss_user, report.pk, inputs.resolution({**base, **change}))
            self.assertEqual(refused.exception.code, "report_closed", change)
        with self.assertRaises(resolution.Refusal):
            self.dismiss(report)
        self.assertEqual(self.reload(report).status, ACTION_TAKEN)

    def test_a_report_the_reporter_withdrew_cannot_be_resolved(self):
        from . import reports

        report = self.filed(self.me, "product")
        reports.withdraw(self.me, report.ref)
        with self.assertRaises(resolution.Refusal) as refused:
            self.dismiss(report)
        self.assertEqual(refused.exception.code, "report_closed")
        self.assertEqual(self.reload(report).status, WITHDRAWN)
        self.assertEqual(Notification.objects.filter(kind=REPORT_CLOSED).count(), 0)  # a withdrawal sends no closure notice

    def test_only_the_super_admin_resolves(self):
        from accounts.test_rbac import account

        report = self.filed(self.me, "product")
        for who in (account("admin"), self.me, account("artisan")):
            with self.assertRaises(PermissionDenied):
                resolution.resolve(who, report.pk, inputs.resolution({"outcome": "dismissed", "note": "Not needed"}))
        self.assertEqual(self.reload(report).status, OPEN)

    def test_a_missing_report_is_a_404(self):
        from rest_framework.exceptions import NotFound

        with self.assertRaises(NotFound):
            resolution.resolve(self.boss_user, 10**9, inputs.resolution({"outcome": "dismissed", "note": "Not needed"}))


class ResolutionInput(TestCase):
    def test_what_each_outcome_takes(self):
        ok = inputs.resolution({"outcome": "dismissed", "note": "Fine as it is"})
        self.assertEqual(ok, {"outcome": "dismissed", "note": "Fine as it is"})
        for data in (
            {"outcome": "dismissed", "note": "Fine", "action": "hide_review"},
            {"outcome": "dismissed", "note": "Fine", "evidence": 3},
            {"outcome": "dismissed", "note": "  "},
            {"outcome": "dismissed", "note": "ab"},
            {"outcome": "SECRET", "note": "Fine as it is"},
            {"outcome": "action_taken", "note": "Fine as it is"},
            {"outcome": "action_taken", "note": "Fine as it is", "action": "remove_product"},
            {"outcome": "action_taken", "note": "Fine as it is", "action": "hide_review", "expected_version": 1},
            {"outcome": "action_taken", "note": "Fine as it is", "action": "hide_review", "evidence": 2, "expected_version": 1, "hide_reason": "Abusive"},
            {"outcome": "action_taken", "note": "Fine as it is", "action": "hide_review", "evidence": "2"},
            {"outcome": "action_taken", "note": "Fine as it is", "action": "nothing", "evidence": 2},
            {"outcome": "action_taken", "note": "Fine as it is", "action": "hide_review", "expected_version": 0, "hide_reason": "Abusive"},
            {"outcome": "action_taken", "note": "x" * 1001, "action": "remove_product", "evidence": 2},
            {"outcome": "action_taken", "note": "bad\x00", "action": "remove_product", "evidence": 2},
        ):
            with self.assertRaises(ValidationError, msg=str(data)) as error:
                inputs.resolution(data)
            self.assertNotIn("SECRET", str(error.exception.detail))

    def test_the_fingerprint_covers_every_material_parameter(self):
        base = {"outcome": "action_taken", "action": "hide_review", "note": "Hidden", "expected_version": 1, "hide_reason": "Abusive"}
        seen = {inputs.resolution_fingerprint(inputs.resolution(base))}
        for change in ({"note": "Hidden!"}, {"hide_reason": "Abusive!"}, {"expected_version": 2}):
            seen.add(inputs.resolution_fingerprint(inputs.resolution({**base, **change})))
        seen.add(inputs.resolution_fingerprint(inputs.resolution({"outcome": "action_taken", "action": "hide_review", "note": "Hidden", "evidence": 5})))
        seen.add(inputs.resolution_fingerprint(inputs.resolution({"outcome": "action_taken", "action": "hide_review", "note": "Hidden", "evidence": 6})))
        seen.add(inputs.resolution_fingerprint(inputs.resolution({"outcome": "dismissed", "note": "Hidden"})))
        self.assertEqual(len(seen), 7)  # the base, three changes, two evidence ids and a dismissal
        # normalisation: spacing differences in the note do not make a different request
        a = inputs.resolution_fingerprint(inputs.resolution({"outcome": "dismissed", "note": "  Fine as it is \r\n"}))
        b = inputs.resolution_fingerprint(inputs.resolution({"outcome": "dismissed", "note": "Fine as it is"}))
        self.assertEqual(a, b)
