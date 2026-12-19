"""Filing, withdrawing and the rules around them, through the services: every target and reason, who may report,
what is public, duplicates, idempotent retries, the ten-a-day quota and the seven-day cooldown with their exact
boundaries."""

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from accounts.models import AuditLog, User
from accounts.test_rbac import account
from artisans import products as product_services
from artisans.models import BusinessProfile, Product
from messaging.helpers import key
from reviews import services as review_services

from . import inputs, reports
from .helpers import Moderated, at
from .models import COOLDOWN_DAYS, DAILY_LIMIT, DISMISSED, OPEN, REASONS, WITHDRAWN, Report


class Filing(Moderated, TestCase):
    def setUp(self):
        self.world()

    def test_every_target_and_every_reason_files_one_open_report(self):
        for kind, reasons in REASONS.items():
            for reason in reasons:
                who = self.customer()
                report, created = self.file(who, kind, reason=reason, details="It is wrong" if reason == "other" else "")
                self.assertTrue(created)
                self.assertEqual((report.status, report.target_type, report.reason, report.reporter_id), (OPEN, kind, reason, who.pk))
        self.assertEqual(Report.objects.count(), sum(len(r) for r in REASONS.values()))

    def test_the_filing_evidence_is_captured_and_public_safe(self):
        shop = self.filed(self.me, "shop")
        self.assertEqual((shop.label, shop.target_key), (self.shop.business_name, self.shop.slug))
        product = self.filed(self.me, "product")
        self.assertEqual((product.label, product.target_key), (self.product.title, str(self.product.pk)))
        review = self.filed(self.me, "review")
        # a review's label is the reviewed product's title: never the text, the rating or the reviewer
        self.assertEqual((review.label, review.target_key), (self.product.title, self.review.ref))
        self.assertNotIn(self.review.body, review.label)
        self.assertEqual((review.snapshot_rating, review.snapshot_body, review.snapshot_version), (4, "Lovely bowl", 1))
        self.assertEqual((product.snapshot_rating, product.snapshot_body), (None, ""))

    def test_artisans_and_drivers_report_as_customers_do(self):
        for kind in ("artisan", "driver", "artisan_driver"):
            self.assertTrue(self.file(account(kind), "product")[1], kind)

    def test_staff_and_inactive_accounts_cannot_report(self):
        for who in (account("admin"), self.boss_user, account("inactive")):
            with self.assertRaises(PermissionDenied):
                self.file(who, "product")
        self.assertEqual(Report.objects.count(), 0)

    def test_a_missing_or_nonpublic_target_is_one_404_and_files_nothing(self):
        gone = self.shop.pk + 999
        cases = [("product", gone), ("shop", "no-such-shop"), ("review", "0" * 24)]
        for kind, target in cases:
            with self.assertRaises(NotFound):
                self.file(self.me, kind, target)
        Product.objects.filter(pk=self.product.pk).update(status="hidden")  # unpublished
        with self.assertRaises(NotFound):
            self.file(self.me, "product")
        with self.assertRaises(NotFound):
            self.file(self.me, "review")  # the product is not public, so neither is its review
        Product.objects.filter(pk=self.product.pk).update(status="published")
        BusinessProfile.objects.filter(pk=self.shop.pk).update(restricted_at=timezone.now(), restriction_reason="x")
        with self.assertRaises(NotFound):
            self.file(self.me, "shop")
        self.assertEqual(Report.objects.count(), 0)

    def test_withdrawn_and_hidden_reviews_are_not_reportable(self):
        review_services.withdraw(self.author, self.review.ref, 1)
        with self.assertRaises(NotFound):
            self.file(self.me, "review")
        review_services.republish(self.author, self.review.ref, 2, now=self.base + timedelta(hours=1))
        from . import reviewmod

        reviewmod.hide(self.boss_user, self.review.pk, 3, "Abusive")
        with self.assertRaises(NotFound):
            self.file(self.me, "review")

    def test_your_own_public_content_is_refused_as_own_content(self):
        from .reports import OwnContent

        for kind in ("product", "shop"):
            with self.assertRaises(OwnContent):
                self.file(self.owner, kind)
        with self.assertRaises(OwnContent):
            self.file(self.author, "review")
        # a shop owner may report a review of their own product: it is not their content
        self.assertTrue(self.file(self.owner, "review")[1])
        self.assertEqual(Report.objects.count(), 1)

    def test_own_content_that_is_not_public_is_the_same_404(self):
        Product.objects.filter(pk=self.product.pk).update(status="hidden")
        with self.assertRaises(NotFound):
            self.file(self.owner, "product")

    def test_one_open_report_per_reporter_and_target_but_others_may_report(self):
        first = self.filed(self.me, "product")
        with self.assertRaises(reports.Refused) as refused:
            self.file(self.me, "product", reason="unsafe")
        self.assertEqual((refused.exception.code, refused.exception.report.pk), ("already_reported", first.pk))
        other = self.customer()
        self.assertTrue(self.file(other, "product")[1])
        self.assertEqual(Report.objects.filter(status=OPEN).count(), 2)

    def test_the_same_request_with_the_same_key_is_a_replay_and_costs_nothing(self):
        k = key()
        first, created = self.file(self.me, "product", key_=k)
        again, created_again = self.file(self.me, "product", key_=k)
        self.assertEqual((created, created_again, again.pk), (True, False, first.pk))
        self.assertEqual(Report.objects.count(), 1)

    def test_the_same_key_for_another_request_is_a_conflict_and_changes_nothing(self):
        k = key()
        first, _ = self.file(self.me, "product", key_=k, reason="unsafe")
        for kind, reason in (("product", "misleading"), ("shop", "fraud")):
            with self.assertRaises(reports.Refused) as refused:
                self.file(self.me, kind, reason=reason, key_=k)
            self.assertEqual(refused.exception.code, "idempotency_conflict")
        self.assertEqual(self.reload(first).reason, "unsafe")
        self.assertEqual(Report.objects.count(), 1)

    def test_a_new_key_on_a_reported_target_is_not_a_replay(self):
        self.filed(self.me, "product", key_=key())
        with self.assertRaises(reports.Refused) as refused:
            self.file(self.me, "product", key_=key())
        self.assertEqual(refused.exception.code, "already_reported")

    def test_a_replay_after_closure_returns_the_original_even_when_the_target_is_gone(self):
        k = key()
        first, _ = self.file(self.me, "product", key_=k)
        reports.withdraw(self.me, first.ref)
        product_services.remove_product(self.boss_user, self.product.pk, "Not allowed")
        again, created = self.file(self.me, "product", key_=k)
        self.assertEqual((created, again.pk, again.status), (False, first.pk, WITHDRAWN))

    def test_a_delayed_retry_never_creates_a_report_after_the_cooldown_expires(self):
        k = key()
        t0 = timezone.now()
        with at(t0):
            first, _ = self.file(self.me, "product", key_=k)
            reports.withdraw(self.me, first.ref)
        with at(t0 + timedelta(days=COOLDOWN_DAYS, seconds=1)):
            again, created = self.file(self.me, "product", key_=k)  # the same key: the original, not a new report
            self.assertEqual((created, again.pk), (False, first.pk))
            second, created = self.file(self.me, "product", key_=key())  # a genuinely new key is a new report
            self.assertTrue(created)
        self.assertEqual(Report.objects.count(), 2)

    def test_malformed_input_is_refused_without_echo(self):
        for data in (
            {"target_type": "shop", "target": "x" * 61, "reason": "fraud"},
            {"target_type": "product", "target": True, "reason": "unsafe"},
            {"target_type": "product", "target": "7", "reason": "unsafe"},
            {"target_type": "product", "target": 1, "reason": "fraud"},
            {"target_type": "SECRET-KIND", "target": 1, "reason": "unsafe"},
            {"target_type": "product", "target": 1, "reason": "unsafe", "extra": 1},
            {"target_type": "product", "target": 1, "reason": "other"},
            {"target_type": "product", "target": 1, "reason": "other", "details": "ab"},
            {"target_type": "product", "target": 1, "reason": "unsafe", "details": "x" * 501},
            {"target_type": "product", "target": 1, "reason": "unsafe", "details": "bad\x00text"},
            {"target_type": "product", "target": 1, "reason": "unsafe", "details": "lone \ud800 surrogate"},
            {"target_type": "review", "target": "ABC", "reason": "abusive"},
        ):
            with self.assertRaises(ValidationError, msg=str(data)) as error:
                inputs.report(data)
            self.assertNotIn("SECRET", str(error.exception.detail), data)


