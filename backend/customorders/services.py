"""The custom-request state machine. Every change is one transaction; nothing else writes these tables.

Lock order, the same everywhere (a subsequence of checkout's: cart, accounts, shop, products, categories,
subcategories), so no cycle can form with `orders` services, which lock an order and then its products:
  1. the Customer's cart row: the one serialisation point of a Customer's changes, shared with checkout
     (conversion, a later stage, takes it first and counts ordinary and custom orders together);
  2. the Customer's and the Artisan's accounts, then the shop, the category, the subcategory (FOR SHARE,
     ascending ids): rules are read after these locks, writers of those rows wait or were seen;
  3. the request, then its quotations.
An Artisan's change skips step 1; a deadline or a withdrawal skips step 2. Limits (drafts, open requests)
are counted under step 1, so simultaneous submissions cannot pass them together.

Deadlines: `lapse(pk)` applies a due expiry in its own transaction. Every service calls it first, so the
body sees an expired request as expired and refuses with its code; it never runs inside another transaction.
Every refusal of a state change is a 409 `Conflict` with a `code`; a bad field is a 400 with the field.
"""

import hashlib
import json
from datetime import date, timedelta

from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from accounts.models import User
from artisans.eligibility import publishing_eligibility
from artisans.models import BusinessProfile, Notification
from artisans.products import public_products
from artisans.shop import shop_state
from catalog.models import Category, Subcategory
from orders import checkout
from orders.checkout import _share
from orders.models import MAX_QUANTITY, Order, OrderItem
from orders.services import Conflict, _locked_cart, fail

from .models import (
    DEFAULT_VALIDITY_DAYS, DRAFT_LIFETIME, MAX_BUDGET_IQD, MAX_COMPLETION_DAYS, MAX_DRAFTS, MAX_OPEN, MAX_OPEN_PER_SHOP, MAX_QUOTE_VERSIONS,
    MAX_UNIT_PRICE_IQD, MAX_VALIDITY_DAYS, REQUEST_LIFETIME, CustomEvent, CustomRequest, Quote,
)

OPEN = CustomRequest.OPEN
TOO_SHORT = timedelta(minutes=1)  # a quotation must stay open at least this long
DRAFT_FIELDS = {"shop", "subcategory", "product", "title", "description", "quantity", "budget_iqd", "preferred_date", "instructions"}
QUOTE_FIELDS = {"unit_price_iqd", "completion_days", "terms", "valid_days"}


def conversion_key(quote_id):
    """The idempotency key of the order made from one quotation (a later stage). It holds a colon, which
    checkout's keys and abandoned attempts can never hold, so the two key spaces cannot collide."""
    return f"custom:{quote_id}"


# --- Validation of what a person typed ---------------------------------------------------------------


def _text(data, name, high, required=True):
    value = data.get(name, "")
    if not isinstance(value, str):
        fail(name, "invalid", "Send text.")
    value = value.strip()
    if required and not value:
        fail(name, "required", "This is required.")
    if len(value) > high:
        fail(name, "too_long", "This is too long.")
    return value


def _number(data, name, low, high, required=True):
    value = data.get(name)
    if value is None and not required:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        fail(name, "invalid", "Send a whole number.")
    if not low <= value <= high:
        fail(name, "out_of_range", "This is outside the allowed range.")
    return value


def _clean_request(data, partial):
    unknown = set(data) - DRAFT_FIELDS
    if unknown:
        fail(sorted(unknown)[0], "unknown_field", "This field is not accepted.")
    out = {}
    wanted = {
        "title": lambda: _text(data, "title", 120),
        "description": lambda: _text(data, "description", 2000),
        "instructions": lambda: _text(data, "instructions", 1000, required=False),
        "quantity": lambda: _number(data, "quantity", 1, MAX_QUANTITY),
        "budget_iqd": lambda: _number(data, "budget_iqd", 1, MAX_BUDGET_IQD, required=False),
        "preferred_date": lambda: _date(data.get("preferred_date")),
    }
    for name, read in wanted.items():
        if name in data or (not partial and name in ("title", "description", "quantity")):
            out[name] = read()
    for name in ("shop", "subcategory"):
        if name in data or not partial:
            out[name + "_id"] = _number(data, name, 1, 2**62)
    if "product" in data:
        out["product_id"] = _number(data, "product", 1, 2**62, required=False)
    return out


