"""Whole numbers taken from query parameters: the ids and prices that lists filter by."""

from rest_framework.exceptions import ErrorDetail, ValidationError

MAX_ID = 2**63 - 1  # the largest id PostgreSQL holds


def whole(raw, name):
    """`int(raw)` for a string of decimal digits; beyond any id, a 400. The length is judged first: Python
    refuses to convert thousands of digits, which would be a server error."""
    if len(raw) > len(str(MAX_ID)) or int(raw) > MAX_ID:
        raise ValidationError({name: [ErrorDetail("A whole number.", code="invalid")]})
    return int(raw)
