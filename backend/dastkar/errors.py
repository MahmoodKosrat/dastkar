"""Every API error is {"error": {"code", "message", "fields"?}}."""

import logging
import re

from django.core.exceptions import RequestDataTooBig
from django.db import DataError, IntegrityError, OperationalError
from django.http import JsonResponse
from rest_framework.exceptions import ParseError, ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from .parsers import RequestTooLarge


logger = logging.getLogger(__name__)

# What the delivery triggers and constraints refuse if a check above them was overtaken: a conflict, not a fault.
# Exact messages and constraint names only; anything else the database raises stays a server error.
_GUARDS = {
    "only the Driver's collection dispatches an order with an open delivery attempt": "driver_assigned",
    "this order cannot keep an open delivery attempt": "driver_assigned",
    "goods with a Driver keep the order out for delivery: a delivery attempt is open": "goods_with_driver",
    "this order cannot be given to a Driver": "order_not_assignable",
    "this Driver may not take the delivery": "driver_unavailable",
    "this Driver cannot be available": "unresolved_delivery",
    "delivery_one_open_per_order": "driver_assigned",
    "delivery_attempt_unique": "delivery_changed",
    "a closed delivery attempt is frozen": "delivery_closed",
    "a revoked delivery attempt gains nothing": "delivery_closed",
}


def guard_code(exc):
    """The API code of an expected delivery refusal, or None."""
    if not isinstance(exc, IntegrityError):
        return None
    diag = getattr(exc.__cause__, "diag", None)
    return diag and (_GUARDS.get(diag.constraint_name) or _GUARDS.get(diag.message_primary))


_NAME = re.compile(r"[A-Za-z0-9_.\-]{1,64}")


def _printable(value):
    """Error details can hold what the client sent. A field is named only if it is a plain identifier, and no text
    that cannot be encoded reaches the renderer (a lone surrogate would turn the answer into a 500)."""
    if isinstance(value, dict):
        return {
            key if isinstance(key, int) or _NAME.fullmatch(str(key)) else "non_field_errors": _printable(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_printable(item) for item in value]
    if isinstance(value, str):
        try:
            value.encode()
        except UnicodeEncodeError:
            return value.encode(errors="replace").decode()
    return value  # untouched, so an `ErrorDetail` keeps its code


def _unstorable(exc):
    """Text that passed the checks above the database but that it, or its driver, cannot hold."""
    if isinstance(exc, UnicodeEncodeError):
        return exc.reason == "surrogates not allowed"
    return isinstance(exc, DataError) and "NUL (0x00)" in str(exc)


def exception_handler(exc, context):
    if isinstance(exc, OperationalError):
        # Answered here: Django's debug page retries the database and is so slow
        # that the app gives up and reports a network problem.
        logger.exception("The database could not be reached", exc_info=exc)
        error = {"code": "service_unavailable", "message": "Try again shortly."}
        return Response({"error": error}, status=503)
    if code := guard_code(exc):
        return Response({"error": {"code": code, "message": "This delivery changed. Reload and try again."}}, status=409)
    if isinstance(exc, RecursionError):  # JSON nested too deeply to read
        exc = ParseError("The request is nested too deeply.")
    if isinstance(exc, RequestDataTooBig):  # Django's cap, met while DRF read the body
        exc = RequestTooLarge()
    if _unstorable(exc):
        exc = ParseError("The request holds characters that are not allowed.")
    response = drf_exception_handler(exc, context)
    if response is None:
        return None  # unexpected error: handled by server_error
    data = response.data
    if isinstance(exc, ValidationError):
        fields = data if isinstance(data, dict) else {"non_field_errors": data}
        error = {
            "code": getattr(exc, "error_code", "validation_error"),
            "message": "Check the submitted fields.",
            "fields": _printable(fields),
            # Same shape as fields, so apps can show their own translated text.
            "codes": _printable(_codes(exc)),
        }
    else:
        detail = data["detail"]
        # Token errors carry their own code; other extra keys are internal.
        error = {"code": str(data.get("code") or detail.code), "message": str(detail)}
    response.data = {"error": error}
    return response


def _codes(exc):
    codes = exc.get_codes()
    return codes if isinstance(codes, dict) else {"non_field_errors": codes}


def _json_error(status, code, message):
    return JsonResponse({"error": {"code": code, "message": message}}, status=status)


def not_found(request, exception=None):
    return _json_error(404, "not_found", "Not found.")


def server_error(request):
    return _json_error(500, "server_error", "Something went wrong on the server.")
