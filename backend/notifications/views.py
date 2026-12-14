"""The notification centre (Stage 10.5), under `/api/notifications/`.

Access: any active, non-staff account, over its own rows only; staff (the Super Admin too) get 403. What an
account may see is decided in `audience.py`. Reading a list or a count writes nothing. A message notice cannot be
marked read here: only reading the conversation does that. The legacy `artisans/notifications/` is unchanged."""

import base64
import binascii
import json
import re
from datetime import datetime, timezone as utc

from django.db.models import Q
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework import serializers as drf
from rest_framework.exceptions import APIException, ErrorDetail, NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsCustomer
from artisans.models import Notification
from artisans.notices import MESSAGE_KINDS

from . import serializers
from .audience import AUDIENCES, CUSTOMER, markable, unread_counts, visible

DEFAULT_LIMIT, MAX_LIMIT = 20, 50
MAX_ID = 2**63 - 1


class MessageNotice(APIException):
    status_code = 409
    default_code = "message_notice"
    default_detail = "Read the conversation to clear this notification."


def fail(field, code, message):
    raise drf.ValidationError({field: [ErrorDetail(message, code=code)]})


def _only(given, allowed):
    for name in given:
        if name not in allowed:
            fail(name, "unknown", "This field is not accepted.")


def _audience(value):
    if not isinstance(value, str) or value not in AUDIENCES:
        fail("audience", "invalid", "Use customer, shop or driver.")
    return value


def _limit(value):
    if value is None:
        return DEFAULT_LIMIT
    if not value.isascii() or not value.isdigit() or len(value) > 2 or not 1 <= int(value) <= MAX_LIMIT:
        fail("limit", "invalid", f"Use a whole number from 1 to {MAX_LIMIT}.")
    return int(value)


def _encode(moment, pk):
    raw = json.dumps([moment.astimezone(utc.utc).isoformat(), pk], separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _decode(cursor):
    """The time and id of the last row of the page before. Both are data the client already holds; the filter
    on the account and audience applies to every page, so a forged cursor reaches nothing more."""
    bad = lambda: fail("cursor", "invalid_cursor", "That page position is not valid.")  # noqa: E731
    if not isinstance(cursor, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", cursor):
        bad()
    try:
        moment, pk = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        moment = datetime.fromisoformat(moment)
    except (binascii.Error, ValueError, TypeError, UnicodeDecodeError, RecursionError):
        bad()
    if moment.tzinfo is None or type(pk) is not int or not 1 <= pk <= MAX_ID:
        bad()
    return moment, pk


class Mine(APIView):
    permission_classes = [IsCustomer]
    throttle_scope = "notifications"


class ListView(Mine):
    """One audience, newest activity first: keyset on (`activity_at` or `created_at`, id), both descending."""

    def get(self, request):
        q = request.query_params
        _only(q, {"audience", "cursor", "limit"})
        side = _audience(q.get("audience", CUSTOMER))
        limit = _limit(q.get("limit"))
        rows = visible(request.user, side).annotate(active=Coalesce("activity_at", "created_at"))
        if "cursor" in q:
            moment, pk = _decode(q["cursor"])
            rows = rows.filter(Q(active__lt=moment) | Q(active=moment, pk__lt=pk))
        page = list(rows.order_by("-active", "-id")[: limit + 1])
        more, page = len(page) > limit, page[:limit]
        return Response({
            "results": serializers.items(page, request.user, side),
            "next": _encode(page[-1].active, page[-1].pk) if more else None,
        })  # fmt: skip


class SummaryView(Mine):
    def get(self, request):
        return Response(unread_counts(request.user))


class ReadOneView(Mine):
    """Marks one notice read. Ownership and visibility are judged before the kind, so another account's id, a
    hidden row and a missing one all answer the same 404."""

    def post(self, request, pk):
        if request.data:
            fail("non_field_errors", "unknown", "This request takes no body.")
        for side in AUDIENCES:
            row = visible(request.user, side).filter(pk=pk).first() if pk <= MAX_ID else None
            if row:
                break
        else:
            raise NotFound()
        if row.kind in MESSAGE_KINDS:
            raise MessageNotice()
        if not row.read_at:
            row.read_at = timezone.now()
            Notification.objects.filter(pk=row.pk, user=request.user, read_at=None).update(read_at=row.read_at)
        return Response(serializers.items([row], request.user, side)[0])


class ReadAllView(Mine):
    """Marks every notice of one audience read, message notices excepted. Answers the counts as they now are."""

    def post(self, request):
        data = request.data
        if not isinstance(data, dict):
            fail("non_field_errors", "invalid", "Send an object.")
        _only(data, {"audience"})
        if "audience" not in data:
            fail("audience", "required", "Say which audience.")
        markable(request.user, _audience(data["audience"])).update(read_at=timezone.now())
        return Response(unread_counts(request.user))
