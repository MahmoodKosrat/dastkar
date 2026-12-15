"""Checkout, order creation and reserved stock.

Placing an order is one transaction that locks, in this order: the cart, the Customer's and the
Artisan's accounts, the shop, the products, their categories and their subcategories (each group by
ascending id). Every rule is read after the last lock: that is the serialisation point. A writer
that changes any of these rows either committed before it (and is seen) or waits for the order.
Accounts, categories and subcategories are locked FOR SHARE, so checkouts do not queue on them.
Changing an existing order (cancel, pay, expire) locks the order and then its products (cancelling one with an
open delivery takes the Driver's account between them); a successful
payment of a custom order instead takes, after the order, the accounts, shop, category and subcategory
FOR SHARE (as confirming does) to confirm it. Checkout and conversion never lock an existing order. So expiry never runs inside a checkout: callers run `expire_overdue` first, each
order in its own transaction.
"""

import hashlib
import json
import re
from datetime import timedelta

from django.db import connection, transaction
from django.db.models import F, Q, Sum, prefetch_related_objects
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ErrorDetail, PermissionDenied, ValidationError

from accounts.models import User
from artisans.eligibility import publishing_eligibility
from artisans.models import BusinessProfile, Notification, Product
from artisans.notices import DELIVERY, DELIVERY_CANCELLED
from artisans.products import public_products
from artisans.shop import can_accept_orders
from catalog.models import Category, Subcategory

from .models import DRIVER_DISCLOSURES, MAX_QUANTITY, AbandonedCheckout, Address, Cart, CartItem, Order, OrderEvent, OrderItem
from .services import Conflict, _locked_cart, fail, line_issues, offers_pickup

MAX_ACTIVE, MAX_UNPAID_SIMULATED = 10, 3
MAX_PENDING_UNITS = MAX_QUANTITY  # of one product, across one Customer's pending orders
PAY_WITHIN, CONFIRM_WITHIN = timedelta(minutes=30), timedelta(hours=24)
UNPAID = ("unpaid", "failed")
KEY = re.compile(r"[A-Za-z0-9_-]{16,64}")
ADDRESS_FIELDS = ("recipient_name", "phone", "city", "district", "details")


class Blocked(ValidationError):
    error_code = "checkout_blocked"


def _share(model, ids):
    """FOR SHARE, which Django cannot express: writers wait, other checkouts do not."""
    with connection.cursor() as cursor:
        table = connection.ops.quote_name(model._meta.db_table)
        cursor.execute(f"SELECT id FROM {table} WHERE id = ANY(%s) ORDER BY id FOR SHARE", [sorted(ids)])


# --- Reserved stock ----------------------------------------------------------------------------------


def _settle(order, outcome, fields):
    """Inside a transaction; the caller saves the order with its new status. The state is read
    again under the order's lock, so a second release or consumption is impossible. Products are
    taken by id, not by visibility: a hidden or restricted product must still give stock back."""
    held = Order.objects.select_for_update().values_list("stock_state", flat=True).get(pk=order.pk)
    if held != "held" or order.stock_state != "held":
        raise Conflict("This order holds no stock.", code="invalid_transition")
    lines = list(order.items.filter(production_mode="ready_made").order_by("product_id").values_list("product_id", "quantity"))
    list(Product.objects.select_for_update(of=("self",)).filter(pk__in=[p for p, _ in lines]).order_by("pk"))
    for product_id, quantity in lines:
        Product.objects.filter(pk=product_id).update(**{field: F(field) - quantity for field in fields})
    order.stock_state = outcome


def release_stock(order):
    """Rejected or cancelled: the units can be sold again."""
    _settle(order, "released", ["reserved_quantity"])


def consume_stock(order):
    """Delivered or collected: the units leave the shop."""
    _settle(order, "consumed", ["reserved_quantity", "stock_quantity"])


# --- The timeline and its notices ---------------------------------------------------------------------

