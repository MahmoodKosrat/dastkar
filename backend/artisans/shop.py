"""The Artisan's shop: what is public, availability, working hours, and every change to it.

A shop is the approved `BusinessProfile` plus its public pictures. Nothing here touches
approval, specialties, the role or a selling restriction. See docs/artisans.md.
"""

import io
from datetime import time
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction
from django.db.models import Exists, OuterRef, Prefetch, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from PIL import Image
from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail, PermissionDenied, Throttled

from accounts.serializers import PhoneNumberField, StrictSerializer
from accounts.models import User
from dastkar.images import clean_image, reject

from .eligibility import publishing_eligibility, specialty_available
from .models import PHONE_CONSENT_VERSION, ApprovedSpecialty, BusinessProfile, ShopImage
from .serializers import SOCIAL_KEYS, text

BAGHDAD = ZoneInfo("Asia/Baghdad")  # the initial business timezone
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
POLICY_KEYS = ("preparation", "custom", "cancellation", "returns", "delivery")
MAX_INTERVALS = 3
LARGE_PUBLISH_LOCK = "dastkar:large-publish"  # a PostgreSQL advisory lock, so it holds across server processes


def fail(field, code, message):
    raise serializers.ValidationError({field: [ErrorDetail(message, code=code)]})


# --- Who is public --------------------------------------------------------------------


def with_specialties(rows):
    """Loads the approved specialties of every shop in `rows` in one extra query (see `public_list_item`)."""
    return rows.prefetch_related(
        Prefetch("specialties", queryset=ApprovedSpecialty.objects.select_related("subcategory__category"), to_attr="loaded_specialties")
    )


def public_profiles():
    """Shops guests may see: an active, non-staff Artisan with no selling restriction
    and at least one approved specialty that is available now. Closed and vacation
    shops stay visible (with their message); restricted, suspended and deleted ones,
    and accounts that lost the role, do not."""
    usable = ApprovedSpecialty.objects.filter(
        profile=OuterRef("pk"),
        subcategory__is_active=True, subcategory__archived_at=None,
        subcategory__category__is_active=True, subcategory__category__archived_at=None,
    )  # fmt: skip
    return (
        BusinessProfile.objects.filter(
            user__is_active=True, user__is_artisan=True, user__is_staff=False, restricted_at=None
        )
        .filter(Exists(usable))
        .select_related("user")
    )


# --- Availability ---------------------------------------------------------------------


def _local(now=None):
    return (now or timezone.now()).astimezone(BAGHDAD)


def shop_state(profile, now=None):
    """The one availability answer. `state` is restricted, vacation, temporarily_closed or
    open; scheduled working hours are separate (`within_hours`, None when unknown or by
    arrangement) and never change the state. Safe to reuse for ordering later."""
    local = _local(now)
    today = local.date()
    state, message = "open", ""
    if profile.restricted_at:
        state = "restricted"
    elif profile.availability == "vacation" and (
        (profile.vacation_start is None or profile.vacation_start <= today)
        and (profile.vacation_end is None or today <= profile.vacation_end)
    ):
        state, message = "vacation", profile.availability_message
    elif profile.availability == "closed":
        state, message = "temporarily_closed", profile.availability_message
    within = None
    intervals = (profile.working_hours or {}).get(DAYS[local.weekday()])
    if not profile.by_arrangement and profile.working_hours:
        now_t = local.strftime("%H:%M")
        within = any(a <= now_t < b for a, b in (intervals or []))
    return {
        "state": state, "message": message, "within_hours": within,
        "accepting_orders": state == "open",
        "vacation_scheduled": profile.availability == "vacation" and state == "open"
        and bool(profile.vacation_start and profile.vacation_start > today),
    }  # fmt: skip


def state_q(state, now=None):
    """The database form of `shop_state(profile)["state"] == state`, so a list can filter and
    paginate in SQL. A restriction wins; a vacation counts only between its dates (inclusive,
    an open end means no limit); anything else that is not closed is open."""
    today = _local(now).date()
    restricted = Q(restricted_at__isnull=False)
    vacation = (
        Q(availability="vacation")
        & (Q(vacation_start__isnull=True) | Q(vacation_start__lte=today))
        & (Q(vacation_end__isnull=True) | Q(vacation_end__gte=today))
    )
    closed = Q(availability="closed")
    return {
        "restricted": restricted,
        "vacation": ~restricted & vacation,
        "temporarily_closed": ~restricted & ~vacation & closed,
        "open": ~restricted & ~vacation & ~closed,
    }[state]


