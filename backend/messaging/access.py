"""Who may see a conversation. One predicate, used by every read (and later by the inbox, the unread summary and
the notification centre as a subquery), so those counts can never disagree.

Customer side: an active, non-staff account (Artisans and Drivers keep their Customer capabilities).
Shop side: the same, **and** the account currently holds the Artisan role, and it owns the conversation's shop
(the approved `BusinessProfile`). Never `IsApprovedArtisan` or ownership alone. Staff never qualify: an Admin
or the Super Admin has no routine access to private messages. A counterpart that became unavailable does not
remove anybody's read access."""

import re

from django.db.models import F, Q

from .models import Conversation, Message

CUSTOMER, SHOP = Message.Side.CUSTOMER, Message.Side.SHOP
REF = re.compile(r"[A-Za-z0-9_-]{1,24}")  # checked before any query: PostgreSQL cannot even hold a NUL


def may_use(user, side):
    """Whether this account can act on that side at all right now."""
    if not (user and user.is_authenticated and user.is_active and not user.is_staff):
        return False
    return side == CUSTOMER or bool(user.is_artisan)


def side_of(user, conversation):
    """The side this account is on, or None. Judged from ids and the current account flags."""
    if user.pk == conversation.customer_id:
        side = CUSTOMER
    elif user.pk == conversation.shop.user_id:
        side = SHOP
    else:
        return None
    return side if may_use(user, side) else None


def conversations(user, side):
    """The conversations this account can read on one side, as a queryset suitable for subqueries."""
    if not may_use(user, side):
        return Conversation.objects.none()
    return Conversation.objects.filter(Q(customer=user) if side == CUSTOMER else Q(shop__user=user))


def unread_q(side):
    """Conversations with a message from the other side above this side's read marker."""
    if side == CUSTOMER:
        return Q(last_shop_seq__gt=F("customer_read_seq"))
    return Q(last_customer_seq__gt=F("shop_read_seq"))


def unread_count(user, side):
    """The badge: conversations (not messages) with unread incoming messages, among those readable now."""
    return conversations(user, side).filter(unread_q(side)).count()
