import re
from collections.abc import Mapping

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.exceptions import InvalidToken, TokenBackendError
from rest_framework_simplejwt.serializers import (
    PasswordField,
    TokenBlacklistSerializer,
    TokenObtainPairSerializer,
    TokenRefreshSerializer,
)

from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.state import token_backend

from push import registration as push  # ends and extends a phone's registration with its session

from . import services
from .audit_safe import safe_changes
from .models import ADMIN_PERMISSIONS, AuditLog, User
from .tokens import RefreshToken, current

# Bounds the work one request can ask of the password hasher and validators.
PASSWORD_MAX_LENGTH = 128


class ProfileSerializer(serializers.ModelSerializer):
    roles = serializers.ReadOnlyField()
    permissions = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "full_name",
            "phone_number",
            "preferred_language",
            "roles",
            "permissions",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_permissions(self, user):
        """What this person may do; the Super Admin may do everything."""
        if user.is_superuser:
            return sorted(ADMIN_PERMISSIONS)
        return services.admin_permissions(user)


class OwnProfileSerializer(ProfileSerializer):
    """What people see about themselves: also whether their address is verified and whether a recovery of the account
    is open, which Admins are not shown."""

    email_status = serializers.ReadOnlyField()
    recovery_open = serializers.ReadOnlyField()

    class Meta(ProfileSerializer.Meta):
        fields = ProfileSerializer.Meta.fields + ["email_status", "recovery_open"]
        read_only_fields = fields


class LowercaseEmailField(serializers.EmailField):
    def to_internal_value(self, data):
        return super().to_internal_value(data).lower()


class PhoneNumberField(serializers.CharField):
    """Accepts separators and Iraqi local mobile numbers (07xxxxxxxxx)."""

    def to_internal_value(self, data):
        value = re.sub(r"[ ()-]", "", super().to_internal_value(data))
        if re.fullmatch(r"07[0-9]{9}", value):
            value = "+964" + value[1:]
        return value


class StrictSerializer(serializers.Serializer):
    """Refuses extra keys, so nobody can believe they set is_staff or similar."""

    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            unknown = set(data) - set(self.fields)
            if unknown:
                raise serializers.ValidationError(
                    {name: ["This field is not allowed."] for name in unknown}
                )
        return super().to_internal_value(data)


class RegisterSerializer(StrictSerializer):
    email = LowercaseEmailField(max_length=254)
    full_name = serializers.CharField(max_length=150)
    phone_number = PhoneNumberField(
        validators=User._meta.get_field("phone_number").validators
    )
    password = serializers.CharField(
        write_only=True, trim_whitespace=False, max_length=PASSWORD_MAX_LENGTH
    )
    preferred_language = serializers.ChoiceField(
        choices=User.Language.choices, required=False
    )

    def validate_email(self, value):
        if User.objects.filter(email=value).exists():
            raise serializers.ValidationError(
                "An account with this email already exists.", code="unique"
            )
        return value

    def validate_phone_number(self, value):
        if User.objects.filter(phone_number=value).exists():
            raise serializers.ValidationError(
                "An account with this phone number already exists.", code="unique"
            )
        return value

    def validate(self, attrs):
        candidate = User(
            email=attrs["email"],
            full_name=attrs["full_name"],
            phone_number=attrs["phone_number"],
        )
        try:
            validate_password(attrs["password"], candidate)
        except DjangoValidationError as error:
            # Keeps codes such as password_too_common.
            raise serializers.ValidationError(
                {"password": serializers.as_serializer_error(error)["non_field_errors"]}
            )
        return attrs

    def create(self, validated_data):
        # Only declared fields reach here, so this always creates a customer.
        try:
            with transaction.atomic():
                return User.objects.create_user(**validated_data)
        except DjangoValidationError as error:
            raise serializers.ValidationError(serializers.as_serializer_error(error))
        except IntegrityError:
            # Another request created the same account after our checks.
            raise serializers.ValidationError(
                {"non_field_errors": ["An account with these details already exists."]}
            )


class ProfileUpdateSerializer(StrictSerializer):
    """What people change about their own account (`self_service.update_profile`)."""

    full_name = serializers.CharField(max_length=150, required=False)
    email = LowercaseEmailField(max_length=254, required=False)
    phone_number = PhoneNumberField(
        validators=User._meta.get_field("phone_number").validators, required=False
    )
    preferred_language = serializers.ChoiceField(
        choices=User.Language.choices, required=False
    )
    current_password = PasswordField(
        required=False, trim_whitespace=False, max_length=4096
    )

    def validate(self, attrs):
        if not set(attrs) - {"current_password"}:
            raise serializers.ValidationError("Send at least one field to change.")
        return attrs


class CurrentPasswordSerializer(StrictSerializer):
    current_password = PasswordField(trim_whitespace=False, max_length=4096)


class PasswordChangeSerializer(CurrentPasswordSerializer):
    new_password = PasswordField(
        trim_whitespace=False, max_length=PASSWORD_MAX_LENGTH
    )


class ForgotSerializer(StrictSerializer):
    email = LowercaseEmailField(max_length=254)


class EmailedCodeSerializer(StrictSerializer):
    code = serializers.RegexField(r"^[0-9]{8}$", max_length=8)


class ResetSerializer(EmailedCodeSerializer):
    request = serializers.CharField(max_length=100)
    new_password = PasswordField(trim_whitespace=False, max_length=PASSWORD_MAX_LENGTH)


class VerifyEmailSerializer(EmailedCodeSerializer):
    current_password = PasswordField(trim_whitespace=False, max_length=4096)


