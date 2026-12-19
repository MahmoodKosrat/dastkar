"""What the notification centre returns: an allowlist. No free text, no account, order or conversation detail
beyond what is needed to name the event and open its screen. A message notice carries only the conversation's
opaque reference; its internal id never leaves the server."""

from artisans.notices import DELIVERY, DRIVER_KINDS, MESSAGE_KINDS, MODERATION_KINDS, REPORT_CLOSED, REPORT_TARGET, REVIEW_TARGET
from deliveries.driver import mine
from messaging import access
from moderation.models import Report
from reviews.models import Review

from .audience import is_driver

# The kinds that name an order or a request; their stored text is only its number. A kind that is not listed,
# even one that starts like these, gets neither a number nor a target.
ORDERS = frozenset((
    "order_confirmed", "order_preparing", "order_out", "order_ready", "order_delivered", "order_rejected",
    "order_cancelled", "order_admin_cancelled", "order_expired", "order_refunded",
    "shop_order_placed", "shop_order_paid", "shop_order_expired", "shop_order_cancelled", "shop_order_admin",
    "shop_order_driver_accepted", "shop_order_driver_declined", "shop_order_driver_released",
    "shop_order_admin_offer", "shop_order_admin_withdraw",
    "order_delivery_failed", "order_delivery_returned", "order_delivery_interrupted", "shop_order_collected", "shop_order_delivered",
    "shop_order_delivery_failed", "shop_order_driver_revoked", "shop_order_admin_return",
))  # fmt: skip
REQUESTS = frozenset((
    "custom_quoted", "custom_quote_revised", "custom_quote_withdrawn", "custom_quote_expired", "custom_declined",
    "custom_expired", "shop_custom_new", "shop_custom_quote_declined", "shop_custom_quote_expired",
    "shop_custom_withdrawn", "shop_custom_expired",
))  # fmt: skip
PRODUCTS = frozenset(("product_removed", "product_restored"))
DELIVERIES = frozenset(DRIVER_KINDS)
TARGET_OF = {"order": ORDERS, "custom_request": REQUESTS, "product": PRODUCTS, DELIVERY: DELIVERIES}


def items(rows, user, side):
    """One query for the conversation references of the whole page, none per row."""
    wanted = [n.target_id for n in rows if n.kind in MESSAGE_KINDS]
    refs = dict(access.conversations(user, side).filter(pk__in=wanted).values_list("pk", "ref")) if wanted else {}
    artisan = access.may_use(user, access.SHOP)
    moderated = _moderated(rows, user)
    offered = [n.target_id for n in rows if n.kind in DELIVERIES]
    # A Driver's notice opens only the reader's own attempt, while they are a Driver and it is not revoked.
    own = set(mine(user).filter(pk__in=offered).values_list("pk", flat=True)) if offered and is_driver(user) else set()
    return [_item(n, side, refs, artisan, own, moderated) for n in rows]


def _moderated(rows, user):
    """{(target type, internal id): opaque reference} for the review and report notices of the page, from at most two
    queries limited to the reader's own reviews and reports. The internal id never leaves; a row that is not the
    reader's own gets no target."""
    reviews = [n.target_id for n in rows if n.kind in MODERATION_KINDS and n.kind != REPORT_CLOSED and n.target_id]
    reports = [n.target_id for n in rows if n.kind == REPORT_CLOSED and n.target_id]
    out = {}
    if reviews:
        out.update({(REVIEW_TARGET, pk): ref for pk, ref in Review.objects.filter(customer=user, pk__in=reviews).values_list("pk", "ref")})
    if reports:
        out.update({(REPORT_TARGET, pk): ref for pk, ref in Report.objects.filter(reporter=user, pk__in=reports).values_list("pk", "ref")})
    return out


def _item(n, side, refs, artisan, own, moderated):
    message = n.kind in MESSAGE_KINDS
    if message:
        target = {"type": "conversation", "ref": refs[n.target_id]} if n.target_id in refs else None
    elif n.kind in MODERATION_KINDS:
        ref = moderated.get((n.target_type, n.target_id))
        target = {"type": n.target_type, "ref": ref} if ref else None  # no text and no id: the app opens the reader's own item
    elif (n.target_id and n.kind in TARGET_OF.get(n.target_type, ()) and (artisan or n.kind not in PRODUCTS)
          and (n.kind not in DELIVERIES or n.target_id in own)):
        # The product is the Artisan's own: without the role the notice stays, and names nothing.
        target = {"type": n.target_type, "id": n.target_id}
    else:
        target = None  # older rows have none: the app opens the matching list
    return {
        "id": n.pk, "kind": n.kind, "audience": side, "created_at": n.created_at,
        "activity_at": n.activity_at or n.created_at, "read": bool(n.read_at), "can_mark_read": not message,
        "target": target, "number": n.message if n.kind in ORDERS | REQUESTS | DELIVERIES else None,
    }  # fmt: skip
