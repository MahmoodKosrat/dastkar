"""What happens to the goods of a delivery under way, on the shop's and the Super Admin's side: readiness, a verified
return, and the two exceptional resolutions.

Locks: the order FOR UPDATE; the shop owner's and the Driver's accounts and the shop FOR SHARE; the attempt; the
products last, inside completion or write-off. Every write is the attempt first, then the order."""

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from accounts.models import AuditLog, User
from artisans.models import BusinessProfile
from artisans.notices import DELIVERY, DELIVERY_READY, DELIVERY_RECORDED, DELIVERY_RETURNED, DELIVERY_WRITTEN_OFF
from orders import checkout, fulfillment
from orders.models import Order

from .services import CARRIABLE, audit, close, exact_cash, refuse, shop_available, tell


def _locked(pk, number, shop):
    """The order locked (the shop's own, or any for the Super Admin), and the attempt as it was then."""
    rows = Order.objects.select_for_update().filter(**({} if shop is None else {"shop": shop}))
    order = get_object_or_404(rows, pk=pk)
    return order, get_object_or_404(order.deliveries, attempt_no=number)


def _relock(order, attempt):
    """The accounts and shop, then the attempt again: a revocation may have closed or frozen it meanwhile."""
    owner = BusinessProfile.objects.values_list("user_id", flat=True).get(pk=order.shop_id)
    checkout._share(User, {owner, attempt.driver_id})
    checkout._share(BusinessProfile, [order.shop_id])
    order.shop = BusinessProfile.objects.select_related("user").get(pk=order.shop_id)  # read after the locks
    row = order.deliveries.select_for_update(of=("self",)).get(pk=attempt.pk)
    if row.closed_at:
        refuse("delivery_closed")
    return row


def _resolvable(attempt):
    """Goods with the Driver, after a failed try or a revocation."""
    if attempt.closed_at:
        refuse("delivery_closed")
    if not attempt.collected_at:
        refuse("invalid_transition")
    if not (attempt.failure_count or attempt.revoked_at):
        refuse("resolution_not_allowed")


def ready(shop, pk, number):
    """The shop's owner says the package is ready for this attempt. A new attempt starts not ready."""
    with transaction.atomic():
        order, attempt = _locked(pk, number, shop)
        if attempt.ready_at and (attempt.closed_at is None or attempt.outcome == "delivered"):
            return attempt
        if attempt.closed_at:
            refuse("delivery_closed")
        if not attempt.accepted_at or order.status not in CARRIABLE:
            refuse("invalid_transition")
        attempt = _relock(order, attempt)
        attempt.ready_at = timezone.now()
        attempt.save(update_fields=["ready_at"])
        tell(attempt.driver_id, DELIVERY_READY, order, DELIVERY, attempt.pk)
        return attempt


def returned(actor, pk, number, reason, shop=None):
    """The goods are back with the shop, in a condition to be sold. The shop's owner confirms it; the Super Admin
    only when the owner cannot. The order stays out for delivery and its stock reserved."""
    with transaction.atomic():
        order, attempt = _locked(pk, number, shop)
        if attempt.outcome == "returned":
            return attempt
        _resolvable(attempt)
        attempt = _relock(order, attempt)
        if shop is None and shop_available(order):
            refuse("shop_must_confirm")
        _resolvable(attempt)
        close(attempt, "returned")
        notes = [
            (order.customer_id, "order_delivery_returned", "order", order.pk),
            (attempt.driver_id, DELIVERY_RETURNED, DELIVERY, attempt.pk),
        ]
        if shop is None:
            notes.append((order.shop.user_id, "shop_order_admin_return", "order", order.pk))
        checkout.record_event(
            order, actor, order.status, order.status, "delivery_returned", also=notes, role="admin" if shop is None else "shop",
        )  # fmt: skip
        if shop is None:
            audit(actor, AuditLog.Action.DELIVERY_RETURNED, order, attempt, reason=reason)
        return attempt


def record_delivery(actor, pk, number, reason, cash=None):
    """Super Admin: the goods were handed over but the Driver cannot say so. Completes the order as any delivery
    does, with the exact cash confirmed where it was due."""
    with transaction.atomic():
        order, attempt = _locked(pk, number, None)
        if attempt.outcome == "delivered":
            if cash is not None and cash != attempt.cash_confirmed_iqd:
                refuse("amount_mismatch")
            return attempt
        _resolvable(attempt)
        attempt = _relock(order, attempt)
        _resolvable(attempt)
        cash = exact_cash(order, cash)
        was, paid = order.status, order.payment_status
        close(attempt, "delivered", cash_confirmed_iqd=cash)
        fulfillment.finish(
            order, actor, "delivery_recorded", "admin",
            also=[(order.shop.user_id, "shop_order_delivered", "order", order.pk),
                  (attempt.driver_id, DELIVERY_RECORDED, DELIVERY, attempt.pk)],
        )  # fmt: skip
        audit(
            actor, AuditLog.Action.DELIVERY_RECORDED, order, attempt, order_status=[was, order.status],
            payment_status=[paid, order.payment_status], reason=reason, **({} if cash is None else {"cash_iqd": cash}),
        )  # fmt: skip
        return attempt


def write_off(actor, pk, number, reason):
    """Super Admin: lost, damaged or never coming back. The whole order: see `checkout.write_off`. The reason stays
    in the audit log; the Customer and the shop see only that the goods were written off."""
    with transaction.atomic():
        order, attempt = _locked(pk, number, None)
        if attempt.outcome == "lost":
            return attempt
        _resolvable(attempt)
        attempt = _relock(order, attempt)
        _resolvable(attempt)
        was, paid, stock = order.status, order.payment_status, order.stock_state
        close(attempt, "lost")
        checkout.write_off(order, actor, "goods_written_off", also=[(attempt.driver_id, DELIVERY_WRITTEN_OFF, DELIVERY, attempt.pk)])
        audit(
            actor, AuditLog.Action.DELIVERY_WRITTEN_OFF, order, attempt, order_status=[was, order.status],
            payment_status=[paid, order.payment_status], stock_state=[stock, order.stock_state], reason=reason,
        )  # fmt: skip
        return attempt
