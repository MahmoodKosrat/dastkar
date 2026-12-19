"""The database is the last line: hostile writes against every material constraint and trigger of `moderation` 0001, each
refusal paired with the legitimate write that stays possible. Rows are written directly (the ORM, bypassing every
service), so what refuses them is PostgreSQL. A final group records what the database does NOT enforce, so the split
between database and service rules is explicit."""

import importlib
from datetime import timedelta

from django.db import DatabaseError, IntegrityError, connection, transaction
from django.test import TestCase
from django.utils import timezone

from accounts.models import AuditLog
from accounts.test_rbac import account
from artisans import products as product_services
from artisans import services as artisan_services
from messaging.helpers import key
from reviews import services as review_services
from reviews.models import Review

from . import reviewmod
from .helpers import DAY, Moderated
from .models import ACTION_TAKEN, DISMISSED, OPEN, WITHDRAWN, Report

A = AuditLog.Action


class Db(Moderated, TestCase):
    def setUp(self):
        self.world()
        self.t0 = timezone.now()

    def make(self, reporter=None, kind="product", **over):
        """A report row written directly. `kind` picks the target; `over` replaces any column."""
        target = {"product": {"product": self.product}, "shop": {"shop": self.shop}, "review": {"review": self.review, "snapshot_rating": 4, "snapshot_body": "Lovely bowl", "snapshot_version": 1}}[kind]
        reason = {"product": "unsafe", "shop": "fraud", "review": "abusive"}[kind]
        fields = {
            "reporter": reporter or self.me, "target_key": "k", "label": "L", "reason": reason, "request_key": key(),
            "request_fingerprint": "f" * 64, "created_at": self.t0, **target, **over,
        }  # fmt: skip
        return Report.objects.create(**fields)

    def refuses(self, work, fragment=None):
        with self.assertRaises(IntegrityError) as raised, transaction.atomic():
            work()
        if fragment:
            self.assertIn(fragment, str(raised.exception))

    def closing(self, **over):
        """The columns of a legitimate administrative dismissal."""
        return {"status": DISMISSED, "closed_at": self.t0 + timedelta(hours=1), "resolver": self.boss_user, "resolution_note": "Fine", "resolution_fingerprint": "r" * 64, **over}


class Targets(Db):
    def test_exactly_one_target(self):
        self.refuses(lambda: self.make(shop=self.shop), "report_exactly_one_target")  # a product and a shop
        self.refuses(lambda: self.make(review=self.review, snapshot_rating=4, snapshot_body="x", snapshot_version=1), "report_exactly_one_target")
        self.refuses(lambda: self.make(product=None))  # none: the trigger (the snapshot of a missing review) or the check refuses it
        self.assertEqual(self.make().target_type, "product")

    def test_the_reason_belongs_to_the_target(self):
        self.refuses(lambda: self.make(reason="fraud"), "report_reason_of_target")  # a shop reason on a product
        self.refuses(lambda: self.make(kind="shop", reason="unsafe"), "report_reason_of_target")
        self.refuses(lambda: self.make(kind="review", reason="misleading"), "report_reason_of_target")
        self.refuses(lambda: self.make(reason="made-up"), "report_reason_of_target")
        self.assertTrue(self.make(kind="review", reason="spam_or_fake", reporter=self.customer()).pk)

    def test_details_are_at_most_500_characters_and_required_for_other(self):
        with self.assertRaises(DatabaseError), transaction.atomic():  # the column is 500 wide; the check is the second line
            self.make(details="x" * 501)
        self.refuses(lambda: self.make(reason="other", details=""), "report_other_needs_details")
        self.assertTrue(self.make(reason="other", details="x" * 500).pk)

    def test_a_review_report_carries_its_snapshot_and_other_reports_carry_none(self):
        self.refuses(lambda: self.make(kind="review", snapshot_rating=None, snapshot_version=None), "the snapshot of a report is the review as it was filed")
        self.refuses(lambda: self.make(snapshot_rating=4, snapshot_version=1), "report_review_snapshot")
        self.refuses(lambda: self.make(snapshot_body="text"), "report_review_snapshot")
        self.refuses(lambda: self.make(kind="review", snapshot_rating=3), "the snapshot of a report is the review as it was filed")
        self.refuses(lambda: self.make(kind="review", snapshot_body="Edited text"), "the snapshot of a report is the review as it was filed")
        self.refuses(lambda: self.make(kind="review", snapshot_version=2), "the snapshot of a report is the review as it was filed")

    def test_a_label_and_a_public_key_are_never_empty(self):
        self.refuses(lambda: self.make(label=""), "report_label_and_key")
        self.refuses(lambda: self.make(target_key=""), "report_label_and_key")

    def test_a_reference_is_24_lowercase_hex_digits(self):
        for ref in ("A" * 24, "g" * 24, "a" * 23, "a" * 25):
            if len(ref) <= 24:
                self.refuses(lambda ref=ref: self.make(ref=ref), "reference")
        self.assertTrue(self.make(ref="ab" * 12).pk)

    def test_nobody_reports_their_own_product_shop_or_review_and_staff_do_not_report(self):
        self.refuses(lambda: self.make(reporter=self.owner), "their own product")
        self.refuses(lambda: self.make(kind="shop", reporter=self.owner), "their own shop")
        self.refuses(lambda: self.make(kind="review", reporter=self.author), "their own review")
        for staff in (self.boss_user, account("admin")):
            self.refuses(lambda staff=staff: self.make(reporter=staff), "only a marketplace account")

    def test_only_a_public_review_is_reported(self):
        review_services.withdraw(self.author, self.review.ref, 1)
        self.refuses(lambda: self.make(kind="review", snapshot_version=2), "only a public review")
        review_services.republish(self.author, self.review.ref, 2, now=self.base + timedelta(hours=1))
        reviewmod.hide(self.boss_user, self.review.pk, 3, "Abusive")
        self.refuses(lambda: self.make(kind="review", snapshot_version=4), "only a public review")
        reviewmod.restore(self.boss_user, self.review.pk, 4)
        self.assertTrue(self.make(kind="review", snapshot_version=5).pk)


