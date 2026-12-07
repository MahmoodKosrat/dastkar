"""Addresses and the cart. Every change locks one row that belongs to the account (the user for
addresses, the cart for lines), so two taps or two devices cannot break a limit or a rule.

Prices, availability and visibility are read live; nothing here decides them: a line is public
only if `public_products()` says so, and the shop takes orders only if `can_accept_orders` does.
"""

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import APIException, ErrorDetail

from accounts.models import User
from artisans.products import public_image_url, public_products
from artisans.shop import can_accept_orders, public_profiles, shop_state

from .models import MAX_ADDRESSES, MAX_LINES, MAX_QUANTITY, Address, Cart, CartItem


class Conflict(APIException):
    status_code = 409


def fail(field, code, message="Invalid."):
    raise serializers.ValidationError({field: [ErrorDetail(message, code=code)]})


# --- Addresses ------------------------------------------------------------------------------------


def _lock_user(user):
    User.objects.select_for_update().get(pk=user.pk)


def _make_default(address):
    Address.objects.filter(user_id=address.user_id, is_default=True).exclude(pk=address.pk).update(is_default=False)
    address.is_default = True
    address.save(update_fields=["is_default"])


@transaction.atomic
def create_address(user, data):
    _lock_user(user)
    count = Address.objects.filter(user=user).count()
    if count >= MAX_ADDRESSES:
        fail("non_field_errors", "too_many_addresses", "You have the most addresses allowed.")
    wanted = data.pop("is_default", False)
    address = Address.objects.create(user=user, **data)
    if wanted or count == 0:  # the first address is the default
        _make_default(address)
    return address


@transaction.atomic
def update_address(user, pk, data):
    _lock_user(user)
    address = get_object_or_404(Address, pk=pk, user=user)
    wanted = data.pop("is_default", None)
    if wanted is False and address.is_default:
        fail("is_default", "default_required", "Choose another default address instead.")
    for name, value in data.items():
        setattr(address, name, value)
    address.save()
    if wanted:
        _make_default(address)
    return address


@transaction.atomic
def delete_address(user, pk):
    _lock_user(user)
    address = get_object_or_404(Address, pk=pk, user=user)
    was_default = address.is_default
    address.delete()
    if was_default:
        first = Address.objects.filter(user=user).order_by("id").first()
        if first:
            _make_default(first)


# --- The cart -----------------------------------------------------------------------------------------


def _locked_cart(user):
    Cart.objects.get_or_create(user=user)
    return Cart.objects.select_for_update().get(user=user)


def _product(pk):
    return get_object_or_404(public_products().select_related("profile__user"), pk=pk)


def _check_purchasable(user, product, quantity):
    """Raises when this many of this public product cannot be put in the cart now."""
    if product.profile.user_id == user.pk:
        fail("product", "own_product", "You cannot order from your own shop.")
    if not product.is_available:
        fail("product", "unavailable", "This product is temporarily unavailable.")
    if quantity > MAX_QUANTITY:
        fail("quantity", "max_quantity", "Too many of one product.")
    if product.production_mode == "ready_made" and quantity > product.available_stock:
        fail("quantity", "insufficient_stock", "Not enough in stock.")


@transaction.atomic
def add_item(user, product_id, quantity, replace=False):
    """Adds `quantity` to the line. A product of another shop needs `replace`, which empties the
    cart first. Nothing is reserved."""
    cart = _locked_cart(user)
    product = _product(product_id)
    items = list(cart.items.select_related("product"))
    existing = next((i for i in items if i.product_id == product.pk), None)
    other_shop = any(i.product.profile_id != product.profile_id for i in items)
    total = quantity + (existing.quantity if existing and not other_shop else 0)
    _check_purchasable(user, product, total)  # before anything is removed
    if other_shop:
        if not replace:
            raise Conflict("The cart holds products of another shop.", code="different_shop")
        cart.items.all().delete()
        items, existing = [], None
    if existing:
        existing.quantity = total
        existing.save(update_fields=["quantity"])
    else:
        if len(items) >= MAX_LINES:
            fail("non_field_errors", "cart_full", "The cart has the most lines allowed.")
        CartItem.objects.create(cart=cart, product=product, quantity=quantity)
    cart.save(update_fields=["updated_at"])