CUSTOMER_KIND = {
    "confirmed": "order_confirmed", "preparing": "order_preparing", "out_for_delivery": "order_out",
    "ready_for_pickup": "order_ready", "delivered": "order_delivered", "rejected": "order_rejected",
}  # fmt: skip


def actor_role(order, actor_id):
    """Who acted: ids are compared, never flags, because flags change over time."""
    if actor_id is None:
        return "system"
    if actor_id == order.customer_id:
        return "customer"
    return "shop" if actor_id == order.shop.user_id else "admin"


def record_event(order, actor, from_status, to_status, reason="", from_payment="", to_payment="", also=(), role=""):
    """The only way an order's timeline grows. The notices come from the event, in its transaction:
    a rollback removes them and a repeated request, which makes no event, makes none. They hold the
    order number only (kinds `order_*` are for the Customer, `shop_order_*` for the shop's owner).
    `also` adds notices with their own target: (user id, kind, target type, target id). A step that keeps the status
    (a failed or returned delivery) tells only those. `role` is the capacity the actor acted in, stored for the
    Driver's and the Super Admin's steps; blank is inferred from the ids."""
    event = OrderEvent.objects.create(
        order=order, actor=actor, from_status=from_status, to_status=to_status, reason=reason,
        from_payment=from_payment, to_payment=to_payment, actor_role=role,
    )  # fmt: skip
    customer, shop = order.customer_id, order.shop.user_id
    if not from_status:
        notes = [(shop, "shop_order_placed")]
    elif to_status == from_status:  # a payment step
        notes = [(shop, "shop_order_paid")] if to_payment == "paid" else []
    elif to_status == "cancelled":
        notes = {
            "system": [(customer, "order_expired"), (shop, "shop_order_expired")],
            "customer": [(shop, "shop_order_cancelled")],
            "shop": [(customer, "order_cancelled")],
            "admin": [(customer, "order_admin_cancelled"), (shop, "shop_order_admin")],
        }[actor_role(order, event.actor_id)]
    else:
        notes = [(customer, CUSTOMER_KIND[to_status])]
    if to_payment == "refunded":
        notes.append((customer, "order_refunded"))
    for user_id, kind, target_type, target_id in [*((u, k, "order", order.pk) for u, k in notes), *also]:
        Notification.objects.create(user_id=user_id, kind=kind, message=order.number, target_type=target_type, target_id=target_id)
    return event


# --- Deadlines, cancellation and payment -------------------------------------------------------------


def deadline(order):
    """When a pending order expires, or None. Cash: 24 hours after creation. Simulated: 30 minutes
    after creation to pay (a decline does not move it), then 24 hours after the payment."""
    if order.status != "pending":
        return None
    if order.payment_method == "cod":
        return order.created_at + CONFIRM_WITHIN
    if order.payment_status in UNPAID:
        return order.created_at + PAY_WITHIN
    paid_at = next((e.created_at for e in order.events.all() if e.to_payment == "paid"), None)  # all(): prefetchable
    return paid_at + CONFIRM_WITHIN if paid_at else None


def _overdue(order):
    due = deadline(order)
    return due is not None and timezone.now() >= due


def _close_attempts(order):
    """Inside the order's lock: an offer or an accepted delivery ends with the order. Goods a Driver holds cannot be
    cancelled. The Driver's account is locked before the attempt, as in every delivery write, and the attempt is read
    again after it, since a revocation may have closed it."""
    open_ = list(order.deliveries.filter(closed_at=None).values_list("driver_id", "collected_at"))
    if not open_:
        return []
    if any(collected for _, collected in open_):
        raise Conflict("A Driver holds these goods.", code="goods_with_driver")
    _share(User, {driver for driver, _ in open_})
    attempts = list(order.deliveries.select_for_update(of=("self",)).filter(closed_at=None))
    for attempt in attempts:
        attempt.closed_at, attempt.outcome = timezone.now(), "order_cancelled"
        attempt.save(update_fields=["closed_at", "outcome"])
    return attempts


