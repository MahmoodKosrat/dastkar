import datetime
import re

from django.db.models import Q
from rest_framework import generics, status
from rest_framework.filters import SearchFilter
from rest_framework.exceptions import ErrorDetail, NotFound, PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import (
    TokenBlacklistView,
    TokenObtainPairView,
    TokenRefreshView,
)

from dastkar.params import whole
from dastkar.throttling import ScopedRateThrottle

from . import email_flows, mail_queue, recovery, self_service, services, sessions
from .models import AuditLog, User
from .permissions import IsAdmin, IsSuperAdmin
from .tokens import SESSION_CLAIM
from .serializers import (
    AccountCreateSerializer,
    AccountFilterSerializer,
    AccountSerializer,
    AccountUpdateSerializer,
    AdminCreateSerializer,
    AdminPermissionsSerializer,
    AuditLogSerializer,
    CurrentPasswordSerializer,
    EmailedCodeSerializer,
    ForgotSerializer,
    LoginSerializer,
    OwnProfileSerializer,
    PasswordChangeSerializer,
    ProfileUpdateSerializer,
    ResetSerializer,
    VerifyEmailSerializer,
    LogoutSerializer,
    RefreshSerializer,
    RegisterSerializer,
    SessionSerializer,
)

from .throttles import (
    EmailCodeDayThrottle,
    EmailCodeHourThrottle,
    ForgotAddressThrottle,
    ForgotNetworkDayThrottle,
    ForgotNetworkHourThrottle,
    LoginAccountThrottle,
    PasswordCheckThrottle,
    RenameThrottle,
)


class RegisterView(APIView):
    authentication_classes = []  # a stale token must not block sign-up
    permission_classes = [AllowAny]
    throttle_scope = "register"

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        refresh = LoginSerializer.get_token(user, platform=sessions.platform_of(request))
        return Response(
            {
                "user": OwnProfileSerializer(user).data,
                "access": str(refresh.access_token),
                "refresh": str(refresh),
            },
            status=status.HTTP_201_CREATED,
        )


class LoginView(TokenObtainPairView):
    serializer_class = LoginSerializer
    throttle_classes = [ScopedRateThrottle, LoginAccountThrottle]
    throttle_scope = "login"


class RefreshView(TokenRefreshView):
    serializer_class = RefreshSerializer
    throttle_scope = "token"


class LogoutView(TokenBlacklistView):
    """Needs only the refresh token, so an expired access token can still log out."""

    serializer_class = LogoutSerializer

    throttle_scope = "token"

    def post(self, request, *args, **kwargs):
        super().post(request, *args, **kwargs)
        return Response(status=status.HTTP_204_NO_CONTENT)


def valid(serializer_class, request):
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class ProfileView(APIView):
    throttle_classes = [PasswordCheckThrottle, RenameThrottle]

    def get(self, request):
        return Response(OwnProfileSerializer(request.user).data)

    def patch(self, request):
        user = self_service.update_profile(request, valid(ProfileUpdateSerializer, request))
        return Response(OwnProfileSerializer(user).data)


class _RestartSessionsView(APIView):
    """Answers like a sign-in: the tokens to use from now on."""

    serializer_class = None
    throttle_classes = [PasswordCheckThrottle]

    def post(self, request):
        user, token = self_service.restart_sessions(request, **valid(self.serializer_class, request))
        return Response(
            {"user": OwnProfileSerializer(user).data, "access": str(token.access_token), "refresh": str(token)}
        )


class PasswordView(_RestartSessionsView):
    serializer_class = PasswordChangeSerializer


class LogoutOthersView(_RestartSessionsView):
    serializer_class = CurrentPasswordSerializer


# --- Email: verification, forgotten passwords, activation -------------------


class ForgotPasswordView(APIView):
    authentication_classes = []  # a stale token must not stand in the way of getting back in
    permission_classes = [AllowAny]
    # The network in general, then this network for this address, then the address from anywhere.
    throttle_classes = [ScopedRateThrottle, ForgotNetworkHourThrottle, ForgotNetworkDayThrottle, ForgotAddressThrottle]
    throttle_scope = "forgot"

    def check_throttles(self, request):
        """Stops at the first refusal: DRF would go on counting, and a stranger's refused requests would use up the
        address's day."""
        for throttle in self.get_throttles():
            if not throttle.allow_request(request, self):
                self.throttled(request, throttle.wait())

    def post(self, request):
        mail_queue.require_email()
        return Response({"request": email_flows.ask_for_password(valid(ForgotSerializer, request)["email"])})


