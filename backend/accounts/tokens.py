"""Session tokens carry the account's authentication version (`User.auth_version`). The database raises it when an
account stops being active, so a token from before never works again, even after reactivation. Issue sessions only
through these classes (`LoginSerializer.get_token`); a token without the claim is refused.

No token is stored: the library writes the whole refresh token into its outstanding list, so every method that
writes a row is replaced here with one that records only the id and expiry (revocation works by id). A trigger
(migration 0015) blanks anything that reaches the table another way."""

import uuid

from django.contrib.auth import get_user_model
from rest_framework_simplejwt import tokens
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.utils import datetime_from_epoch

VERSION_CLAIM = "ver"
# One id per sign-in, kept through every rotation: what ties a phone's push registration to its session (push/).
SESSION_CLAIM = "sid"


class _Versioned:
    @classmethod
    def for_user(cls, user):
        token = super().for_user(user)
        token[VERSION_CLAIM] = user.auth_version
        return token


class AccessToken(_Versioned, tokens.AccessToken):
    pass


class RefreshToken(_Versioned, tokens.RefreshToken):
    access_token_class = AccessToken  # copies the claim, as does rotation

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # A UUIDv7, so a later sign-in sorts after an earlier one. A token from before sessions had ids gets one here,
        # and keeps it from its next rotation on.
        self.payload.setdefault(SESSION_CLAIM, uuid.uuid7().hex)

    @classmethod
    def for_user(cls, user):
        token = tokens.Token.for_user.__func__(cls, user)  # past the library's mixin, which stores the token
        token[VERSION_CLAIM] = user.auth_version
        OutstandingToken.objects.create(jti=token[api_settings.JTI_CLAIM], **token._record(user))
        return token

    def outstand(self):
        user_id = self.payload.get(api_settings.USER_ID_CLAIM)
        user = get_user_model().objects.filter(**{api_settings.USER_ID_FIELD: user_id}).first()
        return OutstandingToken.objects.get_or_create(
            jti=self.payload[api_settings.JTI_CLAIM], defaults=self._record(user)
        )

    def blacklist(self):
        row, _ = self.outstand()
        return BlacklistedToken.objects.get_or_create(token=row)

    def _record(self, user):
        expires = datetime_from_epoch(self.payload["exp"])
        return {"user": user, "token": "", "created_at": self.current_time, "expires_at": expires}


def current(payload, user):
    """Whether a token was issued for the account's present version."""
    return payload.get(VERSION_CLAIM) == user.auth_version
