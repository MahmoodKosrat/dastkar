"""Bodies are read only up to a limit: a declared length above it is `413` before anything is read, and no more than
the limit is ever read. The proxy limits sizes too (docs); this is what holds without it."""

import json

from django.conf import settings
from rest_framework.exceptions import APIException, ParseError
from rest_framework.parsers import JSONParser, MultiPartParser


class RequestTooLarge(APIException):
    status_code = 413
    default_detail = "The request is too large."
    default_code = "request_too_large"


def _declared(request, limit):
    declared = request.META.get("CONTENT_LENGTH") if request is not None else None
    if declared in (None, ""):
        return
    try:
        length = int(declared)
    except ValueError:
        raise ParseError("The request is not valid.") from None
    if length < 0:
        raise ParseError("The request is not valid.")
    if length > limit:
        raise RequestTooLarge()


def _no_constant(name):
    raise ValueError(name)


class BoundedJSONParser(JSONParser):
    """JSON with a hard limit on what is read, and no NaN or Infinity."""

    max_bytes = settings.DATA_UPLOAD_MAX_MEMORY_SIZE

    def parse(self, stream, media_type=None, parser_context=None):
        _declared((parser_context or {}).get("request"), self.max_bytes)
        raw = stream.read(self.max_bytes + 1)
        if len(raw) > self.max_bytes:
            raise RequestTooLarge()
        try:
            return json.loads(raw.decode("utf-8"), parse_constant=_no_constant)
        except (ValueError, RecursionError):  # includes invalid UTF-8
            raise ParseError("The request is not valid JSON.") from None


class BoundedMultiPartParser(MultiPartParser):
    """One picture and its fields. Far above `IMAGE_MAX_BYTES`, so a picture somewhat too large still gets the
    picture's own answer."""

    max_bytes = 10 * 1024 * 1024

    def parse(self, stream, media_type=None, parser_context=None):
        _declared((parser_context or {}).get("request"), self.max_bytes)
        return super().parse(stream, media_type, parser_context)