class ResetPasswordView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "reset"

    def post(self, request):
        mail_queue.require_email()
        data = valid(ResetSerializer, request)
        email_flows.set_password_by_code(data["request"], data["code"], data["new_password"])
        return Response({})


class SendEmailCodeView(APIView):
    throttle_classes = [EmailCodeHourThrottle, EmailCodeDayThrottle]

    def post(self, request):
        email_flows.send_verification(request.user)
        return Response({})


class VerifyEmailView(APIView):
    throttle_classes = [PasswordCheckThrottle]

    def post(self, request):
        mail_queue.require_email()
        data = valid(VerifyEmailSerializer, request)
        user = email_flows.verify(request, data["code"], data["current_password"])
        return Response(OwnProfileSerializer(user).data)


class DisputeRecoveryView(APIView):
    """The holder objects to a recovery of their account: a deliberate act, with the password."""

    throttle_classes = [PasswordCheckThrottle]

    def post(self, request):
        data = valid(CurrentPasswordSerializer, request)
        return Response({"disputed": recovery.dispute_own(request, data["current_password"])})


# --- Administration ---------------------------------------------------------

# The permission an admin needs for each field; everything else is manage_users.
ROLE_PERMISSIONS = {
    "is_artisan": "accounts.manage_artisans",
    "is_driver": "accounts.manage_drivers",
}
MANAGE_USERS = "accounts.manage_users"

ROLE_FILTERS = {
    "customer": Q(is_staff=False),
    "artisan": Q(is_artisan=True),
    "driver": Q(is_driver=True),
    "admin": Q(is_staff=True, is_superuser=False),
    "super_admin": Q(is_superuser=True),
}
STATUS_FILTERS = {
    "active": Q(is_active=True),
    "inactive": Q(is_active=False, suspended_at=None, deleted_at=None),
    "suspended": Q(suspended_at__isnull=False),
    "deleted": Q(deleted_at__isnull=False),
}


def require(user, permissions):
    if not user.has_perms(permissions):
        raise PermissionDenied()


class Pagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100


# --- Sessions ----------------------------------------------------------------


class SessionListView(generics.ListAPIView):
    """Your own sessions that still work, the current one marked. Everyone, staff included, sees only their own."""

    serializer_class = SessionSerializer
    pagination_class = Pagination

    def get_queryset(self):
        return sessions.listing(self.request.user)

    def get_serializer_context(self):
        return super().get_serializer_context() | {"sid": self.request.auth.get(SESSION_CLAIM)}


