"""Session tokens carry the account's authentication version (`User.auth_version`). The database raises it when an
account stops being active, so a token from before never works again, even after reactivation. Issue sessions only
through these classes (`LoginSerializer.get_token`); a token without the claim is refused."""

from rest_framework_simplejwt import tokens

VERSION_CLAIM = "ver"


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


def current(payload, user):
    """Whether a token was issued for the account's present version."""
    return payload.get(VERSION_CLAIM) == user.auth_version
