"""A small marketplace for the review tests, on the messaging World (one approved shop, Customers, a published
product, ordinary orders) with a way to deliver an order at a chosen time. Not a test module."""

from datetime import timedelta
from unittest import mock

from django.utils import timezone

from messaging.helpers import World
from orders import fulfillment
from orders.models import Order, OrderEvent, OrderItem

NOW = timezone.now


class Market(World):
    """Mix into a TestCase or TransactionTestCase and call `self.build()`."""

    def deliver(self, customer, product=None, when=None):
        """A placed pickup order taken all the way to `delivered`. `when` is the time of the delivery event."""
        order = self.order(customer, product)
        for action in ("confirm", "prepare", "ready"):
            fulfillment.act(self.owner, order.pk, action)
        if when is None:
            fulfillment.act(self.owner, order.pk, "complete")
        else:
            with mock.patch("django.utils.timezone.now", return_value=when):
                fulfillment.act(self.owner, order.pk, "complete")
        return Order.objects.get(pk=order.pk)

    def line(self, order):
        return OrderItem.objects.get(order=order)

    def forged_order(self, customer, status="delivered", event_at=None, product=None, quantity=1):
        """A delivered order written straight into the tables, for what the services never allow (the shop's own
        purchase, no delivery event, a wrong event time). `event_at` None writes no event."""
        product = product or self.product
        key = f"forged-{Order.objects.count():016d}"
        order = Order.objects.create(
            customer=customer, shop=self.shop, shop_name="S", shop_phone="07501234567", status=status, payment_method="cod",
            payment_status={"delivered": "paid", "cancelled": "voided"}.get(status, "unpaid"),
            stock_state={"delivered": "consumed", "cancelled": "released"}.get(status, "held"),
            fulfillment="pickup", pickup_instructions="Ring", subtotal_iqd=100 * quantity, delivery_fee_iqd=0, total_iqd=100 * quantity,
            idempotency_key=key, fingerprint="f",
        )  # fmt: skip
        OrderItem.objects.create(
            order=order, product=product, title="Bowl", subcategory_names={}, list_price_iqd=100, unit_price_iqd=100,
            quantity=quantity, line_total_iqd=100 * quantity, production_mode="ready_made",
        )  # fmt: skip
        if event_at is not None:
            with mock.patch("django.utils.timezone.now", return_value=event_at):  # events are never updated: stamp it on creation
                OrderEvent.objects.create(order=order, actor=None, from_status="ready_for_pickup", to_status="delivered")
        return order


def ago(**kw):
    return NOW() - timedelta(**kw)
