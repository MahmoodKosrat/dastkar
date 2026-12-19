"""Hiding and restoring a review: the one authoritative service (Stage 12.4), shared by the Super Admin's direct
endpoints and by the resolution of a report. It writes only the three moderation fields and the version: never the
rating, the text, the author's withdrawal, the editing window or the purchase (the review triggers of `reviews` 0001
refuse any other change to a hidden review, and a hide changes nothing else). Every success writes its audit entry
and the author's notice in the same transaction; a failure of either leaves the review as it was.

The two `_locked` functions assume the caller holds the locks of `locking.SEQUENCES` (users S, then the review X) and
have read the actor again after them. `hide` and `restore` are the direct endpoints' transactions.

Versions are strict preconditions. A stale request is a conflict carrying the review, never repeated because its end
state resembles the current one: a hide sent before an intervening restoration cannot hide the review again."""

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied

from accounts.models import AuditLog, User
from artisans.models import Notification
from artisans.notices import REVIEW_HIDDEN, REVIEW_RESTORED, REVIEW_TARGET
from reviews.models import Review

from . import locking


class ReviewConflict(Exception):
    """A refusal the view answers with `409`, the code and the review as the Super Admin sees it."""

    def __init__(self, code, review):
        super().__init__(code)
        self.code, self.review = code, review


def authorize(actor):
    """The Super Admin, read again after the locks: a demoted or suspended account is refused."""
    fresh = User.objects.get(pk=actor.pk)
    if not (fresh.is_active and fresh.is_superuser):
        raise PermissionDenied()
    return fresh


def _state(review):
    return "hidden" if review.hidden_at else "withdrawn" if review.withdrawn_at else "published"


def _check(actor, review, expected_version):
    if review.customer_id == actor.pk:
        raise PermissionDenied("You cannot moderate your own review.")  # historical reviews of the same account included
    if review.version != expected_version:
        raise ReviewConflict("review_changed", review)


def hide_locked(actor, review, expected_version, reason, now):
    """(review, audit entry). `review` is locked `X`; `reason` is already validated and normalised (non-empty)."""
    _check(actor, review, expected_version)
    if review.hidden_at is not None:
        raise ReviewConflict("invalid_transition", review)
    before, version = _state(review), review.version
    review.hidden_at, review.hidden_by, review.hidden_reason = now, actor, reason
    review.version += 1
    review.save(update_fields=["hidden_at", "hidden_by", "hidden_reason", "version"])
    entry = AuditLog.objects.create(
        actor=actor, target_id=review.customer_id, object_type="review", object_id=review.pk, action=AuditLog.Action.REVIEW_HIDDEN,
        changes={"status": [before, "hidden"], "reason": reason, "version": [version, review.version]},
    )  # fmt: skip
    Notification.objects.create(
        user_id=review.customer_id, kind=REVIEW_HIDDEN, message="", target_type=REVIEW_TARGET, target_id=review.pk
    )
    return review, entry


def restore_locked(actor, review, expected_version, now):
    """(review, audit entry). Clears only the moderator's hide: a withdrawal by the author stays."""
    _check(actor, review, expected_version)
    if review.hidden_at is None:
        raise ReviewConflict("invalid_transition", review)
    version = review.version
    review.hidden_at, review.hidden_by, review.hidden_reason = None, None, ""
    review.version += 1
    review.save(update_fields=["hidden_at", "hidden_by", "hidden_reason", "version"])
    entry = AuditLog.objects.create(
        actor=actor, target_id=review.customer_id, object_type="review", object_id=review.pk, action=AuditLog.Action.REVIEW_RESTORED,
        changes={"status": ["hidden", _state(review)], "version": [version, review.version]},
    )  # fmt: skip
    Notification.objects.create(
        user_id=review.customer_id, kind=REVIEW_RESTORED, message="", target_type=REVIEW_TARGET, target_id=review.pk
    )
    return review, entry


def _locked_review(actor, review_id):
    """Users S (the Super Admin and the author, one statement), then the review X, then the actor read again."""
    author = (
        Review.objects.filter(pk=review_id).values_list("customer_id", flat=True).first()
    )  # unlocked look, only for the author's id: it never changes
    if author is None:
        raise NotFound()
    locking.lock_users({actor.pk, author})
    review = locking.lock_review(review_id, exclusive=True)
    authorize(actor)
    if review is None:
        raise NotFound()
    return review


def hide(actor, review_id, expected_version, reason):
    with transaction.atomic():
        review = _locked_review(actor, review_id)
        return hide_locked(actor, review, expected_version, reason, timezone.now())[0]


def restore(actor, review_id, expected_version):
    with transaction.atomic():
        review = _locked_review(actor, review_id)
        return restore_locked(actor, review, expected_version, timezone.now())[0]
