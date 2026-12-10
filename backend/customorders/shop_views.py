"""The shop's side of custom requests (Stage 9.4): the signed-in Artisan's own shop only; another shop's
request, a draft or a picture of either is a 404. Rules live in `services.py`; the `actions` each answer
lists are what the server would accept now, so the app shows nothing else."""

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsApprovedArtisan
from accounts.views import Pagination
from artisans.eligibility import publishing_eligibility
from artisans.shop import my_profile
from orders.administration import EXPIRE_AT_MOST
from orders.services import fail

from . import services
from .models import DEFAULT_VALIDITY_DAYS, MAX_COMPLETION_DAYS, MAX_QUOTE_VERSIONS, MAX_VALIDITY_DAYS, CustomRequest
from .views import _only, _rows, request_data

STATES = {"new": ["submitted"], "quoted": ["quoted"], "closed": list(CustomRequest.TERMINAL)}
RULES = {
    "max_versions": MAX_QUOTE_VERSIONS, "max_completion_days": MAX_COMPLETION_DAYS,
    "default_valid_days": DEFAULT_VALIDITY_DAYS, "max_valid_days": MAX_VALIDITY_DAYS,
}  # fmt: skip


def _actions(r, can_sell):
    """What the shop may do now; the services check all of it again."""
    if r.status not in CustomRequest.OPEN:
        return []
    versions = len(r.quotes.all())
    quote = can_sell and versions < MAX_QUOTE_VERSIONS and r.expires_at - timezone.now() >= services.TOO_SHORT
    return [*(["quote"] if quote else []), *(["withdraw_quote"] if r.status == "quoted" else []), "decline"]


class ShopRequests(APIView):
    permission_classes = [IsApprovedArtisan]

    def shop(self, http):
        profile = my_profile(http.user)
        services.expire_overdue(shop=profile, limit=EXPIRE_AT_MOST)  # bounded per request
        return profile

    def data(self, http, r, profile, eligible):
        """`eligible` caches publishing eligibility per subcategory, so a page asks once per subcategory."""
        if r.subcategory_id not in eligible:
            eligible[r.subcategory_id] = profile.user.is_active and publishing_eligibility(profile.user, r.subcategory).eligible
        versions = len(r.quotes.all())
        return {
            **request_data(r, http, _actions(r, eligible[r.subcategory_id])),
            "expected_revision": versions, "versions_left": MAX_QUOTE_VERSIONS - versions, "rules": RULES,
        }  # fmt: skip

    def one(self, http, pk, profile=None):
        profile = profile or my_profile(http.user)
        services.lapse(pk)
        r = get_object_or_404(_rows().exclude(status="draft"), pk=pk, shop=profile)
        return Response(self.data(http, r, profile, {}))


class ShopRequestListView(ShopRequests):
    def get(self, http):
        state = http.query_params.get("state", "new")
        if state not in STATES:
            fail("state", "invalid", "Use new, quoted or closed.")
        profile = self.shop(http)
        rows = _rows().filter(shop=profile, status__in=STATES[state])  # newest first
        paginator = Pagination()
        page = paginator.paginate_queryset(rows, http, view=self)
        eligible = {}
        return paginator.get_paginated_response([self.data(http, r, profile, eligible) for r in page])


class ShopRequestView(ShopRequests):
    def get(self, http, pk):
        return self.one(http, pk)


class QuoteView(ShopRequests):
    """A new quotation version. `expected_revision` is the newest version the Artisan has seen."""

    def post(self, http, pk):
        _only(http.data, [*services.QUOTE_FIELDS, "expected_revision"])
        data = {k: v for k, v in http.data.items() if k != "expected_revision"}
        services.offer_quote(http.user, pk, data, http.data.get("expected_revision"))
        return self.one(http, pk)


class WithdrawQuoteView(ShopRequests):
    def post(self, http, pk, quote_id):
        _only(http.data, [])
        services.withdraw_quote(http.user, pk, quote_id)
        return self.one(http, pk)


class DeclineView(ShopRequests):
    def post(self, http, pk):
        _only(http.data, ["reason"])
        services.decline_request(http.user, pk, http.data.get("reason", ""))
        return self.one(http, pk)