def _close(order, actor, reason, status="cancelled"):
    """Cancels or rejects a locked order: delivery offers closed, stock released, payment voided or refunded,
    recorded."""
    attempts = _close_attempts(order)  # before any product is locked
    release_stock(order)
    before, was = order.payment_status, order.status
    order.status = status
    order.payment_status = _closed_payment(order)
    order.save(update_fields=["status", "payment_status", "stock_state", "updated_at"])
    record_event(
        order, actor, was, status, reason, before, order.payment_status,
        also=[(a.driver_id, DELIVERY_CANCELLED, DELIVERY, a.pk) for a in attempts],
    )  # fmt: skip


def _closed_payment(order):
    """What a cancelled order's payment becomes: a paid simulation is refunded, anything else voided."""
    return "refunded" if order.payment_status == "paid" else "voided"


def write_off(order, actor, reason, also=()):
    """Goods lost or damaged with a Driver (Stage 11.4, Super Admin only): the units leave the shop and are never
    sold again, the order is cancelled and its payment voided or refunded. Not a cancellation through `_close`,
    which would put the units back on sale. The caller holds the order and has closed the attempt as lost."""
    _settle(order, "lost", ["reserved_quantity", "stock_quantity"])
    before, was = order.payment_status, order.status
    order.status, order.payment_status = "cancelled", _closed_payment(order)
    order.save(update_fields=["status", "payment_status", "stock_state", "updated_at"])
    record_event(order, actor, was, "cancelled", reason, before, order.payment_status, also=also, role="admin")


def _expire(order):
    unpaid = order.payment_method == "simulated" and order.payment_status in UNPAID
    _close(order, None, "payment_expired" if unpaid else "confirmation_expired")


def expire_overdue(product_ids=None, customer=None, shop=None, limit=None):
    """Expires overdue orders holding these products, placed by this Customer or received by this
    shop (all, with none). Each order has its own transaction and is checked again under its lock, so any
    number of callers release it once. `limit` bounds the work of one request (the oldest first);
    the scheduled command has none. Never call this inside another transaction."""
    now = timezone.now()
    rows = Order.objects.filter(status="pending").filter(
        Q(payment_method="cod", created_at__lte=now - CONFIRM_WITHIN)
        | Q(payment_method="simulated", payment_status__in=UNPAID, created_at__lte=now - PAY_WITHIN)
        | Q(payment_method="simulated", payment_status="paid", events__to_payment="paid", events__created_at__lte=now - CONFIRM_WITHIN)
    )
    if product_ids is not None or customer is not None or shop is not None:
        scope = Q(pk__in=[])
        if product_ids is not None:
            scope |= Q(items__product_id__in=product_ids)
        if customer is not None:
            scope |= Q(customer=customer)
        if shop is not None:
            scope |= Q(shop=shop)
        rows = rows.filter(scope)
    expired = 0
    for pk in sorted(set(rows.values_list("pk", flat=True)))[:limit]:
        with transaction.atomic():
            order = Order.objects.select_for_update().get(pk=pk)
            if _overdue(order):
                _expire(order)
                expired += 1
    return expired


def _mine(user, pk):
    return get_object_or_404(Order.objects.select_for_update(), pk=pk, customer=user)


@transaction.atomic
def cancel_pending(user, pk):
    """The Customer's own pending order. Repeating it changes nothing."""
    order = _mine(user, pk)
    if order.status == "cancelled":
        return order
    if order.status != "pending":
        raise Conflict("This order can no longer be cancelled.", code="invalid_transition")
    if _overdue(order):
        _expire(order)
    else:
        _close(order, user, "customer")
    return order


