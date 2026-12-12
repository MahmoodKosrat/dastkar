"""Messaging services (Stage 10.2): the only way a conversation or a message changes.

Everything here follows the approved Stage 10.1 architecture. `locking.py` holds the lock sequences; every rule
is read again **after** the locks, so a restriction, a suspension, a role change, a catalog change or an order
reaching its end that committed first is seen, and one that commits after is simply later. A participant who
lost access gets `404` and changes nothing, including for close, reopen and read acknowledgements.

Errors follow the project's envelope: 400 field codes through `fail`, 404 `not_found`, and 409 `Conflict` codes:
`read_only` (with `.reason`), `conversation_closed`, `awaiting_reply`, `message_limit`, `conversation_limit`,
`idempotency_conflict`, `try_again`. Messaging never changes an order, a request, a quotation or a shop."""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied

from accounts.models import User
from artisans.eligibility import publishing_eligibility
from artisans.models import BusinessProfile, Notification
from artisans.notices import CONVERSATION, CUSTOMER_MESSAGE, MESSAGE_KINDS, SHOP_MESSAGE
from artisans.products import public_products
from artisans.shop import public_profiles
from customorders.models import CustomRequest, Quote
from orders.models import Order
from orders.services import Conflict, fail

from . import locking, validation
from .access import CUSTOMER, REF, SHOP, may_use, side_of
from .locking import Plan, Stale
from .models import Conversation, Message

DAILY_MESSAGES = 200  # per sender, per conversation, in any rolling 24 hours
UNANSWERED = 10  # consecutive messages by one side without an answer
DAILY_CREATIONS = 20  # new shop conversations a Customer starts by shop slug, in any rolling 24 hours
WINDOW = timedelta(hours=24)
KEY = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
START_FIELDS = {"kind", "shop", "request", "order", "product", "body"}
SEND_FIELDS = {"order", "product", "body"}


class ReadOnly(Conflict):
    """The conversation can be read but not written to now; `reason` says why (for the app to word)."""

    def __init__(self, reason):
        super().__init__("This conversation is read-only.", code="read_only")
        self.reason = reason


@dataclass
class Sent:
    conversation: Conversation
    message: Message
    replayed: bool  # the key had already made this message: nothing was written now
    prev_seq: int  # the message before this one: a client that lacks it fetches the gap before it acknowledges


# --- Input ---------------------------------------------------------------------------------------------------


def _key(value):
    if not isinstance(value, str) or not KEY.match(value):
        fail("idempotency_key", "invalid", "Send an Idempotency-Key header of 16 to 64 letters, digits, - or _.")
    return value


