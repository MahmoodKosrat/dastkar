"""What people change about their own account. Another person's account is changed only by `services.change_account`.

The current password is checked before the account is locked. Under the lock the account is read again, so nothing
happens for a request whose session or password ended while it was on its way."""

from django.contrib.auth.hashers import check_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail, NotFound, PermissionDenied
from rest_framework_simplejwt.exceptions import InvalidToken

from push import registration as push

from . import services, sessions
from .models import AuditLog, User, UserSession
from .serializers import LoginSerializer
from .tokens import SESSION_CLAIM, current

DETAILS = ("full_name", "email", "phone_number")
SENSITIVE = {"email", "phone_number"}  # changing one takes the current password
STAFF = "Staff details are changed by the Super Admin."


def _refuse(field, code, message):
    raise serializers.ValidationError({field: [ErrorDetail(message, code=code)]})


def _confirm(user, password):
    if not check_password(password, user.password):  # not user.check_password: that may rewrite the hash
        _refuse("current_password", "wrong_password", "The current password is not correct.")


def _lock(request, full=False):
    """The caller's account, locked and read again."""
    user = User.objects.select_for_update(no_key=not full).filter(pk=request.user.pk).first()
    if not user or not user.is_active or not current(request.auth, user) or user.password != request.user.password:
        raise InvalidToken()
    # Asked for after the lock, in a query of its own: the session may have been ended while this request waited.
    if not sessions.live(user, request.auth.get(SESSION_CLAIM)).exists():
        raise InvalidToken()
    return user


def _audit(user, changes):
    AuditLog.objects.create(actor=user, target=user, action=AuditLog.Action.ACCOUNT_UPDATED, changes=changes)


@transaction.atomic
def update_profile(request, changes):
    """Name, email, phone and language. Staff change only their language here."""
    changes = dict(changes)
    password = changes.pop("current_password", None)
    if request.user.is_staff and (password is not None or set(DETAILS) & changes.keys()):
        raise PermissionDenied(STAFF)  # before the password is looked at
    if password is not None:
        _confirm(request.user, password)  # before anything can say whether an email or phone is taken
    # Email and phone are unique, so saving one locks the row fully: take that lock from the start.
    user = _lock(request, full=bool(SENSITIVE & changes.keys()))
    if user.is_staff and set(DETAILS) & changes.keys():  # made staff while this request was on its way
        raise PermissionDenied(STAFF)
    changes = {name: value for name, value in changes.items() if getattr(user, name) != value}
    if password is None and SENSITIVE & changes.keys():
        _refuse("current_password", "required", "Enter your current password.")
    if changes:
        saved = {name: getattr(user, name) for name in changes}
        for name, value in changes.items():
            setattr(user, name, value)
        services.save_checked(user, saved)
        if audited := {name: [saved[name], getattr(user, name)] for name in DETAILS if name in saved}:
            _audit(user, audited)
    return user


@transaction.atomic
def restart_sessions(request, current_password, new_password=None):
    """Ends every session of the account and starts one for this phone: a password change, or signing out everywhere
    else. Returns the account and the new refresh token."""
    if request.user.is_superuser:  # before the password is looked at
        raise PermissionDenied("The Super Admin account is managed on the server only.")
    _confirm(request.user, current_password)
    user = _lock(request)
    saved = ["auth_version"]
    if new_password is not None:
        if new_password == current_password:
            _refuse("new_password", "password_unchanged", "Choose a different password.")
        try:
            validate_password(new_password, user)
        except DjangoValidationError as error:  # keeps codes such as password_too_common
            raise serializers.ValidationError(
                {"new_password": serializers.as_serializer_error(error)["non_field_errors"]}
            )
        user.set_password(new_password)
        saved.append("password")
    # This phone's session, read before every one of them goes: the new one is the same sign-in to the person.
    mine = sessions.live(user, request.auth.get(SESSION_CLAIM)).get()
    user.auth_version += 1  # access and refresh tokens from before are refused everywhere
    user.save(update_fields=saved)
    services.revoke_refresh_tokens(user)  # before the new one is issued
    token = LoginSerializer.get_token(user, platform=mine.platform)
    UserSession.objects.filter(sid=token[SESSION_CLAIM]).update(signed_in_at=mine.signed_in_at)
    push.restarted(user, request.auth.get(SESSION_CLAIM), token)
    if new_password is not None:
        _audit(user, {"credentials_reset": [False, True]})
    return user, token


def session_to_end(request, ref):
    """The caller's session `ref`, if they may end it: the role and whose it is are settled before any password."""
    if request.user.is_superuser:
        raise PermissionDenied("The Super Admin account is managed on the server only.")
    target = sessions.listing(request.user).filter(ref=ref).first()
    if target is None:
        raise NotFound()
    if target.sid == request.auth.get(SESSION_CLAIM):
        _refuse("non_field_errors", "current_session", "Log out to end this session.")
    return target


def end_session(request, target, current_password):
    """Ends one of the caller's other sessions: its tokens stop at once and its phone gets no more pushes."""
    _confirm(request.user, current_password)
    with transaction.atomic():
        user = _lock(request)  # the caller's own session is judged again here
        if not UserSession.objects.filter(sid=target.sid, user=user).delete()[0]:
            raise NotFound()  # ended meanwhile
        push.session_ended(user.pk, target.sid)
