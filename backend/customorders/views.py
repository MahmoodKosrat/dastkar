"""The Customer's custom requests (Stage 9.3). Everything belongs to the signed-in account (`IsCustomer`;
staff are refused); another account's request or picture is a 404. The rules live in `services.py` and
`images.py`; these views only translate, so nothing here decides a permission, a limit or a state."""

import mimetypes

from django.db.models import Prefetch
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsCustomer
from accounts.views import Pagination
from artisans.shop import public_profiles
from dastkar.parsers import BoundedMultiPartParser
from dastkar.images import reject
from dastkar.throttling import PictureMinuteThrottle, PictureUploads, ScopedRateThrottle
from orders import checkout
from orders.administration import EXPIRE_AT_MOST
from orders.models import Order
from orders.services import fail

from . import images, services
from .models import CustomEvent, CustomRequest

STATES = {"open": ["draft", "submitted", "quoted"], "closed": list(CustomRequest.TERMINAL)}


def _names(sub):
    return {"en": sub.name_en, "ckb": sub.name_ckb, "ar": sub.name_ar}


def _by(request, actor_id):
    """Who acted, compared by id (flags change over time)."""
    if actor_id is None:
        return "system"
    if actor_id == request.customer_id:
        return "customer"
    return "shop" if actor_id == request.shop.user_id else "admin"


def customer_actions(r):
    return ["accept_quote", "decline_quote"] if r.status == "quoted" else []


def _order(r):
    """The order made from an accepted quotation (from the prefetched quotations: no query)."""
    made = next((q.order_id for q in r.quotes.all() if q.order_id), None)
    return {"id": made, "number": Order(pk=made).number} if made else None


def request_data(r, http, actions=None):
    """For the Customer who owns it (and, with the shop's `actions`, for the shop: nothing here names
    or reaches the Customer). Lists prefetch images, quotes and events; then this queries nothing.
    Picture URLs are API paths that need the owner's token, never storage paths."""
    base = f"/api/custom/requests/{r.pk}/images/"
    revision = {q.pk: q.revision for q in r.quotes.all()}
    return {
        "id": r.pk, "number": r.number, "status": r.status,
        "shop": {"slug": r.shop.slug, "business_name": r.shop.business_name},
        "subcategory": {"id": r.subcategory_id, "names": _names(r.subcategory)},
        "product": {"id": r.product_id, "title": r.product.title} if r.product_id else None,
        "title": r.title, "description": r.description, "quantity": r.quantity, "budget_iqd": r.budget_iqd,
        "preferred_date": r.preferred_date, "instructions": r.instructions,
        "created_at": r.created_at, "submitted_at": r.submitted_at, "expires_at": r.expires_at,
        "decided_at": r.decided_at, "decline_reason": r.decline_reason,
        "can_edit": r.status == "draft", "can_withdraw": r.status in CustomRequest.OPEN,
        "actions": customer_actions(r) if actions is None else actions, "order": _order(r),
        "images": [{"id": i.pk, "position": i.position, "url": http.build_absolute_uri(f"{base}{i.pk}/")} for i in r.images.all()],
        "quotes": [
            {"id": q.pk, "revision": q.revision, "status": q.status, "unit_price_iqd": q.unit_price_iqd, "quantity": q.quantity,
             "total_iqd": q.total_iqd, "completion_days": q.completion_days, "terms": q.terms, "valid_until": q.valid_until,
             "created_at": q.created_at, "decided_at": q.decided_at}
            for q in sorted(r.quotes.all(), key=lambda q: -q.revision)
        ],
        "timeline": [
            {"at": e.created_at, "subject": e.subject, "from_status": e.from_status, "status": e.to_status,
             "revision": revision.get(e.quote_id), "note": e.note, "by": _by(r, e.actor_id)}
            for e in r.events.all()
        ],
    }  # fmt: skip


def _rows():
    return CustomRequest.objects.select_related("shop", "subcategory", "product").prefetch_related(
        "images", "quotes", Prefetch("events", queryset=CustomEvent.objects.order_by("id"))
    )