class EndSessionView(APIView):
    throttle_classes = [PasswordCheckThrottle]

    def post(self, request, ref):
        target = self_service.session_to_end(request, ref)  # before the password is even read
        self_service.end_session(request, target, valid(CurrentPasswordSerializer, request)["current_password"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class AccountSearch(SearchFilter):
    def get_search_terms(self, request):
        # Phone numbers are stored as +964..., but people type 07...
        return [
            "+964" + term[1:] if re.fullmatch(r"07[0-9]+", term) else term
            for term in super().get_search_terms(request)
        ]


def accounts_with_permissions():
    return User.objects.order_by("id").prefetch_related("user_permissions")


def visible_accounts(view):
    """Admins see ordinary accounts; the Super Admin sees everyone."""
    users = accounts_with_permissions()
    if view.request.user.is_superuser:
        return users
    return users.filter(is_staff=False)


class UserListView(generics.ListCreateAPIView):
    permission_classes = [IsAdmin]
    serializer_class = AccountSerializer
    pagination_class = Pagination
    filter_backends = [AccountSearch]
    search_fields = ["full_name", "email", "phone_number"]

    def get_queryset(self):
        query = AccountFilterSerializer(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        wanted = query.validated_data
        users = visible_accounts(self)
        if "role" in wanted:
            users = users.filter(ROLE_FILTERS[wanted["role"]])
        if "status" in wanted:
            return users.filter(STATUS_FILTERS[wanted["status"]])
        return users.filter(deleted_at=None)  # deleted only when asked for

    def create(self, request):
        require(request.user, [MANAGE_USERS])
        serializer = AccountCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        require(
            request.user,
            [perm for role, perm in ROLE_PERMISSIONS.items() if data.get(role)],
        )
        mail_queue.require_email()  # without it the account could never be activated
        user = serializer.save(actor=request.user)
        return Response(AccountSerializer(user).data, status=status.HTTP_201_CREATED)


class UserDetailView(generics.RetrieveAPIView):
    permission_classes = [IsAdmin]
    serializer_class = AccountSerializer
    get_queryset = visible_accounts

    def patch(self, request, pk):
        serializer = AccountUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        changes = serializer.validated_data
        require(
            request.user,
            {ROLE_PERMISSIONS.get(name, MANAGE_USERS) for name in changes},
        )
        user = services.change_account(
            request.user, pk, AuditLog.Action.ACCOUNT_UPDATED, changes
        )
        return Response(AccountSerializer(user).data)

    def delete(self, request, pk):
        require(request.user, [MANAGE_USERS])
        services.delete_account(request.user, pk)
        return Response(status=status.HTTP_204_NO_CONTENT)


class AdminListView(generics.ListCreateAPIView):
    permission_classes = [IsSuperAdmin]
    serializer_class = AccountSerializer
    pagination_class = Pagination

    def get_queryset(self):
        return accounts_with_permissions().filter(is_staff=True, is_superuser=False)

    def create(self, request):
        serializer = AdminCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save(actor=request.user)
        return Response(AccountSerializer(user).data, status=status.HTTP_201_CREATED)


class AdminDetailView(APIView):
    permission_classes = [IsSuperAdmin]

    def put(self, request, pk):
        """Makes an existing account an admin, or replaces its permissions."""
        serializer = AdminPermissionsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = services.change_account(
            request.user,
            pk,
            AuditLog.Action.ADMIN_ROLE_SET,
            {"is_staff": True},
            serializer.validated_data["permissions"],
        )
        return Response(AccountSerializer(user).data)

    def delete(self, request, pk):
        if not User.objects.filter(pk=pk, is_staff=True).exists():
            raise NotFound()
        services.change_account(
            request.user,
            pk,
            AuditLog.Action.ADMIN_ROLE_REVOKED,
            {"is_staff": False},
            permissions=[],
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class AuditLogListView(generics.ListAPIView):
    permission_classes = [IsSuperAdmin]
    serializer_class = AuditLogSerializer
    pagination_class = Pagination

    def get_queryset(self):
        """Filters: action, object_type, actor and target (account ids), date_from and date_to
        (YYYY-MM-DD, inclusive), search (actor or target name or email). Bad values are 400."""
        q = self.request.query_params
        rows = AuditLog.objects.select_related("actor", "target")

        def bad(field, message):
            raise ValidationError({field: [ErrorDetail(message, code="invalid")]})

        if q.get("action"):
            if q["action"] not in AuditLog.Action.values:
                bad("action", "Unknown action.")
            rows = rows.filter(action=q["action"])
        if q.get("object_type"):
            rows = rows.filter(object_type=q["object_type"][:20])
        for param, lookup in (("actor", "actor_id"), ("target", "target_id")):
            if q.get(param):
                if not (q[param].isascii() and q[param].isdigit()):
                    bad(param, "A number.")
                rows = rows.filter(**{lookup: whole(q[param], param)})
        for param, lookup in (("date_from", "created_at__date__gte"), ("date_to", "created_at__date__lte")):
            if q.get(param):
                try:
                    rows = rows.filter(**{lookup: datetime.date.fromisoformat(q[param])})
                except ValueError:
                    bad(param, "Use YYYY-MM-DD.")
        term = q.get("search", "").strip()[:100]
        if term:
            rows = rows.filter(
                Q(actor__email__icontains=term) | Q(actor__full_name__icontains=term)
                | Q(target__email__icontains=term) | Q(target__full_name__icontains=term)
            )  # fmt: skip
        return rows