class AccountSerializer(ProfileSerializer):
    """What admins see about an account."""

    class Meta(ProfileSerializer.Meta):
        fields = ProfileSerializer.Meta.fields + [
            "status",
            "is_active",
            "last_login",
        ]
        read_only_fields = fields

    def get_permissions(self, user):
        return services.admin_permissions(user)  # assigned only


class AccountCreateSerializer(RegisterSerializer):
    """An ordinary account made by an admin. Admins are made on /admins/. No password: the holder sets the first one
    by proving the address is theirs (`email_flows`), so nobody else ever knows it."""

    password = None  # not a field here
    is_artisan = serializers.BooleanField(required=False)
    is_driver = serializers.BooleanField(required=False)

    def validate(self, attrs):
        return attrs

    def create(self, validated_data):
        actor = validated_data.pop("actor")
        with transaction.atomic():
            user = super().create(validated_data | {"password": None, "email_claim": User.EmailClaim.INVITED})
            services.log_creation(actor, user)
            services.invite(user)
            return user


class AccountUpdateSerializer(ProfileUpdateSerializer):
    """What can be changed on another account. Passwords cannot."""

    current_password = None  # not a field here
    status = serializers.ChoiceField(
        choices=["active", "inactive", "suspended"], required=False
    )
    is_artisan = serializers.BooleanField(required=False)
    is_driver = serializers.BooleanField(required=False)


class AccountFilterSerializer(serializers.Serializer):
    role = serializers.ChoiceField(
        choices=["customer", "artisan", "driver", "admin", "super_admin"],
        required=False,
    )
    status = serializers.ChoiceField(
        choices=["active", "inactive", "suspended", "deleted"], required=False
    )


class AdminPermissionsSerializer(StrictSerializer):
    permissions = serializers.MultipleChoiceField(
        choices=list(ADMIN_PERMISSIONS.items())
    )


class AdminCreateSerializer(RegisterSerializer):
    permissions = serializers.MultipleChoiceField(
        choices=list(ADMIN_PERMISSIONS.items())
    )

    def create(self, validated_data):
        actor = validated_data.pop("actor")
        permissions = validated_data.pop("permissions")
        with transaction.atomic():
            # Issued by staff: if the role is ever removed, the owner checks who holds it before email is trusted.
            user = super().create(validated_data | {"email_claim": User.EmailClaim.UNCHECKED})
            return services.change_account(
                actor,
                user.pk,
                AuditLog.Action.ADMIN_CREATED,
                {"is_staff": True},
                permissions,
            )


class AuditAccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "email"]


class AuditLogSerializer(serializers.ModelSerializer):
    actor = AuditAccountSerializer()
    target = AuditAccountSerializer(allow_null=True)

    class Meta:
        model = AuditLog
        fields = [
            "id",
            "action",
            "actor",
            "target",
            "object_type",
            "object_id",
            "changes",
            "created_at",
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["changes"] = safe_changes(data["changes"])  # explicit allowlist, see audit_safe.py
        return data


class LoginSerializer(TokenObtainPairSerializer):
    token_class = RefreshToken

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The library trims passwords; registration does not.
        self.fields["password"] = PasswordField(
            trim_whitespace=False, max_length=4096
        )

    @classmethod
    def get_token(cls, user):
        """Every session starts here: issued under the account's lock, after reading the account again. A suspension,
        deactivation or deletion either committed first, and nothing is issued, or waits, and then revokes what was.
        Without this a session could outlive the change and work again after reactivation (`test_sign_in_races`)."""
        with transaction.atomic():
            fresh = User.objects.select_for_update(no_key=True).filter(pk=user.pk).first()
            # Nor may the token be tied to a password that replaced the one just checked.
            if (
                not api_settings.USER_AUTHENTICATION_RULE(fresh)
                or fresh.password != user.password
                or fresh.auth_version != user.auth_version  # ended and reactivated while this sign-in ran
            ):
                raise AuthenticationFailed()
            return super().get_token(fresh)

    def validate(self, attrs):
        try:
            tokens = super().validate(attrs)
        except AuthenticationFailed:
            # One answer for unknown email, wrong password and inactive account.
            raise AuthenticationFailed(
                "Invalid email or password.", "invalid_credentials"
            )
        return {"user": OwnProfileSerializer(self.user).data, **tokens}


class LogoutSerializer(TokenBlacklistSerializer):
    token_class = RefreshToken  # not the library's, which would store the token

    def validate(self, attrs):
        payload = self.token_class(attrs["refresh"]).payload  # the library's refusals, before anything is ended
        data = super().validate(attrs)
        push.signed_out(payload)
        return data


class RefreshSerializer(TokenRefreshSerializer):
    token_class = RefreshToken

    def validate(self, attrs):
        try:
            with transaction.atomic():
                self._lock_account(attrs["refresh"])
                data = super().validate(attrs)
        except User.DoesNotExist:
            # The library would answer 500 for a deleted account.
            raise AuthenticationFailed(
                self.error_messages["no_active_account"], "no_active_account"
            )
        push.refreshed(data.get("refresh"))  # after the rotation has committed; it cannot undo it
        return data

    @staticmethod
    def _lock_account(raw):
        """Takes one account's refreshes in turn, so a token works only once.

        It also makes a refresh wait for a suspension or deletion in progress, and refuses a token from before the
        account's sessions were ended.
        """
        try:
            payload = token_backend.decode(raw, verify=True)
        except TokenBackendError:
            return  # super() reports the bad token
        user_id = payload.get(api_settings.USER_ID_CLAIM)
        user = User.objects.select_for_update(no_key=True).filter(pk=user_id).first()
        # An inactive account gets the library's own answer; for an active one the version decides.
        if user is not None and user.is_active and not current(payload, user):
            raise InvalidToken()
