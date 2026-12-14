"""The Driver's work profile and the shop's pickup point. Attempts are written from Stage 11.3."""

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from accounts.models import User
from orders import checkout
from orders.services import Conflict, fail

from .models import PHONE_CONSENT_VERSION, Delivery, DriverProfile, PickupPoint

POINT_FIELDS = ("city", "district", "address", "directions")


def profile_data(user):
    """Reading writes nothing: a Driver without a row has the defaults."""
    profile = DriverProfile.objects.filter(user=user).first() or DriverProfile(user=user)
    blocked = Delivery.objects.unresolved().filter(driver=user).exists()
    return {
        "available": profile.available, "work_phone": profile.work_phone,
        "consent_version": PHONE_CONSENT_VERSION, "consent_at": profile.consent_at,
        "blocked": "unresolved_delivery" if blocked else None,
    }  # fmt: skip


@transaction.atomic
def update_profile(user, data):
    """Locks the account (shared), then the profile: the order an account change takes them in."""
    checkout._share(User, [user.pk])
    if not User.objects.filter(pk=user.pk, is_driver=True, is_active=True, is_staff=False).exists():
        raise PermissionDenied()  # changed since the request was authenticated
    DriverProfile.objects.bulk_create([DriverProfile(user=user)], ignore_conflicts=True)  # two first saves
    profile = DriverProfile.objects.select_for_update().get(user=user)
    phone = data.get("work_phone", profile.work_phone)
    if phone != profile.work_phone:
        if phone and not data.get("accept_work_phone"):
            fail("accept_work_phone", "consent_required", "Accept that shops and customers see this number.")
        profile.work_phone = phone
        profile.consent_version = PHONE_CONSENT_VERSION if phone else ""
        profile.consent_at = timezone.now() if phone else None
    profile.available = data.get("available", profile.available)
    if profile.available:
        if not profile.work_phone:
            fail("work_phone", "required", "Add a work phone first.")
        if Delivery.objects.unresolved().filter(driver=user).exists():
            raise Conflict("Goods are still waiting to be resolved.", code="unresolved_delivery")
    profile.save()


def point_data(shop):
    point = PickupPoint.objects.filter(shop=shop).first()
    if point is None:
        return None
    return {**{name: getattr(point, name) for name in POINT_FIELDS}, "updated_at": point.updated_at}


def save_point(shop, data):
    """Later offers copy it; attempts already offered keep the copy they have."""
    PickupPoint.objects.update_or_create(shop=shop, defaults=data)
