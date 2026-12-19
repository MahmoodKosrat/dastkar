"""Which audit entry may show that a report's target was acted on (Stage 12.4).

A report is `action_taken` only when an audit entry of the right kind, about the reported object, is the entry that
produced the state the object is in now. Three facts make "is the entry that produced the current state" checkable
without ordering audit ids across transactions (ids are allocated when a row is inserted, not when it commits):

    review hide   the hide entry records the version the review reached (`changes["version"]`); versions only rise,
                  so a review that is hidden now at exactly that version was hidden by exactly that entry. After
                  hide, restore, hide the first entry can never match again.
    product       the removal sets `removed_at`, then writes its entry, in one transaction on one clock. The entry
    removal,      that produced the current removal is not older than `removed_at`; an entry of an earlier removal,
    shop          reversed since, is always older. The same holds for `restricted_at` (a selling restriction) and
    restriction,  `suspended_at` / `deleted_at` (an owner's account status). The assumption is stated, and checked
    owner status  against the producers in the tests: both timestamps come from `timezone.now()` in one process.

What does not count: an entry about another object, an entry of another kind, an account update that is not a change
of status to `suspended` or `deleted` (a rename is not a sanction), a restriction that was lifted, a suspension that was
reversed, and, for a review, anything done to the author's account (reviews survive account changes, R-16).

`check` is the authority and runs under the target's locks. `candidates` is an advisory list for the Super Admin's
screen, read without locks: the resolution never trusts it."""

from accounts.models import AuditLog, User
from artisans.models import BusinessProfile, Product
from reviews.models import Review

from .models import HIDE_REVIEW, REMOVE_PRODUCT, RESTRICT_SHOP, SANCTION_OWNER

ACCOUNT_AUDITS = (AuditLog.Action.ACCOUNT_UPDATED, AuditLog.Action.ACCOUNT_DELETED)
SANCTIONS = ("suspended", "deleted")


class EvidenceInvalid(Exception):
    """The named entry does not show the claimed action on this target now."""


def _at_or_after(entry, stamp):
    return stamp is not None and entry.created_at >= stamp


def _hide(review, entry):
    version = entry.changes.get("version") if isinstance(entry.changes, dict) else None
    return (
        entry.action == AuditLog.Action.REVIEW_HIDDEN
        and entry.object_type == "review"
        and entry.object_id == review.pk
        and review.hidden_at is not None
        and isinstance(version, list)
        and len(version) == 2
        and version[1] == review.version
    )


def _removed(product, entry):
    return (
        entry.action == AuditLog.Action.PRODUCT_REMOVED
        and entry.object_type == "product"
        and entry.object_id == product.pk
        and product.status == Product.Status.REMOVED
        and _at_or_after(entry, product.removed_at)
    )


def _restricted(shop, entry):
    return (
        entry.action == AuditLog.Action.SELLING_RESTRICTED
        and entry.object_type == "business_profile"
        and entry.object_id == shop.pk
        and shop.restricted_at is not None
        and _at_or_after(entry, shop.restricted_at)
    )


def _owner(owner, entry):
    change = entry.changes.get("status") if isinstance(entry.changes, dict) else None
    if entry.action not in ACCOUNT_AUDITS or entry.target_id != owner.pk:
        return False
    if not (isinstance(change, list) and len(change) == 2 and change[1] in SANCTIONS):
        return False  # an update that did not change the status to a sanction is not a sanction
    stamp = owner.deleted_at if change[1] == "deleted" else owner.suspended_at
    return owner.status == change[1] and _at_or_after(entry, stamp)


def _owner_of(report):
    if report.product_id:
        return User.objects.get(pk=Product.objects.values_list("profile__user_id", flat=True).get(pk=report.product_id))
    return User.objects.get(pk=BusinessProfile.objects.values_list("user_id", flat=True).get(pk=report.shop_id))


def check(report, action, entry_id):
    """The audit entry named by `entry_id` when it shows `action` on the report's target now, else `EvidenceInvalid`.
    Call it with the locks of the sequence held and the target rows read after them."""
    entry = AuditLog.objects.filter(pk=entry_id).first()
    if entry is None:
        raise EvidenceInvalid()
    if action == HIDE_REVIEW and report.review_id:
        ok = _hide(Review.objects.get(pk=report.review_id), entry)
    elif action == REMOVE_PRODUCT and report.product_id:
        ok = _removed(Product.objects.get(pk=report.product_id), entry)
    elif action == RESTRICT_SHOP and report.shop_id:
        ok = _restricted(BusinessProfile.objects.get(pk=report.shop_id), entry)
    elif action == SANCTION_OWNER and (report.product_id or report.shop_id):
        ok = _owner(_owner_of(report), entry)
    else:
        ok = False
    if not ok:
        raise EvidenceInvalid()
    return entry


def candidates(report):
    """[(action code, audit entry)] that `check` would accept now, newest first. Advisory: read without locks."""
    out = []
    if report.review_id:
        review = Review.objects.get(pk=report.review_id)
        for entry in _entries("review", review.pk, AuditLog.Action.REVIEW_HIDDEN):
            if _hide(review, entry):
                out.append((HIDE_REVIEW, entry))
    if report.product_id:
        product = Product.objects.get(pk=report.product_id)
        for entry in _entries("product", product.pk, AuditLog.Action.PRODUCT_REMOVED):
            if _removed(product, entry):
                out.append((REMOVE_PRODUCT, entry))
    if report.shop_id:
        shop = BusinessProfile.objects.get(pk=report.shop_id)
        for entry in _entries("business_profile", shop.pk, AuditLog.Action.SELLING_RESTRICTED):
            if _restricted(shop, entry):
                out.append((RESTRICT_SHOP, entry))
    if report.product_id or report.shop_id:
        owner = _owner_of(report)
        for entry in AuditLog.objects.filter(target=owner, action__in=ACCOUNT_AUDITS).order_by("-created_at", "-id")[:20]:
            if _owner(owner, entry):
                out.append((SANCTION_OWNER, entry))
    return out


def _entries(object_type, object_id, action):
    return AuditLog.objects.filter(object_type=object_type, object_id=object_id, action=action).order_by("-created_at", "-id")[:20]
