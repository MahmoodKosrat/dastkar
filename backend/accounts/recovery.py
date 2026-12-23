"""The owner's manual recovery of an account (`manage.py recover_account`) and the holder's objection to one.

It runs only on the server: no API or screen starts or finishes it, so an Admin cannot. The owner checks identity
outside the system and records only which kinds of check were made. The address the holder proved last is warned, and
nothing happens for 72 hours from the moment the mail server takes that warning; while it has not, the recovery cannot
be finished. The one exception: an account that never proved an address has nobody to warn, so its 72 hours run from
the request and the identity checks are all that protect it. No password is set by anyone: the account moves to the
new address with none, and its holder sets one by proving that address. Signing in, token refreshes and background
requests never touch a recovery."""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from push import registration as push

from . import self_service, services
from .mail_queue import available, notify
from .models import AccountRecovery, AuditLog, EmailRequest, User

Status = AccountRecovery.Status
WAIT = timedelta(hours=72)
# A photo ID checked in person, and at least one of: a call to a phone held since before any Admin edit; facts of the
# account's orders or addresses that Admins cannot see. Only these words are stored.
EVIDENCE = ("photo-id", "phone-call", "order-facts")


class Refused(Exception):
    pass


def _audit(user_id, changes, actor=None):
    AuditLog.objects.create(actor=actor, target_id=user_id, action=AuditLog.Action.ACCOUNT_UPDATED, changes=changes)


def _require_email():
    if not available():
        raise Refused("Email is not set up: the warning and the activation could not be sent.")


def _eligible(user):
    if user.is_superuser:
        raise Refused("The Super Admin is recovered with recover_superadmin.")
    if user.is_staff:
        raise Refused("Remove the Admin role first: an admin account is not moved to another address.")
    if not user.is_active:
        raise Refused("The account is not active.")


def _free(address, user):
    if User.objects.filter(email=address).exclude(pk=user.pk).exists():
        raise Refused("Another account already has the new address.")


@transaction.atomic
def start(email, new_email, evidence):
    _require_email()
    kinds = [kind for kind in EVIDENCE if kind in evidence]
    if "photo-id" not in kinds or len(kinds) < 2:
        raise Refused("A recovery needs photo-id and at least one of phone-call or order-facts.")
    user = User.objects.select_for_update(no_key=True).filter(email=email.strip().lower()).first()
    if user is None:
        raise Refused("No account has that email address.")
    _eligible(user)
    new_email = new_email.strip().lower()
    try:
        validate_email(new_email)
    except ValidationError:
        raise Refused("The new one is not an email address.")
    _free(new_email, user)
    if AccountRecovery.objects.filter(user=user, status__in=AccountRecovery.OPEN).exists():
        raise Refused("A recovery of this account is already open.")
    warn = proven_address(user)
    row = AccountRecovery.objects.create(
        user=user, new_email=new_email, evidence=",".join(kinds), recovery_version=user.recovery_version,
        ready_at=None if warn else timezone.now() + WAIT,
    )  # fmt: skip
    if warn:
        notify(EmailRequest.Kind.RECOVERY_STARTED, user, warn, recovery=row)
    exception = {} if warn else {"no_verified_address": True}
    _audit(user.pk, {"recovery": [None, "started"], "evidence": kinds, **exception})
    return row


def _open(pk):
    """The account, locked, and its recovery: the account is always locked first."""
    found = AccountRecovery.objects.filter(pk=pk).first()
    if found is None:
        raise Refused("There is no such recovery.")
    user = User.objects.select_for_update(no_key=True).get(pk=found.user_id)
    row = AccountRecovery.objects.select_for_update().get(pk=pk)
    if row.status not in AccountRecovery.OPEN:
        raise Refused("That recovery is closed.")
    return user, row


def _close(row, status):
    row.status, row.new_email, row.closed_at = status, "", timezone.now()
    row.save(update_fields=["status", "new_email", "closed_at", "ready_at"])
    EmailRequest.objects.filter(recovery=row).delete()  # nothing more is sent about it