def _date(value):
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value)
        except ValueError:
            fail("preferred_date", "invalid", "Send a date as YYYY-MM-DD.")
    if not isinstance(value, date):
        fail("preferred_date", "invalid", "Send a date as YYYY-MM-DD.")
    today = timezone.localdate()
    if value < today:
        fail("preferred_date", "in_the_past", "Choose a date from today on.")
    if value > today + timedelta(days=365):
        fail("preferred_date", "too_far", "Choose a date within a year.")
    return value


def _clean_quote(data):
    unknown = set(data) - QUOTE_FIELDS
    if unknown:
        fail(sorted(unknown)[0], "unknown_field", "This field is not accepted.")
    days = data.get("valid_days", DEFAULT_VALIDITY_DAYS)
    return {
        "unit_price_iqd": _number(data, "unit_price_iqd", 1, MAX_UNIT_PRICE_IQD),
        "completion_days": _number(data, "completion_days", 1, MAX_COMPLETION_DAYS),
        "terms": _text(data, "terms", 1000, required=False),
        "valid_days": _number({"valid_days": days}, "valid_days", 1, MAX_VALIDITY_DAYS),
    }


# --- Locks and records -------------------------------------------------------------------------------


def _row(pk, **scope):
    """The request's ids, read before its locks (they never change). 404 for anyone else's."""
    row = CustomRequest.objects.filter(pk=pk, **scope).values("customer_id", "shop_id", "subcategory_id", "shop__user_id").first()
    if row is None:
        raise Http404
    return row


def _lock_rules(customer_id, shop_id, subcategory_id):
    """Step 2: accounts, shop, category and subcategory, FOR SHARE. Returns the shop with its owner."""
    owner = BusinessProfile.objects.values_list("user_id", flat=True).get(pk=shop_id)
    _share(User, {customer_id, owner})
    _share(BusinessProfile, {shop_id})
    _share(Category, set(Subcategory.objects.filter(pk=subcategory_id).values_list("category_id", flat=True)))
    _share(Subcategory, {subcategory_id})
    return BusinessProfile.objects.select_related("user").get(pk=shop_id)


def _lock_request(pk):
    return CustomRequest.objects.select_for_update().get(pk=pk)


def _live_quote(request):
    return Quote.objects.select_for_update().filter(request=request, status="offered").first()


def _notices(request, actor, subject, before, after, quote=None):
    """Who hears about this change, as (account, kind). Kinds `custom_*` are the Customer's, `shop_custom_*`
    the shop owner's. Nobody is told about their own step, and a quotation replaced by a newer one says
    nothing (the newer one does)."""
    customer, shop = request.customer_id, request.shop.user_id
    by = "system" if actor is None else "customer" if actor.pk == customer else "shop" if actor.pk == shop else "admin"
    if subject == "quote":
        if after == "offered":
            return [(customer, "custom_quoted" if quote.revision == 1 else "custom_quote_revised")]
        return []
    if (before, after) == ("draft", "submitted"):
        return [(shop, "shop_custom_new")]
    if (before, after) == ("quoted", "submitted"):  # the quotation on offer ended
        return {
            "customer": [(shop, "shop_custom_quote_declined")],
            "shop": [(customer, "custom_quote_withdrawn")],
            "system": [(customer, "custom_quote_expired"), (shop, "shop_custom_quote_expired")],
        }.get(by, [])
    if after == "withdrawn":
        return [(shop, "shop_custom_withdrawn")]
    if after == "declined":
        return [(customer, "custom_declined")]
    if after == "expired":
        return [(customer, "custom_expired"), (shop, "shop_custom_expired")]
    return []


def _record(request, actor, subject, before, after, quote=None, note=""):
    """The only way the history grows. The notices come from the event, in its transaction: a rollback
    removes them, and a repeated request, which makes no event, makes none. They hold the number only."""
    event = CustomEvent.objects.create(
        request=request, quote=quote, subject=subject, actor=actor, from_status=before, to_status=after, note=note
    )
    for user_id, kind in _notices(request, actor, subject, before, after, quote):
        if actor is None or user_id != actor.pk:
            Notification.objects.create(user_id=user_id, kind=kind, message=request.number, target_type="custom_request", target_id=request.pk)
    return event


def _move_request(request, actor, status, note="", **fields):
    before, request.status = request.status, status
    for name, value in fields.items():
        setattr(request, name, value)
    if status in CustomRequest.TERMINAL:
        request.decided_at = timezone.now()
    request.save()
    _record(request, actor, "request", before, status, note=note)