class Withdrawing(Moderated, TestCase):
    def setUp(self):
        self.world()

    def test_the_reporter_withdraws_their_open_report_and_the_replay_is_safe(self):
        report = self.filed(self.me, "product")
        done, changed = reports.withdraw(self.me, report.ref)
        self.assertEqual((done.status, changed, done.closed_at is not None, done.resolver_id), (WITHDRAWN, True, True, None))
        again, changed_again = reports.withdraw(self.me, report.ref)
        self.assertEqual((again.pk, changed_again, again.closed_at), (report.pk, False, done.closed_at))

    def test_another_accounts_report_and_a_missing_one_are_the_same_404(self):
        report = self.filed(self.me, "product")
        for ref in (report.ref, "f" * 24):
            with self.assertRaises(NotFound):
                reports.withdraw(self.customer(), ref)
        self.assertEqual(self.reload(report).status, OPEN)

    def test_an_administratively_closed_report_cannot_be_withdrawn_and_the_outcome_is_not_said(self):
        dismissed = self.filed(self.customer(), "product")
        self.dismiss(dismissed)
        actioned = self.filed(self.customer(), "review")
        self.hide_now(actioned)
        for report in (dismissed, actioned):
            with self.assertRaises(reports.Refused) as refused:
                reports.withdraw(User.objects.get(pk=report.reporter_id), report.ref)
            self.assertEqual((refused.exception.code, refused.exception.report), ("report_closed", None))

    def test_staff_and_a_suspended_reporter_cannot_withdraw(self):
        from accounts import services as accounts

        report = self.filed(self.me, "product")
        accounts.change_account(self.boss_user, self.me.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "suspended"})
        with self.assertRaises(PermissionDenied):
            reports.withdraw(self.me, report.ref)
        self.assertEqual(self.reload(report).status, OPEN)


