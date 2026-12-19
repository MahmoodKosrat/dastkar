"""Reports on public products, public Artisan shops and public reviews (Phase 12, Stage 12.4).

A report has exactly one target, a real foreign key (never a generic one), a reason from that target's own list, and
a lifecycle: `open`, then once `dismissed`, `action_taken` or `withdrawn`. A closed report never changes again.
Everything the database can refuse it refuses (migration 0001): one target, the reason of the target, the
lifecycle fields of each status, one open report per reporter and target, one request key per reporter, frozen
filing evidence, closed reports frozen, no deletion, no self-report and no republication of a review while a report
on it is open. The services give the readable error first. The rules that need the clock or the other apps
(visibility, quota, cooldown, evidence of a sanction) are the services'; docs/artisans.md (Reports) lists both.

`created_at` and `closed_at` are written by the services from one `timezone.now()` per transaction, so the quota and
cooldown boundaries are exact and testable. There is no `auto_now_add`."""

import secrets

from django.db import models
from django.db.models import Q
from django.db.models.functions import Length
from django.db.models.lookups import LessThanOrEqual

from accounts.models import AuditLog, User
from artisans.models import BusinessProfile, Product
from reviews.models import Review

OPEN, DISMISSED, ACTION_TAKEN, WITHDRAWN = "open", "dismissed", "action_taken", "withdrawn"
STATUSES = (OPEN, DISMISSED, ACTION_TAKEN, WITHDRAWN)
CLOSED = (DISMISSED, ACTION_TAKEN, WITHDRAWN)
PRODUCT, SHOP, REVIEW = "product", "shop", "review"
TARGETS = (PRODUCT, SHOP, REVIEW)
REASONS = {
    PRODUCT: ("misleading", "not_handmade", "unsafe", "inappropriate", "other"),
    SHOP: ("fraud", "impersonation", "not_handmade", "inappropriate", "other"),
    REVIEW: ("abusive", "spam_or_fake", "off_topic", "personal_info", "other"),
}
# What a resolver did that makes a report `action_taken`, and the audit actions that may prove it.
HIDE_REVIEW, REMOVE_PRODUCT, RESTRICT_SHOP, SANCTION_OWNER = "hide_review", "remove_product", "restrict_shop", "sanction_owner"
ACTIONS = {
    REVIEW: (HIDE_REVIEW,),
    PRODUCT: (REMOVE_PRODUCT, SANCTION_OWNER),
    SHOP: (RESTRICT_SHOP, SANCTION_OWNER),
}
AUDIT_OF = {
    HIDE_REVIEW: ("review_hidden",),
    REMOVE_PRODUCT: ("product_removed",),
    RESTRICT_SHOP: ("selling_restricted",),
    SANCTION_OWNER: ("account_updated", "account_deleted"),
}
COARSE_FILTER = {"open": (OPEN,), "closed": (DISMISSED, ACTION_TAKEN), "withdrawn": (WITHDRAWN,)}  # My reports' statuses
MAX_DETAILS, MAX_NOTE = 500, 1000
DAILY_LIMIT = 10  # new reports per reporter in any rolling 24 hours, every status
COOLDOWN_DAYS = 7  # after any closure, withdrawal included, before the same reporter may report the same target


def new_ref():
    """The public name of a report: 96 random bits as 24 hex digits, never derived from an id or a time."""
    return secrets.token_hex(12)


def _one_target():
    p, s, r = Q(product__isnull=False), Q(shop__isnull=False), Q(review__isnull=False)
    return (p & ~s & ~r) | (~p & s & ~r) | (~p & ~s & r)


def _reason_of_target():
    clause = Q()
    for target, reasons in REASONS.items():
        clause |= Q(**{f"{target}__isnull": False, "reason__in": reasons})
    return clause


def _lifecycle():
    """The fields each status must, and must not, carry."""
    blank = Q(resolution_note="", resolution_fingerprint="", action="")
    none = Q(resolver__isnull=True, evidence__isnull=True, closed_at__isnull=True)
    return (
        (Q(status=OPEN) & blank & none)
        | (Q(status=WITHDRAWN) & blank & Q(resolver__isnull=True, evidence__isnull=True, closed_at__isnull=False))
        | (
            Q(status=DISMISSED)
            & ~Q(resolution_note="")
            & ~Q(resolution_fingerprint="")
            & Q(action="", resolver__isnull=False, evidence__isnull=True, closed_at__isnull=False)
        )
        | (
            Q(status=ACTION_TAKEN)
            & ~Q(resolution_note="")
            & ~Q(resolution_fingerprint="")
            & ~Q(action="")
            & Q(resolver__isnull=False, evidence__isnull=False, closed_at__isnull=False)
        )
    )