def pay(user, pk, outcome):
    """Simulated payment of the Customer's own order: `outcome` is success or decline. Repeating
    the same outcome changes nothing."""
    with transaction.atomic():
        order = _mine(user, pk)
        if order.payment_method != "simulated":
            raise Conflict("This order is paid in cash.", code="invalid_transition")
        if _overdue(order):
            _expire(order)  # committed here; the refusal is raised outside the transaction
        elif order.status == "pending":
            wanted = "paid" if outcome == "success" else "failed"
            before = order.payment_status
            if before == "paid" and wanted == "failed":
                raise Conflict("This order is already paid.", code="invalid_transition")
            if before != wanted:
                custom = custom_line(order) if wanted == "paid" else None
                if custom:
                    _check_custom_seller(order, custom)  # refuses before anything is written
                order.payment_status = wanted
                order.save(update_fields=["payment_status", "updated_at"])
                record_event(
                    order, user, "pending", "pending", "payment_succeeded" if wanted == "paid" else "payment_declined",
                    before, wanted,
                )
                if custom:  # paid and confirmed in one transaction
                    order.status = "confirmed"
                    order.save(update_fields=["status", "updated_at"])
                    record_event(order, None, "pending", "confirmed")
            return order
        elif outcome == "success" and order.payment_status == "paid" and custom_line(order):
            return order  # confirmed when it was paid: a repeat changes nothing
    if order.events.filter(to_status="cancelled", actor=None).exists():  # not by its text: the shop writes reasons
        raise Conflict("This order expired.", code="order_expired")
    raise Conflict("This order can no longer be paid.", code="invalid_transition")


def custom_line(order):
    """The custom line of an order made from a quotation, or None for an ordinary order."""
    return next((i for i in order.items.all() if i.production_mode == "custom"), None)


def _check_custom_seller(order, line):
    """A custom order paid online is confirmed in the payment's transaction (Phase 9.5), so the shop must still
    be allowed to sell what was agreed. After the order, the accounts, shop, category and subcategory are
    locked FOR SHARE (the order the shop's confirmation uses) and the rules are read after them. If the shop
    may not, the payment is refused (409 with the reason) and nothing is written: the order stays unpaid and
    pending, with its deadline, retry and cancellation unchanged."""
    owner, sub = order.shop.user_id, line.custom["subcategory"]
    _share(User, {order.customer_id, owner})
    _share(BusinessProfile, {order.shop_id})
    _share(Category, set(Subcategory.objects.filter(pk=sub).values_list("category_id", flat=True)))
    _share(Subcategory, {sub})
    allowed = publishing_eligibility(User.objects.get(pk=owner), Subcategory.objects.filter(pk=sub).first())
    if not allowed.eligible:
        raise Conflict("This shop cannot take the order now.", code=allowed.reasons[0])


def can_confirm(order):
    """The guard for the Artisan's confirmation, on a locked order."""
    return order.status == "pending" and not _overdue(order) and (order.payment_method == "cod" or order.payment_status == "paid")


def settle_cod(order):
    """Delivered or collected: cash was received. The caller saves the order."""
    if order.payment_method == "cod" and order.payment_status == "unpaid":
        order.payment_status = "paid"


# --- Recovery of an unanswered checkout --------------------------------------------------------------


def _check_key(key):
    if not KEY.fullmatch(key):
        fail("idempotency_key", "invalid", "Send an Idempotency-Key header of 16 to 64 letters or digits.")


@transaction.atomic
def lookup(user, key):
    """The order this key made, or 404. Writes nothing. Waiting for the cart lock lets a placement
    still being processed finish first."""
    _check_key(key)
    Cart.objects.select_for_update().filter(user=user).first()
    order = Order.objects.filter(customer=user, idempotency_key=key).first()
    if order is None:
        raise Http404
    return order


@transaction.atomic
def abandon(user, key):
    """Returns the order if the key already made one; otherwise the key can never make one."""
    _check_key(key)
    _locked_cart(user)
    order = Order.objects.filter(customer=user, idempotency_key=key).first()
    if order is None:
        AbandonedCheckout.objects.get_or_create(user=user, key=key)
    return order


# --- Checkout ----------------------------------------------------------------------------------------


