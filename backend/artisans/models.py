"""Artisan applications, business profiles and specialties.

Roles, in order of strength (see docs/artisans.md):
1. the account role `User.is_artisan` (set by an approved application, or by an
   administrator on an older account);
2. a `BusinessProfile` (approved business information);
3. `ApprovedSpecialty` rows (approved subcategories);
4. publishing eligibility (`eligibility.py`): all of the above, plus an active
   account, an active subcategory and category, and no selling restriction.
"""

import os

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Coalesce

from accounts.models import User
from catalog.models import AttributeDefinition, AttributeOption, Subcategory

# Versions of the texts the applicant accepts. Drafts, not legally reviewed.
TERMS_VERSION = "artisan-terms-2026-12-draft-1"
PHONE_CONSENT_VERSION = "public-phone-2026-12-draft-1"


class PrivateStorage(FileSystemStorage):
    """Files outside MEDIA_ROOT, with no URL. The folder is read from the settings on
    each use, so tests can point it somewhere temporary."""

    base_url = None

    @property
    def base_location(self):
        return settings.PRIVATE_MEDIA_ROOT

    @property
    def location(self):
        return os.path.abspath(self.base_location)


private = PrivateStorage()


def _path(folder, filename):
    import uuid
    from pathlib import Path

    return f"artisans/{folder}/{uuid.uuid4().hex}{Path(filename).suffix}"


def shop_path(folder, filename):
    import uuid
    from pathlib import Path

    return f"shops/{folder}/{uuid.uuid4().hex}{Path(filename).suffix}"


def shop_logo_path(instance, filename):
    return shop_path("logo", filename)


def shop_cover_path(instance, filename):
    return shop_path("cover", filename)


def shop_image_path(instance, filename):
    return shop_path("portfolio", filename)


def product_image_path(instance, filename):
    return _path("products", filename)  # private storage: never a public URL


def logo_path(instance, filename):
    return _path("logo", filename)


def cover_path(instance, filename):
    return _path("cover", filename)


def portfolio_path(instance, filename):
    return _path("portfolio", filename)


class Application(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft"
        PENDING = "pending"
        CHANGES_REQUESTED = "changes_requested"
        APPROVED = "approved"
        REJECTED = "rejected"
        WITHDRAWN = "withdrawn"

    OPEN = (Status.DRAFT, Status.PENDING, Status.CHANGES_REQUESTED)
    EDITABLE = (Status.DRAFT, Status.CHANGES_REQUESTED)
    # status -> where it may go. Everything else is refused by the services.
    TRANSITIONS = {
        Status.DRAFT: (Status.PENDING, Status.WITHDRAWN),
        Status.PENDING: (
            Status.APPROVED,
            Status.REJECTED,
            Status.CHANGES_REQUESTED,
            Status.WITHDRAWN,
        ),
        Status.CHANGES_REQUESTED: (Status.PENDING, Status.WITHDRAWN),
        Status.APPROVED: (),
        Status.REJECTED: (),
        Status.WITHDRAWN: (),
    }

    class Place(models.TextChoices):
        HOME = "home"
        COMMERCIAL = "commercial"

    user = models.ForeignKey(User, models.PROTECT, related_name="artisan_applications")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    # Reserved when the business name is first saved; never changes.
    slug = models.CharField(max_length=60, blank=True, editable=False)
    business_name = models.CharField(max_length=150, blank=True)
    description = models.TextField(max_length=2000, blank=True)
    years_experience = models.PositiveSmallIntegerField(null=True, blank=True)
    social_links = models.JSONField(default=dict, blank=True)
    operates_from = models.CharField(max_length=12, choices=Place.choices, blank=True)
    logo = models.ImageField(storage=private, upload_to=logo_path, blank=True)
    cover = models.ImageField(storage=private, upload_to=cover_path, blank=True)
    city = models.CharField(max_length=100, blank=True)
    district = models.CharField(max_length=100, blank=True)
    address_detail = models.CharField(max_length=255, blank=True)  # private
    public_phone = models.CharField(max_length=16, blank=True)  # shown only after consent
    offers_delivery = models.BooleanField(default=False)
    offers_pickup = models.BooleanField(default=False)
    accepts_custom_orders = models.BooleanField(default=False)
    public_phone_consent_version = models.CharField(max_length=40, blank=True)
    public_phone_consent_at = models.DateTimeField(null=True, blank=True)
    terms_version = models.CharField(max_length=40, blank=True)
    terms_accepted_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        User, models.PROTECT, null=True, blank=True, related_name="+"
    )
    applicant_message = models.TextField(blank=True)  # the latest message to the applicant
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    status__in=["draft", "pending", "changes_requested", "approved", "rejected", "withdrawn"]
                ),
                name="artisan_application_status_valid",
            ),
            # One unfinished application per account.
            models.UniqueConstraint(
                fields=["user"],
                condition=Q(status__in=["draft", "pending", "changes_requested"]),
                name="artisan_application_one_open",
            ),
            models.UniqueConstraint(
                fields=["slug"], condition=~Q(slug=""), name="artisan_application_slug_unique"
            ),
        ]

    def __str__(self):
        return f"{self.business_name or 'draft'} ({self.status})"