def _close_quote(quote, actor, status, note=""):
    before, quote.status, quote.decided_at = quote.status, status, timezone.now()
    quote.save(update_fields=["status", "decided_at"])
    _record(quote.request, actor, "quote", before, status, quote=quote, note=note)


def _refusal(request, quote=None):
    """The code for an action that the state no longer allows."""
    if quote is not None and request.status in OPEN:
        return {"expired": "quote_expired", "superseded": "quote_changed", "withdrawn": "quote_withdrawn"}.get(
            quote.status, "invalid_transition"
        )
    return {
        "expired": "request_expired", "withdrawn": "request_withdrawn", "declined": "request_declined",
        "ordered": "request_ordered",
    }.get(request.status, "invalid_transition")  # fmt: skip


def _refuse(request, quote=None):
    raise Conflict("This cannot be done in the current state.", code=_refusal(request, quote))


# --- Deadlines -----------------------------------------------------------------------------------------


def _apply_deadlines(request, now):
    """On a locked request: the request has expired, or its quotation ran out. True if it changed."""
    if request.status not in OPEN:
        return False
    live = _live_quote(request)
    if now >= request.expires_at:
        if live:
            _close_quote(live, None, "expired")
        _move_request(request, None, "expired")
        return True
    if live and now >= live.valid_until:
        _close_quote(live, None, "expired")
        _move_request(request, None, "submitted")
        return True
    return False


def lapse(pk, now=None):
    """Applies this request's due deadline, if any, in its own transaction. Never call it inside one."""
    with transaction.atomic():
        request = CustomRequest.objects.select_for_update().filter(pk=pk).first()
        return bool(request) and _apply_deadlines(request, now or timezone.now())


def expire_overdue(customer=None, shop=None, limit=None, now=None):
    """Applies every due deadline (of this Customer's or this shop's requests, or all): the oldest first,
    at most `limit`. Each request has its own transaction and is judged again under its lock, so any
    number of callers, the scheduled command included, change it once. Never call it inside a transaction."""
    now = now or timezone.now()
    due = CustomRequest.objects.filter(status__in=OPEN).filter(
        Q(expires_at__lte=now) | Q(status="quoted", quotes__status="offered", quotes__valid_until__lte=now)
    )
    if customer is not None:
        due = due.filter(customer=customer)
    if shop is not None:
        due = due.filter(shop=shop)
    return sum(lapse(pk, now) for pk in sorted(set(due.values_list("pk", flat=True)))[:limit])


# --- The Customer: draft, submit, withdraw ------------------------------------------------------------


def _check_customer(user):
    if not User.objects.filter(pk=user.pk, is_active=True, is_staff=False).exists():
        raise PermissionDenied()  # suspended or promoted since the request was authenticated


def _check_shop(user, profile, subcategory_id, product_id):
    """Can this Customer send a new request to this shop now? Judged after the locks. A closed or away
    shop and a shop with selling restrictions take no new requests."""
    if profile.user_id == user.pk:
        fail("shop", "own_shop", "This is your own shop.")
    if not profile.accepts_custom_orders:
        fail("shop", "custom_orders_off", "This shop takes no custom requests.")
    allowed = publishing_eligibility(profile.user, Subcategory.objects.get(pk=subcategory_id))
    if not allowed.eligible:
        field = "subcategory" if allowed.reasons[0].startswith(("specialty", "no_available")) else "shop"
        fail(field, allowed.reasons[0], "This shop cannot take this request.")
    if not shop_state(profile)["accepting_orders"]:
        fail("shop", "shop_closed", "This shop is not taking new requests now.")
    if product_id is not None and not public_products().filter(pk=product_id, profile=profile, is_customizable=True).exists():
        fail("product", "not_customizable", "Choose one of this shop's customizable products.")


def _known(model, pk, field):
    if not model.objects.filter(pk=pk).exists():
        fail(field, "unknown", "This does not exist.")


