"""Which account a phone's pushes go to. The account and the sign-in come from the validated token, never from the
request's body. A phone is taken from another account only with the secret it registered with, and never back by an
older sign-in (a request that was still on its way when the next person signed in)."""

import hashlib
import hmac
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, AuthenticationFailed
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.state import token_backend
from rest_framework_simplejwt.utils import datetime_from_epoch

from accounts import sessions
from accounts.models import User
from accounts.tokens import SESSION_CLAIM, VERSION_CLAIM

from .models import Device, EndedSession, forget

logger = logging.getLogger("push")
MAX_PER_ACCOUNT = 5
ENDED_FOR = timedelta(days=1)  # far longer than an access token outlives a sign-out


class Unavailable(APIException):
    status_code = 503
    default_code = "push_unavailable"
    default_detail = "Push notifications are not available."


class SessionOutdated(APIException):
    status_code = 409
    default_code = "session_outdated"
    default_detail = "Sign in again to get notifications on this phone."


class SessionEnded(APIException):
    status_code = 409
    default_code = "session_ended"
    default_detail = "This sign-in has ended."


class StaleSession(APIException):
    status_code = 409
    default_code = "stale_session"
    default_detail = "This phone has been registered by a newer sign-in."


class DeviceMismatch(APIException):
    status_code = 403
    default_code = "device_mismatch"
    default_detail = "This phone is registered to someone else."


def _digest(secret):
    return hashlib.sha256(secret.encode()).hexdigest()


def register(user, token, installation_id, secret, platform):
    if settings.PUSH_PROVIDER == "off":
        raise Unavailable()  # nothing would send, so nothing is queued
    session = token.get(SESSION_CLAIM)
    if not session:
        raise SessionOutdated()  # signed in before sessions had ids; the next refresh gives one
    for attempt in (1, 2):
        try:
            with transaction.atomic():
                return _register(user, token, session, installation_id, secret, platform)
        except IntegrityError:
            # Another sign-in inserted this phone between our read and our write: the second pass sees it and judges.
            if attempt == 2:
                raise StaleSession()


def _register(user, token, session, installation_id, secret, platform):
    """One try, inside the caller's transaction."""
    now = timezone.now()
    account = User.objects.select_for_update(no_key=True).filter(pk=user.pk).first()  # as sign-in does
    if not account or not account.is_active or account.is_staff or token.get(VERSION_CLAIM) != account.auth_version:
        raise AuthenticationFailed()
    # Its own query, after the account's lock: the session may have been ended while this request waited.
    if EndedSession.objects.filter(pk=session, until__gt=now).exists() or not sessions.live(account, session).exists():
        raise SessionEnded()
    held = Device.objects.select_for_update().filter(installation_id=installation_id).first()
    if held and held.expires_at > now:
        if not hmac.compare_digest(held.secret_hash, _digest(secret)):
            raise DeviceMismatch()
        if held.session > session:
            raise StaleSession()
    fields = {
        "user": account, "session": session, "auth_version": account.auth_version, "secret_hash": _digest(secret),
        "platform": platform,  # the refresh token of this access token was issued at its `iat`
        "expires_at": datetime_from_epoch(token["iat"]) + api_settings.REFRESH_TOKEN_LIFETIME,
    }  # fmt: skip
    same = held is not None and held.user_id == account.pk
    Device.objects.filter(user=account, session=session).exclude(pk=held.pk if same else None).delete()
    if same:
        if held.session != session:
            held.ref = secrets.token_urlsafe(32)
        for name, value in fields.items():
            setattr(held, name, value)
        held.save()
        return held
    if held:  # another account's row goes, and with it whatever was still waiting to be sent for them
        held.delete()
    oldest = Device.objects.filter(user=account).order_by("-updated_at").values_list("pk", flat=True)[MAX_PER_ACCOUNT - 1 :]
    Device.objects.filter(pk__in=list(oldest)).delete()
    return Device.objects.create(installation_id=installation_id, ref=secrets.token_urlsafe(32), **fields)


def release(registration, secret):
    """For a phone that signed out while it could not reach the server, and so has no token any more."""
    forget(Device.objects.filter(ref=registration, secret_hash=_digest(secret)))


def _beside(step):
    """A push step that follows a sign-in step which has already happened: whatever goes wrong here, that stands."""
    try:
        with transaction.atomic():
            step()
    except Exception as error:  # only the kind is logged: a database message can quote a row
        logger.warning("push registrations could not be updated (%s)", type(error).__name__)


def signed_out(payload):
    """The session in a refresh token's payload has ended."""
    session_ended(payload.get(api_settings.USER_ID_CLAIM), payload.get(SESSION_CLAIM))


def session_ended(user_id, session):
    """One session of an account has ended: forget its phone and refuse late registrations."""

    def end():
        User.objects.select_for_update(no_key=True).filter(pk=user_id).first()
        EndedSession.objects.update_or_create(pk=session, defaults={"until": timezone.now() + ENDED_FOR})
        Device.objects.filter(user_id=user_id, session=session).delete()

    if session:
        _beside(end)


def restarted(user, session, token):
    """Every sign-in of the account ended and `token` started one for the phone that was signed in as `session` (a
    password change, or signing out everywhere else): its registration moves to the new sign-in, the account's other
    phones are forgotten. The caller holds the account locked, as `register` does, and has raised its version."""

    def move():
        Device.objects.filter(user=user).exclude(session=session or "").delete()
        Device.objects.filter(user=user).update(
            session=token[SESSION_CLAIM], auth_version=user.auth_version, expires_at=datetime_from_epoch(token["exp"])
        )  # fmt: skip

    _beside(move)


def ended(user):
    """Every sign-in of the account ended and none was started (a password reset, an account recovery): its phones are
    forgotten."""
    _beside(lambda: Device.objects.filter(user=user).delete())


def refreshed(raw):
    """A refresh token was just issued (`raw`): the phone's registration lasts as long as it does."""
    if settings.PUSH_PROVIDER == "off" or not raw:
        return

    def extend():
        payload = token_backend.decode(raw, verify=True)
        Device.objects.filter(session=payload[SESSION_CLAIM]).update(expires_at=datetime_from_epoch(payload["exp"]))

    _beside(extend)