class ApplicationSpecialty(models.Model):
    """A subcategory the applicant asks to be approved for. Parent categories are never
    stored here: they follow from the subcategory."""

    class Decision(models.TextChoices):
        PENDING = "pending"
        APPROVED = "approved"
        REJECTED = "rejected"

    application = models.ForeignKey(Application, models.CASCADE, related_name="specialties")
    subcategory = models.ForeignKey(Subcategory, models.PROTECT, related_name="+")
    # What it was called when requested; names may change later.
    label = models.CharField(max_length=250, blank=True)
    decision = models.CharField(max_length=10, choices=Decision.choices, default="pending")
    reason = models.CharField(max_length=500, blank=True)  # visible to the applicant

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["application", "subcategory"], name="artisan_app_specialty_unique"
            )
        ]


class PortfolioImage(models.Model):
    """Past work. Private to the applicant and reviewers until `is_public` is set by
    the applicant (nothing public reads it yet)."""

    application = models.ForeignKey(Application, models.CASCADE, related_name="portfolio")
    image = models.ImageField(storage=private, upload_to=portfolio_path)
    is_public = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


class ApplicationReview(models.Model):
    """The history of an application: who did what, when. `internal_note` is for
    reviewers only; `message` is shown to the applicant."""

    application = models.ForeignKey(Application, models.CASCADE, related_name="history")
    actor = models.ForeignKey(User, models.PROTECT, related_name="+")
    action = models.CharField(max_length=20)
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20, blank=True)
    message = models.TextField(blank=True)
    internal_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


class BusinessProfile(models.Model):
    """Approved business information; the base for the Phase 3 shop."""

    user = models.OneToOneField(User, models.PROTECT, related_name="business_profile")
    application = models.OneToOneField(Application, models.PROTECT, related_name="profile")
    slug = models.CharField(max_length=60, unique=True)
    business_name = models.CharField(max_length=150)
    description = models.TextField(max_length=2000)
    years_experience = models.PositiveSmallIntegerField(null=True, blank=True)
    social_links = models.JSONField(default=dict, blank=True)
    operates_from = models.CharField(max_length=12)
    city = models.CharField(max_length=100)
    district = models.CharField(max_length=100)
    address_detail = models.CharField(max_length=255, blank=True)  # private
    public_phone = models.CharField(max_length=16)
    public_phone_consent_version = models.CharField(max_length=40)
    public_phone_consent_at = models.DateTimeField()
    offers_delivery = models.BooleanField(default=False)
    offers_pickup = models.BooleanField(default=False)
    delivery_fee_iqd = models.PositiveIntegerField(default=0)  # whole dinars, charged once per delivery order
    accepts_custom_orders = models.BooleanField(default=False)
    approved_at = models.DateTimeField()
    # --- The shop (Phase 3). Public pictures live in MEDIA_ROOT, apart from the private
    # application pictures; the slug above never changes.
    bio = models.TextField(max_length=1500, blank=True)
    logo = models.ImageField(upload_to=shop_logo_path, blank=True)
    cover = models.ImageField(upload_to=shop_cover_path, blank=True)
    # address_detail is shown only when the Artisan chose so, with the warning.
    address_public = models.BooleanField(default=False)
    address_public_at = models.DateTimeField(null=True, blank=True)
    availability = models.CharField(max_length=10, default="open")  # open, closed or vacation
    vacation_start = models.DateField(null=True, blank=True)  # Asia/Baghdad calendar days
    vacation_end = models.DateField(null=True, blank=True)
    availability_message = models.CharField(max_length=300, blank=True)
    working_hours = models.JSONField(default=dict, blank=True)  # {"mon": [["09:00", "17:00"]], ...}
    by_arrangement = models.BooleanField(default=False)
    service_areas = models.JSONField(default=list, blank=True)
    delivery_info = models.CharField(max_length=500, blank=True)
    pickup_instructions = models.CharField(max_length=500, blank=True)  # public only with the address
    preparation_info = models.CharField(max_length=300, blank=True)
    policies = models.JSONField(default=dict, blank=True)  # the Artisan's own, not platform terms
    # A selling restriction: set by an administrator, ends eligibility, keeps the rest.
    restricted_at = models.DateTimeField(null=True, blank=True)
    restriction_reason = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(delivery_fee_iqd__lte=1_000_000), name="profile_delivery_fee_sane"),
        ]


