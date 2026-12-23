"""The Driver's work profile, the shop's pickup point, and what offers (`assignment`) and Driver actions (`driver`)
share."""

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from accounts.models import AuditLog, User
from accounts.names import names_at
from artisans.models import Notification
from orders import checkout
from orders.services import Conflict, fail

from .models import PHONE_CONSENT_VERSION, Delivery, DriverProfile, PickupPoint

POINT_FIELDS = ("city", "district", "address", "directions")
CARRIABLE = ("preparing", "out_for_delivery")  # an order a package can be collected from
FAILURES = ("unreachable", "wrong_address", "refused", "damaged", "lost", "other")  # the app translates them
REFUSALS = {
    "amount_mismatch": "The cash amount does not match the order.",
    "failure_limit": "The most failed tries are already reported. Deliver it or have it returned.",
    "not_ready": "The shop has not confirmed the package is ready.",
    "resolution_not_allowed": "This needs a failed or revoked delivery.",
    "shop_must_confirm": "The shop confirms returned goods.",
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


def close(attempt, outcome, **fields):
    """An attempt the caller holds locked."""
    fields.update(closed_at=timezone.now(), outcome=outcome)
    for name, value in fields.items():
        setattr(attempt, name, value)
    attempt.save(update_fields=list(fields))


def shop_available(order):
    """Whether the shop's owner can still act on the order (restriction, closing and vacation do not matter)."""
    owner = order.shop.user
    return owner.is_active and owner.is_artisan and not owner.is_staff


def exact_cash(order, cash):
    """Cash on delivery: the amount must be the server's total. A prepaid order takes none."""
    if order.payment_method != "cod":
        if cash is not None:
            fail("cash_iqd", "not_allowed", "This order was paid in advance.")
        return None
    if cash is None:
        fail("cash_iqd", "required", "Confirm the cash collected.")
    if cash != order.total_iqd:
        refuse("amount_mismatch")
    return cash


def audit(actor, action, order, attempt, **changes):
    """A Super Admin step on a delivery: numbers and the reason given, never an address or phone."""
    AuditLog.objects.create(
        actor=actor, object_type="order", object_id=order.pk, action=action,
        changes={"attempt": attempt.attempt_no, "driver": attempt.driver_id, **changes},
    )  # fmt: skip


def customer_view(order):
    """For the Customer's own order: the Driver's name and work phone from collection until the attempt closes or is
    revoked, and whether a delivery failed or the goods went back."""
    last = order.deliveries.filter(collected_at__isnull=False).order_by("-attempt_no").first()
    if last is None or order.status != "out_for_delivery":
        return None
    live = last.closed_at is None and last.revoked_at is None
    if last.outcome == "returned":
        state_ = "returned"
    else:  # "interrupted": the Driver was revoked while holding the goods; no reason is given
        state_ = "interrupted" if last.revoked_at else "failed" if last.failure_count else "on_the_way"
    who = None
    if live:
        phone = DriverProfile.objects.get(user=last.driver_id).work_phone
        who = {"name": names_at([(last.driver, last.offered_at)])[0], "work_phone": phone}
    return {"state": state_, "driver": who}


# --- Revocation notices (connected in apps.py) --------------------------------------------------------------
# The account trigger revokes; it writes only delivery rows. These tell the shop, and the Customer of goods already
# collected, in the saving transaction, for any save() of an account. shortcut: a QuerySet.update() or raw SQL revokes without a notice; the shop still sees it.


def before_account_save(sender, instance, update_fields=None, raw=False, **kwargs):
    instance._open_attempts = []
    if raw or instance.pk is None or (instance.is_driver and instance.is_active):
        return
    if update_fields is not None and not {"is_driver", "is_active"} & set(update_fields):
        return
    rows = Delivery.objects.open().filter(driver=instance.pk, revoked_at=None)
    instance._open_attempts = list(rows.values_list("pk", flat=True))


def after_account_save(sender, instance, **kwargs):
    ids, instance._open_attempts = getattr(instance, "_open_attempts", []), []
    if ids:
        for attempt in Delivery.objects.filter(pk__in=ids, revoked_at__isnull=False).select_related("order__shop"):
            order = attempt.order
            tell(order.shop.user_id, "shop_order_driver_revoked", order, "order", order.pk)
            if attempt.collected_at:  # the Customer was told it was on its way; nothing about why it stopped
                tell(order.customer_id, "order_delivery_interrupted", order, "order", order.pk)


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
