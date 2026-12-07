"""Every API error is {"error": {"code", "message", "fields"?}}."""

import logging

from django.db import OperationalError
from django.http import JsonResponse
from rest_framework.exceptions import ParseError, ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler


logger = logging.getLogger(__name__)


def exception_handler(exc, context):
    if isinstance(exc, OperationalError):
        # Answered here: Django's debug page retries the database and is so slow
        # that the app gives up and reports a network problem.
        logger.exception("The database could not be reached", exc_info=exc)
        error = {"code": "service_unavailable", "message": "Try again shortly."}
        return Response({"error": error}, status=503)
    if isinstance(exc, RecursionError):  # JSON nested too deeply to read
        exc = ParseError("The request is nested too deeply.")
    response = drf_exception_handler(exc, context)
    if response is None:
        return None  # unexpected error: handled by server_error
    data = response.data
    if isinstance(exc, ValidationError):
        fields = data if isinstance(data, dict) else {"non_field_errors": data}
        error = {
            "code": getattr(exc, "error_code", "validation_error"),
            "message": "Check the submitted fields.",
            "fields": fields,
            # Same shape as fields, so apps can show their own translated text.
            "codes": _codes(exc),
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