class ShopImage(models.Model):
    """A public portfolio picture of a shop: an independent copy, never the private
    application picture it may have been made from."""

    profile = models.ForeignKey(BusinessProfile, models.CASCADE, related_name="shop_images")
    image = models.ImageField(upload_to=shop_image_path)
    caption = models.CharField(max_length=150, blank=True)
    position = models.PositiveIntegerField(default=0)
    is_published = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "id"]


class ApprovedSpecialty(models.Model):
    """The authoritative list of what an Artisan may sell. Never deleted: if the
    subcategory or its category is deactivated or archived it is simply unavailable,
    and it works again when they are restored."""

    profile = models.ForeignKey(BusinessProfile, models.CASCADE, related_name="specialties")
    subcategory = models.ForeignKey(Subcategory, models.PROTECT, related_name="+")
    approved_at = models.DateTimeField(auto_now_add=True)
    approved_by = models.ForeignKey(User, models.PROTECT, related_name="+")
    source = models.CharField(max_length=12)  # "application" or "request"

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["profile", "subcategory"], name="artisan_approved_specialty_unique"
            )
        ]


class SpecialtyRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending"
        APPROVED = "approved"
        REJECTED = "rejected"

    profile = models.ForeignKey(BusinessProfile, models.CASCADE, related_name="requests")
    subcategory = models.ForeignKey(Subcategory, models.PROTECT, related_name="+")
    label = models.CharField(max_length=250, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default="pending")
    reason = models.CharField(max_length=500, blank=True)  # visible to the applicant
    internal_note = models.TextField(blank=True)
    requested_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(User, models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["profile", "subcategory"],
                condition=Q(status="pending"),
                name="artisan_specialty_request_one_pending",
            )
        ]


class Notification(models.Model):
    """In-app notice. Review and moderation decisions; `order_*` kinds are the Customer's order updates and
    `shop_order_*` the shop owner's. The message of an order notice is only its number."""

    user = models.ForeignKey(User, models.CASCADE, related_name="artisan_notifications")
    kind = models.CharField(max_length=30)
    message = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)
    # Phase 10 (additive): what a notice points at, and when a grouped one last grew. Order, custom-request and
    # product moderation notices carry a target since Stage 10.5; rows written before it, and the review
    # decisions, have none. A message notice holds no text; its read state follows the conversation's read marker.
    target_type = models.CharField(max_length=20, null=True, blank=True)
    target_id = models.PositiveBigIntegerField(null=True, blank=True)
    activity_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]
        indexes = [
            models.Index(fields=["user", "kind"], condition=Q(read_at__isnull=True), name="notice_unread_idx"),
            models.Index(
                F("user"), Coalesce("activity_at", "created_at").desc(), F("id").desc(), name="notice_activity_idx"
            ),  # the notification centre's order (Stage 10.5)
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "target_type", "target_id"],
                condition=Q(read_at__isnull=True, kind__in=["message_new", "shop_message_new"]),
                name="notice_one_unread_message",
            ),
            models.CheckConstraint(
                condition=~Q(kind__in=["message_new", "shop_message_new"])
                | (Q(target_type="conversation") & Q(target_id__isnull=False)),
                name="notice_message_has_target",
            ),
        ]


# --- Products (Phase 4) --------------------------------------------------------------------


