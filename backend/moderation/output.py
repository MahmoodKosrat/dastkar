"""What the report and moderation endpoints return: explicit allowlists, one per audience, nothing serialised by a field
list.

The reporter's `My reports` summary holds the reference, the target's type and public identifier, the label copied at
filing, the reason, the filing time, a coarse status (`open`, `closed`, `withdrawn`) and whether it can be withdrawn.
It never says whether an administrative closure was a dismissal or an action, who closed it, why, what was done, an
audit reference, the private snapshot, another report, or whether the target is still public. The Super Admin's
payloads carry the people and the private evidence they need to judge, and are built only behind `IsSuperAdmin`."""

from accounts.audit_safe import safe_changes
from reviews.output import state_of

from .models import ACTION_TAKEN, DISMISSED, OPEN, PRODUCT, SHOP, WITHDRAWN

COARSE = {OPEN: "open", WITHDRAWN: "withdrawn", DISMISSED: "closed", ACTION_TAKEN: "closed"}


def target(report):
    """The public identifier the reporter used, as filed."""
    kind = report.target_type
    if kind == PRODUCT:
        return {"type": kind, "id": int(report.target_key)}
    return {"type": kind, "slug": report.target_key} if kind == SHOP else {"type": kind, "ref": report.target_key}


def mine(report):
    return {
        "ref": report.ref, "target": target(report), "label": report.label, "reason": report.reason,
        "created_at": report.created_at, "status": COARSE[report.status], "can_withdraw": report.status == OPEN,
    }  # fmt: skip


def person(user):
    return None if user is None else {"id": user.pk, "full_name": user.full_name}


def admin_row(report):
    """A queue line. `reporter` and `resolver` must be loaded with the rows (select_related)."""
    return {
        "id": report.pk, "ref": report.ref, "status": report.status, "target": target(report), "label": report.label,
        "reason": report.reason, "reporter": person(report.reporter), "created_at": report.created_at,
        "closed_at": report.closed_at, "action": report.action,
    }  # fmt: skip


def current_target(report):
    """The reported object as it is now, for the Super Admin only."""
    if report.product_id:
        p = report.product
        return {"type": PRODUCT, "id": p.pk, "title": p.title, "status": p.status, "shop": p.profile_id}
    if report.shop_id:
        s = report.shop
        return {"type": SHOP, "id": s.pk, "slug": s.slug, "business_name": s.business_name, "restricted": s.restricted_at is not None}
    r = report.review
    return {
        "type": "review", "id": r.pk, "ref": r.ref, "state": state_of(r), "version": r.version, "rating": r.rating, "body": r.body,
        "product": {"id": r.product_id, "title": r.product.title}, "reviewer": person(r.customer),
    }  # fmt: skip


def admin_detail(report, other_open):
    """`other_open`: how many other reports on the same target are open (an administrator's context, never a reporter's)."""
    data = admin_row(report)
    data.update({
        "details": report.details, "target_now": current_target(report), "other_open_reports": other_open,
        "snapshot": None if not report.review_id else {
            "rating": report.snapshot_rating, "body": report.snapshot_body, "review_version": report.snapshot_version,
        },
        "resolver": person(report.resolver), "resolution_note": report.resolution_note,
        "evidence": None if report.evidence_id is None else evidence_item(report.action, report.evidence),
    })  # fmt: skip
    return data


def evidence_item(action, entry):
    return {
        "id": entry.pk, "action": action, "audit_action": entry.action, "created_at": entry.created_at,
        "changes": safe_changes(entry.changes),
    }  # fmt: skip


def admin_review(review, open_reports):
    """A review as the Super Admin sees it: the reviewer, the text, the moderation state and the version a hide or a
    restore must send."""
    return {
        "id": review.pk, "ref": review.ref, "product": {"id": review.product_id, "title": review.product.title},
        "reviewer": person(review.customer), "rating": review.rating, "body": review.body, "state": state_of(review),
        "created_at": review.created_at, "edited": review.edited_at is not None, "withdrawn": review.withdrawn_at is not None,
        "hidden_reason": review.hidden_reason, "hidden_at": review.hidden_at, "hidden_by": person(review.hidden_by),
        "version": review.version, "open_reports": open_reports,
    }  # fmt: skip
