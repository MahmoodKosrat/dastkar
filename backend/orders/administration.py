"""The Super Admin's view of every order, and the one exceptional step: cancelling.

Nothing here edits a status freely. `cancel` reuses `checkout._close`, so stock, payment and the
timeline move exactly as for any other cancellation; it also writes an audit entry. It locks the
order, then the Driver's account if an open delivery closes, then the products; never a shop, so it cannot
cycle with them. Responses carry
a name and the delivery city and district; never a phone number or a street address.
"""

import re
from datetime import date, datetime, time, timedelta

from django.db import transaction
from django.db.models import Count, Q, Sum, prefetch_related_objects
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import AuditLog
from accounts.names import names_at
from accounts.permissions import IsSuperAdmin
from accounts.serializers import StrictSerializer
from accounts.views import Pagination
from artisans.shop import BAGHDAD

from . import checkout
from .models import Order
from .services import Conflict, fail

ACTIVE = ("confirmed", "preparing", "out_for_delivery", "ready_for_pickup")
# Confirmed, not finished, and nobody can finish it: the Artisan is suspended or deleted, or lost the role.
# (A restricted Artisan can still finish; a pending order expires on its own.) Or goods are with a Driver who was
# revoked (`deliveries`, read through the relation): they await a verified return or a written-off attempt.
_REVOKED_CUSTODY = Order.objects.filter(deliveries__revoked_at__isnull=False, deliveries__closed_at=None).values("pk")
STUCK = Q(status__in=ACTIVE) & (
    Q(shop__user__is_active=False) | Q(shop__user__is_artisan=False) | Q(shop__user__is_staff=True) | Q(pk__in=_REVOKED_CUSTODY)
)
EXPIRE_AT_MOST = 200  # one administrator request never does unbounded work
PAYMENT = ("unpaid", "paid", "failed", "voided", "refunded")
NUMBER = re.compile(r"\s*(?:dk-?)?0*(\d{1,9})\s*", re.I)


def statistics():
    """Counts and the value of delivered orders in two aggregates. The value is the sum of the order
    totals (delivery fees included) of delivered orders: it is not platform revenue, and cancelled,
    rejected and refunded orders are not in it."""
    c = Order.objects.aggregate(
        total=Count("id"),
        pending=Count("id", filter=Q(status="pending")),
        active=Count("id", filter=Q(status__in=ACTIVE)),
        delivered=Count("id", filter=Q(status="delivered")),
        cancelled=Count("id", filter=Q(status="cancelled")),
        rejected=Count("id", filter=Q(status="rejected")),
        delivered_value_iqd=Coalesce(Sum("total_iqd", filter=Q(status="delivered")), 0),
    )
    c["needs_attention"] = Order.objects.filter(STUCK).count()
    return c


def _with_revoked_driver(order):
    return any(d.revoked_at and not d.closed_at for d in order.deliveries.all())


def _holds_goods(order):
    return any(d.collected_at and not d.closed_at for d in order.deliveries.all())


def _stuck_reason(order):
    owner = order.shop.user
    if order.status not in ACTIVE:
        return ""
    if _with_revoked_driver(order):
        return "driver_revoked"
    if not owner.is_active:
        return "account_suspended" if owner.suspended_at else "account_inactive"
    return "role_removed" if not owner.is_artisan or owner.is_staff else ""


def orders_data(orders):
    """A page of them, with the names they were placed under read together."""
    names = names_at((o.customer, o.created_at) for o in orders)
    return [order_data(o, name) for o, name in zip(orders, names)]


def order_data(order, customer_name=None):
    prefetch_related_objects([order], "items", "events", "deliveries")
    delivery = order.fulfillment == "delivery"
    why = _stuck_reason(order)
    return {
        "id": order.pk, "number": order.number, "status": order.status, "payment_method": order.payment_method,
        "payment_status": order.payment_status, "fulfillment": order.fulfillment, "created_at": order.created_at,
        "expires_at": checkout.deadline(order), "cancel_reason": checkout._cancel_reason(order),
        "shop": {"id": order.shop_id, "business_name": order.shop_name},
        "customer_name": customer_name or names_at([(order.customer, order.created_at)])[0],
        "area": {"city": order.city, "district": order.district} if delivery else None,
        "custom": checkout.custom_line(order) is not None, "items": checkout.items_data(order, pictures=False),
        "subtotal_iqd": order.subtotal_iqd, "delivery_fee_iqd": order.delivery_fee_iqd, "total_iqd": order.total_iqd,
        "timeline": checkout._timeline(order),
        "stuck": bool(why), "stuck_reason": why,
        # Goods with a Driver cannot be cancelled (the database refuses it too).
        "actions": [] if order.status in Order.TERMINAL or _holds_goods(order) else ["cancel"],
    }  # fmt: skip


