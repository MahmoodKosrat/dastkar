"""Push notifications (Stage 13.1). A push only announces a notice of the notification centre: what it says, who may
read it and whether it was read stay in `artisans.Notification`. A database trigger (migration 0001) queues one
`Outbox` row per notice for an account with a registered phone; the worker (`worker.py`) does the rest."""

from django.conf import settings
from django.db import models, transaction
from django.db.models import Q


class Device(models.Model):
    """A phone registered by one sign-in of one account. It ends with that sign-in."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="+")
    installation_id = models.CharField(max_length=200, unique=True)  # Firebase installation ID: where to send
    secret_hash = models.CharField(max_length=64)  # of a secret only that installation holds
    platform = models.CharField(max_length=10)
    session = models.CharField(max_length=32)  # the tokens' `sid`: a UUIDv7, so a later sign-in sorts after
    auth_version = models.PositiveIntegerField()
    ref = models.CharField(max_length=43, unique=True)  # names this registration for a release without signing in
    expires_at = models.DateTimeField()  # the end of the sign-in's refresh token
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "session"], name="push_one_device_per_session")]


def forget(phones):
    """Deletes the phones of a query under their row locks, and says whether there was one. A plain `delete()` reads
    without locking and then deletes by id: it could remove a row that registered again in between."""
    with transaction.atomic():
        found = list(phones.select_for_update())
        for phone in found:
            phone.delete()
    return bool(found)


class EndedSession(models.Model):
    """Signed out: a registration from it, arriving late, is refused."""

    session = models.CharField(max_length=32, primary_key=True)
    until = models.DateTimeField()


class Outbox(models.Model):
    """One notice to announce. Written by the trigger, inside the transaction of what happened, with no foreign key:
    nothing here may make that transaction fail."""

    ref = models.UUIDField(unique=True)  # what a push carries: random, and no one's id
    notice_id = models.BigIntegerField()
    user_id = models.BigIntegerField()
    created_at = models.DateTimeField()
    expires_at = models.DateTimeField()  # after this nothing more is tried; the notice is still in the app
    expanded_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=["id"], condition=Q(expanded_at=None), name="push_outbox_new")]


class Delivery(models.Model):
    """One push to one phone, and how it went."""

    outbox = models.ForeignKey(Outbox, models.CASCADE, related_name="deliveries")
    device = models.ForeignKey(Device, models.CASCADE, related_name="deliveries")
    status = models.CharField(max_length=10, default="pending")  # pending, sent, dropped, failed
    attempts = models.PositiveSmallIntegerField(default=0)
    next_at = models.DateTimeField()  # when it is due; while claimed, when the claim runs out
    lease = models.CharField(max_length=32, blank=True, default="")
    code = models.CharField(max_length=40, blank=True, default="")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["outbox", "device"], name="push_one_delivery")]
        indexes = [models.Index(fields=["next_at"], condition=Q(status="pending"), name="push_delivery_due")]
