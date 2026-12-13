"""What the API reads (Stage 10.3): no writes, no locks, never a second copy of a business rule.

`judge` answers "may this conversation be written to now?" for a whole page of conversations in a bounded number
of queries (never one per row). It follows the same order as `services._write` and `services._judge`: the other
account, then closure, then the context. It is a *hint for a screen*: a send judges every rule again under its
locks, and `test_api.py` checks that the hint and the real send agree. The inbox, the history and the detail all
load through the participant predicate in `access.py`, so a counter and a list can never disagree."""

import base64
import binascii
import json
import re
from datetime import datetime, timezone as utc

from django.db.models import Count, IntegerField, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from rest_framework.exceptions import NotFound

from artisans.shop import public_profiles
from customorders.models import CustomRequest, Quote
from orders.models import Order
from orders.services import fail

from . import access
from .access import CUSTOMER, SHOP
from .models import Conversation, Message

DEFAULT_LIMIT, MAX_LIMIT = 30, 50
MAX_SEQ = 2**31 - 1


def other(side):
    return SHOP if side == CUSTOMER else CUSTOMER


def rows():
    """Conversations with everything a presentation needs, so nothing queries per row."""
    return Conversation.objects.select_related("customer", "shop__user", "request")


def find(user, ref):
    """The conversation and the viewer's side, or 404: a stranger, staff, a lost role and a missing conversation
    are indistinguishable."""
    conversation = rows().filter(ref=ref).first() if isinstance(ref, str) and access.REF.fullmatch(ref) else None
    side = access.side_of(user, conversation) if conversation else None
    if side is None:
        raise NotFound()
    return conversation, side


# --- Writability ------------------------------------------------------------------------------------------------


def judge(conversations, side):
    """{conversation pk: (writable, reason)} for conversations the viewer is on `side` of. Reasons: the Stage 10.1
    ones (`participant_unavailable`, `shop_not_public`, `not_eligible`, `context_closed`) and `conversation_closed`."""
    shop_ids = {c.shop_id for c in conversations if c.kind == "shop"}
    public = set(public_profiles().filter(pk__in=shop_ids).values_list("pk", flat=True)) if shop_ids else set()
    custom = [c for c in conversations if c.kind == "custom"]
    open_ = [c for c in custom if c.request.status in CustomRequest.OPEN]
    approved = set()
    if open_:
        approved = set(
            _usable_specialties().filter(profile_id__in={c.shop_id for c in open_}, subcategory_id__in={c.request.subcategory_id for c in open_})
            .values_list("profile_id", "subcategory_id")
        )  # fmt: skip
    ordered = [c for c in custom if c.request.status == "ordered"]
    linked = {}
    if ordered:
        linked = dict(Quote.objects.filter(request_id__in=[c.request_id for c in ordered], status="accepted").values_list("request_id", "order__status"))
    result = {}
    for c in conversations:
        counterpart = c.shop.user if other(side) == SHOP else c.customer
        if not access.may_use(counterpart, other(side)):
            result[c.pk] = (False, "participant_unavailable")
        elif c.customer_closed_at or c.shop_closed_at:
            result[c.pk] = (False, "conversation_closed")
        elif c.kind == "shop":
            live = c.shop_id in public
            result[c.pk] = (live, None if live else "shop_not_public")
        elif c.request.status in CustomRequest.OPEN:
            eligible = not c.shop.restricted_at and (c.shop_id, c.request.subcategory_id) in approved
            result[c.pk] = (eligible, None if eligible else "not_eligible")
        else:
            state = linked.get(c.request_id) if c.request.status == "ordered" else None
            live = state is not None and state not in Order.TERMINAL
            result[c.pk] = (live, None if live else "context_closed")
    return result


def _usable_specialties():
    from artisans.models import ApprovedSpecialty

    return ApprovedSpecialty.objects.filter(
        subcategory__is_active=True, subcategory__archived_at=None, subcategory__category__is_active=True, subcategory__category__archived_at=None
    )  # fmt: skip


def order_exception(conversation):
    """For a general conversation whose shop is not public: whether an active ordinary order of the pair still
    allows a message that references it (a structural exception; the server cannot read the message's purpose)."""
    custom_made = Quote.objects.filter(order__isnull=False).values("order_id")
    return (
        Order.objects.filter(customer_id=conversation.customer_id, shop_id=conversation.shop_id)
        .exclude(status__in=Order.TERMINAL).exclude(pk__in=custom_made).exists()
    )  # fmt: skip


