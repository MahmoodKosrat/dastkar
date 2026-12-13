"""What the notification centre returns: an allowlist. No free text, no account, order or conversation detail
beyond what is needed to name the event and open its screen. A message notice carries only the conversation's
opaque reference; its internal id never leaves the server."""

from artisans.notices import MESSAGE_KINDS
from messaging import access

# The kinds that name an order or a request; their stored text is only its number. A kind that is not listed,
# even one that starts like these, gets neither a number nor a target.
ORDERS = frozenset((
    "order_confirmed", "order_preparing", "order_out", "order_ready", "order_delivered", "order_rejected",
    "order_cancelled", "order_admin_cancelled", "order_expired", "order_refunded",
    "shop_order_placed", "shop_order_paid", "shop_order_expired", "shop_order_cancelled", "shop_order_admin",
))  # fmt: skip
REQUESTS = frozenset((
    "custom_quoted", "custom_quote_revised", "custom_quote_withdrawn", "custom_quote_expired", "custom_declined",
    "custom_expired", "shop_custom_new", "shop_custom_quote_declined", "shop_custom_quote_expired",
    "shop_custom_withdrawn", "shop_custom_expired",
))  # fmt: skip
PRODUCTS = frozenset(("product_removed", "product_restored"))
TARGET_OF = {"order": ORDERS, "custom_request": REQUESTS, "product": PRODUCTS}


def items(rows, user, side):
    """One query for the conversation references of the whole page, none per row."""
    wanted = [n.target_id for n in rows if n.kind in MESSAGE_KINDS]
    refs = dict(access.conversations(user, side).filter(pk__in=wanted).values_list("pk", "ref")) if wanted else {}
    artisan = access.may_use(user, access.SHOP)
    return [_item(n, side, refs, artisan) for n in rows]


def _item(n, side, refs, artisan):
    message = n.kind in MESSAGE_KINDS
    if message:
        target = {"type": "conversation", "ref": refs[n.target_id]} if n.target_id in refs else None
    elif n.target_id and n.kind in TARGET_OF.get(n.target_type, ()) and (artisan or n.kind not in PRODUCTS):
        # The product is the Artisan's own: without the role the notice stays, and names nothing.
        target = {"type": n.target_type, "id": n.target_id}
    else:
        target = None  # older rows have none: the app opens the matching list
    return {
        "id": n.pk, "kind": n.kind, "audience": side, "created_at": n.created_at,
        "activity_at": n.activity_at or n.created_at, "read": bool(n.read_at), "can_mark_read": not message,
        "target": target, "number": n.message if n.kind in ORDERS | REQUESTS else None,
    }  # fmt: skip
