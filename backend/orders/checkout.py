"""Checkout, order creation and reserved stock.

Placing an order is one transaction that locks, in this order: the cart, the Customer's and the
Artisan's accounts, the shop, the products, their categories and their subcategories (each group by
ascending id). Every rule is read after the last lock: that is the serialisation point. A writer
that changes any of these rows either committed before it (and is seen) or waits for the order.
Accounts, categories and subcategories are locked FOR SHARE, so checkouts do not queue on them.
Changing an existing order locks the order and then its products; checkout never locks one.
"""

import hashlib
import json
import re

from django.db import connection, transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ErrorDetail, PermissionDenied, ValidationError

from accounts.models import User
from artisans.models import BusinessProfile, Product
from artisans.products import public_products
from artisans.shop import can_accept_orders
from catalog.models import Category, Subcategory

from .models import Address, Cart, CartItem, Order, OrderEvent, OrderItem
from .services import Conflict, _locked_cart, fail, line_issues, offers_pickup

MAX_ACTIVE, MAX_UNPAID_SIMULATED = 10, 3
SIMULATED_PAYMENTS = False  # until payment and expiry exist: nothing may hold stock unpaid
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


@transaction.atomic
def cancel_pending(user, pk):
    """The Customer's own pending order. Repeating it changes nothing."""
    order = get_object_or_404(Order.objects.select_for_update(), pk=pk, customer=user)
    if order.status == "cancelled":
        return order
    if order.status != "pending":
        raise Conflict("This order can no longer be cancelled.", code="invalid_transition")
    release_stock(order)
    order.status = "cancelled"
    if order.payment_status in ("unpaid", "failed"):
        order.payment_status = "voided"
    order.save(update_fields=["status", "payment_status", "stock_state", "updated_at"])
    OrderEvent.objects.create(order=order, actor=user, from_status="pending", to_status="cancelled")
    return order


# --- Checkout ----------------------------------------------------------------------------------------


def _lines(user):
    items = list(CartItem.objects.filter(cart__user=user).select_related("product").order_by("product_id"))
    if not items:
        raise Conflict("The cart is empty.", code="cart_empty")
    return items


def _quote(user, items, profile, fulfillment, address, payment_method):
    """What would be ordered now, from current records; raises when it cannot be."""
    if payment_method == "simulated" and not SIMULATED_PAYMENTS:
        fail("payment_method", "unavailable", "Simulated payment is not available yet.")
    if not can_accept_orders(profile):
        raise Conflict("This shop is not taking orders now.", code="shop_cannot_accept_orders")
    live = {
        p.pk: p
        for p in public_products().filter(pk__in=[i.product_id for i in items]).select_related("profile__user", "subcategory")
    }
    problems, lines = {}, []
    for item in items:
        product = live.get(item.product_id)
        issues = line_issues(user, product, item.quantity) if product else ["not_available"]
        if issues:
            problems[f"items.{item.product_id}"] = [ErrorDetail("Cannot be ordered.", code=c) for c in issues]
        else:
            lines.append((product, item.quantity))
    if problems:
        raise Blocked(problems)
    if fulfillment == "delivery":
        if not profile.offers_delivery:
            fail("fulfillment", "delivery_unavailable", "This shop does not deliver.")
        if address is None:
            fail("address", "required", "Choose an address.")
        chosen = Address.objects.filter(pk=address, user=user).first()
        if chosen is None:  # another account's id looks like one that does not exist
            fail("address", "unknown_address", "Choose one of your addresses.")
        snapshot, fee = {f: getattr(chosen, f) for f in ADDRESS_FIELDS}, profile.delivery_fee_iqd
    else:
        if not offers_pickup(profile):
            fail("fulfillment", "pickup_unavailable", "This shop does not offer pickup.")
        if address is not None:
            fail("address", "not_allowed", "Pickup needs no address.")
        snapshot, fee = {}, 0
    subtotal = sum(p.effective_price_iqd * q for p, q in lines)
    return {"lines": lines, "address": snapshot, "subtotal": subtotal, "fee": fee, "total": subtotal + fee}


