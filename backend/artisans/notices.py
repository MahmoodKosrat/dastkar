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


# Delivery notices (Phase 11). `delivery_*` are the Driver's own: a third audience, in no legacy scope. The shop's
# are `shop_order_driver_*`, ordinary shop order notices.
DELIVERY = "delivery"  # `target_type` of a Driver's notice; `target_id` is the attempt's id
DELIVERY_OFFERED, DELIVERY_WITHDRAWN, DELIVERY_CANCELLED = "delivery_offered", "delivery_withdrawn", "delivery_cancelled"
DELIVERY_READY, DELIVERY_RETURNED = "delivery_ready", "delivery_returned"
DELIVERY_RECORDED, DELIVERY_WRITTEN_OFF = "delivery_recorded", "delivery_written_off"
DRIVER_KINDS = (
    DELIVERY_OFFERED, DELIVERY_WITHDRAWN, DELIVERY_CANCELLED, DELIVERY_READY, DELIVERY_RETURNED, DELIVERY_RECORDED,
    DELIVERY_WRITTEN_OFF,
)  # fmt: skip


# Review moderation and report notices (Phase 12.4). Customer-audience kinds: they are in no legacy scope, and the
# legacy default scope (the Artisan's decisions) leaves them out. `target_id` is the internal id of the reader's own
# review or report; the notification centre never sends it, only the opaque reference of a row the reader owns.
REVIEW_HIDDEN, REVIEW_RESTORED, REPORT_CLOSED = "review_hidden", "review_restored", "report_closed"
REVIEW_TARGET, REPORT_TARGET = "review", "report"  # `target_type` of those notices
MODERATION_KINDS = (REVIEW_HIDDEN, REVIEW_RESTORED, REPORT_CLOSED)


def moderation_q():
    """The kinds that belong to the Customer audience for review moderation and report closure."""
    return Q(kind__in=MODERATION_KINDS)


def driver_q():
    """Every kind that belongs to the Driver audience."""
    return Q(kind__startswith="delivery_")


def message_q():
    """Every kind owned by messaging."""
    q = Q()
    for prefix in MESSAGE_PREFIXES:
        q |= Q(kind__startswith=prefix)
    return q