def _lines(user):
    items = list(CartItem.objects.filter(cart__user=user).select_related("product").order_by("product_id"))
    if not items:
        raise Conflict("The cart is empty.", code="cart_empty")
    return items


def _quote(user, items, profile, fulfillment, address):
    """What would be ordered now, from current records; raises when it cannot be."""
    if not can_accept_orders(profile):
        raise Conflict("This shop is not taking orders now.", code="shop_cannot_accept_orders")
    live = {
        p.pk: p
        for p in public_products().filter(pk__in=[i.product_id for i in items]).select_related("profile__user", "subcategory")
    }
    pending = dict(
        OrderItem.objects.filter(
            order__customer=user, order__status="pending", production_mode="ready_made", product_id__in=live
        ).values_list("product_id").annotate(Sum("quantity")).order_by()
    )  # fmt: skip
    problems, lines = {}, []
    for item in items:
        product = live.get(item.product_id)
        issues = line_issues(user, product, item.quantity) if product else ["not_available"]
        if product and product.production_mode == "ready_made" and pending.get(product.pk, 0) + item.quantity > MAX_PENDING_UNITS:
            issues = [*issues, "pending_limit"]
        if issues:
            problems[f"items.{item.product_id}"] = [ErrorDetail("Cannot be ordered.", code=c) for c in issues]
        else:
            lines.append((product, item.quantity))
    if problems:
        raise Blocked(problems)
    snapshot, fee = delivery_terms(user, profile, fulfillment, address)
    subtotal = sum(p.effective_price_iqd * q for p, q in lines)
    return {"lines": lines, "address": snapshot, "subtotal": subtotal, "fee": fee, "total": subtotal + fee}


def delivery_terms(user, profile, fulfillment, address):
    """(address copy, fee) for delivery to one of the Customer's addresses or pickup, read now; raises
    when the shop does not offer it. Shared by checkout and custom-order conversion."""
    if fulfillment == "delivery":
        if not profile.offers_delivery:
            fail("fulfillment", "delivery_unavailable", "This shop does not deliver.")
        if address is None:
            fail("address", "required", "Choose an address.")
        chosen = Address.objects.filter(pk=address, user=user).first()
        if chosen is None:  # another account's id looks like one that does not exist
            fail("address", "unknown_address", "Choose one of your addresses.")
        return {f: getattr(chosen, f) for f in ADDRESS_FIELDS}, profile.delivery_fee_iqd
    if not offers_pickup(profile):
        fail("fulfillment", "pickup_unavailable", "This shop does not offer pickup.")
    if address is not None:
        fail("address", "not_allowed", "Pickup needs no address.")
    return {}, 0


def pickup_copy(profile, fulfillment):
    """Where to collect, copied into a pickup order."""
    if fulfillment != "pickup":
        return {}
    return {
        "pickup_city": profile.city, "pickup_district": profile.district, "pickup_address": profile.address_detail,
        "pickup_instructions": profile.pickup_instructions.strip(),
    }  # fmt: skip


def check_disclosure(version, fulfillment):
    """The delivery-information notice the app says it showed: a supported version, on a delivery order only."""
    if not version:
        return
    if version not in DRIVER_DISCLOSURES:
        fail("driver_disclosure", "invalid_choice", "This notice version is not supported.")
    if fulfillment != "delivery":
        fail("driver_disclosure", "not_allowed", "Pickup shares nothing with a Driver.")


def check_limits(user, payment_method):
    """The caps on one Customer's orders in progress, ordinary and custom together. The caller holds the
    Customer's cart lock, the one serialisation point, so two placements cannot pass a cap together."""
    active = Order.objects.filter(customer=user).exclude(status__in=Order.TERMINAL)
    if active.count() >= MAX_ACTIVE:
        raise Conflict("Too many orders in progress.", code="order_limit")
    if payment_method == "simulated" and active.filter(
        payment_method="simulated", payment_status__in=UNPAID
    ).count() >= MAX_UNPAID_SIMULATED:
        raise Conflict("Too many unpaid orders.", code="unpaid_limit")


