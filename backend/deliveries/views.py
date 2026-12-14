"""The API only translates. Output is built field by field in `services`; the pickup point has no other reader."""

from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from accounts.permissions import IsApprovedArtisan, IsDriver
from accounts.serializers import PhoneNumberField, StrictSerializer
from artisans.shop import my_profile

from . import services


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