class Uniqueness(Db):
    def test_one_open_report_per_reporter_and_target_but_other_reporters_and_closed_ones_may_repeat(self):
        first = self.make()
        self.refuses(lambda: self.make(), "report_one_open_product")
        self.assertTrue(self.make(reporter=self.customer()).pk)  # another reporter
        Report.objects.filter(pk=first.pk).update(status=WITHDRAWN, closed_at=self.t0 + timedelta(minutes=1))
        self.assertTrue(self.make().pk)  # the database allows it: the seven-day cooldown is the service's
        for kind in ("shop", "review"):
            self.make(kind=kind)
            self.refuses(lambda kind=kind: self.make(kind=kind), f"report_one_open_{kind}")

    def test_one_request_key_per_reporter(self):
        self.make(request_key="the-same-key-0000001")
        self.refuses(lambda: self.make(kind="shop", request_key="the-same-key-0000001"), "report_one_request_key")
        self.assertTrue(self.make(reporter=self.customer(), request_key="the-same-key-0000001").pk)


class Lifecycle(Db):
    def test_a_report_starts_open_and_each_status_carries_exactly_its_fields(self):
        self.refuses(lambda: self.make(**self.closing()), "a report starts open")
        self.refuses(lambda: self.make(status="bogus"), "a report starts open")
        self.refuses(lambda: self.make(closed_at=self.t0 + timedelta(hours=1)), "report_lifecycle_fields")  # open with a closing time
        self.refuses(lambda: self.make(resolution_note="x" * 3), "report_lifecycle_fields")
        report = self.make()
        for over in (
            {"status": WITHDRAWN},  # no closing time
            {"status": WITHDRAWN, "closed_at": self.t0 + timedelta(hours=1), "resolver": self.boss_user},
            {"status": DISMISSED, "closed_at": self.t0 + timedelta(hours=1)},  # no resolver, note or fingerprint
            self.closing(resolution_note=""),
            self.closing(resolution_fingerprint=""),
            self.closing(action="hide_review"),  # a dismissal names no action
            {**self.closing(), "status": ACTION_TAKEN},  # no action, no evidence
            {"status": OPEN, "resolver": self.boss_user},
            {"status": WITHDRAWN, "closed_at": self.t0 - DAY},  # closed before it was filed
        ):
            self.refuses(lambda over=over: Report.objects.filter(pk=report.pk).update(**over), "")
        self.assertEqual(Report.objects.get(pk=report.pk).status, OPEN)

    def test_the_legitimate_closures_succeed(self):
        for kind in ("withdrawn", "dismissed"):
            report = self.make(reporter=self.customer())
            over = {"status": WITHDRAWN, "closed_at": self.t0 + timedelta(hours=1)} if kind == "withdrawn" else self.closing()
            self.assertEqual(Report.objects.filter(pk=report.pk).update(**over), 1)

    def test_a_closed_report_is_frozen_and_its_filing_never_changes(self):
        report = self.make()
        for over in (
            {"reason": "misleading"}, {"details": "changed"}, {"label": "Other"}, {"target_key": "other"}, {"request_key": key()},
            {"request_fingerprint": "e" * 64}, {"created_at": self.t0 - DAY}, {"reporter": self.customer()}, {"ref": "ab" * 12},
            {"product": None, "shop": self.shop}, {"snapshot_body": "x"},
        ):
            self.refuses(lambda over=over: Report.objects.filter(pk=report.pk).update(**over), "")
        Report.objects.filter(pk=report.pk).update(**self.closing())
        for over in ({"resolution_note": "Changed"}, {"status": OPEN, "closed_at": None, "resolver": None, "resolution_note": "", "resolution_fingerprint": ""}, {"closed_at": self.t0 + DAY}):
            self.refuses(lambda over=over: Report.objects.filter(pk=report.pk).update(**over), "a closed report is frozen")
        self.refuses(lambda: Report.objects.filter(pk=report.pk).update(status=WITHDRAWN), "a closed report is frozen")

    def test_a_report_is_never_deleted(self):
        report = self.make()
        self.refuses(lambda: Report.objects.filter(pk=report.pk).delete(), "a report is never deleted")
        self.refuses(lambda: connection.cursor().execute("DELETE FROM moderation_report"), "a report is never deleted")
        Report.objects.filter(pk=report.pk).update(**self.closing())
        self.refuses(lambda: Report.objects.filter(pk=report.pk).delete(), "a report is never deleted")
        self.assertEqual(Report.objects.count(), 1)

    def test_only_the_super_admin_closes_a_report_administratively(self):
        report = self.make()
        for who in (account("admin"), self.author, self.me):
            self.refuses(lambda who=who: Report.objects.filter(pk=report.pk).update(**self.closing(resolver=who)), "only the Super Admin")
        self.assertEqual(Report.objects.filter(pk=report.pk).update(**self.closing()), 1)

    def test_action_taken_rests_on_an_audit_entry_of_the_matching_action_on_the_reported_object(self):
        review_report = self.make(kind="review")
        product_report = self.make(reporter=self.customer())
        shop_report = self.make(kind="shop", reporter=self.customer())
        closing = lambda action, entry: self.closing(status=ACTION_TAKEN, action=action, evidence=entry)  # noqa: E731
        other = self.reviewed(self.customer(), product=self.titled("Cup"))  # before the shop is restricted
        reviewmod.hide(self.boss_user, other.pk, 1, "Abusive")
        elsewhere = AuditLog.objects.get(action=A.REVIEW_HIDDEN)  # the hide of another review
        reviewmod.hide(self.boss_user, self.review.pk, 1, "Abusive")
        hide = AuditLog.objects.filter(action=A.REVIEW_HIDDEN).latest("id")
        product_services.remove_product(self.boss_user, self.product.pk, "Not allowed")
        removal = AuditLog.objects.get(action=A.PRODUCT_REMOVED)
        artisan_services.set_restriction(self.boss_user, self.shop.pk, "Misleading")
        restriction = AuditLog.objects.get(action=A.SELLING_RESTRICTED)
        unrelated = AuditLog.objects.create(actor=self.boss_user, target=self.me, action=A.ACCOUNT_UPDATED, changes={"full_name": ["a", "b"]})
        for report, action, entry in (
            (review_report, "hide_review", removal), (review_report, "remove_product", hide), (review_report, "hide_review", unrelated),
            (product_report, "remove_product", hide), (product_report, "remove_product", unrelated), (product_report, "restrict_shop", restriction),
            (shop_report, "restrict_shop", removal), (shop_report, "sanction_owner", unrelated), (shop_report, "hide_review", hide),
        ):
            self.refuses(lambda r=report, a=action, e=entry: Report.objects.filter(pk=r.pk).update(**closing(a, e)), "matching action")
        self.refuses(lambda: Report.objects.filter(pk=review_report.pk).update(**closing("hide_review", elsewhere)), "matching action")  # another review's hide
        for report, action, entry in ((review_report, "hide_review", hide), (product_report, "remove_product", removal), (shop_report, "restrict_shop", restriction)):
            self.assertEqual(Report.objects.filter(pk=report.pk).update(**closing(action, entry)), 1)

    def test_an_owner_sanction_entry_must_be_about_the_owner(self):
        report = self.make(kind="shop")
        from accounts import services as accounts

        accounts.change_account(self.boss_user, self.me.pk, A.ACCOUNT_UPDATED, {"status": "suspended"})
        about_someone_else = AuditLog.objects.get(action=A.ACCOUNT_UPDATED)
        self.refuses(lambda: Report.objects.filter(pk=report.pk).update(**self.closing(status=ACTION_TAKEN, action="sanction_owner", evidence=about_someone_else)), "matching action")
        accounts.change_account(self.boss_user, self.owner.pk, A.ACCOUNT_UPDATED, {"status": "suspended"})
        about_owner = AuditLog.objects.filter(action=A.ACCOUNT_UPDATED).latest("id")
        self.assertEqual(Report.objects.filter(pk=report.pk).update(**self.closing(status=ACTION_TAKEN, action="sanction_owner", evidence=about_owner)), 1)

    def test_an_audit_entry_that_a_report_rests_on_cannot_be_deleted(self):
        report = self.make(kind="review")
        reviewmod.hide(self.boss_user, self.review.pk, 1, "Abusive")
        hide = AuditLog.objects.get(action=A.REVIEW_HIDDEN)
        Report.objects.filter(pk=report.pk).update(**self.closing(status=ACTION_TAKEN, action="hide_review", evidence=hide))
        self.refuses(lambda: AuditLog.objects.filter(pk=hide.pk).delete())  # a protected reference


