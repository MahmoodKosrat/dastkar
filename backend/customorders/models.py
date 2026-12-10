"""Custom orders (Phase 9): a Customer's personalised request to one shop, and the shop's quotations.

A request is a draft until the Customer submits it; from then on its contents, its pictures and each
quotation's terms are frozen by database triggers (migration 0001), so what was agreed can still be
read, unchanged, when an order is made from it (a later stage). Nothing here is an order: it holds no
stock and has no catalog product. State changes go through `services.py` only. See docs/artisans.md.
"""

from datetime import timedelta

from django.db import models
from django.db.models import F, Q

from accounts.models import User
from artisans.models import BusinessProfile, Product, private
from catalog.models import Subcategory
from orders.models import MAX_QUANTITY, Order

REQUEST_LIFETIME = timedelta(days=14)
MAX_QUOTE_VERSIONS = 5
MAX_VALIDITY_DAYS, DEFAULT_VALIDITY_DAYS = 14, 3
MAX_COMPLETION_DAYS = 180
MAX_UNIT_PRICE_IQD = 100_000_000  # the same ceiling as a catalog product
MAX_BUDGET_IQD = MAX_UNIT_PRICE_IQD * MAX_QUANTITY  # 5e9: needs a bigint, like an order's totals
MAX_IMAGES = 5
MAX_DRAFTS, MAX_OPEN, MAX_OPEN_PER_SHOP = 3, 10, 2  # per Customer
DRAFT_LIFETIME = timedelta(days=30)  # an untouched draft is removed after this

REQUEST_STATES = ("draft", "submitted", "quoted", "declined", "withdrawn", "expired", "ordered")
QUOTE_STATES = ("offered", "accepted", "declined", "superseded", "withdrawn", "expired")


def request_image_path(instance, filename):
    import uuid
    from pathlib import Path

    return f"customorders/requests/{uuid.uuid4().hex}{Path(filename).suffix}"  # private storage: never a URL


class CustomRequest(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft"
        SUBMITTED = "submitted"  # waiting for a quotation
        QUOTED = "quoted"  # one quotation is on offer
        DECLINED = "declined"  # by the Artisan
        WITHDRAWN = "withdrawn"  # by the Customer
        EXPIRED = "expired"
        ORDERED = "ordered"  # a quotation was accepted and became an order

    OPEN = ("submitted", "quoted")
    TERMINAL = ("declined", "withdrawn", "expired", "ordered")

    customer = models.ForeignKey(User, models.PROTECT, related_name="+")
    shop = models.ForeignKey(BusinessProfile, models.PROTECT, related_name="+")
    # Inspiration only: never ordered, never stocked.
    product = models.ForeignKey(Product, models.PROTECT, null=True, blank=True, related_name="+")
    subcategory = models.ForeignKey(Subcategory, models.PROTECT, related_name="+")
    title = models.CharField(max_length=120)
    description = models.TextField(max_length=2000)
    quantity = models.PositiveSmallIntegerField()
    budget_iqd = models.PositiveBigIntegerField(null=True, blank=True)  # whole dinars
    preferred_date = models.DateField(null=True, blank=True)  # advisory
    instructions = models.CharField(max_length=1000, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default="draft")
    submitted_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decline_reason = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-id"]
        indexes = [
            models.Index(fields=["customer", "status"], name="custom_request_customer_idx"),
            models.Index(fields=["shop", "status"], name="custom_request_shop_idx"),
            models.Index(fields=["expires_at"], condition=Q(status__in=["submitted", "quoted"]), name="custom_request_expiry_idx"),
            models.Index(fields=["updated_at"], condition=Q(status="draft"), name="custom_request_stale_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(status__in=REQUEST_STATES), name="custom_request_status_valid"),
            models.CheckConstraint(condition=Q(quantity__gte=1, quantity__lte=MAX_QUANTITY), name="custom_request_quantity"),
            models.CheckConstraint(condition=~Q(title="") & ~Q(description=""), name="custom_request_text_required"),
            models.CheckConstraint(
                condition=Q(budget_iqd__isnull=True) | Q(budget_iqd__gt=0, budget_iqd__lte=MAX_BUDGET_IQD), name="custom_request_budget"
            ),
            models.CheckConstraint(
                condition=(Q(status="draft", submitted_at__isnull=True, expires_at__isnull=True))
                | (~Q(status="draft") & Q(submitted_at__isnull=False) & Q(expires_at=F("submitted_at") + REQUEST_LIFETIME)),
                name="custom_request_deadlines",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["draft", "submitted", "quoted"], decided_at__isnull=True)
                | Q(status__in=["declined", "withdrawn", "expired", "ordered"], decided_at__isnull=False),
                name="custom_request_decided",
            ),
            models.CheckConstraint(condition=~Q(status="declined") | ~Q(decline_reason=""), name="custom_request_decline_reason"),
        ]

    @property
    def number(self):
        return f"CR-{self.pk:06d}"


class RequestImage(models.Model):
    """A reference picture in protected storage, served only by the API to the Customer and the shop.
    Frozen once the request is submitted."""

    request = models.ForeignKey(CustomRequest, models.PROTECT, related_name="images")
    image = models.ImageField(storage=private, upload_to=request_image_path)
    position = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(fields=["request", "position"], name="custom_image_position_unique"),
            models.CheckConstraint(condition=Q(position__lt=MAX_IMAGES), name="custom_image_position_range"),
        ]


