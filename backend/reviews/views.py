"""The review endpoints. Views only translate: input is taken by `inputs`, every rule is in `services`, output is
in `output`. Public reads show only public reviews of a public product; everything else belongs to the signed-in
Customer, and another account's review is a `404`."""

from django.utils import timezone
from rest_framework.exceptions import ErrorDetail, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsCustomer
from accounts.views import Pagination
from artisans.product_views import PublicView
from artisans.products import public_products
from artisans.shop import BAGHDAD

from . import inputs, output, ratings, services
from .models import Review

MESSAGES = {
    "review_changed": "This review changed. Reload it.",
    "review_hidden": "This review was hidden by moderators.",
    "review_withdrawn": "This review is withdrawn. Publish it again first.",
    "review_under_report": "This review cannot be published again while a report on it is open.",
    "review_exists": "You already reviewed this product.",
    "invalid_transition": "That is not possible now.",
    "edit_window_closed": "The time to edit this review has passed.",
    "edit_limit": "No edits are left in this period.",
}


class Mine(APIView):
    permission_classes = [IsCustomer]  # active, non-staff; Artisans and Drivers keep it
    parser_classes = [inputs.BoundedJSONParser]


class Write(Mine):
    throttle_scope = "reviews_write"

    def conflict(self, error):
        """A refusal that carries the author's current summary: only ever reached for their own review."""
        review = error.review
        return Response(
            {"error": {"code": error.code, "message": MESSAGES[error.code], "review": output.own_data(review, timezone.now())}}, status=409
        )

    def run(self, work, success=200):
        try:
            return Response(output.own_data(work(), timezone.now()), status=success)
        except services.ReviewConflict as error:
            return self.conflict(error)


class Read(Mine):
    throttle_scope = "reviews_read"


def _page(request, view, rows):
    paginator = Pagination()
    return paginator, paginator.paginate_queryset(rows, request, view=view)


class ProductReviewsView(PublicView):
    """The public reviews of a public product, newest first. Anything else is a `404`."""

    def get(self, request, pk):
        product = get_object_or_404(public_products(), pk=pk)
        rows = ratings.public_reviews().filter(product=product).order_by("-created_at", "-id")
        paginator, page = _page(request, self, rows)
        return paginator.get_paginated_response([output.public_data(r) for r in page])


class ReviewsView(Write):
    def post(self, request):
        data = inputs.take(request.data, {"product", "rating", "body"}, required=("product", "rating"))
        product = inputs.product_id(data["product"])
        rating = inputs.rating(data["rating"])
        body = inputs.body(data["body"]) if "body" in data else ""
        created = []

        def work():
            review, new = services.create(request.user, product, rating, body)
            created.append(new)
            return review

        response = self.run(work, 201)
        if response.status_code == 201 and not created[0]:
            response.status_code = 200
        return response


class PendingView(Read):
    def get(self, request):
        now = timezone.now()
        paginator, page = _page(request, self, services.pending(request.user, now).order_by("-delivered_at", "-id"))
        public = set(public_products().filter(pk__in=[i.product_id for i in page]).values_list("pk", flat=True))
        return paginator.get_paginated_response([
            {"product": i.product_id, "title": i.title, "order": i.order.number,
             "delivered_on": i.delivered_at.astimezone(BAGHDAD).date().isoformat(),
             "review_until": i.delivered_at + services.CREATION_WINDOW, "product_public": i.product_id in public}
            for i in page
        ])  # fmt: skip


STATES = {
    "published": {"withdrawn_at__isnull": True, "hidden_at__isnull": True},
    "withdrawn": {"withdrawn_at__isnull": False, "hidden_at__isnull": True},
    "hidden": {"hidden_at__isnull": False},
}


class MineView(Read):
    def get(self, request):
        state = request.query_params.get("state", "")
        if state and state not in STATES:
            raise ValidationError({"state": [ErrorDetail("Use published, withdrawn or hidden.", code="invalid")]})
        rows = Review.objects.filter(customer=request.user, **STATES.get(state, {})).select_related("product").order_by("-id")
        paginator, page = _page(request, self, rows)
        return paginator.get_paginated_response(output.own_rows(page, timezone.now()))


class ReviewView(Write):
    def patch(self, request, ref):
        data = inputs.take(request.data, {"rating", "body", "expected_version"}, required=("expected_version",))
        if "rating" not in data and "body" not in data:
            raise ValidationError({"non_field_errors": [ErrorDetail("Send a rating or a text to change.", code="required")]})
        version = inputs.version(data["expected_version"])
        rating = inputs.rating(data["rating"]) if "rating" in data else None
        body = inputs.body(data["body"]) if "body" in data else None
        return self.run(lambda: services.edit(request.user, ref, version, rating, body))


class StepView(Write):
    step = None  # "withdraw" or "republish"

    def post(self, request, ref):
        data = inputs.take(request.data, {"expected_version"}, required=("expected_version",))
        version = inputs.version(data["expected_version"])
        return self.run(lambda: getattr(services, self.step)(request.user, ref, version))