class Report(models.Model):
    ref = models.CharField(max_length=24, unique=True, default=new_ref)
    reporter = models.ForeignKey(User, models.PROTECT, related_name="+")
    product = models.ForeignKey(Product, models.PROTECT, null=True, blank=True, related_name="+")
    shop = models.ForeignKey(BusinessProfile, models.PROTECT, null=True, blank=True, related_name="+")
    review = models.ForeignKey(Review, models.PROTECT, null=True, blank=True, related_name="+")
    # The public identifier of the target at filing (a product id, a shop slug, a review reference) and its public-safe
    # label (a product title, a shop name, the title of the reviewed product): My reports reads these two, so it never
    # asks what the target is now. A review's text and its author are never in a label.
    target_key = models.CharField(max_length=60)
    label = models.CharField(max_length=200)
    reason = models.CharField(max_length=20)
    details = models.CharField(max_length=MAX_DETAILS, blank=True, default="")
    request_key = models.CharField(max_length=64)
    request_fingerprint = models.CharField(max_length=64)
    # Private filing evidence of a reported review: what the moderator is judging, frozen when it was reported.
    snapshot_rating = models.PositiveSmallIntegerField(null=True, blank=True)
    snapshot_body = models.TextField(blank=True, default="")
    snapshot_version = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField()
    status = models.CharField(max_length=12, default=OPEN)
    closed_at = models.DateTimeField(null=True, blank=True)
    # Administrative closure (Super Admin only). The note is private: no notice, audit output or API shows it to the reporter.
    resolver = models.ForeignKey(User, models.PROTECT, null=True, blank=True, related_name="+")
    resolution_note = models.TextField(blank=True, default="")
    resolution_fingerprint = models.CharField(max_length=64, blank=True, default="")
    action = models.CharField(max_length=16, blank=True, default="")
    # The audit entry of the moderation action that makes `action_taken` true. Several reports may share one.
    evidence = models.ForeignKey(AuditLog, models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-id"]
        indexes = [
            models.Index(fields=["reporter", "-created_at"], name="report_reporter_idx"),  # quota, My reports
            models.Index(fields=["status", "created_at", "id"], name="report_queue_idx"),  # the administrator's queue
            models.Index(fields=["review"], condition=Q(status=OPEN, review__isnull=False), name="report_open_review_idx"),
            models.Index(fields=["product"], condition=Q(status=OPEN, product__isnull=False), name="report_open_product_idx"),
            models.Index(fields=["shop"], condition=Q(status=OPEN, shop__isnull=False), name="report_open_shop_idx"),
            models.Index(
                fields=["reporter", "product", "-closed_at"],
                condition=Q(closed_at__isnull=False, product__isnull=False),
                name="report_cooldown_product_idx",
            ),
            models.Index(
                fields=["reporter", "shop", "-closed_at"],
                condition=Q(closed_at__isnull=False, shop__isnull=False),
                name="report_cooldown_shop_idx",
            ),
            models.Index(
                fields=["reporter", "review", "-closed_at"],
                condition=Q(closed_at__isnull=False, review__isnull=False),
                name="report_cooldown_review_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(fields=["reporter", "request_key"], name="report_one_request_key"),
            models.UniqueConstraint(
                fields=["reporter", "product"], condition=Q(status=OPEN, product__isnull=False), name="report_one_open_product"
            ),
            models.UniqueConstraint(
                fields=["reporter", "shop"], condition=Q(status=OPEN, shop__isnull=False), name="report_one_open_shop"
            ),
            models.UniqueConstraint(
                fields=["reporter", "review"], condition=Q(status=OPEN, review__isnull=False), name="report_one_open_review"
            ),
            models.CheckConstraint(condition=_one_target(), name="report_exactly_one_target"),
            models.CheckConstraint(condition=_reason_of_target(), name="report_reason_of_target"),
            models.CheckConstraint(condition=Q(status__in=STATUSES), name="report_status_valid"),
            models.CheckConstraint(condition=LessThanOrEqual(Length("details"), MAX_DETAILS), name="report_details_length"),
            models.CheckConstraint(condition=~Q(reason="other") | ~Q(details=""), name="report_other_needs_details"),
            models.CheckConstraint(condition=_lifecycle(), name="report_lifecycle_fields"),
            models.CheckConstraint(
                condition=Q(closed_at__isnull=True) | Q(closed_at__gte=models.F("created_at")), name="report_closed_after_filing"
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        review__isnull=False, snapshot_rating__isnull=False, snapshot_rating__gte=1, snapshot_rating__lte=5,
                        snapshot_version__isnull=False, snapshot_version__gte=1,
                    )  # explicit: a NULL passes a CHECK, so a missing snapshot must be named
                    | Q(review__isnull=True, snapshot_rating__isnull=True, snapshot_version__isnull=True, snapshot_body="")
                ),
                name="report_review_snapshot",
            ),
            models.CheckConstraint(condition=~Q(label="") & ~Q(target_key=""), name="report_label_and_key"),
            models.CheckConstraint(condition=LessThanOrEqual(Length("resolution_note"), MAX_NOTE), name="report_note_length"),
        ]

    @property
    def target_type(self):
        return PRODUCT if self.product_id else SHOP if self.shop_id else REVIEW
