"""Writing reviews. Every function is one transaction with the lock sequence the audit test pins:

    create:              accounts_user S (the author)
    edit, withdraw,
    republish:           accounts_user S (the author), then reviews_review X (the author's own, found by `ref`)

No order, shop or product is ever locked. A delivered order and its lines cannot change (orders 0002 and the
delivered guard in reviews 0001), so a purchase needs no lock; the unique constraint settles two creations at once.
The author is read again after the share lock (a suspension waits for it, so it cannot interleave); a request that
passed that check commits, as in the Phase 11 in-flight boundary. A foreign or unknown `ref` is one `404`, whatever
the review's state. Versions are strict preconditions: a stale request is a conflict with the current summary, never
repeated because its end state resembles the current one.

The editing window is an epoch: `edit_state` is the one function that decides it, from the stored epoch and the
Customer's later delivered purchases. A renewal is recorded only inside an edit or a republication, in the same
update that spends the first edit of the new window; reads compute it without writing."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.apps import apps
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, PermissionDenied

from accounts.models import User
from orders.checkout import _share

from .eligibility import CREATION_WINDOW, anchor_for, qualifying
from .models import MAX_EDITS, Review

EDIT_WINDOW = timedelta(days=30)
__all__ = ["create", "edit", "withdraw", "republish", "edit_state", "edit_states", "EditState", "ReviewConflict"]

LOCKS = {"create": [("accounts_user", "S")], "mutate": [("accounts_user", "S"), ("reviews_review", "X")]}  # the audited sequences


class NotEligible(APIException):
    status_code = 403
    default_detail = "You can only review a product you received."
    default_code = "review_not_eligible"


class WindowClosed(APIException):
    status_code = 409
    default_detail = "The time to review this purchase has passed."
    default_code = "review_window_closed"


class ReviewConflict(Exception):
    """A refusal the view answers with `409`, the code and the author's current summary of the review."""

    def __init__(self, code, review):
        super().__init__(code)
        self.code, self.review = code, review


@dataclass(frozen=True)
class EditState:
    start: datetime  # the active window begins here
    source_id: int | None  # the later purchase that opened it, None for the first window
    used: int  # edits spent in it
    renewed: bool  # a delivery newer than the stored epoch opens it: not stored yet
    until: datetime
    open: bool  # now is strictly before `until`
    left: int  # edits still allowed; 0 once the window has closed

    @property
    def can_edit(self):
        return self.open and self.left > 0


def edit_states(reviews, now):
    """{review pk: EditState} for reviews of ONE Customer, in one query. A delivered purchase of the same product
    newer than the review's epoch (and not in the future) renews it; the latest one wins, the highest line id on a
    tie, so overlapping purchases and equal timestamps give one deterministic window and no accumulation."""
    reviews = list(reviews)
    if not reviews:
        return {}
    customer = {r.customer_id for r in reviews}
    assert len(customer) == 1, "one Customer's reviews at a time"
    later = list(
        qualifying(customer.pop(), {r.product_id for r in reviews})
        .filter(delivered_at__gt=min(r.epoch_start for r in reviews), delivered_at__lte=now)
    )  # fmt: skip
    out = {}
    for r in reviews:
        newest = next((i for i in later if i.product_id == r.product_id and i.delivered_at > r.epoch_start), None)
        start, source, used = (newest.delivered_at, newest.pk, 0) if newest else (r.epoch_start, r.epoch_source_id, r.epoch_edits)
        until = start + EDIT_WINDOW
        is_open = now < until  # the instant of expiry is already closed
        out[r.pk] = EditState(start, source, used, newest is not None, until, is_open, max(MAX_EDITS - used, 0) if is_open else 0)
    return out


def edit_state(review, now):
    return edit_states([review], now)[review.pk]


# --- Locks and lookups ---------------------------------------------------------------------------------------------


def _lock_account(user):
    """The author's account FOR SHARE, then read again: an inactive or staff account is refused."""
    _share(User, [user.pk])
    fresh = User.objects.get(pk=user.pk)
    if not fresh.is_active or fresh.is_staff:
        raise PermissionDenied()


def _owned(user, ref):
    review = Review.objects.select_for_update().filter(ref=ref, customer_id=user.pk).first()
    if review is None:
        raise NotFound()  # the same answer for another account's review, a missing one and any state
    return review


def _guard(review, expected_version):
    """Hidden first, then the version: the strict precondition of every author mutation."""
    if review.hidden_at is not None:
        raise ReviewConflict("review_hidden", review)
    if review.version != expected_version:
        raise ReviewConflict("review_changed", review)


def _spend(review, state):
    """One edit of the window the review will be in; a renewed window is stored with its first edit."""
    if state.renewed:
        review.epoch_start, review.epoch_source_id, review.epoch_edits = state.start, state.source_id, 1
    else:
        review.epoch_edits += 1
    review.version += 1


