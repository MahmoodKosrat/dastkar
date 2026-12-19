"""Closing a report as the Super Admin (Stage 12.4): `dismissed`, or `action_taken` with durable evidence.

One transaction: the locks of `locking.SEQUENCES` (users S, the target's shop, product and review rows, then the report
`X` last), the Super Admin read again, then the report. The report is looked at without a lock first only to learn its
target and the people to lock; a report's target never changes, so nothing found there can go stale.

`action_taken` needs an audit entry that shows the action on the target now (`evidence.check`, under the target's locks,
never the advisory candidate list). Hiding a review can be done in the same transaction (`action: hide_review` with the
review's current `expected_version` and a `hide_reason`): `reviewmod.hide_locked` hides it, writes its audit entry and
the author's notice, and the report links to that entry. Product removal, selling restriction and owner sanctions are
done through their existing services first, in their own transactions, and named by their audit entry.

Idempotency. Every material parameter goes into a fingerprint (outcome, action, evidence, version, the normalised note and
hide reason). The exact request again, against a report already closed by it, returns the stored result and writes no
audit entry and no notice; any other request against a closed report is `409 report_closed`. An old inline hide cannot hide
a review again after its restoration: its report is closed, so it replays.

The audit entry `report_resolved` and the reporter's notice `report_closed` are written in the same transaction as the
closure; a failure of either rolls back the closure and, for an inline hide, the hide."""

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError, ErrorDetail

from accounts.models import AuditLog
from artisans.models import BusinessProfile, Notification, Product
from artisans.notices import REPORT_CLOSED, REPORT_TARGET

from . import evidence, inputs, locking, reviewmod
from .models import ACTION_TAKEN, ACTIONS, DISMISSED, HIDE_REVIEW, OPEN, Report


class Refusal(Exception):
    """A `409` the view answers with the code and the report as the Super Admin sees it (and the review, when the
    refusal came from hiding it: its current state, so the screen can refresh)."""

    def __init__(self, code, report, review=None):
        super().__init__(code)
        self.code, self.report, self.review = code, report, review


def _look(report_id):
    """Everything needed to take the locks, read without any: ids that never change."""
    row = (
        Report.objects.filter(pk=report_id)
        .values("reporter_id", "product_id", "shop_id", "review_id", "product__profile_id", "product__profile__user_id", "shop__user_id", "review__customer_id")
        .first()
    )
    if row is None:
        raise NotFound()
    return row


def _bad(field, code, message):
    return ValidationError({field: [ErrorDetail(message, code=code)]})


def resolve(actor, report_id, data):
    """(report, replayed). `data` is `inputs.resolution`'s output."""
    fingerprint = inputs.resolution_fingerprint(data)
    look = _look(report_id)
    inline = data["outcome"] == ACTION_TAKEN and data["action"] == HIDE_REVIEW and "expected_version" in data
    with transaction.atomic():
        people = {actor.pk, look["reporter_id"], look["product__profile__user_id"], look["shop__user_id"], look["review__customer_id"]}
        locking.lock_users(people)
        locking.share(BusinessProfile, [look["product__profile_id"] or look["shop_id"]])
        if look["product_id"]:
            locking.share(Product, [look["product_id"]])
        review = locking.lock_review(look["review_id"], exclusive=inline) if look["review_id"] else None
        report = Report.objects.select_for_update().get(pk=report_id)
        reviewmod.authorize(actor)
        if report.reporter_id == actor.pk:
            raise PermissionDenied("You cannot close your own report.")
        if report.status != OPEN:
            if report.status in (DISMISSED, ACTION_TAKEN) and report.resolution_fingerprint == fingerprint:
                return report, True
            raise Refusal("report_closed", report)
        now = timezone.now()
        action, entry = data.get("action", ""), None
        if data["outcome"] == ACTION_TAKEN:
            if action not in ACTIONS[report.target_type]:
                raise _bad("action", "invalid", "Not an action for this kind of report.")
            if inline:
                try:  # `review` is the row locked `X` above, before the report: nothing is locked again here
                    _, entry = reviewmod.hide_locked(actor, review, data["expected_version"], data["hide_reason"], now)
                except reviewmod.ReviewConflict as conflict:
                    raise Refusal(conflict.code, report, conflict.review) from conflict
            else:
                try:
                    entry = evidence.check(report, action, data["evidence"])
                except evidence.EvidenceInvalid:
                    raise Refusal("evidence_invalid", report) from None
        report.status, report.closed_at, report.resolver = data["outcome"], now, actor
        report.resolution_note, report.resolution_fingerprint, report.action, report.evidence = data["note"], fingerprint, action, entry
        report.save(update_fields=["status", "closed_at", "resolver", "resolution_note", "resolution_fingerprint", "action", "evidence"])
        AuditLog.objects.create(
            actor=actor, object_type="report", object_id=report.pk, action=AuditLog.Action.REPORT_RESOLVED,
            changes={"status": [OPEN, report.status], "outcome": action or "dismissed", "target_type": report.target_type,
                     "report": report.ref, **({"evidence": entry.pk} if entry else {})},
        )  # fmt: skip
        Notification.objects.create(
            user_id=report.reporter_id, kind=REPORT_CLOSED, message="", target_type=REPORT_TARGET, target_id=report.pk
        )
    return report, False
