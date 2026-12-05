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
from django.db.models import Q

from accounts.models import User
from catalog.models import Subcategory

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
    """In-app notice of a review decision. Only application and specialty decisions."""

    user = models.ForeignKey(User, models.CASCADE, related_name="artisan_notifications")
    kind = models.CharField(max_length=30)
    message = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]
