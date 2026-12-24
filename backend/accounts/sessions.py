"""One row per sign-in (`UserSession`). A token is accepted only while its session has a row, so ending a session is
deleting the row. A row is written only when a session starts (`tokens.RefreshToken.for_user`): nothing creates one
from a token. Whoever needs the answer under the account's lock asks in a query of its own, after taking the lock:
ending a session does not change the account's row, so a query that joined them could be answered from before it."""

from django.utils import timezone

from .models import UserSession

HEADER = "x-dastkar-platform"  # claimed by the app, so for display only


def platform_of(request):
    """The platform the app named at sign-in: exactly one of the three it may name, else `unknown`."""
    value = request.headers.get(HEADER) if request is not None else None
    return value if value in ("android", "ios", "web") else UserSession.Platform.UNKNOWN


def live(user, sid):
    """The session `sid` of `user` if it is recorded for the account's present version. A token's expiry is its own,
    signed: whoever has no token in hand (the list, the push worker) also asks for `unexpired`."""
    return UserSession.objects.filter(sid=sid, user_id=user.pk, auth_version=user.auth_version)


def unexpired(sessions):
    return sessions.filter(expires_at__gt=timezone.now())


def listing(user):
    """The sessions of `user` that still work, the one used last first."""
    mine = UserSession.objects.filter(user_id=user.pk, auth_version=user.auth_version)
    return unexpired(mine).order_by("-last_used_at", "-signed_in_at", "ref")


def renew(sid, expires_at):
    """A refresh token was rotated. An update only: a session that is gone is never written again."""
    return UserSession.objects.filter(sid=sid).update(last_used_at=timezone.now(), expires_at=expires_at) == 1
