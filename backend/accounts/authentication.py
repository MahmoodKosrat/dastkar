from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken

from .tokens import current


class VersionedJWTAuthentication(JWTAuthentication):
    """Also refuses a token issued before the account's sessions were ended. It reads the account the library has
    just loaded, so it adds no query."""

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if not current(validated_token, user):
            raise InvalidToken()  # the app then tries a refresh, is refused, and signs out
        return user
