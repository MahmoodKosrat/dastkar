"""Two-level taxonomy: Category -> Subcategory. Records are archived, never deleted."""

import unicodedata
import uuid
from pathlib import Path

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

LANGUAGES = ("en", "ckb", "ar")

# Keys the app maps to its own icons. Codepoints are never stored.
ICONS = [
    "restaurant", "cake", "bakery", "palette", "brush", "handyman", "diamond",
    "checkroom", "redeem", "category", "local_florist", "home", "style",
    "shopping_bag", "coffee", "star",
]  # fmt: skip


def normalise(text):
    """NFC, trimmed, inner whitespace collapsed to one space."""
    return " ".join(unicodedata.normalize("NFC", text or "").split())


def image_path(instance, filename):
    # The client's file name is never used.
    return f"catalog/{instance._meta.model_name}/{uuid.uuid4().hex}{Path(filename).suffix}"


class Node(models.Model):
    """Fields shared by both levels."""

    slug = models.CharField(
        max_length=60,
        validators=[RegexValidator(r"^[a-z0-9]+(?:-[a-z0-9]+)*\Z", "Use a-z, 0-9, -.")],
        editable=False,  # never changes after creation: it is the stable public key
    )
    name_en = models.CharField(max_length=100)
    # Blank only while a draft is inactive (see the constraint on each model).
    name_ckb = models.CharField(max_length=100, blank=True)
    name_ar = models.CharField(max_length=100, blank=True)
    description_en = models.CharField(max_length=500, blank=True)
    description_ckb = models.CharField(max_length=500, blank=True)
    description_ar = models.CharField(max_length=500, blank=True)
    image = models.ImageField(upload_to=image_path, blank=True)
    icon = models.CharField(max_length=30, blank=True)
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=False)
    # Archiving keeps is_active as it was, so a restore returns to the same state.
    archived_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
        ordering = ["display_order", "id"]

    def __str__(self):
        return self.name_en

    @property
    def is_archived(self):
        return self.archived_at is not None

    def save(self, *args, update_fields=None, **kwargs):
        for lang in LANGUAGES:
            setattr(self, f"name_{lang}", normalise(getattr(self, f"name_{lang}")))
            setattr(
                self,
                f"description_{lang}",
                normalise(getattr(self, f"description_{lang}")),
            )
        if update_fields is not None:
            update_fields = {*update_fields, "updated_at"}
        super().save(*args, update_fields=update_fields, **kwargs)


def _constraints(prefix, scope=()):
    """Database rules; the API checks the same things first to give field errors."""
    unique = [
        models.UniqueConstraint(
            *scope,
            Lower("name_en"),
            name=f"{prefix}_name_en_unique",
            violation_error_code="duplicate_name",
        )
    ]
    for lang in ("ckb", "ar"):  # blank drafts must not collide with each other
        unique.append(
            models.UniqueConstraint(
                *scope,
                Lower(f"name_{lang}"),
                condition=~Q(**{f"name_{lang}": ""}),
                name=f"{prefix}_name_{lang}_unique",
                violation_error_code="duplicate_name",
            )
        )
    return unique + [
        models.CheckConstraint(
            condition=Q(is_active=False) | (~Q(name_ckb="") & ~Q(name_ar="")),
            name=f"{prefix}_active_has_all_names",
            violation_error_code="names_required",
        ),
        models.CheckConstraint(condition=~Q(name_en=""), name=f"{prefix}_name_en_set"),
    ]


class Category(Node):
    class Meta(Node.Meta):
        verbose_name_plural = "categories"
        constraints = _constraints("category") + [
            models.UniqueConstraint(fields=["slug"], name="category_slug_unique")
        ]


class Subcategory(Node):
    category = models.ForeignKey(
        Category, models.PROTECT, related_name="subcategories", editable=False
    )

    class Meta(Node.Meta):
        verbose_name_plural = "subcategories"
        constraints = _constraints("subcategory", ("category",)) + [
            models.UniqueConstraint(
                fields=["category", "slug"], name="subcategory_slug_unique"
            )
        ]


# --- Product attribute definitions (managed by the Super Admin) --------------------------


