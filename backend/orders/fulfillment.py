"""What the Artisan does with the shop's orders.

An action locks the order first, then (only to confirm) the Artisan's account and shop FOR SHARE,
as checkout does, or (to move stock) the products. Nothing that holds an account, shop or product
lock ever waits for an existing order, so there is no cycle. `allowed_actions` is both what the
app is told and what is enforced.
"""

from django.db import transaction
from django.db.models import prefetch_related_objects
from django.shortcuts import get_object_or_404

from accounts.models import User
from accounts.names import names_at
from artisans.models import BusinessProfile
from artisans.shop import my_profile

from . import checkout
from .models import Order
from .services import Conflict, fail

TARGET = {
    "confirm": "confirmed", "reject": "rejected", "prepare": "preparing", "dispatch": "out_for_delivery",
    "ready": "ready_for_pickup", "complete": "delivered", "cancel": "cancelled",
}  # fmt: skip
NEEDS_REASON = ("reject", "cancel")
CONTACT_VISIBLE = ("confirmed", "preparing", "out_for_delivery", "ready_for_pickup", "delivered")


def open_attempt(order):
    """The Driver delivery now offered or under way, or None (`deliveries`, read through the relation)."""
    return next((d for d in order.deliveries.all() if d.closed_at is None), None)


def allowed_actions(order, unrestricted):
    """Closing the shop or going on vacation stops new checkouts, not the fulfilment of orders already
    placed. A restricted shop confirms nothing, but may still reject, and finish or cancel what it
    had confirmed. While an order is offered to a Driver only the Driver dispatches and completes it, and once
    they hold the goods nobody here cancels it."""
    actions = _steps(order, unrestricted)
    attempt = open_attempt(order) if actions else None
    if attempt is None:
        return actions
    theirs = ("dispatch", "complete", "cancel") if attempt.collected_at else ("dispatch", "complete")
    return [a for a in actions if a not in theirs]


def _steps(order, unrestricted):
    status = order.status
    if status == "pending":
        if checkout._overdue(order):
            return []
        return (["confirm"] if unrestricted and checkout.can_confirm(order) else []) + ["reject"]
    if status == "confirmed":
        return ["prepare", "cancel"]
    if status == "preparing":
        return ["ready" if order.fulfillment == "pickup" else "dispatch", "cancel"]
    if status in ("out_for_delivery", "ready_for_pickup"):
        return ["complete", "cancel"]
    return []


def act(user, pk, action, reason=""):
    """One step on the shop's own order. Repeating a step already taken changes nothing."""
    target = TARGET[action]
    with transaction.atomic():
        order = get_object_or_404(Order.objects.select_for_update(), pk=pk, shop=my_profile(user))
        if order.status == target and order.events.filter(to_status=target, actor=user).exists():
            return order
        if checkout._overdue(order):
            checkout._expire(order)  # committed here; the refusal is raised outside the transaction
        else:
            _apply(user, order, action, target, reason)
            return order
    raise Conflict("This order expired.", code="order_expired")


def _apply(user, order, action, target, reason):
    unrestricted = True
    if action == "confirm":
        checkout._share(User, [user.pk])
        checkout._share(BusinessProfile, [order.shop_id])
        unrestricted = not BusinessProfile.objects.values_list("restricted_at", flat=True).get(pk=order.shop_id)  # after the locks
    if action not in allowed_actions(order, unrestricted):
        attempt = open_attempt(order)
        if attempt and action in ("dispatch", "complete"):
            raise Conflict("A Driver has this delivery.", code="driver_assigned")
        if attempt and attempt.collected_at and action == "cancel":
            raise Conflict("A Driver holds these goods.", code="goods_with_driver")
        if action == "confirm" and order.status == "pending":
            if not unrestricted:
                raise Conflict("Selling is restricted for this shop.", code="selling_restricted")
            raise Conflict("This order has not been paid.", code="payment_required")
        raise Conflict("This order cannot do that now.", code="invalid_transition")
    if action in NEEDS_REASON:
        if not reason:
            fail("reason", "required", "Say why.")
        checkout._close(order, user, reason, target)
        return
    if action == "complete":
        finish(order, user)
        return
    was = order.status
    order.status = target
    order.save(update_fields=["status", "updated_at"])
    checkout.record_event(order, user, was, target)


def finish(order, actor, reason="", role="", also=()):
    """Delivered or collected: stock consumed, cash settled, recorded. The one way an order completes, for the shop,
    the Driver and a Super Admin recording a delivery. The caller holds the order locked and has checked who may."""
    was, paid_before = order.status, order.payment_status
    checkout.consume_stock(order)
    checkout.settle_cod(order)
    order.status = "delivered"
    order.save(update_fields=["status", "payment_status", "stock_state", "updated_at"])
    changed = order.payment_status != paid_before
    checkout.record_event(
        order, actor, was, "delivered", reason,
        paid_before if changed else "", order.payment_status if changed else "", also=also, role=role,
    )  # fmt: skip


def orders_data(orders, unrestricted):
    """A page of them: the names pickup orders were placed under are read together."""
    pickup = [o for o in orders if o.fulfillment != "delivery"]
    names = dict(zip((o.pk for o in pickup), names_at((o.customer, o.created_at) for o in pickup)))
    return [order_data(o, unrestricted, names.get(o.pk)) for o in orders]


def order_data(order, unrestricted, customer_name=None):
    """For the shop that received the order: never the account's email or phone. Before
    confirmation, and after a rejection or cancellation, only a name and the delivery area."""
    prefetch_related_objects([order], "items", "events", "deliveries")
    delivery = order.fulfillment == "delivery"
    return {
        "id": order.pk, "number": order.number, "status": order.status, "payment_method": order.payment_method,
        "payment_status": order.payment_status, "fulfillment": order.fulfillment, "created_at": order.created_at,
        "expires_at": checkout.deadline(order), "cancel_reason": checkout._cancel_reason(order),
        "actions": allowed_actions(order, unrestricted),
        "customer_name": order.recipient_name if delivery else customer_name or names_at([(order.customer, order.created_at)])[0],
        "area": {"city": order.city, "district": order.district} if delivery else None,
        "address": {f: getattr(order, f) for f in checkout.ADDRESS_FIELDS}
        if delivery and order.status in CONTACT_VISIBLE else None,
        "custom": checkout.custom_line(order) is not None, "items": checkout.items_data(order),
        "subtotal_iqd": order.subtotal_iqd, "delivery_fee_iqd": order.delivery_fee_iqd, "total_iqd": order.total_iqd,
        "timeline": checkout._timeline(order),
    }  # fmt: skip
