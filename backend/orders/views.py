"""Addresses, cart and checkout API. Everything belongs to the signed-in account (`IsCustomer`: Customers,
Artisans and Drivers; staff are refused). Another account's address is a 404."""

from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from accounts.permissions import IsApprovedArtisan, IsCustomer
from accounts.serializers import PhoneNumberField, StrictSerializer
from accounts.views import Pagination
from artisans.shop import my_profile
from reviews import orderinfo as reviews_info

from . import checkout, fulfillment, services
from .models import DRIVER_DISCLOSURES, MAX_LINES, MAX_QUANTITY, Address, CartItem, Order


class AddressSerializer(StrictSerializer):
    recipient_name = serializers.CharField(max_length=100)
    phone = PhoneNumberField(validators=User._meta.get_field("phone_number").validators)
    city = serializers.CharField(max_length=100)
    district = serializers.CharField(max_length=100)
    details = serializers.CharField(max_length=255)
    is_default = serializers.BooleanField(required=False)


def _address(a):
    return {
        "id": a.pk, "recipient_name": a.recipient_name, "phone": a.phone, "city": a.city,
        "district": a.district, "details": a.details, "is_default": a.is_default,
    }  # fmt: skip


class Mine(APIView):
    permission_classes = [IsCustomer]


class AddressListView(Mine):
    def get(self, request):
        return Response({"results": [_address(a) for a in Address.objects.filter(user=request.user)]})

    def post(self, request):
        data = AddressSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(_address(services.create_address(request.user, dict(data.validated_data))), status=201)


class AddressView(Mine):
    def get(self, request, pk):
        return Response(_address(get_object_or_404(Address, pk=pk, user=request.user)))

    def patch(self, request, pk):
        data = AddressSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        return Response(_address(services.update_address(request.user, pk, dict(data.validated_data))))

    def delete(self, request, pk):
        services.delete_address(request.user, pk)
        return Response(status=204)


class _Add(StrictSerializer):
    product = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1, max_value=MAX_QUANTITY, default=1)
    replace = serializers.BooleanField(default=False)


class _Quantity(StrictSerializer):
    quantity = serializers.IntegerField(min_value=1, max_value=MAX_QUANTITY)


class CartMixin(Mine):
    def expire(self, request, *products):
        """Before stock is judged: overdue orders of this Customer or holding these products."""
        in_cart = CartItem.objects.filter(cart__user=request.user).values_list("product_id", flat=True)
        checkout.expire_overdue(product_ids=[*in_cart, *products], customer=request.user)

    def cart(self, request):
        return Response(services.cart_data(request.user, request))


class CartView(CartMixin):
    def get(self, request):
        self.expire(request)
        return self.cart(request)

    def delete(self, request):
        services.clear(request.user)
        return self.cart(request)


class CartItemsView(CartMixin):
    def post(self, request):
        data = _Add(data=request.data)
        data.is_valid(raise_exception=True)
        d = data.validated_data
        self.expire(request, d["product"])
        services.add_item(request.user, d["product"], d["quantity"], d["replace"])
        return self.cart(request)


class CartItemView(CartMixin):
    def put(self, request, product_id):
        data = _Quantity(data=request.data)
        data.is_valid(raise_exception=True)
        self.expire(request, product_id)
        services.set_quantity(request.user, product_id, data.validated_data["quantity"])
        return self.cart(request)

    def delete(self, request, product_id):
        services.remove_item(request.user, product_id)
        return self.cart(request)


class _Choice(StrictSerializer):
    fulfillment = serializers.ChoiceField(choices=["delivery", "pickup"])
    address = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    payment_method = serializers.ChoiceField(choices=["cod", "simulated"], default="cod")


class _ExpectedLine(StrictSerializer):
    product = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1, max_value=MAX_QUANTITY)
    unit_price_iqd = serializers.IntegerField(min_value=0)


class _Place(_Choice):
    """The choice plus what the Customer reviewed."""

    # Sent only by an app that showed the delivery notice; without it no Driver may be given the order.
    driver_disclosure = serializers.ChoiceField(choices=DRIVER_DISCLOSURES, required=False)
    items = _ExpectedLine(many=True, allow_empty=False, max_length=MAX_LINES)
    delivery_fee_iqd = serializers.IntegerField(min_value=0)
    total_iqd = serializers.IntegerField(min_value=0)


