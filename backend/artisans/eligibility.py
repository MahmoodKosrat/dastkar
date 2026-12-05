"""Who may publish products (used by the product phase; nothing publishes yet)."""

from dataclasses import dataclass, field

from catalog.models import Subcategory

from .models import ApprovedSpecialty, BusinessProfile


def usable_subcategories():
    """Subcategories guests can see: active, not archived, in an active category."""
    return Subcategory.objects.filter(
        is_active=True,
        archived_at=None,
        category__is_active=True,
        category__archived_at=None,
    ).select_related("category")


def specialty_available(approved):
    sub, cat = approved.subcategory, approved.subcategory.category
    return sub.is_active and not sub.archived_at and cat.is_active and not cat.archived_at


@dataclass
class Eligibility:
    eligible: bool
    reasons: list = field(default_factory=list)  # codes; empty when eligible


def publishing_eligibility(user, subcategory=None, specialties=None):
    """Can `user` publish (in `subcategory`, or anywhere if None)? Checks the active
    account, the Artisan role, an approved business profile, an approved specialty
    whose subcategory and category are both active, and no selling restriction.
    `specialties` may pass the profile's already loaded `ApprovedSpecialty` rows (with
    `subcategory__category` loaded) so a list of shops needs no query per row; the rules are the same."""
    reasons = []
    if not user.is_active:
        reasons.append("inactive_account")
    if not user.is_artisan or user.is_staff:
        reasons.append("not_artisan")
    try:
        profile = user.business_profile
    except BusinessProfile.DoesNotExist:
        profile = None
    if profile is None:
        reasons.append("no_business_profile")
    else:
        if profile.restricted_at:
            reasons.append("selling_restricted")
        if specialties is not None and subcategory is None:
            rows = list(specialties)
        else:
            rows = ApprovedSpecialty.objects.filter(profile=profile).select_related(
                "subcategory__category"
            )
        if subcategory is not None:
            rows = rows.filter(subcategory=subcategory)
            if not rows.exists():
                reasons.append("specialty_not_approved")
        if not any(specialty_available(r) for r in rows):
            if "specialty_not_approved" not in reasons:
                reasons.append("specialty_unavailable" if subcategory else "no_available_specialty")
    return Eligibility(not reasons, reasons)
