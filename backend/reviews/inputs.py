"""What the review endpoints accept (Stage 12.2): a bounded JSON object whose every field is type-checked before
any value is used, and errors that never echo the input.

The shared `StrictSerializer` is deliberately not used: it puts unknown field names into its answer, and a lone
surrogate in one makes the answer unencodable (a known follow-up, not part of Phase 12). Here an unknown name is
named only when it is a plain identifier. DRF's `ChoiceField` echoes a rejected value too, so there is none.

Request size: the JSON parser below refuses a declared length above `MAX_BODY_BYTES` before reading anything and
never reads more than that from the stream, whatever the header says. A request with no `Content-Length` is
read by Django's WSGI input as empty (the server decodes a chunked body before Django sees it, or does not), so
it is answered as a missing field. A deployment's own limits (headers, timeouts) are the web server's."""

import json
import re

from rest_framework.exceptions import APIException, ErrorDetail, ParseError, ValidationError
from rest_framework.parsers import JSONParser

from dastkar.params import MAX_ID

from . import text
from .models import MAX_BODY, MIN_BODY

MAX_BODY_BYTES = 32 * 1024  # a 1,000 character text is at most 12,000 bytes even when every character is escaped
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,40}\Z")
MAX_VERSION = 2**31 - 1


class RequestTooLarge(APIException):
    status_code = 413
    default_detail = "The request is too large."
    default_code = "request_too_large"


def fail(field, code, message="Invalid."):
    return ValidationError({field: [ErrorDetail(message, code=code)]})


class BoundedJSONParser(JSONParser):
    """JSON with a hard limit on what is read, and no NaN or Infinity."""

    def parse(self, stream, media_type=None, parser_context=None):
        request = (parser_context or {}).get("request")
        declared = request.META.get("CONTENT_LENGTH") if request is not None else None
        if declared not in (None, ""):
            try:
                length = int(declared)
            except ValueError:
                raise ParseError("The request is not valid.") from None
            if length < 0:
                raise ParseError("The request is not valid.")
            if length > MAX_BODY_BYTES:
                raise RequestTooLarge()
        raw = stream.read(MAX_BODY_BYTES + 1)
        if len(raw) > MAX_BODY_BYTES:
            raise RequestTooLarge()
        try:
            return json.loads(raw.decode("utf-8"), parse_constant=_no_constant)
        except (ValueError, RecursionError):  # includes invalid UTF-8
            raise ParseError("The request is not valid JSON.") from None


def _no_constant(name):
    raise ValueError(name)


def take(data, allowed, required=()):
    """The fields of a JSON object, only those in `allowed`: {name: value}. Types are checked by `integer` and
    `string` below, by the caller, per field."""
    if not isinstance(data, dict):
        raise fail("non_field_errors", "invalid", "Send a JSON object.")
    unknown = [k for k in data if k not in allowed]
    if unknown:
        named = {k: [ErrorDetail("This field is not allowed.", code="unknown_field")] for k in unknown if IDENTIFIER.match(k)}
        if len(named) < len(unknown):
            named["non_field_errors"] = [ErrorDetail("An unknown field was sent.", code="unknown_field")]
        raise ValidationError(named)
    missing = [k for k in required if k not in data]
    if missing:
        raise ValidationError({k: [ErrorDetail("This field is required.", code="required")] for k in missing})
    return data


def integer(value, field, low, high):
    """A JSON integer (never a boolean, a float or a numeric string) within [low, high]."""
    if type(value) is not int:
        raise fail(field, "invalid", "A whole number.")
    if not low <= value <= high:
        raise fail(field, "out_of_range", "Out of range.")
    return value


def string(value, field):
    if type(value) is not str:
        raise fail(field, "invalid", "Text.")
    return value


def rating(value):
    return integer(value, "rating", 1, 5)


def product_id(value):
    return integer(value, "product", 1, MAX_ID)


def version(value):
    return integer(value, "expected_version", 1, MAX_VERSION)


def body(value):
    """The review text: empty or `MIN_BODY` to `MAX_BODY` characters."""
    try:
        return text.normalise(string(value, "body"), minimum=MIN_BODY, maximum=MAX_BODY)
    except text.BadText as bad:
        raise fail("body", bad.code, "This text is not allowed.") from None
