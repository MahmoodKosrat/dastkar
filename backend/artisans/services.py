"""Every change to applications, profiles and specialties: locks, validates, saves, writes
the history and the audit entry in one transaction."""

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.text import slugify
from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail, PermissionDenied

from accounts import services as account_services
from accounts.models import AuditLog, User

from .eligibility import usable_subcategories
from .models import (
    PHONE_CONSENT_VERSION,
    TERMS_VERSION,
    Application,
    ApplicationReview,
    ApplicationSpecialty,
    ApprovedSpecialty,
    BusinessProfile,
    Notification,
    SpecialtyRequest,
)

S = Application.Status


def fail(field, code, message):
    raise serializers.ValidationError({field: [ErrorDetail(message, code=code)]})


def label_of(sub):
    return f"{sub.category.name_en} / {sub.name_en}"


def _history(app, actor, action, before, after, message="", note=""):
    ApplicationReview.objects.create(
        application=app, actor=actor, action=action, from_status=before,
        to_status=after, message=message, internal_note=note,
    )  # fmt: skip


def _notify(user, kind, message=""):
    Notification.objects.create(user=user, kind=kind, message=message[:500])


def _audit(actor, applicant, action, object_type, object_id, changes):
    AuditLog.objects.create(
        actor=actor, target=applicant, action=action, object_type=object_type,
        object_id=object_id, changes=changes,
    )  # fmt: skip


def _move(app, to):
    if to not in Application.TRANSITIONS[app.status]:
        fail("non_field_errors", "invalid_transition", "This change is not allowed now.")
    before, app.status = app.status, to
    return before


def _locked(pk, **filters):
    return get_object_or_404(Application.objects.select_for_update(), pk=pk, **filters)


def _chosen(ids):
    """Subcategories by id; each must be visible to guests right now."""
    ids = list(dict.fromkeys(ids))
    found = {s.pk: s for s in usable_subcategories().filter(pk__in=ids)}
    missing = [i for i in ids if i not in found]
    if missing:
        fail("specialties", "unavailable_specialty", "A chosen specialty is not available.")
    return [found[i] for i in ids]


# --- Applicant ------------------------------------------------------------------


def current_application(user):
    return Application.objects.filter(user=user, status__in=Application.OPEN).first()


REUSED = [
    "business_name", "description", "years_experience", "social_links", "operates_from", "city",
    "district", "address_detail", "public_phone", "offers_delivery", "offers_pickup", "accepts_custom_orders",
]  # Never copied: status, decisions, consents (new terms must be accepted again), pictures.


def start_application(user, copy_from=None):
    """The open application, or a new draft. Returns (application, created).
    `copy_from` is the id of one of the user's earlier applications whose business
    details (not its decisions or consents) pre-fill the new draft."""
    if BusinessProfile.objects.filter(user=user).exists():
        fail("non_field_errors", "already_approved", "This account is already approved.")
    existing = current_application(user)
    if existing:
        return existing, False
    old = None
    if copy_from is not None:
        old = Application.objects.filter(user=user, pk=copy_from).exclude(status=S.DRAFT).first()
        if old is None:
            raise serializers.ValidationError({"copy_from": [ErrorDetail("Not found.", code="not_found")]})
    try:
        with transaction.atomic():
            app = Application(user=user, **({f: getattr(old, f) for f in REUSED} if old else {}))
            if app.business_name:
                _reserve_slug(app)
            app.save()
            if old:
                usable = usable_subcategories().filter(pk__in=old.specialties.values_list("subcategory_id", flat=True))
                ApplicationSpecialty.objects.bulk_create(
                    ApplicationSpecialty(application=app, subcategory=sub, label=label_of(sub)) for sub in usable
                )  # fmt: skip
            return app, True
    except IntegrityError:  # a parallel request created it first
        return current_application(user), False


def _reserve_slug(app):
    base = slugify(app.business_name)[:50] or "artisan"
    taken = set(Application.objects.exclude(pk=app.pk).values_list("slug", flat=True))
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    app.slug = slug