class Republication(Db):
    def withdrawn_with_open_report(self):
        report = self.make(kind="review")
        review_services.withdraw(self.author, self.review.ref, 1)
        return report

    def republish_sql(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE reviews_review SET withdrawn_at = NULL, version = version + 1, epoch_edits = epoch_edits + 1 WHERE id = %s", [self.review.pk]
            )

    def test_a_withdrawn_review_with_an_open_report_cannot_be_republished_by_any_write(self):
        report = self.withdrawn_with_open_report()
        self.refuses(self.republish_sql, "a review with an open report cannot be republished")
        self.assertIsNotNone(Review.objects.get(pk=self.review.pk).withdrawn_at)
        Report.objects.filter(pk=report.pk).update(status=WITHDRAWN, closed_at=self.t0 + timedelta(hours=1))
        self.republish_sql()  # closed: the same write now succeeds
        self.assertIsNone(Review.objects.get(pk=self.review.pk).withdrawn_at)

    def test_a_closed_or_other_report_does_not_block_and_the_other_review_triggers_still_hold(self):
        other = self.reviewed(self.customer(), product=self.titled("Cup"))
        self.make(kind="review")  # an open report on this review, not on `other`
        review_services.withdraw(other.customer, other.ref, 1)
        review_services.republish(other.customer, other.ref, 2)  # unaffected
        # the reviews 0001 rules are untouched: a hidden review keeps its content, nothing is deleted, the version rises by one
        reviewmod.hide(self.boss_user, self.review.pk, 1, "Abusive")
        for sql in ("UPDATE reviews_review SET rating = 1, version = version + 1 WHERE id = %s", "DELETE FROM reviews_review WHERE id = %s",
                    "UPDATE reviews_review SET hidden_reason = 'x', version = version + 5 WHERE id = %s"):
            with self.assertRaises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(sql, [self.review.pk])


