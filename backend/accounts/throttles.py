import hashlib
from collections.abc import Mapping

from dastkar.throttling import DatabaseThrottle


class PasswordCheckThrottle(DatabaseThrottle):
    """Limits guessing the current password with a stolen access token, per account: a password change, signing out
    everywhere else and a change of email or phone together."""

    scope = "password_check"

    def get_cache_key(self, request, view):
        data = request.data
        if request.method != "POST" and not (
            isinstance(data, Mapping) and {"current_password", "email", "phone_number"} & set(data)
        ):
            return None  # reading, or changing only a name or a language
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


class RenameThrottle(DatabaseThrottle):
    """Limits how often a person changes their name: every rename is an audit entry for good, read again whenever a
    past order or delivery is shown."""

    scope = "rename"

    def get_cache_key(self, request, view):
        data = request.data
        if request.method != "PATCH" or not (isinstance(data, Mapping) and "full_name" in data):
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


class LoginAccountThrottle(DatabaseThrottle):
    """Limits password guessing against one email from many addresses."""

    scope = "login_account"

    def get_cache_key(self, request, view):
        data = request.data
        email = data.get("email") if isinstance(data, Mapping) else None
        if not isinstance(email, str):
            return None  # rejected by validation; the per-address limit applies
        digest = hashlib.sha256(
            email.strip().lower().encode(errors="replace")
        ).hexdigest()
        return self.cache_format % {"scope": self.scope, "ident": digest}