class Quota(Moderated, TestCase):
    def setUp(self):
        self.world()
        self.products = [self.titled(f"P{n}") for n in range(DAILY_LIMIT + 2)]

    def file_n(self, n, at_time=None, who=None):
        with at(at_time or timezone.now()):
            return self.file(who or self.me, "product", self.products[n].pk, "unsafe")

    def test_ten_new_reports_in_a_rolling_day_then_the_eleventh_is_refused(self):
        for n in range(DAILY_LIMIT):
            self.assertTrue(self.file_n(n)[1])
        with self.assertRaises(reports.Refused) as refused:
            self.file_n(DAILY_LIMIT)
        self.assertEqual(refused.exception.code, "report_limit")
        self.assertEqual(Report.objects.filter(reporter=self.me).count(), DAILY_LIMIT)

    def test_the_boundary_is_strictly_after_now_minus_24_hours(self):
        t0 = timezone.now()
        for n in range(DAILY_LIMIT):
            self.file_n(n, t0)
        with self.assertRaises(reports.Refused):
            self.file_n(DAILY_LIMIT, t0 + timedelta(hours=24) - timedelta(microseconds=1))  # the ten are still inside the day
        self.assertTrue(self.file_n(DAILY_LIMIT, t0 + timedelta(hours=24))[1])  # created_at == now - 24h is no longer counted

    def test_withdrawing_does_not_refund_the_quota_and_a_replay_costs_nothing(self):
        for n in range(DAILY_LIMIT - 1):
            self.file_n(n)
        last, _ = self.file_n(DAILY_LIMIT - 1)
        reports.withdraw(self.me, last.ref)
        with self.assertRaises(reports.Refused) as refused:
            self.file_n(DAILY_LIMIT)
        self.assertEqual(refused.exception.code, "report_limit")
        # a replay of an old filing is still a replay at the limit
        k = key()
        other = self.customer()
        first, _ = self.file(other, "product", self.products[0].pk, "unsafe", key_=k)
        again, created = self.file(other, "product", self.products[0].pk, "unsafe", key_=k)
        self.assertEqual((again.pk, created), (first.pk, False))

    def test_a_refused_filing_uses_no_quota_and_other_reporters_are_independent(self):
        for n in range(DAILY_LIMIT):
            self.file_n(n)
        for _ in range(3):
            with self.assertRaises(reports.Refused):
                self.file_n(DAILY_LIMIT)
        self.assertEqual(Report.objects.filter(reporter=self.me).count(), DAILY_LIMIT)
        self.assertTrue(self.file_n(DAILY_LIMIT, who=self.customer())[1])