@transaction.atomic
def set_quantity(user, product_id, quantity):
    """Lowering is always allowed, so a line with a problem can be corrected; raising needs the
    product to be purchasable in that number now."""
    cart = _locked_cart(user)
    item = get_object_or_404(cart.items, product_id=product_id)
    if quantity > item.quantity:
        _check_purchasable(user, _product(product_id), quantity)
    item.quantity = quantity
    item.save(update_fields=["quantity"])


@transaction.atomic
def remove_item(user, product_id):
    _locked_cart(user).items.filter(product_id=product_id).delete()


@transaction.atomic
def clear(user):
    _locked_cart(user).items.all().delete()


def line_issues(user, product, quantity):
    """Why this many of a public product cannot be ordered now (also used by checkout)."""
    issues = []
    if product.profile.user_id == user.pk:
        issues.append("own_product")
    if not product.is_available:
        issues.append("unavailable")
    if product.production_mode == "ready_made" and product.available_stock < quantity:
        issues.append("insufficient_stock" if product.available_stock else "out_of_stock")
    return issues


def offers_pickup(profile):
    """Pickup can be ordered only when the shop also says how to collect."""
    return profile.offers_pickup and bool(profile.pickup_instructions.strip())


def cart_data(user, request):
    """The cart with live prices. A line whose product is not public shows only its id and
    quantity. Totals count only lines without a problem."""
    items = list(CartItem.objects.filter(cart__user=user).select_related("product"))
    live = {
        p.pk: p
        for p in public_products().filter(pk__in=[i.product_id for i in items])
        .select_related("profile__user").prefetch_related("images")
    }  # fmt: skip
    # The shop block is shown only while the shop itself is public.
    profile = public_profiles().filter(pk__in=[i.product.profile_id for i in items]).first() if items else None
    shop = None
    if profile:
        accepting = can_accept_orders(profile)
        shop = {
            "slug": profile.slug, "business_name": profile.business_name, "state": shop_state(profile)["state"],
            "accepting_orders": accepting, "offers_delivery": profile.offers_delivery,
            "offers_pickup": offers_pickup(profile), "delivery_fee_iqd": profile.delivery_fee_iqd,
        }  # fmt: skip
    lines, subtotal = [], 0
    for item in items:
        p = live.get(item.product_id)
        if p is None:
            lines.append({"product_id": item.product_id, "quantity": item.quantity, "issues": ["not_available"]})
            continue
        issues = line_issues(user, p, item.quantity)
        line_total = p.effective_price_iqd * item.quantity
        if not issues:
            subtotal += line_total
        cover = next((i for i in p.images.all() if i.is_cover), None)
        lines.append({
            "product_id": p.pk, "quantity": item.quantity, "issues": issues, "title": p.title,
            "price_iqd": p.price_iqd, "unit_price_iqd": p.effective_price_iqd, "line_total_iqd": line_total,
            "max_quantity": MAX_QUANTITY if p.available_stock is None else min(p.available_stock, MAX_QUANTITY),
            "production_mode": p.production_mode,
            "cover": public_image_url(request, p, cover) if cover else None,
        })  # fmt: skip
    ready = bool(items) and bool(shop and shop["accepting_orders"]) and not any(line["issues"] for line in lines)
    return {
        "shop": shop, "items": lines, "count": sum(i.quantity for i in items), "subtotal_iqd": subtotal, "ready": ready,
        "totals": {
            "delivery": subtotal + shop["delivery_fee_iqd"] if shop and shop["offers_delivery"] else None,
            "pickup": subtotal if shop and shop["offers_pickup"] else None,
        },
    }  # fmt: skip