def _shop_id(data):
    """The app knows a shop by its public slug; only a shop guests can see is found."""
    data = dict(data)
    if "shop" in data:
        slug = data["shop"]
        found = public_profiles().filter(slug=slug).values_list("pk", flat=True).first() if isinstance(slug, str) else None
        if found is None:
            fail("shop", "unknown", "This shop does not exist.")
        data["shop"] = found
    return data


class Mine(APIView):
    permission_classes = [IsCustomer]

    def one(self, http, pk):
        services.lapse(pk)  # a due deadline first, in its own transaction
        return Response(request_data(get_object_or_404(_rows(), pk=pk, customer=http.user), http))


class RequestListView(Mine):
    def get(self, http):
        state = http.query_params.get("state", "open")
        if state not in STATES:
            fail("state", "invalid", "Use open or closed.")
        services.expire_overdue(customer=http.user, limit=EXPIRE_AT_MOST)  # bounded per request
        rows = _rows().filter(customer=http.user, status__in=STATES[state])  # newest first
        paginator = Pagination()
        page = paginator.paginate_queryset(rows, http, view=self)
        return paginator.get_paginated_response([request_data(r, http) for r in page])

    def post(self, http):
        made = services.create_draft(http.user, _shop_id(http.data))
        return Response(self.one(http, made.pk).data, status=201)


class RequestView(Mine):
    def get(self, http, pk):
        return self.one(http, pk)

    def patch(self, http, pk):
        services.update_draft(http.user, pk, _shop_id(http.data))
        return self.one(http, pk)

    def delete(self, http, pk):
        services.delete_draft(http.user, pk)
        return Response(status=204)


class SubmitView(Mine):
    def post(self, http, pk):
        if http.data:
            fail(sorted(http.data)[0], "unknown_field", "This field is not accepted.")
        services.submit(http.user, pk)
        return self.one(http, pk)


class WithdrawView(Mine):
    def post(self, http, pk):
        if http.data:
            fail(sorted(http.data)[0], "unknown_field", "This field is not accepted.")
        services.withdraw(http.user, pk)
        return self.one(http, pk)


def _only(data, allowed):
    unknown = set(data) - set(allowed)
    if unknown:
        fail(sorted(unknown)[0], "unknown_field", "This field is not accepted.")


class DeclineQuoteView(Mine):
    """The Customer turns down the quotation on offer, with an optional note the shop reads."""

    def post(self, http, pk, quote_id):
        _only(http.data, ["note"])
        services.decline_quote(http.user, pk, quote_id, http.data.get("note", ""))
        return self.one(http, pk)


class AcceptPreviewView(Mine):
    """What accepting this quotation would make now: `{fulfillment, address?, payment_method}`. Reads only."""

    def post(self, http, pk, quote_id):
        return Response(services.accept_preview(http.user, pk, quote_id, http.data))


class AcceptView(Mine):
    """Accepts with what the Customer reviewed; `201` with the order, `200` with the first order on a repeat."""

    def post(self, http, pk, quote_id):
        order, created = services.accept_quote(http.user, pk, quote_id, http.data)
        return Response(checkout.order_data(order), status=201 if created else 200)


class ImageUploadView(PictureUploads, Mine):
    throttle_classes = [PictureMinuteThrottle, ScopedRateThrottle]  # the minute of every upload, its own hour
    throttle_scope = "custom_images"  # per account
    parser_classes = [BoundedMultiPartParser]

    def post(self, http, pk):
        upload = http.FILES.get("image")
        if upload is None:
            reject("required", "Send an image.")
        images.add_image(http.user, pk, upload)
        return Response(self.one(http, pk).data, status=201)


class ImageView(Mine):
    def get(self, http, pk, image_id):
        file = images.open_image(http.user, pk, image_id)
        if not file:
            raise NotFound()
        response = FileResponse(file.open("rb"), content_type=mimetypes.guess_type(file.name)[0] or "image/jpeg")
        response["Cache-Control"] = "private, no-store"  # access is decided on every request
        response["X-Content-Type-Options"] = "nosniff"
        return response

    def delete(self, http, pk, image_id):
        images.delete_image(http.user, pk, image_id)
        return self.one(http, pk)