def can_accept_orders(profile, now=None):
    """For the ordering phase: eligible to publish and open (not closed, away or restricted)."""
    return publishing_eligibility(profile.user).eligible and shop_state(profile, now)["accepting_orders"]


# --- Output ---------------------------------------------------------------------------


def _url(request, file):
    return request.build_absolute_uri(file.url) if file else None


def _names(obj):
    return {"en": obj.name_en, "ckb": obj.name_ckb, "ar": obj.name_ar}


def _specialties(profile, rows=None):
    """The available approved specialties; `rows` are the profile's loaded `ApprovedSpecialty`
    (with `subcategory__category`) when the caller already has them."""
    rows = profile.specialties.select_related("subcategory__category") if rows is None else rows
    return [
        {"subcategory": r.subcategory_id, "category": r.subcategory.category_id,
         "names": _names(r.subcategory), "category_names": _names(r.subcategory.category)}
        for r in rows
        if specialty_available(r)
    ]  # fmt: skip


def _images(profile, request, published_only=True):
    rows = profile.shop_images.all()
    if published_only:
        rows = rows.filter(is_published=True)
    return [
        {"id": i.pk, "url": _url(request, i.image), "caption": i.caption, "position": i.position,
         **({} if published_only else {"is_published": i.is_published})}
        for i in rows
    ]  # fmt: skip


def public_list_item(profile, request):
    subs = _specialties(profile, getattr(profile, "loaded_specialties", None))  # a list prefetches them: no query per shop
    return {
        "slug": profile.slug, "business_name": profile.business_name, "logo": _url(request, profile.logo),
        "city": profile.city, "district": profile.district,
        "state": shop_state(profile)["state"],
        "specialties": [{"subcategory": s["subcategory"], "names": s["names"]} for s in subs[:4]],
    }  # fmt: skip


def public_shop(profile, request):
    """Everything a guest may see. The personal email and phone, application records,
    notes, restriction details and (unless the Artisan chose otherwise) the exact
    address are not here."""
    show = profile.address_public
    return {
        "slug": profile.slug, "business_name": profile.business_name, "approved_artisan": True,
        "description": profile.description, "bio": profile.bio, "years_experience": profile.years_experience,
        "logo": _url(request, profile.logo), "cover": _url(request, profile.cover),
        "city": profile.city, "district": profile.district,
        "address": profile.address_detail if show else "",
        "operates_from": profile.operates_from, "public_phone": profile.public_phone,
        "social_links": profile.social_links, "specialties": _specialties(profile),
        "portfolio": _images(profile, request),
        "working_hours": profile.working_hours, "by_arrangement": profile.by_arrangement,
        "timezone": "Asia/Baghdad", "availability": shop_state(profile),
        "offers_delivery": profile.offers_delivery, "offers_pickup": profile.offers_pickup,
        "delivery_fee_iqd": profile.delivery_fee_iqd,
        "accepts_custom_orders": profile.accepts_custom_orders,
        "service_areas": profile.service_areas, "delivery_info": profile.delivery_info,
        "pickup_instructions": profile.pickup_instructions if show else "",
        "preparation_info": profile.preparation_info, "policies": profile.policies,
        "path": f"/shops/{profile.slug}",  # a shareable route; no deep link is configured
    }  # fmt: skip


def completeness(profile):
    checks = {
        "logo": bool(profile.logo), "cover": bool(profile.cover), "bio": bool(profile.bio.strip()),
        "hours": bool(profile.working_hours) or profile.by_arrangement,
        "portfolio": profile.shop_images.filter(is_published=True).exists(),
        "policies": any((profile.policies or {}).values()),
        "social": bool(profile.social_links),
    }
    return {"percent": round(100 * sum(checks.values()) / len(checks)), "missing": [k for k, v in checks.items() if not v]}


