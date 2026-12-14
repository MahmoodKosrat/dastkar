"""The signed-in Driver's own attempts. Every read and replay starts from `mine`: a revoked attempt does not exist
for its Driver, and a lost role is refused by the permission class and again under the locks.

Locks, in this order: the order FOR UPDATE; the Driver's and the shop owner's accounts FOR SHARE; the shop FOR
SHARE; the Driver's profile FOR UPDATE (serialising the limit); the attempt."""

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from accounts.models import User
from artisans.models import BusinessProfile
from orders import checkout
from orders.models import Order
from orders.services import fail

from .models import MAX_ACTIVE, Delivery, DriverProfile
from .services import close, refuse, state, tell

STATES = {
    "offers": {"closed_at": None, "accepted_at": None},
    "active": {"closed_at": None, "accepted_at__isnull": False},
    "history": {"closed_at__isnull": False},
}
ACTIONS = {"offered": ["accept", "decline"], "accepted": ["release"]}


def mine(user):
    return Delivery.objects.filter(driver=user, revoked_at=None)


def listing(user, name):
    if name not in STATES:
        fail("state", "invalid", "Unknown filter.")
    return mine(user).filter(**STATES[name]).select_related("order").prefetch_related("order__items").order_by("-id")


def data(attempt):
    """An allowlist by stage. Offered: districts, count and cash. Accepted: also the pickup address, the shop's
    public phone and the items. Closed: history only. The recipient's name, street and phone come with collection
    (Stage 11.4). A custom line's title is the Customer's own words, so it is never sent."""
    order, now = attempt.order, state(attempt)
    out = {
        "id": attempt.pk, "state": now, "outcome": attempt.outcome, "order_number": order.number,
        "shop_name": order.shop_name, "dropoff": {"city": order.city, "district": order.district},
        "offered_at": attempt.offered_at, "closed_at": attempt.closed_at, "actions": ACTIONS.get(now, []),
    }  # fmt: skip
    if attempt.closed_at:
        return out
    lines = list(order.items.all())
    out["pickup"] = {"city": attempt.pickup_city, "district": attempt.pickup_district}
    out["item_count"] = sum(i.quantity for i in lines)
    out["cash_to_collect_iqd"] = order.total_iqd if order.payment_method == "cod" else 0
    if attempt.accepted_at:
        out["pickup"].update(address=attempt.pickup_address, directions=attempt.pickup_directions)
        out["shop_phone"] = order.shop_phone
        out["items"] = [
            {"custom": i.production_mode == "custom", "title": None if i.production_mode == "custom" else i.title,
             "quantity": i.quantity}
            for i in lines
        ]  # fmt: skip
    return out


def _accept(attempt, order, owner, profile):
    """Availability is not asked: it governs new offers only."""
    if attempt.outcome == "delivered" or (attempt.closed_at is None and attempt.accepted_at):
        return
    if attempt.closed_at:
        refuse("delivery_closed")
    if not User.objects.filter(pk=owner, is_active=True, is_artisan=True, is_staff=False).exists():
        refuse("shop_unavailable")
    if Delivery.objects.unresolved().filter(driver=attempt.driver_id).exists():
        refuse("unresolved_delivery")
    if Delivery.objects.load().filter(driver=attempt.driver_id).count() >= MAX_ACTIVE:
        refuse("delivery_limit")
    if profile is None or not profile.work_phone:
        refuse("work_phone_required")
    attempt.accepted_at = timezone.now()
    attempt.save(update_fields=["accepted_at"])
    tell(owner, "shop_order_driver_accepted", order, "order", order.pk)


def _decline(attempt, order, owner, profile):
    if attempt.outcome == "declined":
        return
    if attempt.closed_at:
        refuse("delivery_closed")
    if attempt.accepted_at:
        refuse("invalid_transition")
    close(attempt, "declined")
    tell(owner, "shop_order_driver_declined", order, "order", order.pk)


def _release(attempt, order, owner, profile):
    if attempt.outcome == "released":
        return
    if attempt.closed_at:
        refuse("delivery_closed")
    if not attempt.accepted_at:
        refuse("invalid_transition")
    if attempt.collected_at:
        refuse("goods_with_driver")
    close(attempt, "released")
    tell(owner, "shop_order_driver_released", order, "order", order.pk)


STEPS = {"accept": _accept, "decline": _decline, "release": _release}


def act(user, pk, action):
    """accept, decline or release the Driver's own attempt. Repeating a step already taken changes nothing."""
    order_id = get_object_or_404(mine(user).values_list("order_id", flat=True), pk=pk)  # to lock the order first
    with transaction.atomic():
        order = get_object_or_404(Order.objects.select_for_update(), pk=order_id)
        owner = BusinessProfile.objects.values_list("user_id", flat=True).get(pk=order.shop_id)
        checkout._share(User, {user.pk, owner})
        if not User.objects.filter(pk=user.pk, is_driver=True, is_active=True, is_staff=False).exists():
            raise PermissionDenied()  # changed since the request was authenticated
        checkout._share(BusinessProfile, [order.shop_id])
        profile = DriverProfile.objects.select_for_update().filter(user=user).first()
        attempt = get_object_or_404(mine(user).select_for_update(of=("self",)), pk=pk)  # revoked meanwhile: gone
        attempt.order = order
        STEPS[action](attempt, order, owner, profile)
    return attempt
