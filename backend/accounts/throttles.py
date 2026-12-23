import hashlib
from collections.abc import Mapping

from django.conf import settings

from dastkar.throttling import DatabaseThrottle, forget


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


def _by_email(throttle, request):
    """One counter per email address typed, whether or not an account has it."""
    data = request.data
    email = data.get("email") if isinstance(data, Mapping) else None
    if not isinstance(email, str):
        return None  # rejected by validation; the per-address limit applies
    return _email_key(throttle.scope, email)


def _email_key(scope, email):
    digest = hashlib.sha256(email.strip().lower().encode(errors="replace")).hexdigest()
    return DatabaseThrottle.cache_format % {"scope": scope, "ident": digest}


class LoginAccountThrottle(DatabaseThrottle):
    """Limits password guessing against one email from many addresses."""

    scope = "login_account"

    def get_cache_key(self, request, view):
        return _by_email(self, request)

    @classmethod
    def forget(cls, email):
        forget(_email_key(cls.scope, email))


# "Forgot password" for one typed address, whether or not anyone has it. The limits on one network's requests for it
# come first, so that a stranger cannot shut the owner out; the address's own day bounds the mail it can be sent.


class _ForgotFromNetwork(DatabaseThrottle):
    """One client network's requests for one address."""

    def get_cache_key(self, request, view):
        key = _by_email(self, request)
        return key and f"{key}:{self.get_ident(request)}"


class ForgotNetworkHourThrottle(_ForgotFromNetwork):
    scope = "forgot_address_network"


class ForgotNetworkDayThrottle(_ForgotFromNetwork):
    """At most half of the address's day, so that one network cannot use all of it up."""

    scope = "forgot_address_network_day"

    def get_rate(self):
        return f"{max(settings.EMAIL_DAILY_PER_ACCOUNT // 2, 1)}/day"


class ForgotAddressThrottle(DatabaseThrottle):
    """The address's requests in a day, from any network."""

    scope = "forgot_address"

    def get_rate(self):
        return f"{settings.EMAIL_DAILY_PER_ACCOUNT}/day"

    def get_cache_key(self, request, view):
        return _by_email(self, request)


class _PerAccount(DatabaseThrottle):
    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


class EmailCodeHourThrottle(_PerAccount):
    scope = "email_code_hour"


class EmailCodeDayThrottle(_PerAccount):
    scope = "email_code_day"

    def get_rate(self):
        return f"{settings.EMAIL_DAILY_PER_ACCOUNT}/day"
