"""Helpers shared by test modules."""

from contextlib import contextmanager
from unittest.mock import patch

from accounts.tokens import AccessToken

from .throttling import TABLE


@contextmanager
def signed_in(*users):
    """Signs these accounts in now. What asks for their access token inside the block gets that one, so a block whose
    queries or writes are counted holds only the request's own."""
    issue = AccessToken.for_user
    tokens = {user.pk: issue(user) for user in users}
    with patch.object(AccessToken, "for_user", lambda user: tokens.get(user.pk) or issue(user)):
        yield


def unthrottled(captured):
    """Captured queries without the rate limiter's own: it writes a counter on every limited request, which tests
    about what a view reads or changes do not mean. Savepoints go too (they are its transaction, among others)."""
    return [q for q in captured if TABLE not in q["sql"] and "SAVEPOINT" not in q["sql"]]
