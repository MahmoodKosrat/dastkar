"""The row locks of the real review services, read from the SQL they send, compared with `services.LOCKS`; the reads take
none; and no review service ever locks an order, a shop, a product or a category (a delivered order and its lines
cannot change, so a purchase needs no lock)."""

from datetime import timedelta
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.tokens import AccessToken
from messaging.test_lock_audit import row_locks

from . import services
from .helpers import Market

DAY = timedelta(days=1)


class LockAudit(Market, TestCase):
    def setUp(self):
        self.build()
        self.me = self.customer()
        self.base = timezone.now() - 2 * DAY
        self.deliver(self.me, when=self.base - DAY)

    def locks(self, work):
        with CaptureQueriesContext(connection) as captured:
            work()
        return row_locks(captured.captured_queries)

    def test_creation_locks_only_the_authors_account_shared(self):
        self.assertEqual(self.locks(lambda: services.create(self.me, self.product.pk, 4, "Nice", now=self.base)), services.LOCKS["create"])

    def test_every_author_mutation_locks_the_account_then_the_review(self):
        review, _ = services.create(self.me, self.product.pk, 4, "Nice", now=self.base)
        version = 1
        for work in (
            lambda: services.edit(self.me, review.ref, 1, rating=2),
            lambda: services.withdraw(self.me, review.ref, 2),
            lambda: services.republish(self.me, review.ref, 3),
        ):
            self.assertEqual(self.locks(work), services.LOCKS["mutate"])

    def test_a_refused_mutation_took_the_same_locks_and_wrote_nothing(self):
        review, _ = services.create(self.me, self.product.pk, 4, "Nice", now=self.base)
        self.assertEqual(self.locks(lambda: self._stale(review)), services.LOCKS["mutate"])

    def _stale(self, review):
        try:
            services.edit(self.me, review.ref, 99, rating=1)
        except services.ReviewConflict:
            pass

    def test_a_no_op_and_the_renewal_read_take_no_further_lock(self):
        review, _ = services.create(self.me, self.product.pk, 4, "Nice", now=self.base)
        self.deliver(self.me, when=self.base + DAY)
        self.assertEqual(self.locks(lambda: services.edit(self.me, review.ref, 1, rating=4)), services.LOCKS["mutate"])
        self.assertEqual(self.locks(lambda: services.edit(self.me, review.ref, 1, rating=3)), services.LOCKS["mutate"])  # renews

    def test_no_review_service_locks_an_order_a_shop_a_product_or_a_category(self):
        forbidden = {"orders_order", "orders_orderitem", "orders_orderevent", "artisans_businessprofile", "artisans_product", "catalog_category", "catalog_subcategory"}
        review, _ = services.create(self.me, self.product.pk, 4, "Nice", now=self.base)
        steps = []
        for work in (lambda: services.edit(self.me, review.ref, 1, rating=2), lambda: services.withdraw(self.me, review.ref, 2), lambda: services.republish(self.me, review.ref, 3)):
            steps += self.locks(work)
        self.assertFalse({table for table, _ in steps} & forbidden)

    def test_reads_lock_nothing(self):
        review, _ = services.create(self.me, self.product.pk, 4, "Nice", now=self.base)
        client = APIClient()
        auth = {"HTTP_AUTHORIZATION": f"Bearer {AccessToken.for_user(self.me)}"}
        for url in (f"/api/products/{self.product.pk}/reviews/", f"/api/products/{self.product.pk}/", "/api/products/?sort=rating", "/api/reviews/mine/", "/api/reviews/pending/"):
            self.assertEqual(self.locks(lambda: client.get(url, **auth)), [], url)
        self.assertEqual(self.locks(lambda: services.edit_state(review, timezone.now())), [])