@transaction.atomic
def create_draft(user, data):
    cleaned = _clean_request(data, partial=False)
    cleaned.setdefault("product_id", None)
    _known(BusinessProfile, cleaned["shop_id"], "shop")
    _known(Subcategory, cleaned["subcategory_id"], "subcategory")
    _locked_cart(user)
    _check_customer(user)
    profile = _lock_rules(user.pk, cleaned["shop_id"], cleaned["subcategory_id"])
    if CustomRequest.objects.filter(customer=user, status="draft").count() >= MAX_DRAFTS:
        raise Conflict("Too many drafts.", code="draft_limit")
    _check_shop(user, profile, cleaned["subcategory_id"], cleaned["product_id"])
    return CustomRequest.objects.create(customer=user, **cleaned)


def _mine_draft(user, pk):
    request = get_object_or_404(CustomRequest.objects.select_for_update(), pk=pk, customer=user)
    if request.status != "draft":
        raise Conflict("Only a draft can be edited.", code="not_a_draft")
    return request


@transaction.atomic
def update_draft(user, pk, data):
    """The shop of a draft never changes: start another draft for another shop."""
    if "shop" in data:
        fail("shop", "unchangeable", "The shop cannot be changed.")
    cleaned = _clean_request(data, partial=True)
    _locked_cart(user)
    _check_customer(user)
    row = _row(pk, customer=user)
    sub = cleaned.get("subcategory_id", row["subcategory_id"])
    _known(Subcategory, sub, "subcategory")
    profile = _lock_rules(user.pk, row["shop_id"], sub)
    request = _mine_draft(user, pk)
    for name, value in cleaned.items():
        setattr(request, name, value)
    _check_shop(user, profile, request.subcategory_id, request.product_id)
    request.save()
    return request


@transaction.atomic
def delete_draft(user, pk):
    """Only a draft is ever deleted. Its pictures go with it; their files are removed after the commit."""
    from . import images

    _locked_cart(user)
    request = _mine_draft(user, pk)
    images.drop_all(request)
    request.delete()


def submit(user, pk):
    """draft -> submitted. Repeating it on a request already waiting or quoted changes nothing."""
    lapse(pk)
    with transaction.atomic():
        _locked_cart(user)
        _check_customer(user)
        row = _row(pk, customer=user)
        profile = _lock_rules(user.pk, row["shop_id"], row["subcategory_id"])
        request = _lock_request(pk)
        if request.status in OPEN:
            return request
        if request.status != "draft":
            _refuse(request)
        mine = CustomRequest.objects.filter(customer=user, status__in=OPEN)
        if mine.count() >= MAX_OPEN:
            raise Conflict("Too many open requests.", code="request_limit")
        if mine.filter(shop_id=request.shop_id).count() >= MAX_OPEN_PER_SHOP:
            raise Conflict("Too many open requests to this shop.", code="shop_request_limit")
        _check_shop(user, profile, request.subcategory_id, request.product_id)
        if request.preferred_date:
            _date(request.preferred_date)  # a date that passed while it was a draft
        now = timezone.now()
        _move_request(request, user, "submitted", submitted_at=now, expires_at=now + REQUEST_LIFETIME)
        return request


def withdraw(user, pk):
    """submitted or quoted -> withdrawn; a quotation on offer is withdrawn with it. Repeating it changes nothing."""
    lapse(pk)
    with transaction.atomic():
        _locked_cart(user)
        _row(pk, customer=user)
        request = _lock_request(pk)
        if request.status == "withdrawn":
            return request
        if request.status not in OPEN:
            _refuse(request)
        live = _live_quote(request)
        if live:
            _close_quote(live, user, "withdrawn")
        _move_request(request, user, "withdrawn")
        return request


def decline_quote(user, pk, quote_id, note=""):
    """The Customer turns the quotation down; the request waits for a new one. Repeating it changes nothing."""
    note = _text({"note": note}, "note", 500, required=False)
    lapse(pk)
    with transaction.atomic():
        _locked_cart(user)
        _row(pk, customer=user)
        request = _lock_request(pk)
        quote = get_object_or_404(Quote.objects.select_for_update(), pk=quote_id, request=request)
        if quote.status == "declined":
            return quote
        if quote.status != "offered" or request.status != "quoted":
            _refuse(request, quote)
        _close_quote(quote, user, "declined", note)
        _move_request(request, user, "submitted")
        return quote


# --- The Artisan: quote, withdraw a quotation, decline --------------------------------------------------


def _shop_request(user, pk):
    """The ids of a submitted request addressed to this account's shop; 404 for anything else."""
    row = _row(pk, shop__user=user)
    if CustomRequest.objects.filter(pk=pk, status="draft").exists():
        raise Http404
    return row


