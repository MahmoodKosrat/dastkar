"""Offering a delivery to a Driver: the shop's owner (`shop`) or the Super Admin (`shop=None`), whose offers and
withdrawals are also audited and told to the shop.

Locks, in this order: the order FOR UPDATE; the shop owner's and the Driver's accounts FOR SHARE (by id); the shop
FOR SHARE; the Driver's profile FOR UPDATE; the attempt. The order lock serialises the rules about an order (one
open attempt, five offers a day, no second offer after a decline or release); the profile lock those about a Driver
(outstanding offers, one per shop). Every rule is read after the locks."""

from datetime import timedelta

from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404
from django.utils import timezone

from accounts.models import AuditLog, User
from accounts.names import names_at
from artisans.models import BusinessProfile
from artisans.notices import DELIVERY, DELIVERY_OFFERED, DELIVERY_WITHDRAWN
from dastkar.search import search_q
from orders import checkout
from orders.models import Order

from .models import (
    MAX_ACTIVE, MAX_OFFERS_PER_DRIVER, MAX_OFFERS_PER_ORDER_PER_DAY, MAX_OFFERS_PER_SHOP_AND_DRIVER, Delivery, DriverProfile, PickupPoint,
)  # fmt: skip
from .services import CARRIABLE, POINT_FIELDS, audit, close, refuse, shop_available, state, tell

ASSIGNABLE = ("confirmed", "preparing", "out_for_delivery")
DIRECTORY_SIZE = 20


def _scope(shop):
    return {} if shop is None else {"shop": shop}


def _by_admin(actor, action, kind, order, attempt):
    """The Super Admin acted on a shop's order: the audit log and the shop hear of it, in this transaction. Numbers
    only: the Driver by id, no address or phone."""
    audit(actor, action, order, attempt)
    tell(order.shop.user_id, kind, order, "order", order.pk)


def blocked(order):
    """Why this order cannot be offered now, or None."""
    attempts = list(order.deliveries.all())
    if order.fulfillment != "delivery" or not order.driver_disclosure or order.status not in ASSIGNABLE:
        return "order_not_assignable"
    if any(a.closed_at is None for a in attempts):
        return "driver_assigned"
    collected = [a for a in attempts if a.collected_at]
    if order.status == "out_for_delivery" and not (collected and collected[-1].outcome == "returned"):
        return "order_not_assignable"  # the shop is delivering it itself
    if not shop_available(order):
        return "shop_unavailable"
    if not PickupPoint.objects.filter(shop=order.shop_id).exists():
        return "pickup_point_required"
    since = timezone.now() - timedelta(hours=24)
    if sum(a.offered_at >= since for a in attempts) >= MAX_OFFERS_PER_ORDER_PER_DAY:
        return "offer_limit"
    return None


def _full(rows, limit):
    """The Drivers holding at least `limit` of these attempts."""
    return rows.values("driver_id").annotate(n=Count("id")).filter(n__gte=limit).values("driver_id")


def candidates(order):
    """Profiles of the Drivers who can be offered this order now. The offer asks this again under its locks."""
    open_ = Delivery.objects.open().order_by()
    refused = [a.driver_id for a in order.deliveries.all() if a.outcome in ("declined", "released")]
    return (
        DriverProfile.objects.filter(available=True, user__is_driver=True, user__is_active=True, user__is_staff=False)
        .exclude(user_id__in=[order.customer_id, order.shop.user_id, *refused])
        .exclude(user_id__in=open_.filter(revoked_at__isnull=False).values("driver_id"))
        .exclude(user_id__in=_full(open_.filter(accepted_at__isnull=False), MAX_ACTIVE))
        .exclude(user_id__in=_full(open_.filter(accepted_at=None), MAX_OFFERS_PER_DRIVER))
        .exclude(user_id__in=_full(open_.filter(accepted_at=None, order__shop=order.shop_id), MAX_OFFERS_PER_SHOP_AND_DRIVER))
    )


def directory(pk, search, shop=None):
    """A name and an opaque reference, at most twenty, only for an order that can be offered now."""
    order = get_object_or_404(Order.objects.filter(**_scope(shop)).select_related("shop__user"), pk=pk)
    if code := blocked(order):
        refuse(code)
    rows = candidates(order)
    if match := search_q(search, ["user__full_name"]):
        rows = rows.filter(match)
    rows = rows.select_related("user").order_by("user__full_name", "ref")[:DIRECTORY_SIZE]
    return [{"driver": p.ref, "name": p.user.full_name} for p in rows]


def _actions(attempt, shop):
    """What this caller may do with the attempt now; the services check the same again."""
    order = attempt.order
    if attempt.closed_at:
        return []
    if attempt.collected_at:
        if not (attempt.failure_count or attempt.revoked_at):
            return []
        if shop is not None:
            return ["returned"]
        return ["delivered", "write_off"] + ([] if shop_available(order) else ["returned"])
    can_ready = shop is not None and attempt.accepted_at and not attempt.ready_at and order.status in CARRIABLE
    return (["ready"] if can_ready else []) + ["withdraw"]


