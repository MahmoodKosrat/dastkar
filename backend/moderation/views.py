"""The report and moderation endpoints. Views only translate: input is taken by `inputs`, every rule is in `reports`,
`resolution` and `reviewmod`, output is in `output`. The reporter's three endpoints are for an active, non-staff
account and touch only its own reports (another account's report is a `404`); everything under `admin/` is the Super
Admin's alone (`IsSuperAdmin`: no delegated permission and no other staff account reaches it)."""

from django.db.models import Case, Count, F, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Coalesce
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsCustomer, IsSuperAdmin
from accounts.views import Pagination
from reviews.models import Review
from reviews.views import STATES

from . import evidence, inputs, output, reports, resolution, reviewmod
from .models import COARSE_FILTER, OPEN, Report, TARGETS

MESSAGES = {
    "idempotency_conflict": "This request key was used for a different report.",
    "already_reported": "You already have an open report on this.",
    "report_cooldown": "You reported this recently. You can report it again later.",
    "report_limit": "You have filed too many reports today.",
    "report_closed": "This report is already closed.",
    "evidence_invalid": "That audit entry does not show this action on the reported item now.",
    "review_changed": "This review changed. Reload it.",
    "invalid_transition": "That is not possible now.",
}


def _page(request, view, rows):
    inputs.pagination(request.query_params)
    paginator = Pagination()
    return paginator, paginator.paginate_queryset(rows, request, view=view)


def _refusal(code, **extra):
    return Response({"error": {"code": code, "message": MESSAGES[code], **extra}}, status=409)


# --- The reporter ---------------------------------------------------------------------------------------------------


class Mine(APIView):
    permission_classes = [IsCustomer]  # active, non-staff; Artisans and Drivers keep it
    parser_classes = [inputs.BoundedJSONParser]


class ReportsView(Mine):
    throttle_scope = "reports_write"

    def post(self, request):
        key = inputs.key(request.headers.get("Idempotency-Key", ""))
        data = inputs.report(request.data)
        try:
            report, created = reports.create(request.user, key, data)
        except reports.Refused as refused:
            return _refusal(refused.code, **({"report": output.mine(refused.report)} if refused.report else {}))
        return Response(output.mine(report), status=201 if created else 200)


class MineView(Mine):
    throttle_scope = "reports_read"

    def get(self, request):
        status = inputs.choice(request.query_params, "status", tuple(COARSE_FILTER))
        rows = Report.objects.filter(reporter=request.user, **({"status__in": COARSE_FILTER[status]} if status else {}))
        paginator, page = _page(request, self, rows.order_by("-created_at", "-id"))
        return paginator.get_paginated_response([output.mine(r) for r in page])


class WithdrawView(Mine):
    throttle_scope = "reports_write"

    def post(self, request, ref):
        inputs.take(request.data, set())
        try:
            report, _ = reports.withdraw(request.user, ref)
        except reports.Refused as refused:
            return _refusal(refused.code)
        return Response(output.mine(report))


# --- The Super Admin ------------------------------------------------------------------------------------------------


class Admin(APIView):
    permission_classes = [IsSuperAdmin]
    parser_classes = [inputs.BoundedJSONParser]


def _detail(pk):
    report = (
        Report.objects.select_related("reporter", "resolver", "evidence", "product", "shop", "review__product", "review__customer")
        .filter(pk=pk)
        .first()
    )
    if report is None:
        raise NotFound()
    field = f"{report.target_type}_id"  # the three target types are named like their foreign keys
    others = Report.objects.filter(status=OPEN, **{field: getattr(report, field)}).exclude(pk=report.pk).count()
    return output.admin_detail(report, others)


class ReportListView(Admin):
    """The queue: open reports first, oldest first; then the closed ones, the latest closure first."""

    def get(self, request):
        q = request.query_params
        status = inputs.choice(q, "status", inputs.STATUS_FILTERS)
        kind = inputs.choice(q, "target_type", TARGETS)
        rows = Report.objects.select_related("reporter")
        if status:
            rows = rows.filter(status=status)
        if kind:
            rows = rows.filter(**{f"{kind}__isnull": False})
        rows = rows.annotate(
            rank=Case(When(status=OPEN, then=Value(0)), default=Value(1)),
            open_since=Case(When(status=OPEN, then=F("created_at"))),
        ).order_by("rank", F("open_since").asc(nulls_last=True), F("closed_at").desc(nulls_last=True), "-id")
        paginator, page = _page(request, self, rows)
        return paginator.get_paginated_response([output.admin_row(r) for r in page])


class ReportView(Admin):
    def get(self, request, pk):
        return Response(_detail(pk))


class EvidenceView(Admin):
    """The audit entries that would show an action on this report's target now. Advisory: resolving checks again."""

    def get(self, request, pk):
        report = Report.objects.filter(pk=pk).first()
        if report is None:
            raise NotFound()
        return Response({"results": [output.evidence_item(action, entry) for action, entry in evidence.candidates(report)]})


class ResolveView(Admin):
    def post(self, request, pk):
        data = inputs.resolution(request.data)
        try:
            resolution.resolve(request.user, pk, data)
        except resolution.Refusal as refusal:
            extra = {"report": _detail(pk)}
            if refusal.review is not None:
                extra["review"] = _review(refusal.review.pk)
            return _refusal(refusal.code, **extra)
        return Response(_detail(pk))


# --- Review moderation ------------------------------------------------------------------------------------------------


def _open_reports():
    return Coalesce(
        Subquery(Report.objects.filter(review=OuterRef("pk"), status=OPEN).order_by().values("review").annotate(c=Count("pk")).values("c")), 0
    )


def _reviews():
    return Review.objects.select_related("product", "customer", "hidden_by").annotate(open_reports=_open_reports())


def _review(pk):
    review = _reviews().filter(pk=pk).first()
    if review is None:
        raise NotFound()
    return output.admin_review(review, review.open_reports)


class ReviewListView(Admin):
    def get(self, request):
        q = request.query_params
        state = inputs.choice(q, "state", tuple(STATES))
        product = inputs.number(q, "product")
        text = inputs.search(q)
        rows = _reviews()
        if state:
            rows = rows.filter(**STATES[state])
        if product:
            rows = rows.filter(product_id=product)
        if text:
            rows = rows.filter(
                Q(body__icontains=text) | Q(product__title__icontains=text) | Q(customer__full_name__icontains=text) | Q(ref=text.lower())
            )
        paginator, page = _page(request, self, rows.order_by("-id"))
        return paginator.get_paginated_response([output.admin_review(r, r.open_reports) for r in page])


class ReviewView(Admin):
    def get(self, request, pk):
        return Response(_review(pk))


class HideView(Admin):
    def post(self, request, pk):
        data = inputs.take(request.data, {"expected_version", "reason"}, required=("expected_version", "reason"))
        version, reason = inputs.version(data["expected_version"]), inputs.moderation_reason(data["reason"])
        try:
            reviewmod.hide(request.user, pk, version, reason)
        except reviewmod.ReviewConflict as conflict:
            return _refusal(conflict.code, review=_review(pk))
        return Response(_review(pk))


class RestoreView(Admin):
    def post(self, request, pk):
        data = inputs.take(request.data, {"expected_version"}, required=("expected_version",))
        version = inputs.version(data["expected_version"])
        try:
            reviewmod.restore(request.user, pk, version)
        except reviewmod.ReviewConflict as conflict:
            return _refusal(conflict.code, review=_review(pk))
        return Response(_review(pk))
