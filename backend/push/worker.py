"""Sends what the trigger queued: claim, commit, send outside any transaction, record. Delivery is at least once, and a
phone shows a repeat in place of the first (the tag is the push's reference). Whether a push may still go is judged
again just before it is sent, by the notification centre's own rule. Nothing here writes outside the push tables."""

import logging
import random
import uuid
from datetime import timedelta

from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone

from accounts import sessions
from accounts.models import User
from notifications.audience import AUDIENCES, visible  # push is the one app that may import notifications

from . import text
from .models import Delivery, Device, EndedSession, Outbox, forget

logger = logging.getLogger("push")
MAX_ATTEMPTS = 6
CLAIM = 10  # pushes at a time, so a claim outlasts them even when every call times out
LEASE = timedelta(seconds=150)
TTL = 3600  # seconds Firebase may hold a push for a phone that is off
# All the worker reads of an account; the database role may read no other column of it (deploy/roles.sql).
ACCOUNT_FIELDS = ("id", "is_active", "is_staff", "is_superuser", "is_artisan", "is_driver", "auth_version", "preferred_language")


class Paused(Exception):
    """Firebase refuses this server: nothing is sent and no phone is forgotten until someone puts it right."""


def expand(limit=100):
    """One delivery for each phone of each newly queued notice's account."""
    now = timezone.now()
    with transaction.atomic():
        rows = list(Outbox.objects.select_for_update(skip_locked=True).filter(expanded_at=None, expires_at__gt=now).order_by("id")[:limit])
        phones = {}
        for pk, user_id in Device.objects.filter(user_id__in=[r.user_id for r in rows], expires_at__gt=now).values_list("pk", "user_id"):
            phones.setdefault(user_id, []).append(pk)
        Delivery.objects.bulk_create(
            [Delivery(outbox=row, device_id=pk, next_at=now) for row in rows for pk in phones.get(row.user_id, [])],
            ignore_conflicts=True,
        )  # fmt: skip
        Outbox.objects.filter(pk__in=[r.pk for r in rows]).update(expanded_at=now)
    return len(rows)


def claim():
    now = timezone.now()
    with transaction.atomic():
        due = Delivery.objects.select_for_update(skip_locked=True, of=("self",)).filter(status="pending", next_at__lte=now)
        rows = list(due.select_related("outbox", "device").order_by("next_at", "id")[:CLAIM])
        for row in rows:
            row.lease, row.next_at, row.attempts = uuid.uuid4().hex, now + LEASE, row.attempts + 1
        Delivery.objects.bulk_update(rows, ["lease", "next_at", "attempts"])
    return rows


def allowed(delivery):
    """(language, time to live) if this push may still go to this phone, else None."""
    now = timezone.now()
    queued = delivery.outbox
    if queued.expires_at <= now:
        return None
    device = Device.objects.filter(pk=delivery.device_id, user_id=queued.user_id, expires_at__gt=now).first()
    user = device and User.objects.only(*ACCOUNT_FIELDS).filter(pk=queued.user_id).first()
    if not user or not user.is_active or user.is_staff or user.is_superuser or device.auth_version != user.auth_version:
        return None
    if not any(visible(user, side).filter(pk=queued.notice_id, read_at=None).exists() for side in AUDIENCES):
        return None
    # Last, as close to the sending as can be: a phone whose session has ended gets nothing, whether or not its
    # registration has been removed yet.
    if not sessions.unexpired(sessions.live(user, device.session)).exists():
        return None
    return user.preferred_language, min(TTL, max(int((device.expires_at - now).total_seconds()), 1))  # not past the session


def message(delivery, language, ttl):
    ref = str(delivery.outbox.ref)
    return {
        "fid": delivery.device.installation_id,
        "notification": {"title": text.TITLE, "body": text.BODY.get(language, text.BODY["en"])},
        "data": {"ref": ref},
        "android": {"ttl": f"{ttl}s", "notification": {"tag": ref}},
    }


def _record(delivery, **fields):
    """Only while the claim is still ours: a late answer never overwrites a newer claim's."""
    Delivery.objects.filter(pk=delivery.pk, lease=delivery.lease).update(**fields)


def deliver(sender, delivery):
    may = allowed(delivery)
    if may is None:
        _record(delivery, status="dropped")
        return
    result = sender.send(message(delivery, *may))
    logger.info("push %s: %s %s", delivery.pk, result.kind, result.code)  # never the installation
    if result.kind == "sent":
        _record(delivery, status="sent", code="")
    elif result.kind == "gone":
        # Unless the phone registered again while this was on its way.
        if not forget(Device.objects.filter(pk=delivery.device_id, updated_at=delivery.device.updated_at)):
            _record(delivery, status="failed", code=result.code)
    elif result.kind == "refused":
        _record(delivery, attempts=delivery.attempts - 1, next_at=timezone.now(), code=result.code)
        raise Paused(result.code)
    elif result.kind == "retry":
        wait = result.retry_after or 10 * 2 ** (delivery.attempts - 1) * random.uniform(1, 1.5)
        if result.code == "QUOTA_EXCEEDED":
            wait = max(wait, 60)
        due = timezone.now() + timedelta(seconds=wait)
        if delivery.attempts >= MAX_ATTEMPTS or due >= delivery.outbox.expires_at:
            _record(delivery, status="failed", code=result.code)
        else:
            _record(delivery, next_at=due, code=result.code)
    else:
        _record(delivery, status="failed", code=result.code)


def run_once(sender):
    """Returns how many pushes were claimed."""
    expand()
    claimed = claim()
    for position, delivery in enumerate(claimed):
        try:
            deliver(sender, delivery)
        except Paused:
            for untried in claimed[position + 1 :]:
                _record(untried, attempts=F("attempts") - 1, next_at=timezone.now())
            raise
    return len(claimed)


def cleanup():
    """What is over: ended-session marks, a day-old queue, and phones whose sign-in ended a month ago."""
    now = timezone.now()
    EndedSession.objects.filter(until__lte=now).delete()
    queued = Outbox.objects.filter(created_at__lt=now - timedelta(days=1)).delete()[0]
    ended = Device.objects.filter(expires_at__lt=now - timedelta(days=30))
    phones = ended.count()
    forget(ended)
    return queued, phones


def purge():
    """Forgets every phone and unsent push: after a restore, or a new signing key, every session has ended. Plain
    deletes, as the server's own role; a database restored from before push has no tables yet."""
    existing = set(connection.introspection.table_names())
    with transaction.atomic(), connection.cursor() as cursor:
        for model in (Delivery, Outbox, Device, EndedSession):
            if model._meta.db_table in existing:
                cursor.execute(f"DELETE FROM public.{model._meta.db_table}")
