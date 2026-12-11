"""Messaging (Phase 10): persistent one-to-one conversations between a Customer and a shop.

Two kinds. A `shop` conversation is one per Customer and shop; its messages may reference a product or an
ordinary order. A `custom` conversation is one per submitted custom request and shares no identifier with any
`shop` conversation, so nothing here links an unconverted request to its Customer's other conversations.
The shop is the existing `BusinessProfile`; nothing duplicates an account or a shop.

Sequence numbers, read markers, closure flags and the counters that decide "unread" live on the conversation
row and change only under its row lock (`locking.py`). Messages are plain text and immutable. The database
enforces identity, ownership, no self-messaging, monotonic counters and valid references (migration 0001);
`services.py` decides who may do what now. See docs/artisans.md (Messaging)."""

import secrets

from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Greatest, Length
from django.db.models.lookups import GreaterThanOrEqual, LessThanOrEqual
from django.utils import timezone

from accounts.models import User
from artisans.models import BusinessProfile, Product
from customorders.models import CustomRequest
from orders.models import Order

MAX_BODY = 2000
PREVIEW = 120


def new_ref():
    """The public name of a conversation: random, never derived from an id or a time."""
    return secrets.token_urlsafe(12)  # 16 URL-safe characters, 96 bits


class Conversation(models.Model):
    class Kind(models.TextChoices):
        SHOP = "shop"
        CUSTOM = "custom"

    class Origin(models.TextChoices):
        SLUG = "slug"  # a Customer chose the shop
        ORDER = "order"  # either side, from an ordinary order of the pair
        REQUEST = "request"  # either side, from a submitted custom request

    ref = models.CharField(max_length=24, unique=True, default=new_ref)
    kind = models.CharField(max_length=6, choices=Kind.choices)
    origin = models.CharField(max_length=7, choices=Origin.choices)
    customer = models.ForeignKey(User, models.PROTECT, related_name="+")
    shop = models.ForeignKey(BusinessProfile, models.PROTECT, related_name="+")
    request = models.ForeignKey(CustomRequest, models.PROTECT, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    # Per-conversation counters, written only under the conversation's row lock.
    last_seq = models.PositiveIntegerField(default=0)
    last_customer_seq = models.PositiveIntegerField(default=0)  # the latest message by each side
    last_shop_seq = models.PositiveIntegerField(default=0)
    # What each participant has acknowledged as received and displayed. A send never moves them.
    customer_read_seq = models.PositiveIntegerField(default=0)
    shop_read_seq = models.PositiveIntegerField(default=0)
    # Either side may close; while any flag is set nobody may send. Each side clears only its own.
    customer_closed_at = models.DateTimeField(null=True, blank=True)
    shop_closed_at = models.DateTimeField(null=True, blank=True)
    last_activity_at = models.DateTimeField(default=timezone.now)
    last_side = models.CharField(max_length=8, blank=True)
    last_preview = models.CharField(max_length=PREVIEW, blank=True)  # the sender's own words, one line

    class Meta:
        ordering = ["-last_activity_at", "ref"]
        indexes = [
            models.Index(fields=["customer", "-last_activity_at", "ref"], name="conversation_customer_idx"),
            models.Index(fields=["shop", "-last_activity_at", "ref"], name="conversation_shop_idx"),
            models.Index(fields=["customer", "created_at"], condition=Q(origin="slug"), name="conversation_creation_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=["shop", "custom"]), name="conversation_kind_valid"),
            models.CheckConstraint(condition=Q(origin__in=["slug", "order", "request"]), name="conversation_origin_valid"),
            models.CheckConstraint(
                condition=(Q(kind="shop", request__isnull=True, origin__in=["slug", "order"]))
                | (Q(kind="custom", request__isnull=False, origin="request")),
                name="conversation_kind_matches_request",
            ),
            models.UniqueConstraint(fields=["customer", "shop"], condition=Q(kind="shop"), name="conversation_one_general_per_pair"),
            models.UniqueConstraint(fields=["request"], condition=Q(kind="custom"), name="conversation_one_per_request"),
            models.CheckConstraint(
                condition=Q(last_customer_seq__lte=F("last_seq"), last_shop_seq__lte=F("last_seq"))
                & Q(last_seq=Greatest("last_customer_seq", "last_shop_seq")),
                name="conversation_counters",
            ),
            models.CheckConstraint(
                condition=Q(customer_read_seq__lte=F("last_seq"), shop_read_seq__lte=F("last_seq")), name="conversation_read_markers"
            ),
        ]


class Message(models.Model):
    class Side(models.TextChoices):
        CUSTOMER = "customer"
        SHOP = "shop"

    conversation = models.ForeignKey(Conversation, models.PROTECT, related_name="messages")
    seq = models.PositiveIntegerField()
    side = models.CharField(max_length=8, choices=Side.choices)
    sender = models.ForeignKey(User, models.PROTECT, related_name="+")
    body = models.TextField()  # normalised plain text (validation.py)
    product = models.ForeignKey(Product, models.PROTECT, null=True, blank=True, related_name="+")
    order = models.ForeignKey(Order, models.PROTECT, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    idempotency_key = models.CharField(max_length=64)
    fingerprint = models.CharField(max_length=64)

    class Meta:
        ordering = ["conversation", "seq"]
        indexes = [
            models.Index(fields=["conversation", "sender", "created_at"], name="message_sender_age_idx"),  # the daily limit
            models.Index(fields=["conversation", "side", "seq"], name="message_side_seq_idx"),  # the unanswered run, markers
        ]
        constraints = [
            models.UniqueConstraint(fields=["conversation", "seq"], name="message_seq_unique"),
            models.UniqueConstraint(fields=["sender", "idempotency_key"], name="message_idempotency_unique"),
            models.CheckConstraint(condition=Q(side__in=["customer", "shop"]), name="message_side_valid"),
            models.CheckConstraint(condition=Q(seq__gte=1), name="message_seq_positive"),
            models.CheckConstraint(
                condition=GreaterThanOrEqual(Length("body"), 1) & LessThanOrEqual(Length("body"), MAX_BODY), name="message_body_length"
            ),
            models.CheckConstraint(condition=Q(product__isnull=True) | Q(order__isnull=True), name="message_one_reference"),
        ]