def owner_shop(profile, request):
    result = publishing_eligibility(profile.user)
    return {
        **public_shop(profile, request),
        "id": profile.pk,
        "address_detail": profile.address_detail, "address_public": profile.address_public,
        "pickup_instructions": profile.pickup_instructions, "address": profile.address_detail,
        "public_phone_consent_version": profile.public_phone_consent_version,
        "public_phone_consent_at": profile.public_phone_consent_at,
        "availability_setting": profile.availability, "vacation_start": profile.vacation_start,
        "vacation_end": profile.vacation_end, "availability_message": profile.availability_message,
        "portfolio": _images(profile, request, published_only=False),
        "restricted": bool(profile.restricted_at), "restriction_reason": profile.restriction_reason,
        "eligible_to_publish": result.eligible, "ineligible_reasons": result.reasons,
        "publicly_visible": public_profiles().filter(pk=profile.pk).exists(),
        "specialty_count": len(_specialties(profile)),
        "published_images": profile.shop_images.filter(is_published=True).count(),
        "completeness": completeness(profile),
        "portfolio_limit": settings.SHOP_PORTFOLIO_MAX_IMAGES,
        "application_pictures": _application_pictures(profile),
    }  # fmt: skip


def _application_pictures(profile):
    """Ids only (never paths): what the Artisan may choose to publish."""
    app = profile.application
    return {
        "logo": bool(app.logo), "cover": bool(app.cover),
        "portfolio": list(app.portfolio.values_list("id", flat=True)),
    }  # fmt: skip


# --- Input ----------------------------------------------------------------------------


class ShopSerializer(StrictSerializer):
    """What the owner may change. Approval, specialties, role, restriction and slug are
    not here, so sending them is refused."""

    business_name = serializers.CharField(max_length=150, required=False)
    description = serializers.CharField(max_length=2000, required=False)
    bio = text(1500)
    years_experience = serializers.IntegerField(min_value=0, max_value=80, required=False, allow_null=True)
    social_links = serializers.DictField(child=serializers.URLField(max_length=200), required=False)
    operates_from = serializers.ChoiceField(choices=("home", "commercial"), required=False)
    city = serializers.CharField(max_length=100, required=False)
    district = serializers.CharField(max_length=100, required=False)
    address_detail = text(255)
    address_public = serializers.BooleanField(required=False)
    confirm_address_public = serializers.BooleanField(required=False)
    public_phone = PhoneNumberField(validators=User._meta.get_field("phone_number").validators, required=False)
    accept_public_phone = serializers.BooleanField(required=False)
    offers_delivery = serializers.BooleanField(required=False)
    offers_pickup = serializers.BooleanField(required=False)
    delivery_fee_iqd = serializers.IntegerField(min_value=0, max_value=1_000_000, required=False)
    accepts_custom_orders = serializers.BooleanField(required=False)
    service_areas = serializers.ListField(child=serializers.CharField(max_length=60, allow_blank=True), required=False, max_length=20)
    delivery_info = text(500)
    pickup_instructions = text(500)
    preparation_info = text(300)
    policies = serializers.DictField(child=serializers.CharField(max_length=500, allow_blank=True), required=False)
    availability = serializers.ChoiceField(choices=("open", "closed", "vacation"), required=False)
    vacation_start = serializers.DateField(required=False, allow_null=True)
    vacation_end = serializers.DateField(required=False, allow_null=True)
    availability_message = text(300)
    working_hours = serializers.DictField(required=False)
    by_arrangement = serializers.BooleanField(required=False)

    def to_internal_value(self, data):
        if isinstance(data, dict) and isinstance(data.get("delivery_fee_iqd"), (bool, float)):  # whole dinars only
            raise serializers.ValidationError({"delivery_fee_iqd": [ErrorDetail("A whole number.", code="invalid")]})
        return super().to_internal_value(data)

    def validate_social_links(self, value):
        if set(value) - set(SOCIAL_KEYS):
            raise serializers.ValidationError("Unknown link type.", code="unknown_key")
        return value

    def validate_policies(self, value):
        if set(value) - set(POLICY_KEYS):
            raise serializers.ValidationError("Unknown policy.", code="unknown_key")
        return value

    def validate_service_areas(self, value):
        return [a.strip() for a in value if a.strip()]

    def validate_working_hours(self, value):
        return clean_hours(value)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Send at least one field to change.")
        return attrs


