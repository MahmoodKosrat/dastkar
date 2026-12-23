"""The primitives of email (Phase A.4a) that the account services need too: whether it is on, queueing a message,
and the keyed hash of a code. It imports nothing but the models."""

import hashlib
import hmac

from django.conf import settings
from rest_framework.exceptions import APIException

from .models import EmailRequest


class EmailUnavailable(APIException):
    status_code = 503
    default_code = "email_unavailable"
    default_detail = "Email is not set up on this server."


def available():
    return settings.EMAIL_DELIVERY == "smtp" and len(settings.EMAIL_CODE_KEY) >= 32


def require_email():
    if not available():
        raise EmailUnavailable()


def queue(kind, **fields):
    return EmailRequest.objects.create(kind=kind, **fields)


def notify(kind, user, address, **fields):
    """A notice the account's holder should get. With email off there is nobody to send it, and nothing is kept."""
    if available():
        queue(kind, user=user, address=address, **fields)


def code_mac(row, code):
    """Bound to the row, so one row's hash is worth nothing on another; keyed, so the database alone cannot be searched."""
    return hmac.new(settings.EMAIL_CODE_KEY.encode(), f"{row.pk}:{code}".encode(), hashlib.sha256).hexdigest()