def attempt_data(attempt, shop, name=None):
    """For the shop or the Super Admin. Only the shop gets the work phone, from acceptance until the attempt closes."""
    who = {"name": name or names_at([(attempt.driver, attempt.offered_at)])[0]}
    open_ = attempt.closed_at is None
    if shop is not None and open_ and attempt.accepted_at:
        who["work_phone"] = DriverProfile.objects.get(user=attempt.driver_id).work_phone
    return {
        "attempt": attempt.attempt_no, "state": state(attempt), "outcome": attempt.outcome, "driver": who,
        "offered_at": attempt.offered_at, "accepted_at": attempt.accepted_at, "ready_at": attempt.ready_at,
        "collected_at": attempt.collected_at, "closed_at": attempt.closed_at,
        "failures": {"count": attempt.failure_count, "reason": attempt.failure_reason},
        "revoked": open_ and attempt.revoked_at is not None,  # goods held by someone who is no longer a Driver
        "actions": _actions(attempt, shop),
    }  # fmt: skip


def attempts_data(pk, shop=None):
    order = get_object_or_404(Order.objects.filter(**_scope(shop)).select_related("shop__user"), pk=pk)
    attempts = list(order.deliveries.select_related("driver"))  # at most a handful: offers are capped per day
    return {
        "results": [attempt_data(a, shop, n) for a, n in zip(attempts, names_at((a.driver, a.offered_at) for a in attempts))],
        "next_attempt": max((a.attempt_no for a in attempts), default=0) + 1,
        "blocked": blocked(order),
    }


def offer(actor, pk, ref, number, shop=None):
    """Returns (attempt, created). `number` is the attempt the caller means to create, so a repeated or late
    request never makes another one, even after that attempt has closed."""
    with transaction.atomic():
        order = get_object_or_404(Order.objects.select_for_update().filter(**_scope(shop)), pk=pk)
        attempts = list(order.deliveries.select_related("driver"))
        profile = DriverProfile.objects.filter(ref=ref).first()
        same = next((a for a in attempts if a.attempt_no == number), None)
        if same:
            if profile is None or same.driver_id != profile.user_id:
                refuse("delivery_changed")
            return same, False
        if number != max((a.attempt_no for a in attempts), default=0) + 1:
            refuse("delivery_changed")
        if profile is None:
            refuse("driver_unavailable")
        owner = BusinessProfile.objects.values_list("user_id", flat=True).get(pk=order.shop_id)
        checkout._share(User, {owner, profile.user_id})
        checkout._share(BusinessProfile, [order.shop_id])
        order.shop = BusinessProfile.objects.select_related("user").get(pk=order.shop_id)  # read after the locks
        if code := blocked(order):
            refuse(code)
        DriverProfile.objects.select_for_update().get(pk=profile.pk)
        if not candidates(order).filter(pk=profile.pk).exists():
            refuse("driver_unavailable")  # one answer: the shop learns nothing about why
        point = PickupPoint.objects.get(shop=order.shop_id)
        attempt = Delivery.objects.create(
            order=order, attempt_no=number, driver=User.objects.get(pk=profile.user_id), offered_by=actor,
            **{f"pickup_{name}": getattr(point, name) for name in POINT_FIELDS},
        )  # fmt: skip
        tell(attempt.driver_id, DELIVERY_OFFERED, order, DELIVERY, attempt.pk)
        if shop is None:
            _by_admin(actor, AuditLog.Action.DELIVERY_OFFERED, "shop_order_admin_offer", order, attempt)
        return attempt, True


def withdraw(actor, pk, number, shop=None):
    """Takes back an offer or an accepted delivery that was not collected. Repeating it changes nothing."""
    with transaction.atomic():
        order = get_object_or_404(Order.objects.select_for_update().filter(**_scope(shop)), pk=pk)
        attempt = get_object_or_404(order.deliveries.select_related("driver"), attempt_no=number)
        if attempt.outcome == "withdrawn":
            return attempt
        if attempt.closed_at:
            refuse("delivery_closed")
        if attempt.collected_at:
            refuse("goods_with_driver")
        checkout._share(User, {order.shop.user_id, attempt.driver_id})
        locked = order.deliveries.select_for_update(of=("self",)).get(pk=attempt.pk)  # a revocation may have closed it
        if locked.closed_at:
            refuse("delivery_closed")
        close(locked, "withdrawn")
        tell(locked.driver_id, DELIVERY_WITHDRAWN, order, DELIVERY, locked.pk)
        if shop is None:
            _by_admin(actor, AuditLog.Action.DELIVERY_WITHDRAWN, "shop_order_admin_withdraw", order, locked)
        return locked