def preview(user, fulfillment, address=None, payment_method="cod"):
    """Reads only: no lock, no reservation. Placing checks everything again."""
    items = _lines(user)
    profile = BusinessProfile.objects.select_related("user").get(pk=items[0].product.profile_id)
    quote = _quote(user, items, profile, fulfillment, address)
    return {
        "shop": {"slug": profile.slug, "business_name": profile.business_name},
        "fulfillment": fulfillment, "payment_method": payment_method, "address": quote["address"] or None,
        "items": [
            {"product": p.pk, "title": p.title, "quantity": q, "unit_price_iqd": p.effective_price_iqd,
             "line_total_iqd": p.effective_price_iqd * q}
            for p, q in quote["lines"]
        ],
        "subtotal_iqd": quote["subtotal"], "delivery_fee_iqd": quote["fee"], "total_iqd": quote["total"],
    }  # fmt: skip


def _fingerprint(data):
    items = sorted((i["product"], i["quantity"], i["unit_price_iqd"]) for i in data["items"])
    parts = [data["fulfillment"], data["address"], data["payment_method"], items, data["delivery_fee_iqd"], data["total_iqd"]]
    if data.get("driver_disclosure"):  # only when sent, so earlier orders and older apps keep their fingerprints
        parts.append(data["driver_disclosure"])
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def _check_reviewed(data, quote):
    """Each product, quantity, price, the fee and the total, as the Customer saw them."""
    seen = sorted((i["product"], i["quantity"]) for i in data["items"])
    if seen != sorted((p.pk, q) for p, q in quote["lines"]):
        raise Conflict("The cart changed.", code="cart_changed")
    prices = {i["product"]: i["unit_price_iqd"] for i in data["items"]}
    if (
        any(prices[p.pk] != p.effective_price_iqd for p, _ in quote["lines"])
        or data["delivery_fee_iqd"] != quote["fee"]
        or data["total_iqd"] != quote["total"]
    ):
        raise Conflict("Prices changed.", code="price_changed")


@transaction.atomic
def place(user, key, data):
    """Returns (order, created). The same key with the same payload returns the first order."""
    _check_key(key)
    disclosure = data.get("driver_disclosure", "")
    check_disclosure(disclosure, data["fulfillment"])
    fingerprint = _fingerprint(data)
    cart = _locked_cart(user)  # serialises this account's checkouts, so the lookup below is safe
    first = Order.objects.filter(customer=user, idempotency_key=key).first()
    if first:
        if first.fingerprint != fingerprint:
            raise Conflict("This key was used for another order.", code="idempotency_conflict")
        return first, False
    if AbandonedCheckout.objects.filter(user=user, key=key).exists():
        raise Conflict("This attempt was given up.", code="attempt_abandoned")
    items = _lines(user)
    check_limits(user, data["payment_method"])
    shop_id = items[0].product.profile_id
    _share(User, {user.pk, BusinessProfile.objects.values_list("user_id", flat=True).get(pk=shop_id)})
    if not User.objects.filter(pk=user.pk, is_active=True, is_staff=False).exists():
        raise PermissionDenied()  # suspended or promoted since the request was authenticated
    profile = BusinessProfile.objects.select_for_update(of=("self",)).select_related("user").get(pk=shop_id)
    locked = Product.objects.select_for_update(of=("self",)).filter(pk__in=[i.product_id for i in items]).order_by("pk")
    subcategories = {p.subcategory_id for p in locked}
    _share(Category, set(Subcategory.objects.filter(pk__in=subcategories).values_list("category_id", flat=True)))
    _share(Subcategory, subcategories)
    quote = _quote(user, items, profile, data["fulfillment"], data["address"])  # after the locks
    _check_reviewed(data, quote)
    order = Order.objects.create(
        customer=user, shop=profile, shop_name=profile.business_name, shop_phone=profile.public_phone,
        payment_method=data["payment_method"], fulfillment=data["fulfillment"], subtotal_iqd=quote["subtotal"],
        delivery_fee_iqd=quote["fee"], total_iqd=quote["total"], idempotency_key=key, fingerprint=fingerprint,
        driver_disclosure=disclosure,
        **quote["address"], **pickup_copy(profile, data["fulfillment"]),
    )  # fmt: skip
    for product, quantity in quote["lines"]:
        OrderItem.objects.create(
            order=order, product=product, title=product.title, quantity=quantity,
            subcategory_names={x: getattr(product.subcategory, f"name_{x}") for x in ("en", "ckb", "ar")},
            list_price_iqd=product.price_iqd, unit_price_iqd=product.effective_price_iqd,
            line_total_iqd=product.effective_price_iqd * quantity, production_mode=product.production_mode,
            prep_time_value=product.prep_time_value, prep_time_unit=product.prep_time_unit,
        )  # fmt: skip
        if product.production_mode == "ready_made":
            Product.objects.filter(pk=product.pk).update(reserved_quantity=F("reserved_quantity") + quantity)
    record_event(order, user, "", "pending", to_payment=order.payment_status)
    CartItem.objects.filter(cart=cart).delete()
    Cart.objects.filter(pk=cart.pk).update(updated_at=order.created_at)
    return order, True