EPOCH = ["epoch_start", "epoch_source", "epoch_edits", "version"]


def under_report(review_ids):
    """The ids among `review_ids` that have an open report (Stage 12.4), in one query and without a lock. A report on
    a review is filed only while it holds the review's `S` lock, and a republication holds its `X` lock, so a read made
    under the republication's own lock cannot miss a report that has committed; the database trigger of `moderation` 0001
    is the backstop. `moderation` is looked up by name: `reviews` never imports it, and its migrations never depend on it."""
    return set(
        apps.get_model("moderation", "Report").objects.filter(review_id__in=list(review_ids), status="open").values_list("review_id", flat=True)
    )


def _check_window(review, state):
    if not state.open:
        raise ReviewConflict("edit_window_closed", review)
    if state.left == 0:
        raise ReviewConflict("edit_limit", review)


# --- The operations ----------------------------------------------------------------------------------------------------


def create(user, product_id, rating, body, now=None):
    """(review, created). One review per Customer and product, from the latest qualifying delivered purchase if it is
    within 90 days of its delivery. Repeating a request whose review still stands exactly so is a replay (created
    False); anything else against an existing review is `review_exists`, never an overwrite."""
    with transaction.atomic():
        _lock_account(user)
        now = now or timezone.now()
        existing = Review.objects.filter(customer_id=user.pk, product_id=product_id).first()
        if existing:
            return _replay(existing, rating, body), False
        line, found = anchor_for(user.pk, product_id, now)
        if found == "none":
            raise NotEligible()
        if found == "window":
            raise WindowClosed()
        try:
            with transaction.atomic():  # a savepoint: a duplicate made at the same moment leaves the account lock usable
                review = Review.objects.create(
                    customer_id=user.pk, product_id=product_id, order_item=line, anchor_delivered_at=line.delivered_at,
                    rating=rating, body=body, created_at=now, epoch_start=now,
                )  # fmt: skip
        except IntegrityError:
            existing = Review.objects.filter(customer_id=user.pk, product_id=product_id).first()
            if existing is None:
                raise
            return _replay(existing, rating, body), False
    return review, True


def _replay(existing, rating, body):
    if existing.withdrawn_at is None and existing.hidden_at is None and (existing.rating, existing.body) == (rating, body):
        return existing
    raise ReviewConflict("review_exists", existing)


def edit(user, ref, expected_version, rating=None, body=None, now=None):
    """Changes the rating and/or the text of a published review. The same content is a no-op (nothing is written,
    no edit is spent), but only after the version matched."""
    with transaction.atomic():
        _lock_account(user)
        review = _owned(user, ref)
        now = now or timezone.now()
        _guard(review, expected_version)
        if review.withdrawn_at is not None:
            raise ReviewConflict("review_withdrawn", review)
        rating = review.rating if rating is None else rating
        body = review.body if body is None else body
        if (rating, body) == (review.rating, review.body):
            return review
        state = edit_state(review, now)
        _check_window(review, state)
        review.rating, review.body, review.edited_at = rating, body, now
        _spend(review, state)
        review.save(update_fields=["rating", "body", "edited_at", *EPOCH])
    return review


def withdraw(user, ref, expected_version):
    """The author takes the review down: always possible unless a moderator hid it. No window, no edit spent."""
    with transaction.atomic():
        _lock_account(user)
        review = _owned(user, ref)
        _guard(review, expected_version)
        if review.withdrawn_at is not None:
            raise ReviewConflict("invalid_transition", review)
        review.withdrawn_at = timezone.now()
        review.version += 1
        review.save(update_fields=["withdrawn_at", "version"])
    return review


def republish(user, ref, expected_version, now=None):
    """A withdrawn review is public again: it spends one edit of the window, which may be a renewed one."""
    with transaction.atomic():
        _lock_account(user)
        review = _owned(user, ref)
        now = now or timezone.now()
        _guard(review, expected_version)
        if review.withdrawn_at is None:
            raise ReviewConflict("invalid_transition", review)
        if under_report([review.pk]):
            raise ReviewConflict("review_under_report", review)
        state = edit_state(review, now)
        _check_window(review, state)
        review.withdrawn_at = None
        _spend(review, state)
        review.save(update_fields=["withdrawn_at", *EPOCH])
    return review


def pending(user, now):
    """The Customer's products they may still review: one line per product (the latest qualifying purchase, never
    an older one of the same product), none already reviewed, only within 90 days of delivery."""
    fresh = qualifying(user.pk).filter(delivered_at__gt=now - CREATION_WINDOW)
    latest = fresh.order_by("product_id", "-delivered_at", "-id").distinct("product_id").values("pk")
    reviewed = Review.objects.filter(customer_id=user.pk).values("product_id")
    return qualifying(user.pk).filter(pk__in=latest).exclude(product_id__in=reviewed).select_related("order")
