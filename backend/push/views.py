"""`/api/push/`: register a phone, release it without signing in, and open what a push referred to. Signed-in calls are
for marketplace accounts (Customers, Artisans, Drivers), never staff, as the notification centre."""

from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsCustomer
from accounts.serializers import StrictSerializer
from notifications.audience import AUDIENCES, visible
from notifications.serializers import items

from . import registration
from .models import Outbox


def _secret():
    return serializers.RegexField(r"^[A-Za-z0-9_-]{32,128}\Z", trim_whitespace=False)


class DeviceSerializer(StrictSerializer):
    installation_id = serializers.RegexField(r"^[A-Za-z0-9_-]{16,200}\Z")
    secret = _secret()
    platform = serializers.ChoiceField(choices=["android", "ios"])


class ReleaseSerializer(StrictSerializer):
    registration = serializers.RegexField(r"^[A-Za-z0-9_-]{20,43}\Z")
    secret = _secret()


def _read(kind, request):
    serializer = kind(data=request.data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class DeviceView(APIView):
    permission_classes = [IsCustomer]
    throttle_scope = "push_device"

    def post(self, request):
        device = registration.register(request.user, request.auth, **_read(DeviceSerializer, request))
        return Response({"registration": device.ref})


class ReleaseView(APIView):
    """No sign-in: the registration's reference and the installation's secret are the proof. Always the same answer."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "push_release"

    def post(self, request):
        registration.release(**_read(ReleaseSerializer, request))
        return Response(status=204)


class OpenView(APIView):
    """What a tapped push was about, only for the account it was for, and only what that account may see now."""

    permission_classes = [IsCustomer]
    throttle_scope = "notifications"

    def get(self, request, ref):
        queued = Outbox.objects.filter(ref=ref, user_id=request.user.pk).first()
        if queued:
            for side in AUDIENCES:
                row = visible(request.user, side).filter(pk=queued.notice_id).first()
                if row:
                    return Response(items([row], request.user, side)[0])
        raise NotFound()
