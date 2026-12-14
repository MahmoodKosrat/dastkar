"""The Driver's work profile, the shop's pickup point, and what offers (`assignment`) and Driver actions (`driver`)
share."""

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from accounts.models import User
from artisans.models import Notification
from orders import checkout
from orders.services import Conflict, fail

from .models import PHONE_CONSENT_VERSION, Delivery, DriverProfile, PickupPoint

POINT_FIELDS = ("city", "district", "address", "directions")
REFUSALS = {
    "delivery_changed": "The delivery changed. Reload and try again.",
    "delivery_closed": "This delivery has ended.",
    "delivery_limit": "Too many deliveries in progress.",
    "driver_assigned": "A Driver already has this delivery.",
    "driver_unavailable": "This Driver cannot be offered this delivery.",
    "goods_with_driver": "A Driver holds these goods.",
    "invalid_transition": "This delivery cannot do that now.",
    "offer_limit": "Too many offers for this order today.",
    "order_not_assignable": "This order cannot be given to a Driver.",
    "pickup_point_required": "Set where Drivers collect first.",
    "shop_unavailable": "This shop cannot hand over deliveries now.",
    "unresolved_delivery": "Goods are still waiting to be resolved.",
    "work_phone_in_use": "Keep a work phone while you hold a delivery. You can replace it.",
    "work_phone_required": "Add a work phone first.",
}


def refuse(code):
    raise Conflict(REFUSALS[code], code=code)


def state(attempt):
    if attempt.closed_at:
        return "closed"
    return "collected" if attempt.collected_at else "accepted" if attempt.accepted_at else "offered"


def close(attempt, outcome):
    """An attempt the caller holds locked."""
    attempt.closed_at, attempt.outcome = timezone.now(), outcome
    attempt.save(update_fields=["closed_at", "outcome"])


def tell(user_id, kind, order, target_type, target_id):
    """A delivery notice, in the transaction of what it reports: the order number and nothing else."""
    Notification.objects.create(user_id=user_id, kind=kind, message=order.number, target_type=target_type, target_id=target_id)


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
        # Accepted or collected work, revoked custody included, is reached on this number. Acceptance takes the same
        # profile lock, so the two cannot pass each other.
        if not phone and Delivery.objects.load().filter(driver=user).exists():
            refuse("work_phone_in_use")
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