# --- Cursors ----------------------------------------------------------------------------------------------------


def digits(value, low, high):
    """The number in a query parameter, or None. The length is judged first: Python refuses to convert
    thousands of digits, which would be a server error."""
    if not isinstance(value, str) or len(value) > len(str(high)) or not value.isascii() or not value.isdigit():
        return None
    return int(value) if low <= int(value) <= high else None


def number(name, value, minimum):
    """A sequence parameter: digits only, within range, else a stable `invalid_cursor`."""
    found = digits(value, minimum, MAX_SEQ)
    if found is None:
        fail(name, "invalid_cursor", "That is not a valid position in this conversation.")
    return found


def limit_of(params):
    value = params.get("limit")
    if value is None:
        return DEFAULT_LIMIT
    found = digits(value, 1, MAX_LIMIT)
    if found is None:
        fail("limit", "invalid", f"Use a whole number from 1 to {MAX_LIMIT}.")
    return found


def only_params(params, allowed):
    for name in params:
        if name not in allowed:
            fail(name, "unknown", "This parameter is not accepted.")


def _encode(moment, ref):
    raw = json.dumps([moment.astimezone(utc.utc).isoformat(), ref], separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _decode(cursor):
    bad = lambda: fail("cursor", "invalid_cursor", "That page position is not valid.")  # noqa: E731
    if not isinstance(cursor, str) or not 1 <= len(cursor) <= 120 or not re.fullmatch(r"[A-Za-z0-9_-]+", cursor):
        bad()
    try:
        moment, ref = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        moment = datetime.fromisoformat(moment)
    except (binascii.Error, ValueError, TypeError, UnicodeDecodeError):
        bad()
    if moment.tzinfo is None or not isinstance(ref, str) or not access.REF.fullmatch(ref):
        bad()
    return moment, ref


# --- Inbox ------------------------------------------------------------------------------------------------------


def inbox(user, side, cursor, limit):
    """One page of the viewer's conversations on one side, newest activity first: `(rows, next_cursor)`. Keyset on
    (last_activity_at descending, ref ascending); the cursor holds a time and a public reference, never an id.
    Every row carries `unread_count` from one correlated subquery, so a page is a fixed number of queries."""
    if not access.may_use(user, side):
        return [], None
    marker = "customer_read_seq" if side == CUSTOMER else "shop_read_seq"
    incoming = (
        Message.objects.filter(conversation=OuterRef("pk"), side=other(side), seq__gt=OuterRef(marker))
        .order_by().values("conversation").annotate(n=Count("pk")).values("n")
    )  # fmt: skip
    queryset = access.conversations(user, side).select_related("customer", "shop__user", "request").annotate(
        unread_count=Coalesce(Subquery(incoming, output_field=IntegerField()), 0)
    )
    if cursor is not None:
        moment, ref = _decode(cursor)
        queryset = queryset.filter(Q(last_activity_at__lt=moment) | Q(last_activity_at=moment, ref__gt=ref))
    page = list(queryset.order_by("-last_activity_at", "ref")[: limit + 1])
    more = len(page) > limit
    page = page[:limit]
    return page, (_encode(page[-1].last_activity_at, page[-1].ref) if more else None)


# --- History ----------------------------------------------------------------------------------------------------


def history(conversation, before, after, limit):
    """One page of messages in ascending `seq`: the newest `limit` (neither parameter), the `limit` just below
    `before`, or the `limit` just above `after`. Keyed on the sequence alone, so a message that arrives meanwhile
    can neither repeat nor hide one. Returns `(messages, has_older, has_newer)`."""
    query = Message.objects.filter(conversation=conversation).select_related("order")
    if after is not None:
        page = list(query.filter(seq__gt=after).order_by("seq")[: limit + 1])
        newer, page = len(page) > limit, page[:limit]
        return page, (page[0].seq if page else after + 1) > 1, newer
    if before is not None:
        query = query.filter(seq__lt=before)
    page = list(query.order_by("-seq")[: limit + 1])
    older, page = len(page) > limit, page[:limit][::-1]
    return page, older, before is not None and before <= conversation.last_seq