class Quote(models.Model):
    """One version of a quotation. A new version is a new row; the terms of a row never change."""

    class Status(models.TextChoices):
        OFFERED = "offered"
        ACCEPTED = "accepted"  # turned into `order`
        DECLINED = "declined"  # by the Customer
        SUPERSEDED = "superseded"  # replaced by a newer version
        WITHDRAWN = "withdrawn"  # taken back, or its request was withdrawn or declined
        EXPIRED = "expired"

    request = models.ForeignKey(CustomRequest, models.PROTECT, related_name="quotes")
    revision = models.PositiveSmallIntegerField()
    unit_price_iqd = models.PositiveIntegerField()  # per unit; the total is price * quantity
    quantity = models.PositiveSmallIntegerField()  # copied from the request, never changed
    completion_days = models.PositiveSmallIntegerField()
    terms = models.CharField(max_length=1000, blank=True)  # requirements and conditions
    valid_until = models.DateTimeField()
    status = models.CharField(max_length=10, choices=Status.choices, default="offered")
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # The order made from it: set exactly when it is accepted (migration 0002), never changed after.
    order = models.OneToOneField(Order, models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["revision"]
        indexes = [models.Index(fields=["valid_until"], condition=Q(status="offered"), name="custom_quote_expiry_idx")]
        constraints = [
            models.CheckConstraint(
                condition=Q(status="accepted", order__isnull=False) | (~Q(status="accepted") & Q(order__isnull=True)),
                name="custom_quote_accepted_has_order",
            ),
            models.UniqueConstraint(fields=["request"], condition=Q(status="accepted"), name="custom_quote_one_accepted"),
            models.UniqueConstraint(fields=["request", "revision"], name="custom_quote_revision_unique"),
            models.UniqueConstraint(fields=["request"], condition=Q(status="offered"), name="custom_quote_one_offered"),
            models.CheckConstraint(condition=Q(status__in=QUOTE_STATES), name="custom_quote_status_valid"),
            models.CheckConstraint(condition=Q(revision__gte=1, revision__lte=MAX_QUOTE_VERSIONS), name="custom_quote_revision_range"),
            models.CheckConstraint(
                condition=Q(unit_price_iqd__gte=1, unit_price_iqd__lte=MAX_UNIT_PRICE_IQD), name="custom_quote_price_range"
            ),
            models.CheckConstraint(condition=Q(quantity__gte=1, quantity__lte=MAX_QUANTITY), name="custom_quote_quantity"),
            models.CheckConstraint(
                condition=Q(completion_days__gte=1, completion_days__lte=MAX_COMPLETION_DAYS), name="custom_quote_days_range"
            ),
            models.CheckConstraint(
                condition=Q(valid_until__gt=F("created_at"), valid_until__lte=F("created_at") + timedelta(days=MAX_VALIDITY_DAYS)),
                name="custom_quote_validity",
            ),
            models.CheckConstraint(
                condition=Q(status="offered", decided_at__isnull=True) | (~Q(status="offered") & Q(decided_at__isnull=False)),
                name="custom_quote_decided",
            ),
        ]

    @property
    def total_iqd(self):
        return self.unit_price_iqd * self.quantity


class CustomEvent(models.Model):
    """The history: one row per change of a request or of a quotation, never edited or removed. Starts
    at submission (a draft has no history)."""

    request = models.ForeignKey(CustomRequest, models.PROTECT, related_name="events")
    quote = models.ForeignKey(Quote, models.PROTECT, null=True, related_name="+")
    subject = models.CharField(max_length=7)  # request or quote: whose status changed
    actor = models.ForeignKey(User, models.PROTECT, null=True, related_name="+")  # null: the system
    from_status = models.CharField(max_length=10, blank=True)
    to_status = models.CharField(max_length=10)
    note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=Q(subject__in=["request", "quote"]), name="custom_event_subject_valid"),
            models.CheckConstraint(condition=Q(subject="request") | Q(quote__isnull=False), name="custom_event_quote_named"),
        ]