def _cancel_reason(order):
    """Why it was cancelled or rejected; the timeline says by whom."""
    if order.status not in ("cancelled", "rejected"):
        return ""
    return next((e.reason for e in order.events.all() if e.to_status == order.status), "")


def _pickup(order):
    """Where to collect: only once the Artisan has confirmed, and not after a rejection or cancellation."""
    if order.fulfillment != "pickup" or order.status in ("pending", "rejected", "cancelled"):
        return None
    return {
        "city": order.pickup_city, "district": order.pickup_district, "address": order.pickup_address,
        "instructions": order.pickup_instructions,
    }  # fmt: skip


def _timeline(order):
    """What happened, without saying which account did it."""
    return [
        {"at": e.created_at, "from_status": e.from_status, "status": e.to_status, "payment_status": e.to_payment,
         "reason": e.reason, "by": e.actor_role or actor_role(order, e.actor_id)}
        for e in order.events.all()
    ]  # fmt: skip


def items_data(order, pictures=True):
    """The lines of any view of an order. A custom line has no product and carries `custom`, what was agreed;
    `pictures` (reference picture ids, opened through the custom request) only for the Customer and the shop."""
    return [
        {"product": i.product_id, "title": i.title, "quantity": i.quantity, "unit_price_iqd": i.unit_price_iqd,
         "line_total_iqd": i.line_total_iqd,
         "custom": None if i.custom is None else {k: v for k, v in i.custom.items() if pictures or k != "images"}}
        for i in order.items.all()
    ]  # fmt: skip


def order_data(order):
    """For the Customer who placed it. Lists prefetch `items` and `events`; then this queries nothing."""
    prefetch_related_objects([order], "items", "events")
    open_ = order.status == "pending" and not _overdue(order)
    return {
        "can_cancel": open_,
        "can_pay": open_ and order.payment_method == "simulated" and order.payment_status in UNPAID,
        "pickup": _pickup(order), "timeline": _timeline(order),
        "id": order.pk, "number": order.number, "status": order.status, "payment_method": order.payment_method,
        "payment_status": order.payment_status, "fulfillment": order.fulfillment, "created_at": order.created_at,
        "expires_at": deadline(order), "cancel_reason": _cancel_reason(order),
        "shop": {"business_name": order.shop_name, "phone": order.shop_phone},
        "address": {f: getattr(order, f) for f in ADDRESS_FIELDS} if order.fulfillment == "delivery" else None,
        "custom": custom_line(order) is not None, "items": items_data(order),
        "subtotal_iqd": order.subtotal_iqd, "delivery_fee_iqd": order.delivery_fee_iqd, "total_iqd": order.total_iqd,
    }  # fmt: skip
