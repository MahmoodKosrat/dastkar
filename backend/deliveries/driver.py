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
from orders import checkout, fulfillment
from orders.models import Order
from orders.services import fail

from .models import MAX_ACTIVE, MAX_FAILURES, Delivery, DriverProfile
from .services import CARRIABLE, close, exact_cash, refuse, shop_available, state, tell

STATES = {
    "offers": {"closed_at": None, "accepted_at": None},
    "active": {"closed_at": None, "accepted_at__isnull": False},
    "history": {"closed_at__isnull": False},
}
ACTIONS = {"offered": ["accept", "decline"], "accepted": ["release"], "collected": ["deliver", "fail"]}


def mine(user):
    return Delivery.objects.filter(driver=user, revoked_at=None)


def listing(user, name):
    if name not in STATES:
        fail("state", "invalid", "Unknown filter.")
    return mine(user).filter(**STATES[name]).select_related("order").prefetch_related("order__items").order_by("-id")


def data(attempt):
    """An allowlist by stage. Offered: districts, count and cash. Accepted: also the pickup address, the shop's
    public phone and the items. Collected: also the recipient's name, phone and street. Closed: history only. A
    custom line's title is the Customer's own words, so it is never sent."""
    order, now = attempt.order, state(attempt)
    out = {
        "id": attempt.pk, "state": now, "outcome": attempt.outcome, "order_number": order.number,
        "shop_name": order.shop_name, "dropoff": {"city": order.city, "district": order.district},
        "offered_at": attempt.offered_at, "closed_at": attempt.closed_at, "actions": list(ACTIONS.get(now, [])),
    }  # fmt: skip
    if attempt.failure_count >= MAX_FAILURES and "fail" in out["actions"]:
        out["actions"].remove("fail")  # nothing more to report; delivering and returning stay
    if attempt.closed_at:
        if attempt.outcome == "delivered":
            out["cash_confirmed_iqd"] = attempt.cash_confirmed_iqd
        return out
    lines = list(order.items.all())
    out["pickup"] = {"city": attempt.pickup_city, "district": attempt.pickup_district}
    out["item_count"] = sum(i.quantity for i in lines)
    out["cash_to_collect_iqd"] = order.total_iqd if order.payment_method == "cod" else 0
    if attempt.accepted_at:
        out["pickup"].update(address=attempt.pickup_address, directions=attempt.pickup_directions)
        out["shop_phone"] = order.shop_phone
        out["ready_at"] = attempt.ready_at
        if now == "accepted" and attempt.ready_at and order.status in CARRIABLE:
            out["actions"].insert(0, "collect")
        out["items"] = [
            {"custom": i.production_mode == "custom", "title": None if i.production_mode == "custom" else i.title,
             "quantity": i.quantity}
            for i in lines
        ]  # fmt: skip
    if attempt.collected_at:
        out["recipient"] = {
            "name": order.recipient_name, "phone": order.phone, "city": order.city, "district": order.district,
            "details": order.details,
        }  # fmt: skip
        out["failures"] = {"count": attempt.failure_count, "reason": attempt.failure_reason}
    return out


def _accept(attempt, order, owner, profile, data):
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


def _decline(attempt, order, owner, profile, data):
    if attempt.outcome == "declined":
        return
    if attempt.closed_at:
        refuse("delivery_closed")
    if attempt.accepted_at:
        refuse("invalid_transition")
    close(attempt, "declined")
    tell(owner, "shop_order_driver_declined", order, "order", order.pk)


def _release(attempt, order, owner, profile, data):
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


def _collect(attempt, order, owner, profile, data):
    """The Driver takes the package the shop confirmed ready. Restriction, closing and vacation do not matter."""
    if attempt.collected_at:  # collected, or already delivered: a revoked attempt never reaches here
        return
    if attempt.closed_at:
        refuse("delivery_closed")
    if not attempt.accepted_at:
        refuse("invalid_transition")
    if not attempt.ready_at:
        refuse("not_ready")
    if order.status not in CARRIABLE:
        refuse("invalid_transition")
    if not shop_available(order):
        refuse("shop_unavailable")
    if Delivery.objects.unresolved().filter(driver=attempt.driver_id).exists():
        refuse("unresolved_delivery")
    attempt.collected_at = timezone.now()
    attempt.save(update_fields=["collected_at"])  # before the order: only a collection may dispatch it
    was = order.status
    if was == "preparing":
        order.status = "out_for_delivery"
        order.save(update_fields=["status", "updated_at"])
    notes = [(owner, "shop_order_collected", "order", order.pk)]
    if was == "out_for_delivery":  # collected again after a return: the status did not change, so say it here
        notes.append((order.customer_id, "order_out", "order", order.pk))
    checkout.record_event(
        order, attempt.driver, was, "out_for_delivery", "" if was == "preparing" else "delivery_recollected",
        also=notes, role="driver",
    )  # fmt: skip


def _deliver(attempt, order, owner, profile, data):
    """The shop's state is not asked: goods already on the way may still be handed over."""
    cash = data.get("cash_iqd")
    if attempt.outcome == "delivered":
        if cash is not None and cash != attempt.cash_confirmed_iqd:
            refuse("amount_mismatch")
        return
    if attempt.closed_at:
        refuse("delivery_closed")
    if not attempt.collected_at:
        refuse("invalid_transition")
    close(attempt, "delivered", cash_confirmed_iqd=exact_cash(order, cash))
    fulfillment.finish(order, attempt.driver, role="driver", also=[(owner, "shop_order_delivered", "order", order.pk)])


def _fail(attempt, order, owner, profile, data):
    """A try at the door that did not end in delivery; the goods stay with the Driver. `failure` numbers it, so a
    repeated report records nothing. At most `MAX_FAILURES` are reported for one attempt."""
    number, reason = data["failure"], data["reason"]
    if (number, reason) == (attempt.failure_count, attempt.failure_reason):
        return
    if attempt.closed_at:
        refuse("delivery_closed")
    if not attempt.collected_at:
        refuse("invalid_transition")
    if number != attempt.failure_count + 1:
        refuse("delivery_changed")
    if attempt.failure_count >= MAX_FAILURES:  # read under the attempt's lock, so two reports cannot both pass
        refuse("failure_limit")
    attempt.failure_count, attempt.failure_reason, attempt.failed_at = number, reason, timezone.now()
    attempt.save(update_fields=["failure_count", "failure_reason", "failed_at"])
    checkout.record_event(
        order, attempt.driver, order.status, order.status, f"delivery_failed:{reason}", role="driver",
        also=[(order.customer_id, "order_delivery_failed", "order", order.pk),
              (owner, "shop_order_delivery_failed", "order", order.pk)],
    )  # fmt: skip


STEPS = {"accept": _accept, "decline": _decline, "release": _release, "collect": _collect, "deliver": _deliver, "fail": _fail}


def act(user, pk, action, data=None):
    """One step on the Driver's own attempt. Repeating a step already taken changes nothing."""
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
        order.shop = BusinessProfile.objects.select_related("user").get(pk=order.shop_id)  # read after the locks
        STEPS[action](attempt, order, owner, profile, data or {})
    return attempt
