from rest_framework import serializers

from accounts.models import User
from accounts.serializers import PhoneNumberField, StrictSerializer

from . import services
from .eligibility import publishing_eligibility, specialty_available
from .models import PHONE_CONSENT_VERSION, TERMS_VERSION, Application, BusinessProfile

SOCIAL_KEYS = ("instagram", "facebook", "tiktok", "website")


def text(max_length):
    return serializers.CharField(max_length=max_length, required=False, allow_blank=True)


class DraftSerializer(StrictSerializer):
    """What an applicant may write. Status, review fields and slug are not here."""

    business_name = text(150)
    description = text(2000)
    years_experience = serializers.IntegerField(min_value=0, max_value=80, required=False, allow_null=True)
    social_links = serializers.DictField(child=serializers.URLField(max_length=200), required=False)
    operates_from = serializers.ChoiceField(choices=Application.Place.choices, required=False)
    city = text(100)
    district = text(100)
    address_detail = text(255)
    public_phone = PhoneNumberField(
        validators=User._meta.get_field("phone_number").validators, required=False, allow_blank=True
    )
    offers_delivery = serializers.BooleanField(required=False)
    offers_pickup = serializers.BooleanField(required=False)
    accepts_custom_orders = serializers.BooleanField(required=False)
    accept_terms = serializers.BooleanField(required=False)
    accept_public_phone = serializers.BooleanField(required=False)
    specialties = serializers.ListField(child=serializers.IntegerField(), required=False, max_length=60)

    def validate_social_links(self, value):
        unknown = set(value) - set(SOCIAL_KEYS)
        if unknown:
            raise serializers.ValidationError("Unknown link type.", code="unknown_key")
        return value

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Send at least one field to change.")
        return attrs


class DecisionSerializer(StrictSerializer):
    subcategory = serializers.IntegerField()
    approved = serializers.BooleanField()
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)


class ApproveSerializer(StrictSerializer):
    specialties = DecisionSerializer(many=True)
    message = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")
    note = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")


class ReviewSerializer(StrictSerializer):
    message = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")
    note = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")


class NoteSerializer(StrictSerializer):
    note = serializers.CharField(max_length=2000)


class SpecialtyIdsSerializer(StrictSerializer):
    subcategories = serializers.ListField(child=serializers.IntegerField(), min_length=1, max_length=60)


class StartSerializer(StrictSerializer):
    copy_from = serializers.IntegerField(required=False)


class RestrictionSerializer(StrictSerializer):
    reason = serializers.CharField(max_length=500)


class PortfolioToggleSerializer(StrictSerializer):
    is_public = serializers.BooleanField()


# --- Output: plain functions, so applicant and reviewer views share one shape ---------


def _names(obj):
    return {"en": obj.name_en, "ckb": obj.name_ckb, "ar": obj.name_ar}


def specialty_data(sub, **extra):
    return {
        "subcategory": sub.pk,
        "category": sub.category_id,
        "names": _names(sub),
        "category_names": _names(sub.category),
        "available": specialty_available_sub(sub),
        **extra,
    }


def specialty_available_sub(sub):
    return sub.is_active and not sub.archived_at and sub.category.is_active and not sub.category.archived_at


def image_url(request, app, kind, pk=None):
    path = f"/api/artisans/applications/{app.pk}/{kind}/" + (f"{pk}/" if pk else "")
    return request.build_absolute_uri(path)


