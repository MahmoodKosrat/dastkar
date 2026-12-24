from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken

from . import sessions
from .tokens import SESSION_CLAIM, current


class VersionedJWTAuthentication(JWTAuthentication):
    """Also refuses a token issued before the account's sessions were ended, and one whose own session has ended
    (one query, after the account is read)."""

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if not current(validated_token, user) or not sessions.live(user, validated_token.get(SESSION_CLAIM)).exists():
            raise InvalidToken()  # the app then tries a refresh, is refused, and signs out
        return user
