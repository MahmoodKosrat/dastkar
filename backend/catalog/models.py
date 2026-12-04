"""Two-level taxonomy: Category -> Subcategory. Records are archived, never deleted."""

import unicodedata
import uuid
from pathlib import Path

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
