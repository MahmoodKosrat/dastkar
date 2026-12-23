"""Email verification, forgotten passwords and activation (Phase A.4a, docs/api-auth.md). The web server only queues
mail; the mail worker (`mail_worker.py`) sends it. A code is stored only as a keyed hash and is checked here, under
the account's lock. Lock order: the account, then the request row."""

import hashlib
import hmac
import secrets

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail, PermissionDenied

from push import registration as push

from . import self_service, services
from .mail_queue import code_mac, queue, require_email
from .models import AuditLog, EmailRequest, User
from .throttles import LoginAccountThrottle

MAX_ATTEMPTS = 5
Kind, State = EmailRequest.Kind, EmailRequest.State


def request_hash(request_id):
    return hashlib.sha256(request_id.encode(errors="replace")).hexdigest()


def _refuse_code():
    """One answer for every way a code can fail: which it was stays unsaid."""
    raise serializers.ValidationError({"code": [ErrorDetail("That code did not work.", code="invalid_code")]})


def _usable(row, user):
    """Whether this row's code may still be used on this account, everything judged now."""
    return (
        row.state in (State.SENDING, State.LIVE)
        and row.expires_at > timezone.now()
        and row.attempts < MAX_ATTEMPTS
        and user.is_active
        and not user.is_staff
        and not user.is_superuser
        and row.recovery_version == user.recovery_version  # no change since it was issued
        and row.address == user.email
    )


def _matches(row, code):
    return bool(row.code_mac) and hmac.compare_digest(row.code_mac, code_mac(row, code))


def _count_wrong_try(row):
    """Saved on its own: the refusal that follows is raised after this transaction, not inside it."""
    row.attempts += 1
    row.save(update_fields=["attempts"])


# --- Forgotten password, and the activation of a pending account ------------


def ask_for_password(email):
    """The same work and answer for every address; the worker decides what, if anything, is sent."""
    require_email()
    request_id = secrets.token_urlsafe(32)
    queue(Kind.PASSWORD, address=email, request_hash=request_hash(request_id))
    return request_id


def set_password_by_code(request_id, code, new_password):
    """A reset, or the activation of a pending account: every session ends and the person signs in again."""
    require_email()
    email = None
    with transaction.atomic():
        found = EmailRequest.objects.filter(kind=Kind.PASSWORD, request_hash=request_hash(request_id)).first()
        if found:
            user = found.user_id and User.objects.select_for_update(no_key=True).filter(pk=found.user_id).first()
            row = EmailRequest.objects.select_for_update().filter(pk=found.pk).first()
            activating = bool(user) and user.email_claim in User.PENDING
            proven = bool(user) and user.email_claim == "" and user.email_verified_at is not None
            if row and user and (activating or proven) and _usable(row, user) and _matches(row, code):
                _set_password(user, new_password, activating)
                email = user.email
            elif row:
                _count_wrong_try(row)
    if email is None:
        _refuse_code()
    LoginAccountThrottle.forget(email)  # guesses at the old password are no reason to keep the new one out


def _set_password(user, new_password, activating):
    try:  # after the code: without it nothing is said about the password
        validate_password(new_password, user)
    except DjangoValidationError as error:
        raise serializers.ValidationError({"new_password": serializers.as_serializer_error(error)["non_field_errors"]})
    changes = {"credentials_reset": [False, True]}
    user.set_password(new_password)
    user.auth_version += 1
    saved = ["password", "auth_version"]
    if activating:  # the code proved the mailbox
        user.email_claim, user.email_verified_at = "", timezone.now()
        saved += ["email_claim", "email_verified_at"]
        changes["email_verified"] = [False, True]
    user.save(update_fields=saved)
    services.revoke_refresh_tokens(user)
    push.ended(user)
    EmailRequest.objects.filter(user=user, kind__in=[Kind.PASSWORD, Kind.VERIFY]).delete()
    AuditLog.objects.create(actor=user, target=user, action=AuditLog.Action.ACCOUNT_UPDATED, changes=changes)
    queue(Kind.PASSWORD_RESET, user=user, address=user.email)


# --- Verification, signed in ------------------------------------------------


def _may_verify(user):
    if user.is_staff:
        raise PermissionDenied("Staff accounts have no email verification.")
    if user.email_claim == User.EmailClaim.UNCHECKED:
        raise PermissionDenied("The owner must check who holds this account first.", "recovery_required")


def send_verification(user):
    require_email()
    _may_verify(user)
    if user.email_verified_at:
        raise serializers.ValidationError(
            {"non_field_errors": [ErrorDetail("This address is already verified.", code="already_verified")]}
        )
    with transaction.atomic():
        fresh = User.objects.select_for_update(no_key=True).get(pk=user.pk)
        EmailRequest.objects.filter(user=fresh, kind=Kind.VERIFY).delete()  # the newest code is the only one
        queue(Kind.VERIFY, user=fresh, address=fresh.email, recovery_version=fresh.recovery_version)


def verify(request, code, current_password):
    """Marks the caller's address verified: the emailed code, typed into a session that knows the password."""
    require_email()
    _may_verify(request.user)
    self_service._confirm(request.user, current_password)  # first: a mistyped password costs no try
    done = None
    with transaction.atomic():
        user = self_service._lock(request)
        _may_verify(user)
        row = EmailRequest.objects.select_for_update().filter(user=user, kind=Kind.VERIFY).first()
        if row and _usable(row, user) and _matches(row, code):
            user.email_verified_at = timezone.now()
            user.save(update_fields=["email_verified_at"])
            row.delete()
            AuditLog.objects.create(
                actor=user, target=user, action=AuditLog.Action.ACCOUNT_UPDATED, changes={"email_verified": [False, True]}
            )
            done = user
        elif row:
            _count_wrong_try(row)
    if done is None:
        _refuse_code()
    return done