def proven_address(user):
    """The address the holder proved last: the present one if it still counts as verified, or else the one from before
    a change of address or a restore. The audit history has every proof and every change of address."""
    if user.email_verified_at:
        return user.email
    history = AuditLog.objects.filter(target_id=user.pk)
    proof = history.filter(changes__email_verified__1=True).order_by("-id").first()
    if proof is None:
        return None
    change = history.filter(id__gt=proof.id, changes__has_key="email").order_by("id").first()
    return change.changes["email"][0] if change else user.email


def hold_ends(row):
    """When the 72 hours are over, or None while they have not started."""
    if row.ready_at:
        return row.ready_at
    sent = EmailRequest.objects.filter(recovery=row, sent_at__isnull=False).values_list("sent_at", flat=True).first()
    return sent and sent + WAIT


@transaction.atomic
def finish(pk, dispute_reviewed=False):
    _require_email()
    user, row = _open(pk)
    proven = proven_address(user)
    warning = EmailRequest.objects.filter(recovery=row).first()
    if proven and (warning is None or warning.address != proven):
        raise Refused("The verified address of this account was never warned: cancel this recovery and start again.")
    ready = hold_ends(row)
    if ready is None:
        raise Refused(
            "The warning has not reached the mail server yet, so the 72 hours have not started: see that the mail "
            "worker is running."
        )
    if ready > timezone.now():
        raise Refused(f"Not before {ready:%Y-%m-%d %H:%M} UTC: the holder has 72 hours to object.")
    _eligible(user)
    changed = user.recovery_version != row.recovery_version
    disputed = row.status == Status.DISPUTED or changed
    if disputed and not dispute_reviewed:
        raise Refused(
            ("The account changed since this was asked for" if changed else "The holder disputed this")
            + ": it is disputed. Check again, then finish with --dispute-reviewed, or cancel."
        )
    _free(row.new_email, user)
    old, before, row.ready_at = user.email, row.status, ready
    user.email, user.email_claim, user.email_verified_at = row.new_email, User.EmailClaim.RECOVERED, None
    user.set_unusable_password()
    user.auth_version += 1
    user.save(update_fields=["email", "email_claim", "email_verified_at", "password", "auth_version"])
    services.revoke_refresh_tokens(user)
    push.ended(user)
    EmailRequest.objects.filter(user=user, kind__in=[EmailRequest.Kind.PASSWORD, EmailRequest.Kind.VERIFY]).delete()
    moved = {"email": [old, user.email]} if old != user.email else {}
    _close(row, Status.DONE)
    _audit(user.pk, {"recovery": [before, "finished"], **moved, "credentials_reset": [False, True],
                     **({"dispute_reviewed": True} if disputed else {})})  # fmt: skip
    if proven and proven != user.email:
        notify(EmailRequest.Kind.EMAIL_CHANGED, user, proven)
    services.invite(user)


@transaction.atomic
def cancel(pk):
    user, row = _open(pk)
    before = row.status
    _close(row, Status.CANCELLED)
    _audit(user.pk, {"recovery": [before, "cancelled"]})


def mark_disputed(rows, actor=None):
    """Puts the open recoveries in `rows` on hold for the owner to look at."""
    for row in rows.select_for_update().filter(status=Status.PENDING):
        row.status = Status.DISPUTED
        row.save(update_fields=["status"])
        _audit(row.user_id, {"recovery": ["pending", "disputed"]}, actor)


@transaction.atomic
def dispute(pk):
    """The holder told the owner."""
    _, row = _open(pk)
    mark_disputed(AccountRecovery.objects.filter(pk=row.pk))


def dispute_own(request, current_password):
    """The holder objects in the app: a deliberate act, with the password. Returns whether anything was open."""
    if request.user.is_staff:  # before the password is looked at: a stolen staff session learns nothing about it
        raise PermissionDenied("Staff accounts are not recovered this way.")
    self_service._confirm(request.user, current_password)
    with transaction.atomic():
        user = self_service._lock(request)
        rows = AccountRecovery.objects.filter(user=user)
        found = rows.filter(status__in=AccountRecovery.OPEN).exists()
        mark_disputed(rows, user)
    return found


def open_recoveries():
    return AccountRecovery.objects.filter(status__in=AccountRecovery.OPEN).select_related("user").order_by("id")
