"""Which audience a notification belongs to, and what an account may see of it now (Stage 10.5).

Both are built from the legacy scopes and the message kinds, so they cannot drift apart:

- `customer`: the Customer's orders and custom requests, messages on the Customer's side, and review moderation and
  report notices (Stage 12.4);
- `shop` (the Artisan and applicant side): what the shop received, messages to the shop, and every other kind,
  which is the legacy default scope (review, specialty, selling and product moderation decisions). An unknown
  kind therefore lands here, as it does in the legacy list;
- `driver`: the Driver's own delivery notices (`delivery_*`), seen only by an account that is a Driver now.

Seeing is narrower than belonging. Decisions stay readable by the account they were sent to, applicant or former
Artisan alike. What the shop received needs the Artisan role now, and a message notice needs access to its
conversation (`messaging.access`, the predicate the inbox and the unread summary use). A hidden row is neither
deleted nor marked read: it comes back as it was when the access does."""

from django.db.models import Count, Q

from artisans.models import Notification
from artisans.notices import CONVERSATION, CUSTOMER_MESSAGE, MESSAGE_KINDS, driver_q, message_q, moderation_q
from artisans.views import SCOPES
from messaging import access

CUSTOMER, SHOP = access.CUSTOMER, access.SHOP
DRIVER = "driver"
AUDIENCES = (CUSTOMER, SHOP, DRIVER)
NOTHING = Q(pk__in=[])
SHOP_WORK = SCOPES["shop_orders"] | SCOPES["shop_custom"]  # about other people's requests to this shop


def is_driver(user):
    return bool(user.is_active and user.is_driver and not user.is_staff)


def audience_q(side):
    customer = SCOPES["orders"] | SCOPES["custom"] | Q(kind=CUSTOMER_MESSAGE) | moderation_q()
    if side == DRIVER:
        return driver_q()
    return customer if side == CUSTOMER else ~customer & ~driver_q()


def _direct(user, side):
    """The audience's notices that are not message notices, as far as this account may see them."""
    if side == DRIVER and not is_driver(user):
        return NOTHING
    q = audience_q(side) & ~message_q()
    if side == SHOP and not access.may_use(user, SHOP):
        q &= ~SHOP_WORK
    return q


def _messages(user, side):
    """The audience's message notices whose conversation this account can read now."""
    if side == DRIVER:  # messaging has no Driver side
        return NOTHING
    return audience_q(side) & Q(
        kind__in=MESSAGE_KINDS, target_type=CONVERSATION, target_id__in=access.conversations(user, side).values("pk")
    )


def visible_q(user, side):
    return _direct(user, side) | _messages(user, side)


def visible(user, side):
    return Notification.objects.filter(visible_q(user, side), user=user)


def markable(user, side):
    """What "mark all read" may touch: never a message notice, whose read state follows the conversation."""
    return Notification.objects.filter(_direct(user, side), user=user, read_at=None)


def unread_counts(user):
    """One query: unread notices and, among them, unread message notices, per audience. A `driver` entry appears
    only for a Driver."""
    sides = AUDIENCES if is_driver(user) else (CUSTOMER, SHOP)
    counts = {}
    for side in sides:
        counts[side] = Count("pk", filter=visible_q(user, side))
        if side != DRIVER:
            counts[f"{side}_messages"] = Count("pk", filter=_messages(user, side))
    found = Notification.objects.filter(user=user, read_at=None).aggregate(**counts)
    return {
        side: {"unread": found[side], "unread_messages": 0 if side == DRIVER else found[f"{side}_messages"]} for side in sides
    }
