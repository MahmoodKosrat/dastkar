"""Sends the email the server owes (`email_flows`): claim, judge the account as it is now, store the code's hash,
commit, send, record. A code exists only in memory and in the message. It runs as a database role of its own, which
may read a few columns of an account and write nothing but the email tables (`deploy/roles.sql`), and it is the only
process holding the mail server's password."""

import logging
import secrets
from datetime import timedelta
from smtplib import SMTPException

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import connection, transaction
from django.db.models import Case, F, IntegerField, Q, Value, When
from django.db.models.functions import Now
from django.utils import timezone

from . import mail_text
from .mail_queue import code_mac
from .models import AccountRecovery, EmailBudget, EmailRequest, User

logger = logging.getLogger("dastkar.mail")
Kind, State = EmailRequest.Kind, EmailRequest.State
NOTICES = (Kind.EMAIL_CHANGED, Kind.PASSWORD_RESET, Kind.RECOVERY_STARTED)
# All the worker reads of an account; its database role may read no other column (deploy/roles.sql).
ACCOUNT_FIELDS = (
    "id", "email", "is_active", "is_staff", "is_superuser", "email_verified_at", "email_claim", "recovery_version",
    "recovery_changed_at", "preferred_language",
)  # fmt: skip
STALE = timedelta(minutes=10)  # a request for a code older than this is no longer what the person is waiting for
NOTICE_STALE = timedelta(hours=24)
CODE_LIFE = timedelta(minutes=15)
LEASE = timedelta(minutes=2)  # longer than a send can take (EMAIL_TIMEOUT)
MAX_SENDS = 3
LIVE_CODES = 3  # of one account's password codes at a time
NOTICES_PER_ACCOUNT = 3  # a day
RETRY_CAP = timedelta(hours=1)
# A recovery cannot finish until its warning has left, so the warning is never given up: not for its age, not for a mail
# server that fails, not for a used-up budget. Closing the recovery removes it.
WARNING = Kind.RECOVERY_STARTED


def claim():
    """The next row that is due: notices first, then what a signed-in person or an Admin waits for, then the public
    "forgot password" requests."""
    with transaction.atomic():
        rank = Case(
            When(kind__in=NOTICES, then=Value(0)), When(kind=Kind.PASSWORD, then=Value(2)), default=Value(1),
            output_field=IntegerField(),
        )  # fmt: skip
        row = (
            EmailRequest.objects.select_for_update(skip_locked=True)
            .filter(state__in=[State.QUEUED, State.SENDING], due_at__lte=Now())
            .order_by(rank, "id")
            .first()
        )
        if row:
            row.due_at = timezone.now() + LEASE
            row.save(update_fields=["due_at"])
    return row


def _account(**by):
    """The account, locked against changes until this transaction ends."""
    return User.objects.select_for_update(no_key=True).only(*ACCOUNT_FIELDS).filter(**by).first()


def _judge(row, user, age):
    """The template to send, or None: every rule read again now, whatever was true when it was asked."""
    if row.kind == WARNING:
        return row.kind
    if row.kind in NOTICES:
        return row.kind if age <= NOTICE_STALE else None
    if user is None or not user.is_active or user.is_superuser or user.is_staff:
        return None
    pending = user.email_claim in User.PENDING
    if row.kind == Kind.INVITE:
        if not pending or row.address != user.email or age > NOTICE_STALE:
            return None
        return "recovered" if user.email_claim == User.EmailClaim.RECOVERED else "invite"
    # A request for a code: stale, or made before the account last changed, means nobody is waiting for it.
    if age > STALE or (user.recovery_changed_at and row.created_at < user.recovery_changed_at):
        return None
    if row.address != user.email:
        return None
    if row.kind == Kind.VERIFY:
        asked = row.recovery_version == user.recovery_version
        return "verify" if asked and not user.email_claim and not user.email_verified_at else None
    proven = not user.email_claim and user.email_verified_at is not None
    if not (pending or proven):
        return None
    live = EmailRequest.objects.filter(
        user_id=user.pk, kind=Kind.PASSWORD, state__in=[State.SENDING, State.LIVE], expires_at__gt=timezone.now()
    ).exclude(pk=row.pk)  # fmt: skip
    if live.count() >= LIVE_CODES:
        return None
    return "activate" if pending else "reset"


def _charge(key, limit):
    """One more of today's budget, or False if it is used up. One statement, so two workers cannot overdraw it."""
    if limit <= 0:
        return False
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO accounts_emailbudget (day, key, used) VALUES (%s, %s, 1) "
            "ON CONFLICT (day, key) DO UPDATE SET used = accounts_emailbudget.used + 1 "
            "WHERE accounts_emailbudget.used < %s RETURNING used",
            [timezone.now().date(), key, limit],
        )
        return cursor.fetchone() is not None


def _afford(template, row):
    """Every attempt is charged, to the budget of its kind; one account's notices are capped as well."""
    budgets = settings.EMAIL_BUDGETS
    if row.kind in NOTICES:
        capped = row.user_id is not None and row.kind != WARNING  # only the owner's command makes a warning
        return (not capped or _charge(f"account:{row.user_id}", NOTICES_PER_ACCOUNT)) and _charge(
            "notices", budgets["notices"]
        )
    name = "resets" if template == "reset" else "codes"
    return _charge(name, budgets[name])