def _minutes(value):
    try:
        t = time.fromisoformat(value) if isinstance(value, str) and len(value) == 5 else None
    except ValueError:
        t = None
    if t is None:
        raise serializers.ValidationError("Use HH:MM.", code="invalid_time")
    return t.hour * 60 + t.minute


def clean_hours(value):
    """{"mon": [["09:00","13:00"],["16:00","20:00"]], ...}: known days, at most three
    intervals a day, each opening before it closes within the same day, none overlapping."""
    cleaned = {}
    for day, intervals in value.items():
        if day not in DAYS:
            raise serializers.ValidationError("Unknown day.", code="unknown_key")
        if not isinstance(intervals, list) or len(intervals) > MAX_INTERVALS:
            raise serializers.ValidationError("Too many intervals.", code="too_many_intervals")
        pairs = []
        for item in intervals:
            if not (isinstance(item, (list, tuple)) and len(item) == 2):
                raise serializers.ValidationError("Use [open, close].", code="invalid_time")
            a, b = _minutes(item[0]), _minutes(item[1])
            if a >= b:
                raise serializers.ValidationError("Opening must be before closing.", code="invalid_interval")
            pairs.append((a, b))
        pairs.sort()
        if any(pairs[i][1] > pairs[i + 1][0] for i in range(len(pairs) - 1)):
            raise serializers.ValidationError("Intervals overlap.", code="overlapping_intervals")
        if pairs:  # a closed day is simply absent
            cleaned[day] = [[f"{a // 60:02d}:{a % 60:02d}", f"{b // 60:02d}:{b % 60:02d}"] for a, b in pairs]
    return cleaned


# --- Changes --------------------------------------------------------------------------


def my_profile(user, lock=False):
    """The caller's own approved profile. A manually granted Artisan role without an
    approved profile gets nothing here."""
    if not (user.is_active and user.is_artisan and not user.is_staff):
        raise PermissionDenied()
    rows = BusinessProfile.objects.select_related("user", "application")
    profile = (rows.select_for_update(of=("self",)) if lock else rows).filter(user=user).first()
    if profile is None:
        raise PermissionDenied()
    return profile


@transaction.atomic
def update_shop(user, data):
    profile = my_profile(user, lock=True)
    data = dict(data)
    now = timezone.now()
    if "public_phone" in data and data["public_phone"] != profile.public_phone:
        if not data.pop("accept_public_phone", False):
            fail("accept_public_phone", "consent_required", "Accept that the new number is shown to customers.")
        profile.public_phone_consent_version, profile.public_phone_consent_at = PHONE_CONSENT_VERSION, now
    data.pop("accept_public_phone", None)
    confirm = data.pop("confirm_address_public", False)
    if "address_public" in data:
        if data["address_public"] and not profile.address_public:
            if not confirm:
                fail("confirm_address_public", "confirmation_required", "Confirm that the address will be public.")
            if not (data.get("address_detail", profile.address_detail)).strip():
                fail("address_detail", "required", "Enter the address first.")
            profile.address_public_at = now
        if not data["address_public"]:
            profile.address_public_at = None
    if data.get("address_detail") == "" and data.get("address_public", profile.address_public):
        fail("address_detail", "required", "Turn the public address off before clearing it.")
    for field in ("business_name", "description", "city", "district"):
        if field in data and not data[field].strip():
            fail(field, "required", "This field is required.")
    if "policies" in data:
        data["policies"] = {k: v.strip() for k, v in data["policies"].items() if v.strip()}
    if {"availability", "vacation_start", "vacation_end"} & set(data):
        start = data.get("vacation_start", profile.vacation_start)
        end = data.get("vacation_end", profile.vacation_end)
        if start and end and end < start:
            fail("vacation_end", "end_before_start", "The end date is before the start date.")
        mode = data.get("availability", profile.availability)
        if mode == "vacation" and end and end < _local(now).date():
            fail("vacation_end", "date_in_past", "The end date has passed.")
    for name, value in data.items():
        setattr(profile, name, value)
    profile.save()
    return profile


def _stored(content, file):
    file.save(content.name, content, save=False)


def _drop_later(file):
    if file:
        name, storage = file.name, file.storage
        transaction.on_commit(lambda: storage.delete(name))