class Product(models.Model):
    """A listing of an approved Artisan. It belongs to the shop (BusinessProfile) and to one
    subcategory (the category follows from it). Never deleted: orders will point at it."""

    class Status(models.TextChoices):
        DRAFT = "draft"
        PUBLISHED = "published"
        HIDDEN = "hidden"
        ARCHIVED = "archived"
        REMOVED = "removed"  # by an administrator

    class Mode(models.TextChoices):
        READY_MADE = "ready_made"
        MADE_TO_ORDER = "made_to_order"

    class Unit(models.TextChoices):
        HOURS = "hours"
        DAYS = "days"

    # What the Artisan may do. Anything not listed is refused.
    TRANSITIONS = {
        "draft": {"published", "archived"},
        "published": {"hidden", "archived"},
        "hidden": {"published", "archived"},
        "archived": set(),
        "removed": set(),
    }

    profile = models.ForeignKey(BusinessProfile, models.PROTECT, related_name="products")
    subcategory = models.ForeignKey(Subcategory, models.PROTECT, related_name="+")
    title = models.CharField(max_length=150, blank=True)
    description = models.TextField(max_length=2000, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default="draft")
    price_iqd = models.PositiveIntegerField(null=True, blank=True)  # whole dinars, never floats
    discount_price_iqd = models.PositiveIntegerField(null=True, blank=True)
    production_mode = models.CharField(max_length=14, choices=Mode.choices, default="ready_made")
    stock_quantity = models.PositiveIntegerField(null=True, blank=True)  # ready-made only; what is physically there
    reserved_quantity = models.PositiveIntegerField(default=0)  # of that, held for orders; written by ordering only
    prep_time_value = models.PositiveSmallIntegerField(null=True, blank=True)  # made-to-order only
    prep_time_unit = models.CharField(max_length=5, choices=Unit.choices, blank=True)
    is_customizable = models.BooleanField(default=False)
    is_available = models.BooleanField(default=True)  # temporarily unavailable when false
    published_at = models.DateTimeField(null=True, blank=True)
    removed_reason = models.CharField(max_length=500, blank=True)  # administrators and the owner only
    removed_at = models.DateTimeField(null=True, blank=True)
    removed_by = models.ForeignKey(User, models.PROTECT, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-id"]
        indexes = [
            models.Index(fields=["profile", "status"]),
            models.Index(fields=["subcategory", "status"]),
            models.Index(fields=["status", "-published_at", "-id"], name="product_discovery_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["draft", "published", "hidden", "archived", "removed"]),
                name="product_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(price_iqd__isnull=True) | (Q(price_iqd__gt=0) & Q(price_iqd__lte=100_000_000)),
                name="product_price_valid",
            ),
            models.CheckConstraint(
                condition=Q(discount_price_iqd__isnull=True)
                | (Q(price_iqd__isnull=False) & Q(discount_price_iqd__gt=0) & Q(discount_price_iqd__lt=models.F("price_iqd"))),
                name="product_discount_valid",
            ),
            models.CheckConstraint(
                condition=~Q(status="published") | (Q(price_iqd__isnull=False) & ~Q(title="") & ~Q(description="")),
                name="product_published_is_complete",
            ),
            models.CheckConstraint(condition=~Q(status="removed") | ~Q(removed_reason=""), name="product_removed_has_reason"),
            models.CheckConstraint(
                condition=Q(reserved_quantity=0)
                | (Q(production_mode="ready_made", stock_quantity__isnull=False) & Q(reserved_quantity__lte=models.F("stock_quantity"))),
                name="product_reserved_within_stock",
            ),
            models.CheckConstraint(
                condition=Q(production_mode__in=["ready_made", "made_to_order"]), name="product_mode_valid"
            ),
            models.CheckConstraint(
                condition=Q(prep_time_value__isnull=True) | (Q(prep_time_value__gt=0) & Q(prep_time_unit__in=["hours", "days"])),
                name="product_prep_time_valid",
            ),
        ]

    def __str__(self):
        return self.title or f"product {self.pk}"

    @property
    def effective_price_iqd(self):
        """What a customer pays: the discount when there is one. Computed here, never sent."""
        return self.discount_price_iqd if self.discount_price_iqd else self.price_iqd

    @property
    def available_stock(self):
        """Ready-made units that can still be sold; None for made to order."""
        if self.production_mode != "ready_made":
            return None
        return max((self.stock_quantity or 0) - self.reserved_quantity, 0)

    @property
    def in_stock(self):
        return self.production_mode == "made_to_order" or bool(self.available_stock)


class ProductImage(models.Model):
    """A product picture in protected storage, served only by the API."""

    product = models.ForeignKey(Product, models.CASCADE, related_name="images")
    image = models.ImageField(storage=private, upload_to=product_image_path)
    position = models.PositiveIntegerField(default=0)
    is_cover = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(fields=["product"], condition=Q(is_cover=True), name="product_one_cover")
        ]


class ProductAttributeValue(models.Model):
    """One typed value of one definition. Values of definitions that no longer apply (the
    subcategory changed, the definition was archived) stay stored but are not shown."""

    product = models.ForeignKey(Product, models.CASCADE, related_name="values")
    definition = models.ForeignKey(AttributeDefinition, models.PROTECT, related_name="product_values")
    text_value = models.TextField(blank=True)
    number_value = models.DecimalField(max_digits=15, decimal_places=3, null=True, blank=True)
    bool_value = models.BooleanField(null=True, blank=True)
    options = models.ManyToManyField(AttributeOption, blank=True, related_name="product_values")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["product", "definition"], name="product_attribute_value_unique")
        ]
