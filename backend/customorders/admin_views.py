"""The Super Admin's read-only view of custom requests (Stage 9.6), and their statistics.

Only the Super Admin (`IsSuperAdmin`; an Admin holding every permission gets 403). Nothing here changes a
request or a quotation: an order made from one is cancelled, if ever, through the order administration.
Drafts are the Customer's private work and are neither listed nor counted. Answers carry the written
request, the quotation versions, the timeline and the linked order; never a reference picture (not even
its address), a storage path, the Customer's email or phone, or an idempotency key.
"""

import re

from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsSuperAdmin
from accounts.views import Pagination
from orders.administration import EXPIRE_AT_MOST, _day
from orders.services import fail

from . import services
from .models import CustomRequest
from .views import _rows, request_data

STATUSES = [s for s in CustomRequest.Status.values if s != "draft"]
NUMBER = re.compile(r"\s*(?:cr-?)?0*(\d{1,9})\s*", re.I)


def statistics():
    """One aggregate over submitted requests (drafts are private). `conversion_rate` is the share of
    decided requests (ordered, declined, withdrawn or expired) that became an order; requests still
    waiting or quoted are not in its denominator. Custom orders are already counted in the order
    statistics, so no value is added here."""
    c = CustomRequest.objects.exclude(status="draft").aggregate(
        submitted=Count("id"),
        awaiting_quotation=Count("id", filter=Q(status="submitted")),
        quoted=Count("id", filter=Q(status="quoted")),
        ordered=Count("id", filter=Q(status="ordered")),
        declined=Count("id", filter=Q(status="declined")),
        withdrawn=Count("id", filter=Q(status="withdrawn")),
        expired=Count("id", filter=Q(status="expired")),
    )
    c["decided"] = c["ordered"] + c["declined"] + c["withdrawn"] + c["expired"]
    c["conversion_rate"] = round(100 * c["ordered"] / c["decided"], 1) if c["decided"] else None
    return c


def admin_data(r, http):
    data = request_data(r, http, actions=[])
    data.update(images=[], can_edit=False, can_withdraw=False, customer_name=r.customer.full_name)  # no picture, no contact
    data["shop"]["id"] = r.shop_id
    return data


def _admin_rows():
    return _rows().select_related("customer").exclude(status="draft")


class AdminRequests(APIView):
    permission_classes = [IsSuperAdmin]


class AdminRequestListView(AdminRequests):
    def get(self, http):
        services.expire_overdue(limit=EXPIRE_AT_MOST)  # until the command is scheduled, whoever looks applies some
        q = http.query_params
        rows = _admin_rows()
        if q.get("status"):
            if q["status"] not in STATUSES:
                fail("status", "invalid", "Unknown filter.")
            rows = rows.filter(status=q["status"])
        if q.get("shop"):
            if not q["shop"].isdecimal() or len(q["shop"]) > 9:
                fail("shop", "invalid", "Use a shop id.")
            rows = rows.filter(shop_id=int(q["shop"]))
        if q.get("from"):
            rows = rows.filter(submitted_at__gte=_day(q["from"], "from"))
        if q.get("to"):
            rows = rows.filter(submitted_at__lt=_day(q["to"], "to", end=True))
        if q.get("search", "").strip():
            found = NUMBER.fullmatch(q["search"])
            rows = rows.filter(pk=int(found.group(1))) if found else rows.none()
        paginator = Pagination()
        page = paginator.paginate_queryset(rows, http, view=self)
        return paginator.get_paginated_response([admin_data(r, http) for r in page])


class AdminRequestView(AdminRequests):
    def get(self, http, pk):
        services.lapse(pk)
        return Response(admin_data(get_object_or_404(_admin_rows(), pk=pk), http))


class AdminStatisticsView(AdminRequests):
    def get(self, http):
        services.expire_overdue(limit=EXPIRE_AT_MOST)
        return Response(statistics())
