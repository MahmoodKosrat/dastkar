"""What the messaging API returns (Stage 10.3): explicit allowlists, one per side, and nothing else.

No internal id of a conversation, message or account, no fingerprint, no idempotency key and no Customer identity
ever reaches the shop's side: a custom conversation shows the shop only the request's own number, a general one
only a code taken from the conversation's random reference. A product or an order a message points to is judged
again for this viewer on every display; one that is no longer visible becomes a placeholder with no title and no
detail. Builders take rows loaded by `reading` and query nothing per row."""

from artisans.products import public_products
from customorders.models import Quote

from . import reading
from .access import CUSTOMER
from .models import Conversation, Message


def counterpart(c, side):
    """Who is on the other end, safe for this viewer. The shop's side gets no name, contact or id."""
    if side == CUSTOMER:
        return {"kind": "shop", "name": c.shop.business_name, "code": c.shop.slug}
    return {"kind": "customer", "name": None, "code": c.request.number if c.kind == "custom" else c.ref[:6]}


def inbox_row(c, side, judged):
    """One inbox line. `c` came from `reading.inbox` (so it has `unread_count`)."""
    mine = side == CUSTOMER
    writable, reason = judged[c.pk]
    return {
        "ref": c.ref, "kind": c.kind, "side": side, "counterpart": counterpart(c, side), "preview": c.last_preview,
        "last_from_me": c.last_side == side, "last_activity_at": c.last_activity_at, "last_seq": c.last_seq,
        "unread": c.unread_count > 0, "unread_count": c.unread_count, "writable": writable, "read_only_reason": reason,
        "closed_by_me": bool(c.customer_closed_at if mine else c.shop_closed_at),
        "closed_by_other": bool(c.shop_closed_at if mine else c.customer_closed_at),
    }  # fmt: skip


def _order_data(order):
    return {"type": "order", "available": True, "id": order.pk, "number": order.number, "status": order.status}


def context(c, side):
    """The conversation's own context, built from what the viewer may know."""
    if c.kind == "shop":
        return {"type": "shop", "shop": {"slug": c.shop.slug, "name": c.shop.business_name} if side == CUSTOMER else None}
    r = c.request
    made = Quote.objects.filter(request=r, status="accepted").select_related("order").first()
    return {
        "type": "custom", "request": {"id": r.pk, "number": r.number, "status": r.status},
        "order": _order_data(made.order) if made and made.order else None,
    }  # fmt: skip


def detail(c, side, state):
    """The conversation page header. `state` is `services.state`: read marker, last sequence, first unread."""
    judged = reading.judge([c], side)[c.pk]
    data = {
        "ref": c.ref, "kind": c.kind, "side": side, "counterpart": counterpart(c, side), "context": context(c, side),
        "writable": judged[0], "read_only_reason": judged[1], "created_at": c.created_at, "last_activity_at": c.last_activity_at,
        **state,
    }  # fmt: skip
    # A shop that is not public can still be written to about an active order (structural only).
    data["order_exception"] = bool(judged[1] == "shop_not_public" and reading.order_exception(c))
    return data


def messages(page, c, side):
    """Message items in the order given, with references judged again for this viewer."""
    wanted = {m.product_id for m in page if m.product_id}
    visible = {p["pk"]: p for p in public_products().filter(pk__in=wanted).values("pk", "title", "price_iqd")} if wanted else {}
    return [_message(m, c, side, visible) for m in page]


def _message(m, c, side, visible):
    reference = None
    if m.product_id:
        shown = visible.get(m.product_id)
        reference = {"type": "product", "available": True, "id": shown["pk"], "title": shown["title"], "price_iqd": shown["price_iqd"]} if shown else {"type": "product", "available": False}
    elif m.order_id:
        o = m.order
        pair = o.customer_id == c.customer_id and o.shop_id == c.shop_id
        reference = _order_data(o) if pair else {"type": "order", "available": False}
    return {"seq": m.seq, "side": m.side, "mine": m.side == side, "body": m.body, "created_at": m.created_at, "reference": reference}


def sent(result, side):
    """A message just accepted (or replayed): the item and `prev_seq`, for a client that must fetch a gap first."""
    c = Conversation.objects.select_related("customer", "shop__user", "request").get(pk=result.conversation.pk)
    m = Message.objects.select_related("order").get(pk=result.message.pk)
    return {"message": {**messages([m], c, side)[0], "prev_seq": result.prev_seq}, "replayed": result.replayed}, c
