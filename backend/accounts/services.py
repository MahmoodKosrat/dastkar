"""The one path that changes existing accounts through the API, with its audit trail."""

from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail, PermissionDenied
from rest_framework_simplejwt.token_blacklist.models import (
    BlacklistedToken,
    OutstandingToken,
)

from .mail_queue import notify
from .models import ADMIN_PERMISSIONS, AuditLog, EmailRequest, User, UserSession

# Logged with their old and new values. Never add the password here.
AUDITED_FIELDS = [
    "full_name",
    "email",
    "phone_number",
    "preferred_language",
    "is_staff",
    "is_superuser",
    "is_artisan",
    "is_driver",
]
SAVED_FIELDS = AUDITED_FIELDS + ["is_active", "suspended_at", "deleted_at", "password"]


def admin_permissions(user):
    """The admin permissions assigned to this account, sorted."""
    return sorted(
        permission.codename
        for permission in user.user_permissions.all()
        if permission.codename in ADMIN_PERMISSIONS
    )


def _state(user):
    state = {name: getattr(user, name) for name in AUDITED_FIELDS}
    state["status"] = user.status
    state["permissions"] = admin_permissions(user)
    return state


def revoke_refresh_tokens(user):
    """Ends every session, so reactivating an account cannot revive an old one."""
    UserSession.objects.filter(user=user).delete()
    for token in OutstandingToken.objects.filter(
        user=user, blacklistedtoken__isnull=True
    ):
        BlacklistedToken.objects.get_or_create(token=token)


def _set_status(user, status):
    if status == user.status:
        return
    now = timezone.now()
    user.is_active = status == "active"
    user.suspended_at = now if status == "suspended" else None
    if status == "deleted":
        user.deleted_at = now
        user.set_unusable_password()


def _check_rank(actor, target):
    if target.pk == actor.pk:
        raise PermissionDenied("You cannot change your own account here.")
    if target.is_superuser:
        raise PermissionDenied("The Super Admin account is managed on the server only.")
    if target.is_staff and not actor.is_superuser:
        raise PermissionDenied("Only the Super Admin can change an admin account.")


def invite(user):
    """Tells the address of a pending account that there is one. It holds no secret."""
    notify(EmailRequest.Kind.INVITE, user, user.email)


def _refuse(field, code, message):
    raise serializers.ValidationError({field: [ErrorDetail(message, code=code)]})


def log_creation(actor, user):
    AuditLog.objects.create(
        actor=actor,
        target=user,
        action=AuditLog.Action.ACCOUNT_CREATED,
        changes={name: [None, value] for name, value in _state(user).items()},
    )


def save_checked(target, saved):
    """Validates the account and saves the fields that differ from `saved` ({field: old value}). A new address is no
    longer verified (the database sees to it), and an address that was is told."""
    was_verified = target.email_verified_at is not None
    try:
        target.full_clean()  # uniqueness, formats and role combinations
        changed = [n for n in saved if getattr(target, n) != saved[n]]
        with transaction.atomic():
            target.save(update_fields=changed)
    except DjangoValidationError as error:
        errors = serializers.as_serializer_error(error)  # keeps error codes
        if "__all__" in errors:  # DRF's name for errors not tied to one field
            conflicts = errors.pop("__all__")
            errors["non_field_errors"] = [
                ErrorDetail(str(message), code="role_conflict") for message in conflicts
            ]
        raise serializers.ValidationError(errors)
    except IntegrityError:
        # Another request took the email or phone number after the check.
        raise serializers.ValidationError(
            {"non_field_errors": ["An account with these details already exists."]}
        )
    if "email" in saved and target.email != saved["email"]:
        target.email_verified_at = None  # as the database has just done
        if was_verified:
            notify(EmailRequest.Kind.EMAIL_CHANGED, target, saved["email"])


@transaction.atomic
def change_account(actor, pk, action, changes, permissions=None):
    """Applies and audits a change to another account.

    `changes` maps model fields, or "status", to new values. `permissions`, if
    given, replaces all of the account's grants.
    """
    # Lock first, so the rank check and the logged old values cannot go stale. NO KEY UPDATE: it still makes other
    # changes and every FOR SHARE reader wait, but not the foreign-key check of another change's notice to this
    # account, which deadlocked two Drivers carrying each other's parcels. (Changing the email or phone, which are
    # unique, locks the row fully again.)
    target = get_object_or_404(User.objects.select_for_update(no_key=True), pk=pk)
    _check_rank(actor, target)
    if target.deleted_at:
        raise serializers.ValidationError(
            {"non_field_errors": ["This account has been deleted."]},
            code="account_deleted",
        )
    before = _state(target)
    saved = {name: getattr(target, name) for name in SAVED_FIELDS}

    changes = dict(changes)
    status = changes.pop("status", None)
    moved = changes.get("email", target.email) != target.email
    # A recovered account is somebody's, with their history: only they may take it from here.
    if moved and target.email_claim == User.EmailClaim.RECOVERED:
        _refuse("email", "recovery_pending", "The holder has not activated this account yet.")
    if changes.get("is_staff") and target.email_claim in User.PENDING:
        _refuse("non_field_errors", "activation_required", "The holder has to activate this account first.")
    for name, value in changes.items():
        setattr(target, name, value)
    if status:
        _set_status(target, status)

    save_checked(target, saved)
    if moved and target.email_claim == User.EmailClaim.INVITED:
        invite(target)  # an empty account: the invitation follows the address

    if permissions is not None:
        target.groups.clear()  # so no group can keep granting something
        target.user_permissions.set(
            Permission.objects.filter(
                content_type__app_label="accounts", codename__in=permissions
            )
        )
    if status and status != "active":
        revoke_refresh_tokens(target)

    after = _state(target)
    diff = {k: [before[k], after[k]] for k in after if before[k] != after[k]}
    if diff:
        AuditLog.objects.create(actor=actor, target=target, action=action, changes=diff)
    return target


def delete_account(actor, pk):
    """Soft delete: the row and its history stay; access and roles are removed."""
    return change_account(
        actor,
        pk,
        AuditLog.Action.ACCOUNT_DELETED,
        {"status": "deleted", "is_staff": False, "is_artisan": False, "is_driver": False},
        permissions=[],
    )
