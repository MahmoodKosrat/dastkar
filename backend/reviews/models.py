"""Purchase-verified product reviews (Phase 12, Stage 12.2).

One review per Customer and product, anchored for good to the delivered ordinary `OrderItem` that qualified it.
Author withdrawal (`withdrawn_at`) and administrative hiding (`hidden_at`, `hidden_by`, `hidden_reason`) are two
independent facts: a review is public only when both are empty and its product is public (`ratings.PUBLIC`).
The editing window is an epoch (`epoch_start`, `epoch_source`, `epoch_edits`) that a later delivered purchase
renews; `services.edit_state` is the one function that reads it. The database refuses every rewrite the services
would not make (migration 0001); the services give the readable error first. See docs/artisans.md (Reviews)."""

import secrets

from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Length
from django.db.models.lookups import GreaterThanOrEqual, LessThanOrEqual

from accounts.models import User
from artisans.models import Product
from orders.models import OrderItem

MIN_BODY, MAX_BODY = 3, 1000
MAX_EDITS = 3
PUBLIC = Q(withdrawn_at__isnull=True, hidden_at__isnull=True)


def new_ref():
    """The public name of a review: 96 random bits as 24 hex digits, never derived from an id or a time."""
    return secrets.token_hex(12)


class Review(models.Model):
    ref = models.CharField(max_length=24, unique=True, default=new_ref)
    customer = models.ForeignKey(User, models.PROTECT, related_name="+")
    product = models.ForeignKey(Product, models.PROTECT, related_name="+")
    # The delivered ordinary line that qualified the review, and its delivery event's time: frozen for good.
    order_item = models.OneToOneField(OrderItem, models.PROTECT, related_name="+")
    anchor_delivered_at = models.DateTimeField()
    rating = models.PositiveSmallIntegerField()
    body = models.TextField(blank=True, default="")
    created_at = models.DateTimeField()
    edited_at = models.DateTimeField(null=True, blank=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)  # the author's
    hidden_at = models.DateTimeField(null=True, blank=True)  # a moderator's (Stage 12.4 writes it)
    hidden_by = models.ForeignKey(User, models.PROTECT, null=True, blank=True, related_name="+")
    hidden_reason = models.CharField(max_length=500, blank=True, default="")
    # The active editing window: from `epoch_start` (the creation, or the delivery of a later purchase) for 30 days
    # and `epoch_edits` of three edits. `epoch_source` is the later purchase that opened it, null for the first.
    epoch_start = models.DateTimeField()
    epoch_source = models.ForeignKey(OrderItem, models.PROTECT, null=True, blank=True, related_name="+")
    epoch_edits = models.PositiveSmallIntegerField(default=0)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["-id"]
        indexes = [
            models.Index(
                fields=["product", "-created_at", "-id"], include=["rating"], condition=PUBLIC, name="review_public_idx"
            ),  # public lists and rating aggregates
            models.Index(fields=["customer", "-id"], name="review_customer_idx"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["customer", "product"], name="review_one_per_customer_product"),
            models.CheckConstraint(condition=Q(rating__gte=1, rating__lte=5), name="review_rating_range"),
            models.CheckConstraint(
                condition=Q(body="")
                | (GreaterThanOrEqual(Length("body"), MIN_BODY) & LessThanOrEqual(Length("body"), MAX_BODY)),
                name="review_body_length",
            ),
            models.CheckConstraint(
                condition=(Q(hidden_at__isnull=True, hidden_by__isnull=True, hidden_reason=""))
                | (Q(hidden_at__isnull=False, hidden_by__isnull=False) & ~Q(hidden_reason="")),
                name="review_hidden_fields_agree",
            ),
            models.CheckConstraint(condition=Q(epoch_edits__lte=MAX_EDITS), name="review_epoch_edits_cap"),
            models.CheckConstraint(condition=Q(epoch_start__gte=F("created_at")), name="review_epoch_not_before_creation"),
            models.CheckConstraint(
                condition=Q(epoch_source__isnull=True) | Q(epoch_start__gt=F("created_at")), name="review_epoch_source_is_later"
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="review_version_positive"),
        ]