@transaction.atomic
def save_draft(app_id, user, data):
    app = _locked(app_id, user=user)
    if app.status not in Application.EDITABLE:
        fail("non_field_errors", "not_editable", "This application cannot be changed now.")
    data = dict(data)
    specialties = data.pop("specialties", None)
    now = timezone.now()
    for flag, version_field, at_field, version in (
        ("accept_terms", "terms_version", "terms_accepted_at", TERMS_VERSION),
        ("accept_public_phone", "public_phone_consent_version", "public_phone_consent_at", PHONE_CONSENT_VERSION),
    ):
        if flag in data:
            on = data.pop(flag)
            setattr(app, version_field, version if on else "")
            setattr(app, at_field, (getattr(app, at_field) or now) if on else None)
    for name, value in data.items():
        setattr(app, name, value)
    if app.business_name and not app.slug:
        _reserve_slug(app)
    if specialties is not None:
        chosen = _chosen(specialties)
        keep = {s.pk for s in chosen}
        app.specialties.exclude(subcategory_id__in=keep).delete()
        have = set(app.specialties.values_list("subcategory_id", flat=True))
        ApplicationSpecialty.objects.bulk_create(
            ApplicationSpecialty(application=app, subcategory=s, label=label_of(s))
            for s in chosen if s.pk not in have
        )  # fmt: skip
    try:
        app.save()
    except IntegrityError:
        fail("non_field_errors", "conflict", "These details clash with another record.")
    return app


REQUIRED = ["business_name", "description", "operates_from", "city", "district", "public_phone"]


def _check_complete(app):
    errors = {
        name: [ErrorDetail("This field is required.", code="required")]
        for name in REQUIRED
        if not getattr(app, name)
    }
    if not app.public_phone_consent_at:
        errors["accept_public_phone"] = [ErrorDetail("Consent is required.", code="required")]
    if not app.terms_accepted_at:
        errors["accept_terms"] = [ErrorDetail("Accepting the terms is required.", code="required")]
    ids = list(app.specialties.values_list("subcategory_id", flat=True))
    if not ids:
        errors["specialties"] = [ErrorDetail("Choose at least one specialty.", code="required")]
    elif usable_subcategories().filter(pk__in=ids).count() != len(ids):
        errors["specialties"] = [ErrorDetail("A chosen specialty is not available.", code="unavailable_specialty")]
    if errors:
        raise serializers.ValidationError(errors)


@transaction.atomic
def submit(app_id, user):
    app = _locked(app_id, user=user)
    if app.status not in Application.EDITABLE:
        fail("non_field_errors", "invalid_transition", "This change is not allowed now.")
    _check_complete(app)
    again = app.status == S.CHANGES_REQUESTED
    before = _move(app, S.PENDING)
    app.submitted_at = timezone.now()
    app.save(update_fields=["status", "submitted_at", "updated_at"])
    _history(app, user, "resubmitted" if again else "submitted", before, S.PENDING)
    return app


@transaction.atomic
def withdraw(app_id, user):
    app = _locked(app_id, user=user)
    before = _move(app, S.WITHDRAWN)
    app.save(update_fields=["status", "updated_at"])
    _history(app, user, "withdrawn", before, S.WITHDRAWN)
    return app


# --- Reviewers --------------------------------------------------------------------


def _reviewable(pk, actor):
    app = _locked(pk)
    if app.user_id == actor.pk:
        raise PermissionDenied("You cannot review your own application.")
    if app.status != S.PENDING:
        fail("non_field_errors", "invalid_transition", "This change is not allowed now.")
    return app


def _decide(app, actor, to, message):
    before = _move(app, to)
    app.decided_at, app.reviewed_by, app.applicant_message = timezone.now(), actor, message
    app.save(update_fields=["status", "decided_at", "reviewed_by", "applicant_message", "updated_at"])
    return before


