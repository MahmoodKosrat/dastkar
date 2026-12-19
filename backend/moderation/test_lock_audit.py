"""The row locks of the real report and moderation services, read from the SQL they send, compared with
`locking.SEQUENCES`; every sequence follows the one global order (cart, accounts, shop, product, categories,
subcategories, review, report); the reads take none; and no flow here locks an order. A change that breaks the
approved order fails here. The republication of a review is audited by `reviews.test_lock_audit` (unchanged)."""

import inspect

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from accounts.tokens import AccessToken
from messaging.helpers import key
from messaging.test_lock_audit import row_locks
from reviews import services as review_services

from . import inputs, locking, reports, resolution, reviewmod
from .helpers import Moderated
from .locking import ORDER, SEQUENCES


class LockAudit(Moderated, TestCase):
    def setUp(self):
        self.world()
        self.seen = []

    def locks(self, work):
        with CaptureQueriesContext(connection) as captured:
            work()
        steps = row_locks(captured.captured_queries)
        self.seen.append(steps)
        return steps

    def test_filing_locks_the_declared_sequence_for_each_target(self):
        for kind, name in (("product", "file:product"), ("shop", "file:shop"), ("review", "file:review")):
            who = self.customer()
            self.assertEqual(self.locks(lambda who=who, kind=kind: self.file(who, kind)), SEQUENCES[name], kind)

    def test_a_replay_a_missing_target_and_every_refusal_take_no_more_than_the_filing_does(self):
        k = key()
        who = self.customer()
        self.file(who, "product", key_=k)
        self.assertEqual(self.locks(lambda: self.file(who, "product", key_=k)), SEQUENCES["replay"])
        self.assertEqual(self.locks(lambda: self._refused(lambda: self.file(who, "product", self.product.pk + 999))), SEQUENCES["replay"])
        self.assertEqual(self.locks(lambda: self._refused(lambda: self.file(who, "product"))), SEQUENCES["file:product"])  # already reported

    def _refused(self, work):
        try:
            work()
        except Exception:  # noqa: BLE001 - the refusal is the point
            pass

    def test_withdrawing_locks_the_cart_the_reporter_and_the_report(self):
        report = self.filed(self.me, "product")
        self.assertEqual(self.locks(lambda: reports.withdraw(self.me, report.ref)), SEQUENCES["withdraw"])
        self.assertEqual(self.locks(lambda: reports.withdraw(self.me, report.ref)), SEQUENCES["withdraw"])  # a replay

    def test_hiding_and_restoring_lock_the_accounts_then_the_review_exclusively(self):
        self.assertEqual(self.locks(lambda: reviewmod.hide(self.boss_user, self.review.pk, 1, "Abusive")), SEQUENCES["review"])
        self.assertEqual(self.locks(lambda: reviewmod.restore(self.boss_user, self.review.pk, 2)), SEQUENCES["review"])
        self.assertEqual(self.locks(lambda: self._refused(lambda: reviewmod.restore(self.boss_user, self.review.pk, 3))), SEQUENCES["review"])

    def test_resolving_locks_the_target_then_the_report_last(self):
        cases = (
            ("product", SEQUENCES["resolve:product"]), ("shop", SEQUENCES["resolve:shop"]), ("review", SEQUENCES["resolve:review"]),
        )
        for kind, expected in cases:
            report = self.filed(self.customer(), kind)
            self.assertEqual(self.locks(lambda report=report: self.dismiss(report)), expected, kind)
        hide = self.filed(self.customer(), "review")
        self.assertEqual(self.locks(lambda: self.hide_now(hide)), SEQUENCES["resolve:review-hide"])

    def test_every_sequence_follows_the_one_global_order_and_nothing_locks_an_order(self):
        for steps in list(SEQUENCES.values()) + self.seen + [review_services.LOCKS["create"], review_services.LOCKS["mutate"]]:
            ranks = [ORDER.index(table) for table, _ in steps]
            self.assertEqual(ranks, sorted(ranks), steps)
        for steps in self.seen:
            self.assertFalse({t for t, _ in steps} & {"orders_order", "orders_orderitem", "orders_orderevent"}, steps)

    def test_the_reads_lock_nothing(self):
        report = self.filed(self.me, "review")
        client = APIClient()
        for user, urls in (
            (self.me, ("/api/reports/mine/",)),
            (self.boss_user, ("/api/admin/reports/", f"/api/admin/reports/{report.pk}/", f"/api/admin/reports/{report.pk}/evidence/",
                              "/api/admin/reviews/", f"/api/admin/reviews/{self.review.pk}/", "/api/admin/overview/")),
        ):
            auth = {"HTTP_AUTHORIZATION": f"Bearer {AccessToken.for_user(user)}"}
            for url in urls:
                self.assertEqual(self.locks(lambda url=url, auth=auth: client.get(url, **auth)), [], url)

    def test_a_tripwire_for_a_new_mutating_service(self):
        """Counts the transactions of the three service modules: a new one fails this until it is audited above."""
        counts = {m.__name__: inspect.getsource(m).count("transaction.atomic(") for m in (reports, reviewmod, resolution)}
        self.assertEqual(counts, {"moderation.reports": 3, "moderation.reviewmod": 2, "moderation.resolution": 1})  # file + its savepoint, withdraw; hide, restore; resolve
        self.assertTrue(inputs and locking)