def offer_quote(user, pk, data, expected_revision):
    """Offers the next version. `expected_revision` is the newest version the Artisan has seen (0: none),
    so a repeated tap conflicts instead of making two. The version before it, if on offer, is superseded.
    Selling restrictions and a missing specialty block it; a closed or away shop may still quote."""
    cleaned = _clean_quote(data)
    if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or expected_revision < 0:
        fail("expected_revision", "invalid", "Send the newest version you have seen.")
    lapse(pk)
    with transaction.atomic():
        row = _shop_request(user, pk)
        profile = _lock_rules(row["customer_id"], row["shop_id"], row["subcategory_id"])
        if not User.objects.filter(pk=user.pk, is_active=True, is_staff=False).exists():
            raise PermissionDenied()
        allowed = publishing_eligibility(profile.user, Subcategory.objects.get(pk=row["subcategory_id"]))
        if not allowed.eligible:
            raise Conflict("You cannot quote now.", code=allowed.reasons[0])
        request = _lock_request(pk)
        if request.status not in OPEN:
            _refuse(request)
        now = timezone.now()
        live = _live_quote(request)
        last = Quote.objects.filter(request=request).count()
        if expected_revision != last:
            raise Conflict("The quotation changed.", code="quote_changed")
        if last >= MAX_QUOTE_VERSIONS:
            raise Conflict("The most quotation versions were used.", code="quote_limit")
        valid_until = min(now + timedelta(days=cleaned.pop("valid_days")), request.expires_at)
        if valid_until - now < TOO_SHORT:
            raise Conflict("The request is about to expire.", code="request_expiring")
        if live:
            _close_quote(live, user, "superseded")
        quote = Quote.objects.create(request=request, revision=last + 1, quantity=request.quantity, valid_until=valid_until, **cleaned)
        _record(request, user, "quote", "", "offered", quote=quote)
        if request.status != "quoted":
            _move_request(request, user, "quoted")
        return quote


def withdraw_quote(user, pk, quote_id):
    """The Artisan takes the quotation back; the request waits for a new one. Repeating it changes nothing."""
    lapse(pk)
    with transaction.atomic():
        _shop_request(user, pk)
        request = _lock_request(pk)
        quote = get_object_or_404(Quote.objects.select_for_update(), pk=quote_id, request=request)
        if quote.status == "withdrawn":
            return quote
        if quote.status != "offered" or request.status != "quoted":
            _refuse(request, quote)
        _close_quote(quote, user, "withdrawn")
        _move_request(request, user, "submitted")
        return quote


def decline_request(user, pk, reason):
    """The Artisan turns the request down, whatever the shop's state or restrictions. Repeating it changes nothing."""
    reason = _text({"reason": reason}, "reason", 500)
    lapse(pk)
    with transaction.atomic():
        _shop_request(user, pk)
        request = _lock_request(pk)
        if request.status == "declined":
            return request
        if request.status not in OPEN:
            _refuse(request)
        live = _live_quote(request)
        if live:
            _close_quote(live, user, "withdrawn")
        _move_request(request, user, "declined", reason, decline_reason=reason)
        return request


# --- The Customer accepts: the quotation becomes an order (Stage 9.5) -------------------------------------

ACCEPT_FIELDS = {"fulfillment", "address", "payment_method"}
REVIEWED_FIELDS = {"unit_price_iqd", "quantity", "delivery_fee_iqd", "total_iqd"}


def _clean_choice(data, reviewed):
    if not isinstance(data, dict):
        fail("non_field_errors", "invalid", "Send an object.")
    # `driver_disclosure` is not in either set: they are hashed in order, and stored fingerprints must still match.
    allowed = ACCEPT_FIELDS | (REVIEWED_FIELDS | {"driver_disclosure"} if reviewed else set())
    unknown = set(data) - allowed
    if unknown:
        fail(sorted(unknown)[0], "unknown_field", "This field is not accepted.")
    fulfillment, method = data.get("fulfillment"), data.get("payment_method", "cod")
    if fulfillment not in ("delivery", "pickup"):
        fail("fulfillment", "invalid", "Choose delivery or pickup.")
    if method not in ("cod", "simulated"):
        fail("payment_method", "invalid", "Choose cash or the simulated payment.")
    out = {"fulfillment": fulfillment, "payment_method": method, "address": _number(data, "address", 1, 2**62, required=False)}
    if reviewed:
        for name in sorted(REVIEWED_FIELDS):
            out[name] = _number(data, name, 0, 2**62)
    if reviewed and "driver_disclosure" in data:
        if not data["driver_disclosure"]:
            fail("driver_disclosure", "invalid_choice", "This notice version is not supported.")
        checkout.check_disclosure(data["driver_disclosure"], fulfillment)
        out["driver_disclosure"] = data["driver_disclosure"]
    return out