def _day(value, name, end=False):
    try:
        d = date.fromisoformat(value)
    except ValueError:
        fail(name, "invalid", "Use YYYY-MM-DD.")
    return datetime.combine(d + timedelta(days=end), time.min, tzinfo=BAGHDAD)  # the business day, not the server's


def cancel(actor, pk, reason):
    """Exceptionally cancels any order that is not finished. Repeating it changes nothing."""
    reason = reason.strip()
    if not reason:
        fail("reason", "required", "Say why.")
    with transaction.atomic():
        order = get_object_or_404(Order.objects.select_related("customer", "shop__user").select_for_update(of=("self",)), pk=pk)
        if order.status == "cancelled":
            return order
        if order.status in Order.TERMINAL:
            raise Conflict("A finished order cannot be changed.", code="invalid_transition")
        if order.status == "pending" and checkout._overdue(order):
            checkout._expire(order)  # committed here; the refusal is raised outside the transaction
        else:
            was, paid = order.status, order.payment_status
            checkout._close(order, actor, reason, "cancelled")
            AuditLog.objects.create(
                actor=actor, object_type="order", object_id=order.pk, action=AuditLog.Action.ORDER_CANCELLED,
                changes={"status": [was, "cancelled"], "payment_status": [paid, order.payment_status], "reason": reason},
            )  # fmt: skip
            return order
    raise Conflict("This order expired.", code="order_expired")


class _Reason(StrictSerializer):
    reason = serializers.CharField(max_length=500, allow_blank=True, default="")


class AdminOrders(APIView):
    permission_classes = [IsSuperAdmin]

    def one(self, pk):
        order = get_object_or_404(Order.objects.select_related("customer", "shop__user"), pk=pk)
        return Response(order_data(order))


class AdminOrderListView(AdminOrders):
    def get(self, request):
        checkout.expire_overdue(limit=EXPIRE_AT_MOST)  # until `expire_orders` is scheduled, whoever looks releases some
        q = request.query_params
        rows = Order.objects.select_related("customer", "shop__user").prefetch_related("items", "events", "deliveries")
        for name, allowed in (("status", Order.Status.values), ("payment_status", PAYMENT)):
            if q.get(name):
                if q[name] not in allowed:
                    fail(name, "invalid", "Unknown filter.")
                rows = rows.filter(**{name: q[name]})
        if q.get("shop"):
            if not q["shop"].isdecimal() or len(q["shop"]) > 9:
                fail("shop", "invalid", "Use a shop id.")
            rows = rows.filter(shop_id=int(q["shop"]))
        if q.get("from"):
            rows = rows.filter(created_at__gte=_day(q["from"], "from"))
        if q.get("to"):
            rows = rows.filter(created_at__lt=_day(q["to"], "to", end=True))
        if q.get("attention") == "1":
            rows = rows.filter(STUCK)
        if q.get("search", "").strip():
            found = NUMBER.fullmatch(q["search"])
            rows = rows.filter(pk=int(found.group(1))) if found else rows.none()
        paginator = Pagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response(orders_data(page))


class AdminOrderView(AdminOrders):
    def get(self, request, pk):
        checkout.expire_overdue(limit=EXPIRE_AT_MOST)
        return self.one(pk)


class AdminOrderCancelView(AdminOrders):
    def post(self, request, pk):
        s = _Reason(data=request.data)
        s.is_valid(raise_exception=True)
        checkout.expire_overdue(limit=EXPIRE_AT_MOST)
        cancel(request.user, pk, s.validated_data["reason"])
        return self.one(pk)
