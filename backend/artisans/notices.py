"""The vocabulary of `Notification` kinds that other apps write, owned here so that `artisans` never imports
them (the same precedent as the `order_`, `shop_order_`, `custom_` and `shop_custom_` prefixes in views.py).

Message notices (Phase 10) are grouped: one unread row per recipient and conversation. Their read state is
the conversation's read marker, never the row, so they belong to no legacy scope and legacy bulk mark-read
must not touch them."""

from django.db.models import Q

CUSTOMER_MESSAGE = "message_new"  # the Customer side of a conversation
SHOP_MESSAGE = "shop_message_new"  # the shop owner's side
MESSAGE_KINDS = (CUSTOMER_MESSAGE, SHOP_MESSAGE)
MESSAGE_PREFIXES = ("message_", "shop_message_")
CONVERSATION = "conversation"  # `target_type` of a message notice; `target_id` is the conversation's id


def message_q():
    """Every kind owned by messaging."""
    q = Q()
    for prefix in MESSAGE_PREFIXES:
        q |= Q(kind__startswith=prefix)
    return q