def preview(user, fulfillment, address=None, payment_method="cod"):
    """Reads only: no lock, no reservation. Placing checks everything again."""
    items = _lines(user)
    profile = BusinessProfile.objects.select_related("user").get(pk=items[0].product.profile_id)
    quote = _quote(user, items, profile, fulfillment, address, payment_method)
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
    if not KEY.fullmatch(key):
        fail("idempotency_key", "invalid", "Send an Idempotency-Key header of 16 to 64 letters or digits.")
    fingerprint = _fingerprint(data)
    cart = _locked_cart(user)  # serialises this account's checkouts, so the lookup below is safe
    first = Order.objects.filter(customer=user, idempotency_key=key).first()
    if first:
        if first.fingerprint != fingerprint:
            raise Conflict("This key was used for another order.", code="idempotency_conflict")
        return first, False
    items = _lines(user)
    active = Order.objects.filter(customer=user).exclude(status__in=Order.TERMINAL)
    if active.count() >= MAX_ACTIVE:
        raise Conflict("Too many orders in progress.", code="order_limit")
    if data["payment_method"] == "simulated" and active.filter(
        payment_method="simulated", payment_status__in=["unpaid", "failed"]
    ).count() >= MAX_UNPAID_SIMULATED:
        raise Conflict("Too many unpaid orders.", code="unpaid_limit")
    shop_id = items[0].product.profile_id
    _share(User, {user.pk, BusinessProfile.objects.values_list("user_id", flat=True).get(pk=shop_id)})
    if not User.objects.filter(pk=user.pk, is_active=True, is_staff=False).exists():
        raise PermissionDenied()  # suspended or promoted since the request was authenticated
    profile = BusinessProfile.objects.select_for_update(of=("self",)).select_related("user").get(pk=shop_id)
    locked = Product.objects.select_for_update(of=("self",)).filter(pk__in=[i.product_id for i in items]).order_by("pk")
    subcategories = {p.subcategory_id for p in locked}
    _share(Category, set(Subcategory.objects.filter(pk__in=subcategories).values_list("category_id", flat=True)))
    _share(Subcategory, subcategories)
    quote = _quote(user, items, profile, data["fulfillment"], data["address"], data["payment_method"])  # after the locks
    _check_reviewed(data, quote)
    pickup = {}
    if data["fulfillment"] == "pickup":
        pickup = {
            "pickup_city": profile.city, "pickup_district": profile.district, "pickup_address": profile.address_detail,
            "pickup_instructions": profile.pickup_instructions.strip(),
        }  # fmt: skip
    order = Order.objects.create(
        customer=user, shop=profile, shop_name=profile.business_name, shop_phone=profile.public_phone,
        payment_method=data["payment_method"], fulfillment=data["fulfillment"], subtotal_iqd=quote["subtotal"],
        delivery_fee_iqd=quote["fee"], total_iqd=quote["total"], idempotency_key=key, fingerprint=fingerprint,
        **quote["address"], **pickup,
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
    OrderEvent.objects.create(order=order, actor=user, to_status="pending")
    CartItem.objects.filter(cart=cart).delete()
    Cart.objects.filter(pk=cart.pk).update(updated_at=order.created_at)
    return order, True


def order_data(order):
    """For the Customer who placed it. Pickup details are not included before confirmation."""
    return {
        "id": order.pk, "number": order.number, "status": order.status, "payment_method": order.payment_method,
        "payment_status": order.payment_status, "fulfillment": order.fulfillment, "created_at": order.created_at,
        "shop": {"business_name": order.shop_name, "phone": order.shop_phone},
        "address": {f: getattr(order, f) for f in ADDRESS_FIELDS} if order.fulfillment == "delivery" else None,
        "items": [
            {"product": i.product_id, "title": i.title, "quantity": i.quantity, "unit_price_iqd": i.unit_price_iqd,
             "line_total_iqd": i.line_total_iqd}
            for i in order.items.all()
        ],
        "subtotal_iqd": order.subtotal_iqd, "delivery_fee_iqd": order.delivery_fee_iqd, "total_iqd": order.total_iqd,
    }  # fmt: skip