def _terms(user, request, quote, profile, choice):
    """What the order would be now, from current records; raises when it cannot be. The quotation fixes the
    price and quantity; the delivery fee is the shop's current one, as at checkout."""
    address, fee = checkout.delivery_terms(user, profile, choice["fulfillment"], choice["address"])
    subtotal = quote.unit_price_iqd * quote.quantity
    return {"address": address, "fee": fee, "subtotal": subtotal, "total": subtotal + fee}


def _offered(request, quote, now):
    """Refuses unless this quotation is on offer now. `lapse` ran just before, but the clock moves: the
    deadlines are judged again here, under the locks."""
    if request.status != "quoted" or quote.status != "offered":
        _refuse(request, quote)
    if now >= request.expires_at:
        raise Conflict("This request expired.", code="request_expired")
    if now >= quote.valid_until:
        raise Conflict("This quotation expired.", code="quote_expired")


def _check_seller(profile, subcategory_id):
    """The shop must still be allowed to sell what was agreed (not restricted, active, specialty available).
    A closed or away shop may still turn a quotation it gave into an order (approved for custom orders, so
    `can_accept_orders` is deliberately not asked)."""
    allowed = publishing_eligibility(profile.user, Subcategory.objects.get(pk=subcategory_id))
    if not allowed.eligible:
        raise Conflict("This shop cannot take the order now.", code=allowed.reasons[0])


def _preview_data(request, quote, profile, choice, terms):
    """The same shape as checkout's preview, so the app reviews both alike."""
    return {
        "shop": {"slug": profile.slug, "business_name": profile.business_name},
        "fulfillment": choice["fulfillment"], "payment_method": choice["payment_method"], "address": terms["address"] or None,
        "items": [{"product": None, "title": request.title, "quantity": quote.quantity, "unit_price_iqd": quote.unit_price_iqd,
                   "line_total_iqd": terms["subtotal"], "custom": None}],
        "subtotal_iqd": terms["subtotal"], "delivery_fee_iqd": terms["fee"], "total_iqd": terms["total"],
        "quote": {"id": quote.pk, "revision": quote.revision, "completion_days": quote.completion_days, "valid_until": quote.valid_until},
        "starts_as": "confirmed" if choice["payment_method"] == "cod" else "pending",
    }  # fmt: skip


def accept_preview(user, pk, quote_id, data):
    """What accepting would make now. Reads only, locks nothing; accepting checks everything again."""
    choice = _clean_choice(data, reviewed=False)
    lapse(pk)
    _check_customer(user)
    request = get_object_or_404(CustomRequest.objects.select_related("shop__user"), pk=pk, customer=user)
    quote = get_object_or_404(Quote, pk=quote_id, request=request)
    _offered(request, quote, timezone.now())
    _check_seller(request.shop, request.subcategory_id)
    return _preview_data(request, quote, request.shop, choice, _terms(user, request, quote, request.shop, choice))


def _fingerprint(quote_id, choice):
    parts = [quote_id, *(choice[k] for k in sorted(ACCEPT_FIELDS | REVIEWED_FIELDS))]
    if "driver_disclosure" in choice:
        parts.append(choice["driver_disclosure"])
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def _snapshot(request, quote, now):
    """What was agreed, copied into the order line: the request as submitted and the accepted version. The
    pictures stay where they are (frozen since submission) and are named by id."""
    return {
        "request": request.pk, "request_number": request.number, "quote": quote.pk, "revision": quote.revision,
        "subcategory": request.subcategory_id, "description": request.description, "instructions": request.instructions,
        "budget_iqd": request.budget_iqd, "preferred_date": request.preferred_date and request.preferred_date.isoformat(),
        "inspiration": {"id": request.product_id, "title": request.product.title} if request.product_id else None,
        "completion_days": quote.completion_days, "terms": quote.terms, "valid_until": quote.valid_until.isoformat(),
        "accepted_at": now.isoformat(), "images": list(request.images.values_list("pk", flat=True)),
    }  # fmt: skip


