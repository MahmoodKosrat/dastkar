"""A small marketplace for the moderation tests, on the reviews `Market` (one approved shop, Customers, a published
product, delivered orders at chosen times) with a reviewed product, a Super Admin and ways to file and resolve reports.
Not a test module."""

from datetime import timedelta
from unittest import mock

from django.utils import timezone

from accounts.models import User
from artisans.models import Product
from messaging.helpers import key
from reviews import services as review_services
from reviews.helpers import Market

from . import inputs, reports, resolution
from .models import Report

DAY = timedelta(days=1)


def at(moment):
    """Every `timezone.now()` inside the block returns `moment`."""
    return mock.patch("django.utils.timezone.now", return_value=moment)


class Moderated(Market):
    """Mix into a TestCase or TransactionTestCase and call `self.world()`."""

    def world(self):
        self.build()
        self.me = self.customer()  # the usual reporter
        self.boss_user = User.objects.get(pk=self.boss.pk)  # the Super Admin
        self.author = self.customer()
        self.base = timezone.now() - 3 * DAY
        self.review = self.reviewed(self.author)

    def titled(self, title):
        """Another published product of the shop with its own title."""
        product = self.make_product()
        Product.objects.filter(pk=product.pk).update(title=title)
        product.refresh_from_db()
        return product

    def reviewed(self, customer, product=None, rating=4, body="Lovely bowl", when=None):
        """A delivered purchase and a review of it written at `when` (default: `self.base`)."""
        when = when or self.base
        self.deliver(customer, product, when=when - DAY)
        return review_services.create(customer, (product or self.product).pk, rating, body, now=when)[0]

    # -- filing
    def body(self, kind="product", target=None, reason="inappropriate", details=""):
        target = target if target is not None else {"product": self.product.pk, "shop": self.shop.slug, "review": self.review.ref}[kind]
        return {"target_type": kind, "target": target, "reason": reason, "details": details}

    def file(self, user=None, kind="product", target=None, reason=None, details="", key_=None):
        """(report, created) through the service, as the API would call it."""
        reason = reason or {"product": "inappropriate", "shop": "inappropriate", "review": "abusive"}[kind]
        data = inputs.report(self.body(kind, target, reason, details))
        return reports.create(user or self.me, key_ or key(), data)

    def filed(self, *args, **kwargs):
        return self.file(*args, **kwargs)[0]

    # -- resolving
    def dismiss(self, report, note="Nothing wrong here"):
        return resolution.resolve(self.boss_user, report.pk, inputs.resolution({"outcome": "dismissed", "note": note}))

    def hide_now(self, report, reason="Abusive language"):
        """Resolves a review report by hiding the review in the same transaction."""
        review = type(self.review).objects.get(pk=report.review_id)
        data = {"outcome": "action_taken", "action": "hide_review", "note": "Hidden", "expected_version": review.version, "hide_reason": reason}
        return resolution.resolve(self.boss_user, report.pk, inputs.resolution(data))

    def with_evidence(self, report, action, evidence, note="Done"):
        data = {"outcome": "action_taken", "action": action, "note": note, "evidence": evidence}
        return resolution.resolve(self.boss_user, report.pk, inputs.resolution(data))

    def reload(self, report):
        return Report.objects.get(pk=report.pk)