def _id(name, value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        fail(name, "invalid", "Send a number.")
    return value


def _clean(data, allowed):
    if not isinstance(data, dict):
        fail("non_field_errors", "invalid", "Send an object.")
    for name in data:
        if name not in allowed:
            fail(name, "unknown", "This field is not accepted.")
    return data


def _fingerprint(op, target, body, product, order):
    """Every meaningful normalised input, as the client sent it: the operation, its target, the body and both
    references. The same key with anything different is a conflict, never a second message."""
    text = json.dumps({"op": op, "target": target, "body": body, "product": product, "order": order}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


# --- Unlocked looks (they choose a lock sequence; nothing here is trusted afterwards) ---------------------------


def _conversation(user, ref):
    conversation = Conversation.objects.select_related("shop").filter(ref=ref).first() if isinstance(ref, str) and REF.fullmatch(ref) else None
    side = side_of(user, conversation) if conversation else None
    if side is None:
        raise NotFound()  # a stranger, a lost role and a missing conversation look the same
    return conversation, side


def _linked_order(request_id):
    return Quote.objects.filter(request_id=request_id, status="accepted").values_list("order_id", flat=True).first()


def _custom_plan(user, request, side, existing):
    ordered = request.status == "ordered"
    return Plan(
        sequence="O" if ordered else "C", kind="custom", origin="request", side=side, customer_id=request.customer_id,
        shop_id=request.shop_id, owner_id=request.shop.user_id, request_id=request.pk, subcategory_id=request.subcategory_id,
        order_id=_linked_order(request.pk) if ordered else None, existing_pk=existing,
    )  # fmt: skip


def _plan_start(user, data):
    kind, slug, order_id = data.get("kind"), data.get("shop"), _id("order", data.get("order"))
    request_id, product_id = _id("request", data.get("request")), _id("product", data.get("product"))
    if kind == "custom":
        if slug is not None or order_id is not None or product_id is not None:
            fail("kind", "not_allowed", "A custom conversation names only its request.")
        request = CustomRequest.objects.select_related("shop").exclude(status="draft").filter(pk=request_id).first()
        side = None
        if request:
            side = CUSTOMER if user.pk == request.customer_id else SHOP if user.pk == request.shop.user_id else None
        if side is None or not may_use(user, side):
            raise NotFound()
        existing = Conversation.objects.filter(kind="custom", request=request).values_list("pk", flat=True).first()
        return _custom_plan(user, request, side, existing)
    if kind != "shop" or request_id is not None or (slug is None) == (order_id is None):
        fail("kind", "invalid", "Start a shop conversation with a shop or an order, or a custom one with a request.")
    if slug is not None:  # a Customer picks a public shop
        if not isinstance(slug, str) or not may_use(user, CUSTOMER):
            raise PermissionDenied() if isinstance(slug, str) else NotFound()
        shop = public_profiles().select_related("user").filter(slug=slug).first() if slug.isprintable() else None  # no NUL or surrogate
        if shop is None:
            raise NotFound()  # a hidden shop is not there
        if shop.user_id == user.pk:
            fail("shop", "own_shop", "You cannot message your own shop.")
        existing = Conversation.objects.filter(kind="shop", customer=user, shop=shop).values_list("pk", flat=True).first()
        return Plan(
            sequence="P" if product_id else "G", side=CUSTOMER, customer_id=user.pk, shop_id=shop.pk, owner_id=shop.user_id,
            product_id=product_id, existing_pk=existing, by_slug=existing is None,
        )  # fmt: skip
    if product_id is not None:
        fail("product", "not_allowed", "Start from an order or a shop, not both.")
    order = Order.objects.select_related("shop").filter(pk=order_id).first()
    side = None
    if order:
        side = CUSTOMER if user.pk == order.customer_id else SHOP if user.pk == order.shop.user_id else None
    if side is None or not may_use(user, side):
        raise NotFound()
    request_of = Quote.objects.filter(order_id=order.pk).values_list("request_id", flat=True).first()
    if request_of:  # a custom order is discussed in its request's conversation, never in a second one
        request = CustomRequest.objects.select_related("shop").get(pk=request_of)
        existing = Conversation.objects.filter(kind="custom", request=request).values_list("pk", flat=True).first()
        return _custom_plan(user, request, side, existing)
    existing = Conversation.objects.filter(kind="shop", customer_id=order.customer_id, shop_id=order.shop_id).values_list("pk", flat=True).first()
    return Plan(
        sequence="O", origin="order", side=side, customer_id=order.customer_id, shop_id=order.shop_id, owner_id=order.shop.user_id,
        order_id=order.pk, existing_pk=existing,
    )  # fmt: skip


def _plan_send(user, ref, data):
    conversation, side = _conversation(user, ref)
    order_id, product_id = _id("order", data.get("order")), _id("product", data.get("product"))
    if order_id is not None and product_id is not None:
        fail("order", "invalid_reference", "A message references a product or an order, not both.")
    base = dict(
        side=side, customer_id=conversation.customer_id, shop_id=conversation.shop_id, owner_id=conversation.shop.user_id,
        existing_pk=conversation.pk, kind=conversation.kind,
    )  # fmt: skip
    if conversation.kind == "custom":
        if product_id is not None:
            fail("product", "not_allowed", "A custom conversation carries no product reference.")
        request = CustomRequest.objects.select_related("shop").get(pk=conversation.request_id)
        plan = _custom_plan(user, request, side, conversation.pk)
        if order_id is not None:
            plan.order_id = order_id if plan.sequence == "O" and order_id == plan.order_id else fail("order", "invalid_reference", "Not this conversation's order.")
        return plan
    if order_id is not None:
        return Plan(sequence="O", order_id=order_id, product_id=product_id, **base)
    return Plan(sequence="P" if product_id else "G", product_id=product_id, **base)


# --- Replay ---------------------------------------------------------------------------------------------------


def _replay(user, prior, fingerprint):
    """The key already made a message. Replaying needs only read access (it never writes), and the same
    fingerprint; anything else is a conflict. Access is judged from the account as it is now, not from the object
    the request was authenticated with."""
    if side_of(User.objects.get(pk=user.pk), prior.conversation) is None:
        raise NotFound()
    if prior.fingerprint != fingerprint:
        raise Conflict("This key was used for another message.", code="idempotency_conflict")
    return Sent(prior.conversation, prior, True, prior.seq - 1)


def _prior(user, key):
    return Message.objects.select_related("conversation__shop").filter(sender=user, idempotency_key=key).first()


# --- Sending --------------------------------------------------------------------------------------------------


def start(user, data, key):
    """The first message of a conversation, or a message in the one that already exists for that target (so a
    client that does not know the conversation yet can always retry). Conversation and message are made together
    or not at all."""
    key, data = _key(key), _clean(data, START_FIELDS)
    body = validation.normalise(data.get("body"))
    target = {"kind": data.get("kind"), "shop": data.get("shop"), "request": data.get("request")}
    fingerprint = _fingerprint("start", target, body, data.get("product"), data.get("order"))
    prior = _prior(user, key)
    if prior:
        return _replay(user, prior, fingerprint)
    return locking.run(lambda: _plan_start(user, data), lambda plan: _write(plan, body, key, fingerprint))


def send(user, ref, data, key):
    """A message in an existing conversation of this account."""
    key, data = _key(key), _clean(data, SEND_FIELDS)
    body = validation.normalise(data.get("body"))
    fingerprint = _fingerprint("send", {"conversation": ref}, body, data.get("product"), data.get("order"))
    prior = _prior(user, key)
    if prior:
        return _replay(user, prior, fingerprint)
    return locking.run(lambda: _plan_send(user, ref, data), lambda plan: _write(plan, body, key, fingerprint))


def lookup_submission(user, key):
    """Recovery after a lost answer: the message this account's key made, or None. It reads only, only for the
    sender, and only while the sender can still read the conversation."""
    prior = _prior(user, key) if isinstance(key, str) else None
    return prior if prior and side_of(User.objects.get(pk=user.pk), prior.conversation) else None


def _shop_live(shop_id):
    return public_profiles().filter(pk=shop_id).exists()


def _judge(plan, conversation, owner):
    """Whether this message may be written now, from state read under the locks. Returns whether it is exempt
    from the unanswered-message limit (an active ordinary order, or a converted custom order). Raises a 400 for
    a reference that is not allowed and `ReadOnly` for a conversation that cannot be written."""
    if plan.kind == "shop":
        if plan.order_id is None:
            live = _shop_live(plan.shop_id)
            if not live:
                raise ReadOnly("shop_not_public")
            if plan.product_id is not None and not public_products().filter(pk=plan.product_id, profile_id=plan.shop_id).exists():
                fail("product", "invalid_reference", "This product is not available from this shop.")
            return False
        order = Order.objects.filter(pk=plan.order_id, customer_id=plan.customer_id, shop_id=plan.shop_id).first()
        if order is None or Quote.objects.filter(order=order).exists():
            fail("order", "invalid_reference", "This is not an order of this conversation.")
        active = order.status not in Order.TERMINAL
        if conversation is None and not active:
            fail("order", "invalid_reference", "A finished order cannot start a conversation.")
        if not active and not _shop_live(plan.shop_id):
            raise ReadOnly("shop_not_public")
        return active  # only an active order bypasses the unanswered limit; it never bypasses closure
    request = CustomRequest.objects.select_related("subcategory").get(pk=plan.request_id)
    if plan.sequence == "C" and request.status == "ordered":
        raise Stale()  # the request became an order between the look and the locks
    if request.status in CustomRequest.OPEN:
        if not publishing_eligibility(owner, request.subcategory).eligible:
            raise ReadOnly("not_eligible")
        return False
    linked = _linked_order(request.pk) if request.status == "ordered" else None
    if linked is None or Order.objects.get(pk=linked).status in Order.TERMINAL:
        raise ReadOnly("context_closed")
    return True


def _write(plan, body, key, fingerprint):
    """One send, inside the transaction `locking.run` opened."""
    conversation = locking.acquire(plan)
    customer, owner = User.objects.get(pk=plan.customer_id), User.objects.get(pk=plan.owner_id)
    actor, other = (customer, owner) if plan.side == CUSTOMER else (owner, customer)
    other_side = SHOP if plan.side == CUSTOMER else CUSTOMER
    if not may_use(actor, plan.side):
        raise NotFound()  # access was lost since the request was authenticated: nothing is written
    prior = _prior(actor, key)  # again, under the lock: a concurrent duplicate has committed by now
    if prior:
        return _replay(actor, prior, fingerprint)
    if not may_use(other, other_side):
        raise ReadOnly("participant_unavailable")
    if conversation is not None and (conversation.customer_closed_at or conversation.shop_closed_at):
        raise Conflict("This conversation is closed.", code="conversation_closed")  # no exception, not even an order
    if conversation is None and plan.by_slug and not _shop_live(plan.shop_id):
        raise NotFound()
    exempt = _judge(plan, conversation, owner)
    now = timezone.now()
    if conversation is None:
        if plan.by_slug and Conversation.objects.filter(customer_id=customer.pk, origin="slug", created_at__gte=now - WINDOW).count() >= DAILY_CREATIONS:
            raise Conflict("Too many new conversations today.", code="conversation_limit")
    else:
        if Message.objects.filter(conversation=conversation, sender=actor, created_at__gte=now - WINDOW).count() >= DAILY_MESSAGES:
            raise Conflict("Too many messages today.", code="message_limit")
        answered = conversation.last_shop_seq if plan.side == CUSTOMER else conversation.last_customer_seq
        if not exempt and Message.objects.filter(conversation=conversation, side=plan.side, seq__gt=answered).count() >= UNANSWERED:
            raise Conflict("Wait for an answer.", code="awaiting_reply")
    try:
        with transaction.atomic():  # one savepoint for the conversation and its message: a loser leaves nothing
            if conversation is None:
                conversation = Conversation.objects.create(
                    kind=plan.kind, origin=plan.origin, customer_id=plan.customer_id, shop_id=plan.shop_id, request_id=plan.request_id
                )
            return _append(conversation, plan, actor, body, key, fingerprint, now)
    except IntegrityError as error:
        name = getattr(getattr(error.__cause__, "diag", None), "constraint_name", "")
        if name in ("conversation_one_general_per_pair", "conversation_one_per_request"):
            raise Stale()  # another transaction created it first: plan again, as an ordinary send
        if name == "message_idempotency_unique":
            prior = _prior(actor, key)
            if prior:
                return _replay(actor, prior, fingerprint)
        raise


def _append(conversation, plan, actor, body, key, fingerprint, now):
    seq = conversation.last_seq + 1
    message = Message.objects.create(
        conversation=conversation, seq=seq, side=plan.side, sender=actor, body=body, created_at=now, idempotency_key=key,
        fingerprint=fingerprint, product_id=plan.product_id if plan.kind == "shop" else None,
        order_id=plan.order_id if plan.kind == "shop" or plan.sequence == "O" and plan.order_id else None,
    )  # fmt: skip
    # Sending never moves the sender's read marker: only an acknowledgement does.
    conversation.last_seq = seq
    setattr(conversation, f"last_{plan.side}_seq", seq)
    conversation.last_activity_at, conversation.last_side = now, plan.side
    conversation.last_preview = validation.preview(body)
    conversation.save(update_fields=["last_seq", f"last_{plan.side}_seq", "last_activity_at", "last_side", "last_preview"])
    _notify(conversation, plan.side, now)
    return Sent(conversation, message, False, seq - 1)


def _notify(conversation, side, now):
    """One unread notice per recipient and conversation, made with the message (a rollback removes it, a replay
    never gets here). Further messages only move its activity time. It holds a kind and a target, never text."""
    if side == CUSTOMER:
        user_id, kind = conversation.shop.user_id, SHOP_MESSAGE
    else:
        user_id, kind = conversation.customer_id, CUSTOMER_MESSAGE
    grown = Notification.objects.filter(
        user_id=user_id, target_type=CONVERSATION, target_id=conversation.pk, kind__in=MESSAGE_KINDS, read_at=None
    ).update(activity_at=now)
    if not grown:
        Notification.objects.create(user_id=user_id, kind=kind, target_type=CONVERSATION, target_id=conversation.pk, activity_at=now)


# --- Read acknowledgements, close and reopen ----------------------------------------------------------------------


def _toggle_plan(user, ref):
    conversation, side = _conversation(user, ref)
    return Plan(
        sequence="toggle", side=side, customer_id=conversation.customer_id, shop_id=conversation.shop_id,
        owner_id=conversation.shop.user_id, existing_pk=conversation.pk,
    )  # fmt: skip


def _locked(plan):
    """The conversation under the toggle locks, with the actor's access judged again: an account that lost access
    (suspension, role removal) between authentication and now changes nothing."""
    conversation = locking.acquire_toggle(plan)
    actor = User.objects.get(pk=plan.customer_id if plan.side == CUSTOMER else plan.owner_id)
    if conversation is None or not may_use(actor, plan.side):
        raise NotFound()
    return conversation, actor


def acknowledge(user, ref, through):
    """The actor has received and displayed every message of the conversation up to `through`. The marker only
    moves forward; a smaller number changes nothing; zero, a negative number and a sequence the conversation does
    not have are `invalid_cursor`. The grouped notice is marked read when the marker catches up."""

    def work(plan):
        conversation, actor = _locked(plan)
        if isinstance(through, bool) or not isinstance(through, int) or not 1 <= through <= conversation.last_seq:
            fail("through", "invalid_cursor", "That message does not exist in this conversation.")
        marker, other_last = (
            ("customer_read_seq", conversation.last_shop_seq) if plan.side == CUSTOMER else ("shop_read_seq", conversation.last_customer_seq)
        )
        reached = max(getattr(conversation, marker), through)
        if reached != getattr(conversation, marker):
            setattr(conversation, marker, reached)
            conversation.save(update_fields=[marker])
        if reached >= other_last:
            Notification.objects.filter(
                user=actor, target_type=CONVERSATION, target_id=conversation.pk, kind__in=MESSAGE_KINDS, read_at=None
            ).update(read_at=timezone.now())
        return state(conversation, plan.side)

    return locking.run(lambda: _toggle_plan(user, ref), work)


def close(user, ref):
    return _set_closed(user, ref, True)


def reopen(user, ref):
    return _set_closed(user, ref, False)


def _set_closed(user, ref, closing):
    """Sets or clears the actor's own flag; repeating changes nothing. History and unread state are untouched,
    and no order, request or shop is touched."""

    def work(plan):
        conversation, _ = _locked(plan)
        field = f"{plan.side}_closed_at"
        if bool(getattr(conversation, field)) != closing:
            setattr(conversation, field, timezone.now() if closing else None)
            conversation.save(update_fields=[field])
        return state(conversation, plan.side)

    return locking.run(lambda: _toggle_plan(user, ref), work)


# --- Reading state (unlocked: what a screen shows; a send judges the same rules again under its locks) ---------------


def state(conversation, side):
    """The numbers a client needs: `read_seq`, `last_seq`, `first_unread_seq` (the first incoming message above the
    marker, where a screen should open) and the closure flags."""
    mine = side == CUSTOMER
    read = conversation.customer_read_seq if mine else conversation.shop_read_seq
    theirs = conversation.last_shop_seq if mine else conversation.last_customer_seq
    first = (
        Message.objects.filter(conversation=conversation, side=SHOP if mine else CUSTOMER, seq__gt=read).order_by("seq")
        .values_list("seq", flat=True).first()
    )  # fmt: skip
    return {
        "read_seq": read, "last_seq": conversation.last_seq, "first_unread_seq": first, "unread": theirs > read,
        "closed_by_me": bool(conversation.customer_closed_at if mine else conversation.shop_closed_at),
        "closed_by_other": bool(conversation.shop_closed_at if mine else conversation.customer_closed_at),
    }  # fmt: skip


def conversation_state(user, ref):
    conversation, side = _conversation(user, ref)
    return state(conversation, side)
