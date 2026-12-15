"""Who may review what: the Customer's delivered ordinary purchases.

A purchase qualifies when its order is the Customer's, has reached `delivered`, belongs to a shop the Customer
does not own, the line is an ordinary product line, and the order has a `delivered` timeline event. That event
(the earliest one, should there ever be two) is the only clock: a line without it never qualifies. Nothing about
the purchase is taken from the client, and the product's visibility, shop and owner today play no part.

Permanent in PostgreSQL: the review's purchase belongs to its Customer and product, is delivered, was not made from
the Customer's own shop, and has the stored delivery time; lines and the order's owner never change (orders 0002);
a delivered order stays delivered (reviews 0001). What rests on the order services: that `delivered` is reached
only through `fulfillment.finish`, which also writes the event, and that `own_product` and `own_shop` refuse
self-purchase at ordering."""

from datetime import timedelta

from django.db.models import Min, OuterRef, Subquery

from orders.models import OrderEvent, OrderItem

CREATION_WINDOW = timedelta(days=90)


def delivered_at():
    """The delivery event's time of the line's order, as a subquery (null when the order has none)."""
    events = OrderEvent.objects.filter(order_id=OuterRef("order_id"), to_status="delivered").order_by().values("order_id")
    return Subquery(events.annotate(first=Min("created_at")).values("first"))


def qualifying(customer_id, product_ids=None):
    """The Customer's qualifying lines, each with `delivered_at`. Newest delivery first, then the highest id."""
    rows = (
        OrderItem.objects.filter(
            order__customer_id=customer_id, order__status="delivered", product__isnull=False, custom__isnull=True
        )
        .exclude(order__shop__user_id=customer_id)
        .annotate(delivered_at=delivered_at())
        .filter(delivered_at__isnull=False)
    )  # fmt: skip
    if product_ids is not None:
        rows = rows.filter(product_id__in=product_ids)
    return rows.order_by("-delivered_at", "-id")


def anchor_for(customer_id, product_id, now):
    """(line, status): the latest qualifying line of this product and `"ok"`, `"window"` when even it is older than
    the creation window, or (None, `"none"`). Created only when `now` is strictly before delivery plus 90 days."""
    line = qualifying(customer_id, [product_id]).first()
    if line is None:
        return None, "none"
    return line, "ok" if now < line.delivered_at + CREATION_WINDOW else "window"