class WhatTheDatabaseDoesNotEnforce(Db):
    """Service rules, recorded so nobody mistakes them for database invariants."""

    def test_quota_cooldown_and_visibility_are_the_services(self):
        for n in range(12):  # twelve reports in one day: the quota of ten is counted by the service, under the cart lock
            self.make(reporter=self.me, kind="product", product=self.titled(f"P{n}"))
        first = Report.objects.filter(reporter=self.me).first()
        Report.objects.filter(pk=first.pk).update(status=WITHDRAWN, closed_at=self.t0 + timedelta(minutes=1))
        self.assertTrue(self.make(product=first.product).pk)  # inside the cooldown
        product_services.remove_product(self.boss_user, self.product.pk, "Not allowed")
        self.assertTrue(self.make(reporter=self.customer()).pk)  # a product that is not public

    def test_the_reversal_guard_refuses_while_a_report_exists(self):
        migration = importlib.import_module("moderation.migrations.0001_reports_foundation")
        with connection.cursor() as cursor:
            cursor.execute(migration.REFUSE_REVERSAL)  # nothing to refuse yet
        self.make()
        with self.assertRaises(DatabaseError) as raised, transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(migration.REFUSE_REVERSAL)
        self.assertIn("cannot be reversed: reports exist", str(raised.exception))
