import hashlib
from collections.abc import Mapping

from rest_framework.throttling import SimpleRateThrottle


class LoginAccountThrottle(SimpleRateThrottle):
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
