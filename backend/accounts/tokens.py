"""Session tokens carry the account's authentication version (`User.auth_version`). The database raises it when an
account stops being active, so a token from before never works again, even after reactivation. Issue sessions only
through these classes (`LoginSerializer.get_token`); a token without the claim is refused, and so is one whose session
has no row (`sessions`).

No token is stored: the library writes the whole refresh token into its outstanding list, so every method that
writes a row is replaced here with one that records only the id and expiry (revocation works by id). A trigger
(migration 0015) blanks anything that reaches the table another way."""

import uuid

from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework_simplejwt import tokens
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.utils import datetime_from_epoch

from .models import UserSession

VERSION_CLAIM = "ver"
# One id per sign-in, kept through every rotation: its row is what the session is, and ties a phone's push
# registration to it (push/).
SESSION_CLAIM = "sid"


class AccessToken(tokens.AccessToken):
    @classmethod
    def for_user(cls, user):
        """An access token is always a session's: this starts one, ended like any other."""
        return RefreshToken.for_user(user).access_token


class RefreshToken(tokens.RefreshToken):
    access_token_class = AccessToken  # copies the claims, as does rotation

    @classmethod
    def for_user(cls, user, platform=UserSession.Platform.UNKNOWN):
        """The only place a session starts: its id and its row are made together. Nothing about the account is
        checked here, so product code comes through `LoginSerializer.get_token`."""
        token = tokens.Token.for_user.__func__(cls, user)  # past the library's mixin, which stores the token
        token[VERSION_CLAIM] = user.auth_version
        token[SESSION_CLAIM] = uuid.uuid7().hex  # a UUIDv7, so a later sign-in sorts after an earlier one
        with transaction.atomic():
            OutstandingToken.objects.create(jti=token[api_settings.JTI_CLAIM], **token._record(user))
            UserSession.objects.create(
                sid=token[SESSION_CLAIM], user=user, auth_version=user.auth_version, platform=platform,
                signed_in_at=token.current_time, last_used_at=token.current_time,
                expires_at=datetime_from_epoch(token["exp"]),
            )  # fmt: skip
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
