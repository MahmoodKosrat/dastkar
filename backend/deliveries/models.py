"""Driver delivery (Phase 11). A `Delivery` is one Driver's attempt at one order: its state comes from its
timestamps, and the order's status stays the only record of completion. Database triggers (migration 0001)
freeze attempts, check them against their order and revoke a Driver who loses eligibility."""

import secrets

from django.db import models
from django.db.models import Q

from accounts.models import User
from artisans.models import BusinessProfile

MAX_ACTIVE = 5  # accepted or collected deliveries of one Driver
MAX_OFFERS_PER_DRIVER = 5  # unanswered offers
MAX_OFFERS_PER_SHOP_AND_DRIVER = 1  # unanswered
MAX_OFFERS_PER_ORDER_PER_DAY = 5
MAX_FAILURES = 20  # failed tries reported on one attempt; only the report is limited, never the delivery or its resolution
PHONE_CONSENT_VERSION = "driver-phone-v1"

FILLED = r"\S"
UNCOLLECTED_OUTCOMES = ("declined", "released", "withdrawn", "order_cancelled", "revoked")
COLLECTED_OUTCOMES = ("delivered", "returned", "lost")


def new_ref():
    return secrets.token_urlsafe(16)


class DriverProfile(models.Model):
    """What a Driver chooses about their own work. The role itself stays `User.is_driver`."""

    user = models.OneToOneField(User, models.CASCADE, related_name="+")
    ref = models.CharField(max_length=24, unique=True, default=new_ref, editable=False)  # what shops get, not the user id
    available = models.BooleanField(default=False)
    work_phone = models.CharField(max_length=16, blank=True)  # shown to shops and Customers, only with consent
    consent_version = models.CharField(max_length=40, blank=True)
    consent_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(work_phone="", consent_version="", consent_at__isnull=True)
                | (~Q(work_phone="") & ~Q(consent_version="") & Q(consent_at__isnull=False)),
                name="driver_phone_needs_consent",
            ),
            models.CheckConstraint(condition=Q(available=False) | ~Q(work_phone=""), name="driver_available_needs_phone"),
        ]


class PickupPoint(models.Model):
    """Where a shop hands parcels to a Driver. Private: only its owner reads it, and a Driver sees the copy on
    an attempt they accepted. Never part of the public shop."""

    shop = models.OneToOneField(BusinessProfile, models.CASCADE, related_name="+")
    city = models.CharField(max_length=100)
    district = models.CharField(max_length=100)
    address = models.CharField(max_length=255)
    directions = models.CharField(max_length=300, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(city__regex=FILLED) & Q(district__regex=FILLED) & Q(address__regex=FILLED),
                name="pickup_point_filled",
            )
        ]


class DeliveryQuerySet(models.QuerySet):
    def open(self):
        return self.filter(closed_at=None)

    def offers(self):
        """Unanswered."""
        return self.open().filter(accepted_at=None)

    def load(self):
        """What counts against a Driver's limit."""
        return self.open().filter(accepted_at__isnull=False)

    def unresolved(self):
        """Goods still with a Driver who was revoked: they await a verified return or a Super Admin."""
        return self.open().filter(revoked_at__isnull=False)


class Delivery(models.Model):
    """One attempt. Offered until `accepted_at`, then `ready_at` (the shop) and `collected_at` (the Driver),
    closed with an outcome. Rows are never deleted or reopened."""

    order = models.ForeignKey("orders.Order", models.PROTECT, related_name="deliveries")
    attempt_no = models.PositiveSmallIntegerField()
    driver = models.ForeignKey(User, models.PROTECT, related_name="+")
    offered_by = models.ForeignKey(User, models.PROTECT, related_name="+")
    pickup_city = models.CharField(max_length=100)
    pickup_district = models.CharField(max_length=100)
    pickup_address = models.CharField(max_length=255)
    pickup_directions = models.CharField(max_length=300, blank=True)
    offered_at = models.DateTimeField(auto_now_add=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    ready_at = models.DateTimeField(null=True, blank=True)
    collected_at = models.DateTimeField(null=True, blank=True)
    failed_at = models.DateTimeField(null=True, blank=True)  # the latest failed attempt at the door
    failure_reason = models.CharField(max_length=20, blank=True)
    failure_count = models.PositiveSmallIntegerField(default=0)
    revoked_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(max_length=16, blank=True)
    cash_confirmed_iqd = models.PositiveBigIntegerField(null=True, blank=True)

    objects = DeliveryQuerySet.as_manager()

    class Meta:
        ordering = ["order", "attempt_no"]
        indexes = [models.Index(fields=["driver"], condition=Q(closed_at=None), name="delivery_driver_open_idx")]
        constraints = [
            models.UniqueConstraint(fields=["order", "attempt_no"], name="delivery_attempt_unique"),
            models.UniqueConstraint(fields=["order"], condition=Q(closed_at=None), name="delivery_one_open_per_order"),
            models.CheckConstraint(condition=Q(attempt_no__gte=1), name="delivery_attempt_positive"),
            models.CheckConstraint(
                condition=Q(pickup_city__regex=FILLED) & Q(pickup_district__regex=FILLED) & Q(pickup_address__regex=FILLED),
                name="delivery_pickup_filled",
            ),
            models.CheckConstraint(
                condition=Q(closed_at__isnull=True, outcome="") | (Q(closed_at__isnull=False) & ~Q(outcome="")),
                name="delivery_closed_has_outcome",
            ),
            models.CheckConstraint(
                condition=Q(collected_at__isnull=True, outcome__in=["", *UNCOLLECTED_OUTCOMES])
                | Q(collected_at__isnull=False, outcome__in=["", *COLLECTED_OUTCOMES]),
                name="delivery_outcome_matches_custody",
            ),
            models.CheckConstraint(
                condition=(Q(ready_at__isnull=True) | Q(accepted_at__isnull=False))
                & (Q(collected_at__isnull=True) | Q(accepted_at__isnull=False, ready_at__isnull=False)),
                name="delivery_steps_in_order",
            ),
            models.CheckConstraint(
                condition=Q(failure_count=0, failed_at__isnull=True, failure_reason="")
                | (Q(failure_count__gte=1, failed_at__isnull=False, collected_at__isnull=False) & ~Q(failure_reason="")),
                name="delivery_failure_complete",
            ),
            models.CheckConstraint(
                condition=Q(cash_confirmed_iqd__isnull=True) | Q(outcome="delivered"), name="delivery_cash_only_when_delivered"
            ),
            models.CheckConstraint(
                condition=Q(outcome="revoked", revoked_at__isnull=False, collected_at__isnull=True)
                | (~Q(outcome="revoked") & (Q(revoked_at__isnull=True) | Q(collected_at__isnull=False))),
                name="delivery_revocation_consistent",
            ),
        ]
