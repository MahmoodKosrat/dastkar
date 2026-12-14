"""The API only translates. Output is built field by field in `services`; the pickup point has no other reader."""

from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from accounts.permissions import IsApprovedArtisan, IsDriver, IsSuperAdmin
from accounts.serializers import PhoneNumberField, StrictSerializer
from accounts.views import Pagination
from artisans.shop import my_profile

from . import assignment, driver, services


class _Profile(StrictSerializer):
    available = serializers.BooleanField(required=False)
    work_phone = PhoneNumberField(
        validators=User._meta.get_field("phone_number").validators, required=False, allow_blank=True
    )
    accept_work_phone = serializers.BooleanField(required=False)


class _Point(StrictSerializer):
    city = serializers.CharField(max_length=100)
    district = serializers.CharField(max_length=100)
    address = serializers.CharField(max_length=255)
    directions = serializers.CharField(max_length=300, allow_blank=True, default="")


def _valid(serializer, data):
    s = serializer(data=data)
    s.is_valid(raise_exception=True)
    return s.validated_data


class DriverProfileView(APIView):
    """The signed-in Driver's own."""

    permission_classes = [IsDriver]

    def get(self, request):
        return Response(services.profile_data(request.user))

    def patch(self, request):
        services.update_profile(request.user, _valid(_Profile, request.data))
        return self.get(request)


class PickupPointView(APIView):
    """The signed-in Artisan's own approved shop."""

    permission_classes = [IsApprovedArtisan]

    def get(self, request):
        return Response({"pickup_point": services.point_data(my_profile(request.user))})

    def put(self, request):
        services.save_point(my_profile(request.user), _valid(_Point, request.data))
        return self.get(request)


# --- The Driver's own deliveries --------------------------------------------------------------------------


class _Nothing(StrictSerializer):
    pass


class DriverDeliveries(APIView):
    permission_classes = [IsDriver]


class DriverDeliveryListView(DriverDeliveries):
    def get(self, request):
        rows = driver.listing(request.user, request.query_params.get("state", "offers"))
        paginator = Pagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([driver.data(a) for a in page])


class DriverDeliveryView(DriverDeliveries):
    def get(self, request, pk):
        return Response(driver.data(get_object_or_404(driver.mine(request.user).select_related("order"), pk=pk)))


class DriverDeliveryActionView(DriverDeliveries):
    def post(self, request, pk, action):
        if action not in driver.STEPS:
            raise Http404
        _valid(_Nothing, request.data)
        return Response(driver.data(driver.act(request.user, pk, action)))


# --- Offering: the shop, and the Super Admin ---------------------------------------------------------------


class _Attempt(StrictSerializer):
    attempt = serializers.IntegerField(min_value=1, max_value=32767)


class _Offer(_Attempt):
    driver = serializers.CharField(max_length=24)


class _ShopSide(APIView):
    """The signed-in Artisan's own shop; another shop's order is a 404."""

    permission_classes = [IsApprovedArtisan]

    def shop(self):
        return my_profile(self.request.user)


class _AdminSide(APIView):
    permission_classes = [IsSuperAdmin]

    def shop(self):
        return None  # any order


class DirectoryView(_ShopSide):
    throttle_scope = "driver_directory"

    def get(self, request, pk):
        return Response({"results": assignment.directory(pk, request.query_params.get("search", ""), self.shop())})


class AssignmentView(_ShopSide):
    """The order's attempts, and a new offer."""

    throttle_scope = "driver_offers"

    def get_throttles(self):
        return super().get_throttles() if self.request.method == "POST" else []

    def get(self, request, pk):
        return Response(assignment.attempts_data(pk, self.shop()))

    def post(self, request, pk):
        data, shop = _valid(_Offer, request.data), self.shop()
        attempt, created = assignment.offer(request.user, pk, data["driver"], data["attempt"], shop)
        return Response(assignment.attempt_data(attempt, shop), status=201 if created else 200)


class WithdrawView(_ShopSide):
    def post(self, request, pk):
        number, shop = _valid(_Attempt, request.data)["attempt"], self.shop()
        return Response(assignment.attempt_data(assignment.withdraw(request.user, pk, number, shop), shop))


class AdminDirectoryView(_AdminSide, DirectoryView):
    pass


class AdminAssignmentView(_AdminSide, AssignmentView):
    pass


class AdminWithdrawView(_AdminSide, WithdrawView):
    pass
