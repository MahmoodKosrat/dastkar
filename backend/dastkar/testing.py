"""Helpers shared by test modules."""

from .throttling import TABLE


def unthrottled(captured):
    """Captured queries without the rate limiter's own: it writes a counter on every limited request, which tests
    about what a view reads or changes do not mean. Savepoints go too (they are its transaction, among others)."""
    return [q for q in captured if TABLE not in q["sql"] and "SAVEPOINT" not in q["sql"]]
