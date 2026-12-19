"""Filing and withdrawing a report (Stage 12.4). Every function is one transaction with the lock sequence the audit test
pins (`locking.SEQUENCES`). Rules a report may break, in the order they are judged for a genuinely new filing:

    1  the reporter is an active, non-staff account (judged again after the locks, as in every Phase 11 flow)
    2  the same `Idempotency-Key` from this reporter: the same normalised request returns the original report, whatever
       its status now; another request under the same key is `409 idempotency_conflict`
    3  the target exists, is public now (judged under the locks) and is not the reporter's own: otherwise one `404`,
       or `403 own_content` for something public the reporter owns
    4  the reporter has no open report on the target: `409 already_reported`
    5  the seven-day cooldown after any closure, a voluntary withdrawal included: `409 report_cooldown`
    6  at most ten new reports in any rolling 24 hours, withdrawn ones included: `409 report_limit`

A replay, a refused filing and a withdrawal never consume quota; only an inserted report does. The count and the
cooldown are read under the reporter's cart lock, held by one reporter at a time, so two filings at count nine cannot
both pass. Reports never hide content, change ratings, restrict selling or suspend anyone."""

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, PermissionDenied

from accounts.models import User
from artisans.models import BusinessProfile, Product
from artisans.products import public_products
from artisans.shop import public_profiles
from reviews.models import PUBLIC, Review

from . import inputs, locking
from .models import COOLDOWN_DAYS, DAILY_LIMIT, OPEN, PRODUCT, REVIEW, SHOP, WITHDRAWN, Report

COOLDOWN = timedelta(days=COOLDOWN_DAYS)
WINDOW = timedelta(hours=24)
FIELD = {PRODUCT: "product", SHOP: "shop", REVIEW: "review"}  # the foreign key of each target type


class Refused(Exception):
    """A `409` the view answers with its code; `report` is the reporter's own report where it helps (never another's)."""

    def __init__(self, code, report=None):
        super().__init__(code)
        self.code, self.report = code, report


class OwnContent(APIException):
    status_code = 403
    default_detail = "You cannot report your own content."
    default_code = "own_content"


def _reporter(user):
    """The reporter's account read again after the locks: an inactive or staff account is refused."""
    fresh = User.objects.get(pk=user.pk)
    if not fresh.is_active or fresh.is_staff:
        raise PermissionDenied()


def _plan(data):
    """(owner id, shop id, product id, subcategory id, review id) of the target as the unlocked look found it, or
    None. Only used to know what to lock: the identity of a target never changes, and everything is judged again
    under the locks."""
    kind, ident = data["target_type"], data["target"]
    if kind == PRODUCT:
        row = Product.objects.filter(pk=ident).values("pk", "profile_id", "profile__user_id", "subcategory_id").first()
        return row and (row["profile__user_id"], row["profile_id"], row["pk"], row["subcategory_id"], None)
    if kind == SHOP:
        row = BusinessProfile.objects.filter(slug=ident).values("pk", "user_id").first()
        return row and (row["user_id"], row["pk"], None, None, None)
    row = Review.objects.filter(ref=ident).values("pk", "product_id", "product__profile_id", "product__profile__user_id", "product__subcategory_id").first()
    return row and (row["product__profile__user_id"], row["product__profile_id"], row["product_id"], row["product__subcategory_id"], row["pk"])


def _public(data):
    """(target object, owner id, label, public key) when the target is public now, else None."""
    kind, ident = data["target_type"], data["target"]
    if kind == PRODUCT:
        product = public_products().select_related("profile").filter(pk=ident).first()
        return product and (product, product.profile.user_id, product.title, str(product.pk))
    if kind == SHOP:
        shop = public_profiles().filter(slug=ident).first()
        return shop and (shop, shop.user_id, shop.business_name, shop.slug)
    review = (
        Review.objects.filter(PUBLIC, ref=ident, product__in=public_products().values("pk")).select_related("product__profile").first()
    )
    return review and (review, review.customer_id, review.product.title, review.ref)


def create(user, key, data):
    """(report, created). `data` is `inputs.report`'s output and `key` the validated `Idempotency-Key`."""
    fingerprint = inputs.filing_fingerprint(data)
    plan = _plan(data) if not Report.objects.filter(reporter=user, request_key=key).exists() else None
    with transaction.atomic():
        locking.lock_cart(user.pk)
        locking.lock_users({user.pk, plan[0] if plan else None})
        _reporter(user)
        first = Report.objects.filter(reporter=user, request_key=key).first()
        if first is not None:
            if first.request_fingerprint != fingerprint:
                raise Refused("idempotency_conflict")
            return first, False
        if plan is None:
            raise NotFound()
        owner, shop_id, product_id, subcategory_id, review_id = plan
        locking.share(BusinessProfile, [shop_id])
        if product_id:
            locking.share(Product, [product_id])
        locking.lock_catalog(shop_id, [subcategory_id])
        if review_id:
            locking.share(Review, [review_id])
        now = timezone.now()
        found = _public(data)
        if found is None:
            raise NotFound()  # missing, withdrawn, hidden, restricted: one answer
        target, target_owner, label, public_key = found
        if target_owner == user.pk:
            raise OwnContent()
        field = FIELD[data["target_type"]]
        mine = Report.objects.filter(reporter=user, **{field: target})
        open_one = mine.filter(status=OPEN).first()
        if open_one is not None:
            raise Refused("already_reported", open_one)
        closed = mine.filter(closed_at__isnull=False).aggregate(last=Max("closed_at"))["last"]
        if closed is not None and now < closed + COOLDOWN:
            raise Refused("report_cooldown")
        if Report.objects.filter(reporter=user, created_at__gt=now - WINDOW).count() >= DAILY_LIMIT:
            raise Refused("report_limit")
        snapshot = (
            {"snapshot_rating": target.rating, "snapshot_body": target.body, "snapshot_version": target.version}
            if field == "review"
            else {}
        )
        try:
            with transaction.atomic():  # a savepoint: a duplicate made at the same moment leaves the transaction usable
                report = Report.objects.create(
                    reporter_id=user.pk, target_key=public_key, label=label[:200], reason=data["reason"], details=data["details"],
                    request_key=key, request_fingerprint=fingerprint, created_at=now, **{field: target}, **snapshot,
                )  # fmt: skip
        except IntegrityError:
            first = Report.objects.filter(reporter=user, request_key=key).first()
            if first is not None:
                if first.request_fingerprint != fingerprint:
                    raise Refused("idempotency_conflict") from None
                return first, False
            open_one = Report.objects.filter(reporter=user, status=OPEN, **{field: target}).first()
            if open_one is not None:
                raise Refused("already_reported", open_one) from None
            raise
    return report, True


def withdraw(user, ref):
    """(report, changed): the reporter's own open report becomes `withdrawn`; the same request again is a replay; a
    report an administrator closed is `409 report_closed` (the outcome is never said). Another account's report and a
    missing one are the same `404`, judged before anything of the report is read."""
    with transaction.atomic():
        locking.lock_cart(user.pk)
        locking.lock_users({user.pk})
        _reporter(user)
        report = Report.objects.select_for_update().filter(ref=ref, reporter=user).first()
        if report is None:
            raise NotFound()
        if report.status == WITHDRAWN:
            return report, False
        if report.status != OPEN:
            raise Refused("report_closed")
        report.status, report.closed_at = WITHDRAWN, timezone.now()
        report.save(update_fields=["status", "closed_at"])
    return report, True