class Cooldown(Moderated, TestCase):
    def setUp(self):
        self.world()

    def closed_report(self, how, kind="review", t0=None, target=None):
        t0 = t0 or timezone.now()
        with at(t0):
            report = self.filed(self.me, kind, target)
        with at(t0 + timedelta(hours=1)):
            if how == "withdrawn":
                reports.withdraw(self.me, report.ref)
            elif how == "dismissed":
                self.dismiss(report)
            else:
                self.hide_now(report)
        return self.reload(report)

    def test_seven_days_after_any_closure_with_the_exact_boundary(self):
        for how in ("withdrawn", "dismissed"):  # a hidden review is no longer public: its cooldown is the next test
            review = self.reviewed(self.customer(), product=self.titled(f"Q{how}"), body=f"Text {how}")
            closed = self.closed_report(how, kind="review", target=review.ref)
            self.assertEqual(closed.status, {"withdrawn": WITHDRAWN, "dismissed": DISMISSED}[how])
            edge = closed.closed_at + timedelta(days=COOLDOWN_DAYS)
            with at(edge - timedelta(microseconds=1)):
                with self.assertRaises(reports.Refused) as refused:
                    self.file(self.me, "review", review.ref, "spam_or_fake")
                self.assertEqual(refused.exception.code, "report_cooldown", how)
            with at(edge):
                self.assertTrue(self.file(self.me, "review", review.ref, "spam_or_fake")[1], how)

    def test_the_cooldown_after_a_hidden_review_restored_applies_from_the_closure(self):
        from . import reviewmod

        closed = self.closed_report("action_taken")
        review = type(self.review).objects.get(pk=self.review.pk)
        with at(closed.closed_at + timedelta(days=1)):
            reviewmod.restore(self.boss_user, review.pk, review.version)
            with self.assertRaises(reports.Refused) as refused:
                self.file(self.me, "review")
            self.assertEqual(refused.exception.code, "report_cooldown")
        with at(closed.closed_at + timedelta(days=COOLDOWN_DAYS)):
            self.assertTrue(self.file(self.me, "review")[1])

    def test_another_reporter_and_another_target_are_not_in_cooldown(self):
        closed = self.closed_report("dismissed", kind="product")
        with at(closed.closed_at + timedelta(days=1)):
            self.assertTrue(self.file(self.customer(), "product")[1])
            self.assertTrue(self.file(self.me, "shop")[1])

    def test_open_beats_cooldown_in_the_answer(self):
        closed = self.closed_report("withdrawn", kind="product")
        t = closed.closed_at + timedelta(days=COOLDOWN_DAYS)
        with at(t):
            self.filed(self.me, "product")
        with at(t + timedelta(hours=1)), self.assertRaises(reports.Refused) as refused:
            self.file(self.me, "product")
        self.assertEqual(refused.exception.code, "already_reported")


class ReportsChangeNothing(Moderated, TestCase):
    def setUp(self):
        self.world()

    def test_filing_never_hides_content_changes_ratings_or_restricts_selling(self):
        from reviews import ratings

        for kind in ("product", "shop", "review"):
            for who in (self.customer(), self.customer(), self.customer()):
                self.file(who, kind)
        review = type(self.review).objects.get(pk=self.review.pk)
        self.assertEqual((review.hidden_at, review.withdrawn_at, review.version), (None, None, 1))
        self.assertEqual(ratings.distribution(self.product.pk)["count"], 1)
        self.assertEqual(Product.objects.get(pk=self.product.pk).status, "published")
        shop = BusinessProfile.objects.get(pk=self.shop.pk)
        self.assertIsNone(shop.restricted_at)
        self.assertTrue(shop.user.is_active)