def _valid(serializer, data):
    s = serializer(data=data)
    s.is_valid(raise_exception=True)
    return s.validated_data


class PreviewView(CartMixin):
    def post(self, request):
        self.expire(request)
        return Response(checkout.preview(request.user, **_valid(_Choice, request.data)))


def _key(request):
    return request.headers.get("Idempotency-Key", "")


class OrdersView(CartMixin):
    def get(self, request):
        state = request.query_params.get("state", "")
        if state not in ("", "active", "past"):
            services.fail("state", "invalid", "Use active or past.")
        checkout.expire_overdue(customer=request.user)
        rows = Order.objects.filter(customer=request.user).select_related("shop").prefetch_related("items", "events")  # newest first
        if state:
            ended = Q(status__in=Order.TERMINAL)
            rows = rows.filter(ended if state == "past" else ~ended)
        paginator = Pagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        data = [checkout.order_data(o) for o in page]
        reviews_info.add(request.user, page, data)
        return paginator.get_paginated_response(data)

    def post(self, request):
        data = _valid(_Place, request.data)
        self.expire(request)
        order, created = checkout.place(request.user, _key(request), data)
        return Response(checkout.order_data(order), status=201 if created else 200)


class CancelView(Mine):
    def post(self, request, pk):
        return Response(checkout.order_data(checkout.cancel_pending(request.user, pk)))


class _Outcome(StrictSerializer):
    outcome = serializers.ChoiceField(choices=["success", "decline"])  # no card data exists


class OrderView(Mine):
    def get(self, request, pk):
        checkout.expire_overdue(customer=request.user)
        order = get_object_or_404(Order, pk=pk, customer=request.user)
        data = checkout.order_data(order)
        reviews_info.add(request.user, [order], [data])
        return Response(data)


class PayView(Mine):
    def post(self, request, pk):
        outcome = _valid(_Outcome, request.data)["outcome"]
        return Response(checkout.order_data(checkout.pay(request.user, pk, outcome)))


class LookupView(Mine):
    def get(self, request):
        checkout.expire_overdue(customer=request.user)
        return Response(checkout.order_data(checkout.lookup(request.user, _key(request))))


class AbandonView(Mine):
    def post(self, request):
        checkout.expire_overdue(customer=request.user)
        order = checkout.abandon(request.user, _key(request))
        return Response(checkout.order_data(order)) if order else Response(status=204)


# --- The shop's side ----------------------------------------------------------------------------------

STATES = {"new": ["pending"], "active": ["confirmed", "preparing", "out_for_delivery", "ready_for_pickup"], "past": list(Order.TERMINAL)}


class ShopOrders(APIView):
    """The signed-in Artisan's own shop; another shop's order is a 404."""

    permission_classes = [IsApprovedArtisan]

    def shop(self, request):
        profile = my_profile(request.user)
        checkout.expire_overdue(shop=profile)
        return profile

    def one(self, request, pk, profile):
        order = get_object_or_404(Order.objects.select_related("customer", "shop"), pk=pk, shop=profile)
        return Response(fulfillment.order_data(order, not profile.restricted_at))


class ShopOrderListView(ShopOrders):
    def get(self, request):
        profile = self.shop(request)
        rows = Order.objects.filter(shop=profile).select_related("customer", "shop").prefetch_related("items", "events", "deliveries")
        for name, allowed in (("state", STATES), ("status", Order.Status.values)):
            value = request.query_params.get(name, "")
            if value:
                if value not in allowed:
                    services.fail(name, "invalid", "Unknown filter.")
                rows = rows.filter(status__in=allowed[value] if name == "state" else [value])
        paginator = Pagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        unrestricted = not profile.restricted_at
        return paginator.get_paginated_response([fulfillment.order_data(o, unrestricted) for o in page])


class ShopOrderView(ShopOrders):
    def get(self, request, pk):
        return self.one(request, pk, self.shop(request))


class _NoFields(StrictSerializer):
    pass


class _Reason(StrictSerializer):
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class ShopOrderActionView(ShopOrders):
    def post(self, request, pk, action):
        if action not in fulfillment.TARGET:
            raise Http404
        data = _valid(_Reason if action in fulfillment.NEEDS_REASON else _NoFields, request.data)
        fulfillment.act(request.user, pk, action, data.get("reason", ""))
        return self.one(request, pk, my_profile(request.user))