@transaction.atomic
def approve(actor, pk, decisions, message="", note=""):
    """`decisions`: [{"subcategory": id, "approved": bool, "reason": str}] covering every
    requested specialty. At least one must be approved and currently active."""
    app = _reviewable(pk, actor)
    applicant = User.objects.select_for_update().get(pk=app.user_id)
    if not applicant.is_active or applicant.is_staff:
        fail("non_field_errors", "applicant_unavailable", "This account cannot be approved.")
    if BusinessProfile.objects.filter(user=applicant).exists():
        fail("non_field_errors", "already_approved", "This account is already approved.")
    rows = {r.subcategory_id: r for r in app.specialties.select_related("subcategory__category")}
    given = {d["subcategory"]: d for d in decisions}
    if set(given) != set(rows) or len(given) != len(decisions):
        fail("specialties", "decision_mismatch", "Decide every requested specialty once.")
    live = {s.pk for s in usable_subcategories().filter(pk__in=rows)}
    approved = []
    for sub_id, decision in given.items():
        row = rows[sub_id]
        if decision["approved"]:
            if sub_id not in live:
                fail("specialties", "unavailable_specialty", "A chosen specialty is not available.")
            approved.append(row)
        row.decision = "approved" if decision["approved"] else "rejected"
        row.reason = "" if decision["approved"] else decision.get("reason", "")
        row.save(update_fields=["decision", "reason"])
    if not approved:
        fail("specialties", "none_approved", "Approve at least one specialty.")
    profile = BusinessProfile.objects.create(
        user=applicant, application=app, slug=app.slug, business_name=app.business_name,
        description=app.description, years_experience=app.years_experience,
        social_links=app.social_links, operates_from=app.operates_from, city=app.city,
        district=app.district, address_detail=app.address_detail, public_phone=app.public_phone,
        public_phone_consent_version=app.public_phone_consent_version,
        public_phone_consent_at=app.public_phone_consent_at, offers_delivery=app.offers_delivery,
        offers_pickup=app.offers_pickup, accepts_custom_orders=app.accepts_custom_orders,
        approved_at=timezone.now(),
    )  # fmt: skip
    ApprovedSpecialty.objects.bulk_create(
        ApprovedSpecialty(profile=profile, subcategory=r.subcategory, approved_by=actor, source="application")
        for r in approved
    )  # fmt: skip
    was_artisan = applicant.is_artisan
    if not was_artisan:  # through the account service: lock, audit, validation
        account_services.change_account(
            actor, applicant.pk, AuditLog.Action.ACCOUNT_UPDATED, {"is_artisan": True}
        )
    before = _decide(app, actor, S.APPROVED, message)
    _history(app, actor, "approved", before, S.APPROVED, message, note)
    _audit(actor, applicant, AuditLog.Action.APPLICATION_APPROVED, "application", app.pk, {
        "status": [before, S.APPROVED],
        "specialties": [[], [r.subcategory_id for r in approved]],
        "is_artisan": [was_artisan, True],
    })  # fmt: skip
    _notify(applicant, "application_approved", message)
    return app


def _negative(actor, pk, to, action, kind, message, note):
    if not message.strip():
        fail("message", "required", "Give the applicant a reason.")
    app = _reviewable(pk, actor)
    before = _decide(app, actor, to, message)
    _history(app, actor, action, before, to, message, note)
    _audit(actor, app.user, kind, "application", app.pk, {"status": [before, to]})
    _notify(app.user, f"application_{action}", message)
    return app


@transaction.atomic
def reject(actor, pk, message, note=""):
    return _negative(actor, pk, S.REJECTED, "rejected", AuditLog.Action.APPLICATION_REJECTED, message, note)


@transaction.atomic
def request_changes(actor, pk, message, note=""):
    return _negative(
        actor, pk, S.CHANGES_REQUESTED, "changes_requested",
        AuditLog.Action.APPLICATION_CHANGES_REQUESTED, message, note,
    )  # fmt: skip


@transaction.atomic
def add_note(actor, pk, note):
    app = _locked(pk)
    if app.submitted_at is None:
        raise PermissionDenied()
    _history(app, actor, "note", app.status, app.status, note=note)
    return app


# --- Specialty requests -------------------------------------------------------------


