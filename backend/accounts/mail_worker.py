"""Sends the email the server owes (`email_flows`): claim, judge the account as it is now, store the code's hash,
commit, send, record. A code exists only in memory and in the message. It runs as a database role of its own, which
may read a few columns of an account and write nothing but the email tables (`deploy/roles.sql`), and it is the only
process holding the mail server's password."""

import logging
import secrets
from datetime import datetime, time, timedelta
from smtplib import SMTPException

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import connection, transaction
from django.db.models import Case, CharField, F, IntegerField, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Cast, Coalesce, Concat, Now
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
INVITE_STALE = timedelta(hours=24)  # a security notice never goes stale: it waits for as long as its budget makes it
CODE_LIFE = timedelta(minutes=15)
LEASE = timedelta(minutes=2)  # longer than a send can take (EMAIL_TIMEOUT)
MAX_SENDS = 3
MOST_SENDS = 32767  # what the column holds; a warning that keeps failing must not stop at it
NOTICES_PER_ACCOUNT = 3  # a day
RETRY_CAP = timedelta(hours=1)
# A recovery cannot finish until its warning has left, so the warning is never given up: not for its age, not for a mail
# server that fails, not for a used-up budget. Closing the recovery removes it.
WARNING = Kind.RECOVERY_STARTED


def claim():
    """The next row that is due: recovery warnings first, then the other notices, then what a signed-in person or an
    Admin waits for, then the public "forgot password" requests. What a budget holds back is not due, so it is in
    nobody's way."""
    with transaction.atomic():
        rank = Case(
            When(kind=WARNING, then=Value(0)), When(kind__in=NOTICES, then=Value(1)),
            When(kind=Kind.PASSWORD, then=Value(3)), default=Value(2), output_field=IntegerField(),
        )  # fmt: skip
        # Notices take turns by account, so that one account's backlog does not delay another's first one.
        today = EmailBudget.objects.filter(
            day=timezone.now().date(), key=Concat(Value("account:"), Cast(OuterRef("user_id"), CharField()))
        ).values("used")[:1]
        turn = Case(When(kind__in=NOTICES, then=Coalesce(Subquery(today), 0)), default=Value(0), output_field=IntegerField())
        row = (
            EmailRequest.objects.select_for_update(skip_locked=True)
            .filter(state__in=[State.QUEUED, State.SENDING], due_at__lte=Now())
            .order_by(rank, turn, "id")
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
    if row.kind in NOTICES:
        return row.kind
    if user is None or not user.is_active or user.is_superuser or user.is_staff:
        return None
    pending = user.email_claim in User.PENDING
    if row.kind == Kind.INVITE:
        if not pending or row.address != user.email or age > INVITE_STALE:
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


def _afford(template, row, user):
    """Charges every counter the message falls under, or none of them. Every attempt is charged: to the shared budget
    of its kind, and first to the account's own, so that no one account can use up everyone's."""
    budgets = settings.EMAIL_BUDGETS
    if row.kind == WARNING:  # a counter of its own, which other notices cannot use up: only the owner makes warnings
        counters = [("warnings", budgets["notices"])]
    elif row.kind in NOTICES:
        counters = [(f"account:{row.user_id}", NOTICES_PER_ACCOUNT)] if row.user_id else []
        counters.append(("notices", budgets["notices"]))
    else:
        name = "resets" if template == "reset" else "codes"
        counters = [] if row.kind == Kind.INVITE else [(f"{name}:{user.pk}", settings.EMAIL_DAILY_PER_ACCOUNT)]
        counters.append((name, budgets[name]))
    with transaction.atomic():  # a savepoint: a refused shared budget leaves the account's counter as it was
        if all(_charge(key, limit) for key, limit in counters):
            return True
        transaction.set_rollback(True)
    return False


def _until_tomorrow():
    """Until the counters, kept by UTC day, start again."""
    now = timezone.now()
    return datetime.combine(now.date() + timedelta(days=1), time.min, tzinfo=now.tzinfo) - now


def _finish(row, state):
    """Nothing is kept of a row that is over but its kind, account and times."""
    EmailRequest.objects.filter(pk=row.pk).update(state=state, address="", code_mac="")


def _again(row, wait):
    """Back in the queue. A code that did not leave is dead: the next attempt makes another."""
    EmailRequest.objects.filter(pk=row.pk, state__in=[State.QUEUED, State.SENDING]).update(
        state=State.QUEUED, code_mac="", due_at=timezone.now() + wait
    )


def prepare(claimed):
    """(row, template, message) with the code's hash committed, or None if nothing is to be sent. A new code never ends
    an earlier one, since anyone can ask for one: the daily limits and each code's short life bound how many work."""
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
        if template is None:
            _finish(row, State.DROPPED)
            return None
        if not _afford(template, row, user):
            logger.warning("mail %s: today's budget for %s is used up", row.pk, template)
            if row.kind == WARNING:
                _again(row, RETRY_CAP)
            elif row.kind in NOTICES:  # kept, however long it takes
                _again(row, _until_tomorrow())
            else:
                _finish(row, State.DROPPED)  # nobody still waits tomorrow for a code asked for today
            return None
        code = None
        if row.kind in (Kind.PASSWORD, Kind.VERIFY):
            code = f"{secrets.randbelow(10**8):08d}"  # new at every attempt: the old one is never kept to resend
            row.user_id, row.recovery_version = user.pk, user.recovery_version
            row.code_mac = code_mac(row, code)
            row.expires_at = timezone.now() + CODE_LIFE
        row.state, row.sends = State.SENDING, min(row.sends + 1, MOST_SENDS)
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
                EmailBudget.objects.filter(day=timezone.now().date(), key="warnings", used__gt=0).update(used=F("used") - 1)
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
    # Kept however old: a notice still waiting for its turn, and an open recovery's warning, which is the proof of when
    # its hold started.
    waiting = Q(kind__in=NOTICES, state__in=[State.QUEUED, State.SENDING])
    rows = EmailRequest.objects.filter(over).exclude(waiting).exclude(recovery__status__in=AccountRecovery.OPEN).delete()[0]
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
