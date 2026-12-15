"""What the Customer's own order responses say about reviewing (additive): per line `can_review`, `review_until`
and the Customer's own `review` of that product. Only the latest qualifying purchase of a product offers a review,
so repeat purchases show no second opportunity; a product already reviewed shows the review on every line."""

from django.utils import timezone

from .eligibility import CREATION_WINDOW, qualifying
from .models import Review
from .output import state_of


def add(user, orders, payloads, now=None):
    """Adds the keys to every line of `payloads` (the dicts of `checkout.order_data` for `orders`, in order)."""
    now = now or timezone.now()
    for payload in payloads:
        for line in payload["items"]:
            line.update(can_review=False, review_until=None, review=None)
    delivered = [(o, p) for o, p in zip(orders, payloads) if o.status == "delivered"]
    products = {line["product"] for _, p in delivered for line in p["items"] if line["product"]}
    if not products:
        return
    mine = {r.product_id: r for r in Review.objects.filter(customer_id=user.pk, product_id__in=products)}
    newest = {}
    for item in qualifying(user.pk, products):  # newest delivery first: the first of a product is its latest purchase
        newest.setdefault(item.product_id, item)
    for order, payload in delivered:
        for line in payload["items"]:
            review = mine.get(line["product"])
            if review is not None:
                line["review"] = {"ref": review.ref, "rating": review.rating, "state": state_of(review), "version": review.version}
                continue
            item = newest.get(line["product"])
            if item is not None and item.order_id == order.pk and now < item.delivered_at + CREATION_WINDOW:
                line["can_review"], line["review_until"] = True, item.delivered_at + CREATION_WINDOW