def _profile_for_requests(user):
    profile = BusinessProfile.objects.select_for_update().filter(user=user).first()
    if profile is None or not user.is_artisan:
        fail("non_field_errors", "not_an_artisan", "Only approved Artisans can ask for specialties.")
    if profile.restricted_at:
        fail("non_field_errors", "selling_restricted", "Selling is restricted for this account.")
    return profile


@transaction.atomic
def request_specialties(user, ids):
    profile = _profile_for_requests(user)
    chosen = _chosen(ids)
    have = set(profile.specialties.values_list("subcategory_id", flat=True))
    pending = set(profile.requests.filter(status="pending").values_list("subcategory_id", flat=True))
    for sub in chosen:
        if sub.pk in have:
            fail("specialties", "already_approved", "You already have this specialty.")
        if sub.pk in pending:
            fail("specialties", "duplicate_request", "This request is already waiting.")
    return [SpecialtyRequest.objects.create(profile=profile, subcategory=s, label=label_of(s)) for s in chosen]


@transaction.atomic
def decide_request(actor, pk, approve_it, message="", note=""):
    req = get_object_or_404(SpecialtyRequest.objects.select_for_update(), pk=pk)
    applicant = req.profile.user
    if applicant.pk == actor.pk:
        raise PermissionDenied("You cannot review your own request.")
    if req.status != "pending":
        fail("non_field_errors", "invalid_transition", "This change is not allowed now.")
    if not approve_it and not message.strip():
        fail("message", "required", "Give the applicant a reason.")
    if approve_it:
        if not applicant.is_active or not applicant.is_artisan or req.profile.restricted_at:
            fail("non_field_errors", "applicant_unavailable", "This account cannot be approved.")
        if not usable_subcategories().filter(pk=req.subcategory_id).exists():
            fail("non_field_errors", "unavailable_specialty", "This specialty is not available.")
        ApprovedSpecialty.objects.get_or_create(
            profile=req.profile, subcategory=req.subcategory,
            defaults={"approved_by": actor, "source": "request"},
        )  # fmt: skip
    req.status = "approved" if approve_it else "rejected"
    req.reason, req.internal_note = (message, note)
    req.decided_at, req.decided_by = timezone.now(), actor
    req.save()
    _audit(
        actor, applicant,
        AuditLog.Action.SPECIALTY_REQUEST_APPROVED if approve_it else AuditLog.Action.SPECIALTY_REQUEST_REJECTED,
        "specialty_request", req.pk, {"subcategory": req.subcategory_id, "status": ["pending", req.status]},
    )  # fmt: skip
    _notify(applicant, f"specialty_{req.status}", message)
    return req


@transaction.atomic
def set_restriction(actor, profile_id, reason):
    """An empty `reason` lifts the restriction."""
    profile = get_object_or_404(BusinessProfile.objects.select_for_update(), pk=profile_id)
    restricting = bool(reason.strip())
    if restricting == bool(profile.restricted_at):
        fail("non_field_errors", "invalid_transition", "This change is not allowed now.")
    if profile.user_id == actor.pk:
        raise PermissionDenied("You cannot change your own selling status.")
    profile.restricted_at = timezone.now() if restricting else None
    profile.restriction_reason = reason.strip()
    profile.save()
    # Only the flag changes: the account, the Customer functions and the specialties stay.
    # Restoring does not make anyone eligible; publishing_eligibility still decides.
    _audit(
        actor, profile.user,
        AuditLog.Action.SELLING_RESTRICTED if restricting else AuditLog.Action.SELLING_RESTORED,
        "business_profile", profile.pk,
        {"restricted": [not restricting, restricting], **({"reason": reason.strip()} if restricting else {})},
    )  # fmt: skip
    _notify(profile.user, "selling_restricted" if restricting else "selling_restored", reason.strip())
    return profile


def restriction_history(profile):
    return AuditLog.objects.filter(
        object_type="business_profile", object_id=profile.pk,
        action__in=[AuditLog.Action.SELLING_RESTRICTED, AuditLog.Action.SELLING_RESTORED],
    ).select_related("actor").order_by("-created_at", "-id")  # fmt: skip