def _finish(row, state):
    """Nothing is kept of a row that is over but its kind, account and times."""
    EmailRequest.objects.filter(pk=row.pk).update(state=state, address="", code_mac="")


def _again(row, wait):
    """Back in the queue. A code that did not leave is dead: the next attempt makes another."""
    EmailRequest.objects.filter(pk=row.pk, state__in=[State.QUEUED, State.SENDING]).update(
        state=State.QUEUED, code_mac="", due_at=timezone.now() + wait
    )


def prepare(claimed):
    """(row, template, message) with the code's hash committed, or None if nothing is to be sent."""
    with transaction.atomic():
        user = None
        if claimed.user_id:
            user = _account(pk=claimed.user_id)
        elif claimed.kind == Kind.PASSWORD:
            user = _account(email=claimed.address)
        row = EmailRequest.objects.select_for_update().filter(pk=claimed.pk, state__in=[State.QUEUED, State.SENDING]).first()
        if row is None:
            return None  # replaced or consumed meanwhile
        template = _judge(row, user, timezone.now() - row.created_at)
        if template is None or not _afford(template, row):
            if template is not None:
                logger.warning("mail %s: today's budget for %s is used up", row.pk, template)
            if row.kind == WARNING:
                _again(row, RETRY_CAP)
            else:
                _finish(row, State.DROPPED)
            return None
        code = None
        if row.kind in (Kind.PASSWORD, Kind.VERIFY):
            code = f"{secrets.randbelow(10**8):08d}"  # new at every attempt: the old one is never kept to resend
            row.user_id, row.recovery_version = user.pk, user.recovery_version
            row.code_mac = code_mac(row, code)
            row.expires_at = timezone.now() + CODE_LIFE
        row.state, row.sends = State.SENDING, row.sends + 1
        row.save(update_fields=["user", "recovery_version", "code_mac", "expires_at", "state", "sends"])
    subject, text, html = mail_text.compose(template, user.preferred_language if user else "en", code)
    message = EmailMultiAlternatives(subject, text, settings.DEFAULT_FROM_EMAIL, [row.address])
    message.attach_alternative(html, "text/html")
    return row, message


def deliver(message):
    return message.send()


def send(row, message):
    try:
        if deliver(message) != 1:  # it can return without an error and without having sent anything
            raise SMTPException("nothing was sent")
    except Exception as error:  # only the kind of failure is logged: SMTP errors can quote addresses
        logger.warning("mail %s: %s (attempt %s)", row.pk, type(error).__name__, row.sends)
        if row.sends >= MAX_SENDS and row.kind != WARNING:
            _finish(row, State.FAILED)
        else:
            if row.kind == WARNING:  # it retries for as long as it takes, so a failure gives its charge back
                EmailBudget.objects.filter(day=timezone.now().date(), key="notices", used__gt=0).update(used=F("used") - 1)
            _again(row, min(timedelta(seconds=30 * row.sends), RETRY_CAP))
        return
    logger.info("mail %s: sent %s", row.pk, row.kind)
    if row.kind == WARNING:  # this time starts the hold, and the address stays to say who was told
        EmailRequest.objects.filter(pk=row.pk).update(state=State.DONE, sent_at=timezone.now())
    elif row.kind in (Kind.PASSWORD, Kind.VERIFY):
        EmailRequest.objects.filter(pk=row.pk, state=State.SENDING).update(state=State.LIVE)
    else:
        _finish(row, State.DONE)


def run_once():
    """One row, if one is due. Returns how many were taken."""
    claimed = claim()
    if claimed is None:
        return 0
    prepared = prepare(claimed)
    if prepared:
        send(*prepared)
    return 1


def prune():
    """Rows that can no longer matter, a day after, and old budget counters."""
    day_ago = timezone.now() - timedelta(days=1)
    over = Q(created_at__lt=day_ago) & (~Q(state=State.LIVE) | Q(expires_at__lt=day_ago))
    # A recovery's warning stays while the recovery is open: it is the proof of when the hold started.
    rows = EmailRequest.objects.filter(over).exclude(recovery__status__in=AccountRecovery.OPEN).delete()[0]
    EmailBudget.objects.filter(day__lt=timezone.now().date() - timedelta(days=2)).delete()
    return rows


def purge():
    """After a restore, or a new key: every code and queued email is forgotten, no address counts as verified and no
    recovery is under way. Plain SQL as the server's own role; a database restored from before email has no tables."""
    existing = set(connection.introspection.table_names())
    with transaction.atomic(), connection.cursor() as cursor:
        if EmailRequest._meta.db_table in existing:
            cursor.execute(f"DELETE FROM public.{EmailRequest._meta.db_table}")
            cursor.execute("UPDATE public.accounts_user SET email_verified_at = NULL WHERE email_verified_at IS NOT NULL")
            cursor.execute(
                f"UPDATE public.{AccountRecovery._meta.db_table} SET status = 'cancelled', new_email = '', closed_at = now() "
                "WHERE status IN ('pending', 'disputed')"
            )