def accept_quote(user, pk, quote_id, data):
    """Turns the quotation on offer into an order; returns (order, created). The idempotency key is
    `custom:<quote id>`: repeating the same reviewed payload returns the first order, another payload is
    `idempotency_conflict`. Cash orders start confirmed; simulated ones pending until paid. The Customer's
    cart is never touched; the cart row is only the shared lock that counts ordinary and custom orders
    together against the caps."""
    choice = _clean_choice(data, reviewed=True)
    key, fingerprint = conversion_key(quote_id), _fingerprint(quote_id, choice)
    checkout.expire_overdue(customer=user)  # frees the caps, each order in its own transaction
    lapse(pk)
    with transaction.atomic():
        _locked_cart(user)  # 1: the Customer's serialisation point, shared with checkout
        first = Order.objects.filter(customer=user, idempotency_key=key).first()
        if first:
            if first.fingerprint != fingerprint:
                raise Conflict("This quotation was accepted with other choices.", code="idempotency_conflict")
            return first, False
        row = _row(pk, customer=user)
        profile = _lock_rules(user.pk, row["shop_id"], row["subcategory_id"])  # 2: accounts, shop, category, subcategory
        _check_customer(user)
        request = _lock_request(pk)  # 3: the request, then its quotation
        quote = get_object_or_404(Quote.objects.select_for_update(), pk=quote_id, request=request)
        now = timezone.now()
        _offered(request, quote, now)
        checkout.check_limits(user, choice["payment_method"])
        _check_seller(profile, row["subcategory_id"])
        terms = _terms(user, request, quote, profile, choice)
        if choice["unit_price_iqd"] != quote.unit_price_iqd or choice["quantity"] != quote.quantity:
            raise Conflict("The quotation changed.", code="quote_changed")
        if choice["delivery_fee_iqd"] != terms["fee"] or choice["total_iqd"] != terms["total"]:
            raise Conflict("Prices changed.", code="price_changed")
        order = Order.objects.create(
            customer=user, shop=profile, shop_name=profile.business_name, shop_phone=profile.public_phone,
            status="confirmed" if choice["payment_method"] == "cod" else "pending",
            payment_method=choice["payment_method"], fulfillment=choice["fulfillment"], subtotal_iqd=terms["subtotal"],
            delivery_fee_iqd=terms["fee"], total_iqd=terms["total"], idempotency_key=key, fingerprint=fingerprint,
            driver_disclosure=choice.get("driver_disclosure", ""),
            **terms["address"], **checkout.pickup_copy(profile, choice["fulfillment"]),
        )  # fmt: skip
        sub = request.subcategory
        OrderItem.objects.create(
            order=order, product=None, title=request.title, quantity=quote.quantity,
            subcategory_names={x: getattr(sub, f"name_{x}") for x in ("en", "ckb", "ar")},
            list_price_iqd=quote.unit_price_iqd, unit_price_iqd=quote.unit_price_iqd, line_total_iqd=terms["subtotal"],
            production_mode="custom", prep_time_value=quote.completion_days, prep_time_unit="days",
            custom=_snapshot(request, quote, now),
        )  # fmt: skip
        checkout.record_event(order, user, "", order.status, to_payment=order.payment_status)
        quote.order = order
        before, quote.status, quote.decided_at = quote.status, "accepted", now
        quote.save(update_fields=["status", "decided_at", "order"])
        _record(request, user, "quote", before, "accepted", quote=quote)
        _move_request(request, user, "ordered")
        return order, True


def purge_stale_drafts(now=None, limit=None):
    """Deletes drafts untouched for `DRAFT_LIFETIME`, with their pictures. Each has its own transaction and
    is judged again under its lock, so a draft being edited right now is kept. Submitted requests are never touched."""
    from . import images

    cutoff = (now or timezone.now()) - DRAFT_LIFETIME
    stale = CustomRequest.objects.filter(status="draft", updated_at__lt=cutoff).order_by("pk")
    removed = 0
    for pk in list(stale.values_list("pk", flat=True)[:limit]):
        with transaction.atomic():
            draft = CustomRequest.objects.select_for_update().filter(pk=pk, status="draft", updated_at__lt=cutoff).first()
            if draft:
                images.drop_all(draft)
                draft.delete()
                removed += 1
    return removed