class AttributeDefinition(models.Model):
    """A field the product editor shows for a category or one subcategory. The key is the
    stable machine name (never changes); labels and order may. Definitions are archived,
    never deleted, so stored product values keep their meaning."""

    class Type(models.TextChoices):
        SHORT_TEXT = "short_text"
        LONG_TEXT = "long_text"
        NUMBER = "number"
        MEASUREMENT = "measurement"  # a number with a fixed `unit`
        BOOLEAN = "boolean"
        SINGLE = "single"
        MULTIPLE = "multiple"

    # Exactly one of these is set: a category applies to all of its subcategories.
    category = models.ForeignKey(Category, models.PROTECT, null=True, blank=True, related_name="attributes")
    subcategory = models.ForeignKey(Subcategory, models.PROTECT, null=True, blank=True, related_name="attributes")
    key = models.CharField(
        max_length=40,
        validators=[RegexValidator(r"^[a-z][a-z0-9_]*\Z", "Use a-z, 0-9, _.")],
        editable=False,
    )
    type = models.CharField(max_length=12, choices=Type.choices)
    label_en = models.CharField(max_length=100)
    label_ckb = models.CharField(max_length=100, blank=True)
    label_ar = models.CharField(max_length=100, blank=True)
    help_en = models.CharField(max_length=300, blank=True)
    help_ckb = models.CharField(max_length=300, blank=True)
    help_ar = models.CharField(max_length=300, blank=True)
    is_required = models.BooleanField(default=False)
    unit = models.CharField(max_length=20, blank=True)  # measurement only, e.g. "cm"
    min_value = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    max_value = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    max_length = models.PositiveSmallIntegerField(null=True, blank=True)  # text only
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=False)
    archived_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["display_order", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(category__isnull=False) & Q(subcategory__isnull=True))
                | (Q(category__isnull=True) & Q(subcategory__isnull=False)),
                name="attribute_exactly_one_scope",
            ),
            models.UniqueConstraint(
                fields=["category", "key"], condition=Q(category__isnull=False), name="attribute_category_key_unique"
            ),
            models.UniqueConstraint(
                fields=["subcategory", "key"], condition=Q(subcategory__isnull=False), name="attribute_subcategory_key_unique"
            ),
            models.CheckConstraint(
                condition=Q(is_active=False) | (~Q(label_ckb="") & ~Q(label_ar="")),
                name="attribute_active_has_all_labels",
            ),
            models.CheckConstraint(condition=~Q(label_en=""), name="attribute_label_en_set"),
        ]

    def __str__(self):
        return self.key

    @property
    def is_archived(self):
        return self.archived_at is not None


class AttributeOption(models.Model):
    """A choice of a single or multiple selection. Archived options stay on products that
    already chose them but cannot be chosen again."""

    definition = models.ForeignKey(AttributeDefinition, models.PROTECT, related_name="options")
    key = models.CharField(max_length=40, editable=False)
    label_en = models.CharField(max_length=100)
    label_ckb = models.CharField(max_length=100, blank=True)
    label_ar = models.CharField(max_length=100, blank=True)
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["display_order", "id"]
        constraints = [
            models.UniqueConstraint(fields=["definition", "key"], name="attribute_option_key_unique"),
            models.CheckConstraint(condition=~Q(label_en=""), name="attribute_option_label_en_set"),
        ]


class CategorySuggestion(models.Model):
    """An Artisan's proposal for a category that is missing. Deciding it records the answer only: the
    category itself is made in the Categories section, where all three names are required."""

    class Status(models.TextChoices):
        PENDING = "pending"
        APPROVED = "approved"
        REJECTED = "rejected"

    artisan = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, related_name="+")
    name = models.CharField(max_length=100)
    reason = models.CharField(max_length=500)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    note = models.CharField(max_length=500, blank=True)  # shown to the Artisan
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-id"]
        constraints = [
            models.UniqueConstraint("artisan", Lower("name"), condition=Q(status="pending"), name="category_suggestion_one_pending_name"),
            models.CheckConstraint(condition=~Q(name=""), name="category_suggestion_name_set"),
            models.CheckConstraint(condition=~Q(status="rejected", note=""), name="category_suggestion_rejection_reason"),
            models.CheckConstraint(
                condition=Q(status="pending", decided_at=None, decided_by=None)
                | Q(status__in=["approved", "rejected"], decided_at__isnull=False, decided_by__isnull=False),
                name="category_suggestion_decided_together",
            ),
        ]