def application_data(app, request, reviewer=False):
    """The application as its owner sees it; reviewers also get contact data and notes."""
    data = {
        "id": app.pk,
        "status": app.status,
        "slug": app.slug,
        "business_name": app.business_name,
        "description": app.description,
        "years_experience": app.years_experience,
        "social_links": app.social_links,
        "operates_from": app.operates_from,
        "city": app.city,
        "district": app.district,
        "address_detail": app.address_detail,
        "public_phone": app.public_phone,
        "offers_delivery": app.offers_delivery,
        "offers_pickup": app.offers_pickup,
        "accepts_custom_orders": app.accepts_custom_orders,
        "public_phone_consent": bool(app.public_phone_consent_at),
        "public_phone_consent_version": app.public_phone_consent_version,
        "public_phone_consent_at": app.public_phone_consent_at,
        "terms_accepted": bool(app.terms_accepted_at),
        "terms_version": app.terms_version,
        "terms_accepted_at": app.terms_accepted_at,
        "logo": image_url(request, app, "logo") if app.logo else None,
        "cover": image_url(request, app, "cover") if app.cover else None,
        "portfolio": [
            {"id": p.pk, "is_public": p.is_public, "url": image_url(request, app, "portfolio", p.pk)}
            for p in app.portfolio.all()
        ],
        "specialties": [
            specialty_data(r.subcategory, decision=r.decision, reason=r.reason, label=r.label)
            for r in app.specialties.select_related("subcategory__category")
        ],
        "applicant_message": app.applicant_message,
        "submitted_at": app.submitted_at,
        "decided_at": app.decided_at,
        "created_at": app.created_at,
        "updated_at": app.updated_at,
        "editable": app.status in Application.EDITABLE,
        "can_withdraw": app.status in Application.OPEN,
        "history": [
            {
                "id": h.pk, "action": h.action, "from_status": h.from_status, "to_status": h.to_status,
                "message": h.message, "created_at": h.created_at,
                **({"actor": h.actor.email, "internal_note": h.internal_note} if reviewer else {}),
            }
            for h in app.history.select_related("actor")
            if reviewer or h.action != "note"
        ],  # fmt: skip
    }
    if reviewer:
        user = app.user
        data["applicant"] = {
            "id": user.pk, "full_name": user.full_name, "email": user.email,
            "phone_number": user.phone_number, "is_artisan": user.is_artisan,
            "is_active": user.is_active,
        }  # fmt: skip
        data["reviewed_by"] = app.reviewed_by.email if app.reviewed_by else None
        profile = BusinessProfile.objects.filter(user=user).first()
        data["profile_id"] = profile.pk if profile and app.status == "approved" else None
    return data


def restriction_data(profile):
    """Reviewer view: eligibility, current restriction and its history."""
    return {
        **profile_data(profile),
        "restricted_at": profile.restricted_at,
        "account_active": profile.user.is_active,
        "history": [
            {
                "id": e.pk, "restricted": e.action == "selling_restricted",
                "reason": (e.changes or {}).get("reason", ""),
                "actor": e.actor.email if e.actor else None, "created_at": e.created_at,
            }
            for e in services.restriction_history(profile)
        ],
    }  # fmt: skip


def profile_data(profile):
    result = publishing_eligibility(profile.user)
    rows = profile.specialties.select_related("subcategory__category")
    return {
        "id": profile.pk,
        "slug": profile.slug,
        "business_name": profile.business_name,
        "restricted": bool(profile.restricted_at),
        "restriction_reason": profile.restriction_reason,
        "approved_at": profile.approved_at,
        "eligible_to_publish": result.eligible,
        "ineligible_reasons": result.reasons,
        "specialties": [
            specialty_data(r.subcategory, approved_at=r.approved_at, available=specialty_available(r))
            for r in rows
        ],
    }


def request_data(req, reviewer=False):
    data = {
        "id": req.pk,
        "status": req.status,
        "reason": req.reason,
        "requested_at": req.requested_at,
        "decided_at": req.decided_at,
        **specialty_data(req.subcategory, label=req.label),
    }
    if reviewer:
        data["business_name"] = req.profile.business_name
        data["applicant"] = {"id": req.profile.user_id, "full_name": req.profile.user.full_name, "email": req.profile.user.email}
        data["internal_note"] = req.internal_note
    return data


TERMS = {"terms_version": TERMS_VERSION, "public_phone_consent_version": PHONE_CONSENT_VERSION}