@transaction.atomic
def set_picture(user, kind, content):
    """kind is logo or cover; `content` is already cleaned. Saves only that field."""
    profile = my_profile(user, lock=True)
    _drop_later(getattr(profile, kind))
    _stored(content, getattr(profile, kind))
    profile.save(update_fields=[kind, "updated_at"])
    return profile


@transaction.atomic
def remove_picture(user, kind):
    profile = my_profile(user, lock=True)
    _drop_later(getattr(profile, kind))
    setattr(profile, kind, "")
    profile.save(update_fields=[kind, "updated_at"])
    return profile


def _next_position(profile):
    last = profile.shop_images.order_by("-position").values_list("position", flat=True).first()
    return 0 if last is None else last + 1


def portfolio_room(profile):
    """Also asked before a picture is decoded, so that one the shop has no room for never is."""
    if profile.shop_images.count() >= settings.SHOP_PORTFOLIO_MAX_IMAGES:
        reject("too_many_images", "The portfolio is full.")


@transaction.atomic
def add_shop_image(user, content, caption=""):
    profile = my_profile(user, lock=True)
    portfolio_room(profile)
    item = ShopImage(profile=profile, caption=caption.strip()[:150], position=_next_position(profile))
    item.image.save(content.name, content, save=False)
    try:
        item.save()
    except Exception:
        item.image.storage.delete(item.image.name)  # no file without a row
        raise
    return profile


@transaction.atomic
def edit_shop_image(user, pk, data):
    profile = my_profile(user, lock=True)
    item = get_object_or_404(ShopImage, pk=pk, profile=profile)
    if "caption" in data:
        item.caption = data["caption"].strip()
    if "is_published" in data:
        item.is_published = data["is_published"]
    item.save()
    return profile


@transaction.atomic
def delete_shop_image(user, pk):
    profile = my_profile(user, lock=True)
    item = get_object_or_404(ShopImage, pk=pk, profile=profile)
    _drop_later(item.image)
    item.delete()
    return profile


@transaction.atomic
def reorder_shop_images(user, ids):
    profile = my_profile(user, lock=True)
    have = set(profile.shop_images.values_list("pk", flat=True))
    if len(ids) != len(set(ids)) or set(ids) != have:
        fail("ids", "invalid_order", "List every picture exactly once.")
    for position, pk in enumerate(ids):
        ShopImage.objects.filter(pk=pk, profile=profile).update(position=position)
    return profile


def _beyond_upload_size(raw):
    """Whether a stored picture's header shows a side no upload may have. An unreadable one is `clean_image`'s to refuse."""
    try:
        return max(Image.open(io.BytesIO(raw)).size) > settings.IMAGE_MAX_SIDE
    except Exception:
        return False


def publish_application_picture(user, kind, pk, confirm):
    """Makes an independent public copy of one of the Artisan's own application
    pictures: re-encoded through `clean_image`, stored in public media. The private
    original and its application record are untouched. Needs an explicit confirmation."""
    if not confirm:
        fail("confirm", "confirmation_required", "Confirm that this picture becomes public.")
    profile = my_profile(user)  # unlocked read to find the source file
    app = profile.application
    if kind == "portfolio":
        portfolio_room(profile)
        source = get_object_or_404(app.portfolio, pk=pk).image
    elif kind in ("logo", "cover"):
        source = getattr(app, kind)
    else:
        fail("kind", "invalid_choice", "Choose logo, cover or portfolio.")
    if not source:
        fail("kind", "not_found", "There is no such picture.")
    try:
        with source.open("rb") as f:
            raw = f.read()
    except OSError:
        fail("kind", "not_found", "There is no such picture.")
    with transaction.atomic():  # holds the lock below for the decode only
        if _beyond_upload_size(raw):  # hundreds of MB to decode: one at a time, or the container runs out of memory
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s))", [LARGE_PUBLISH_LOCK])
                if not cursor.fetchone()[0]:
                    raise Throttled(wait=5)  # never wait here: that would hold a server process
        content = clean_image(  # the same checks and metadata removal, with the limits of a stored picture
            SimpleUploadedFile("copy", raw), max_bytes=settings.STORED_IMAGE_MAX_BYTES, max_side=settings.STORED_IMAGE_MAX_SIDE
        )
    if kind == "portfolio":
        return add_shop_image(user, content)
    return set_picture(user, kind, content)
