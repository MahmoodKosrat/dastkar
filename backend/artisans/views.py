import mimetypes

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdmin, IsCustomer
from accounts.views import Pagination
from dastkar.parsers import BoundedMultiPartParser
from dastkar.images import clean_image, reject
from dastkar.params import whole
from dastkar.throttling import PictureUploads

from . import serializers as s, services
from .models import (
    Application, ApplicationSpecialty, BusinessProfile, Notification, PortfolioImage, SpecialtyRequest,
)
from .notices import driver_q, message_q, moderation_q

MANAGE = "accounts.manage_artisans"
LOGO, COVER = "logo", "cover"


class CanReviewArtisans(IsAdmin):
    """Super Admin always; an Admin only with manage_artisans."""

    def allows(self, user):
        return user.is_staff and user.has_perm(MANAGE)


def _mine(request, pk=None):
    """The caller's own open application (404 when there is none)."""
    app = (
        Application.objects.filter(user=request.user, pk=pk)
        if pk
        else Application.objects.filter(user=request.user, status__in=Application.OPEN)
    ).first()
    if app is None:
        raise NotFound()
    return app


def _data(request, app):
    return s.application_data(app, request)


# --- Applicant -----------------------------------------------------------------------


class MeView(APIView):
    permission_classes = [IsCustomer]

    def get(self, request):
        user = request.user
        profile = BusinessProfile.objects.filter(user=user).select_related("user").first()
        app = (
            Application.objects.filter(user=user, status__in=Application.OPEN).first()
            or Application.objects.filter(user=user).first()
        )
        return Response(
            {
                "profile": s.profile_data(profile) if profile else None,
                "application": _data(request, app) if app else None,
                "can_apply": profile is None
                and not Application.objects.filter(user=user, status__in=Application.OPEN).exists(),
                **_unread(user),
                "terms": s.TERMS,
            }
        )


class ApplicationView(APIView):
    permission_classes = [IsCustomer]

    def get(self, request):
        return Response(_data(request, _mine(request)))

    def post(self, request):
        data = s.StartSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        app, created = services.start_application(request.user, data.validated_data.get("copy_from"))
        return Response(_data(request, app), status=201 if created else 200)

    def patch(self, request):
        data = s.DraftSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        app = services.save_draft(_mine(request).pk, request.user, data.validated_data)
        return Response(_data(request, app))


class ApplicationListView(APIView):
    """The caller's own earlier applications (rejected and withdrawn ones stay here)."""

    permission_classes = [IsCustomer]

    def get(self, request):
        rows = Application.objects.filter(user=request.user).exclude(status="draft")
        return Response(
            [
                {"id": a.pk, "status": a.status, "business_name": a.business_name,
                 "submitted_at": a.submitted_at, "decided_at": a.decided_at,
                 "applicant_message": a.applicant_message}
                for a in rows
            ]
        )  # fmt: skip


class ApplicationDetailView(APIView):
    permission_classes = [IsCustomer]

    def get(self, request, pk):
        return Response(_data(request, _mine(request, pk)))


class ActionView(APIView):
    permission_classes = [IsCustomer]
    action = None

    def post(self, request):
        app = getattr(services, self.action)(_mine(request).pk, request.user)
        return Response(_data(request, app))


def _editable_application(request, lock=True):
    """The caller's open application, row-locked (call inside a transaction): a
    submit, withdrawal or decision running at the same time is waited for, so the
    status is re-checked on the current row and a stale copy is never saved.
    Without the lock it only refuses early, before a picture is decoded."""
    rows = Application.objects.select_for_update() if lock else Application.objects
    app = rows.filter(user=request.user, status__in=Application.OPEN).first()
    if app is None:
        raise NotFound()
    if app.status not in Application.EDITABLE:
        services.fail("non_field_errors", "not_editable", "This application cannot be changed now.")
    return app


def _upload(request):
    upload = request.FILES.get("image")
    if upload is None:
        reject("required", "Send an image.")
    return clean_image(upload)


def _drop_later(file):
    if file:
        name, storage = file.name, file.storage
        transaction.on_commit(lambda: storage.delete(name))


def _portfolio_room(app):
    if app.portfolio.count() >= settings.ARTISAN_PORTFOLIO_MAX_IMAGES:
        reject("too_many_images", "The portfolio is full.")


class SingleImageView(PictureUploads, APIView):
    """The business logo or cover of the open application."""

    permission_classes = [IsCustomer]
    parser_classes = [BoundedMultiPartParser]
    kind = LOGO

    @transaction.atomic
    def put(self, request):
        _editable_application(request, lock=False)  # refused before it is decoded
        content = _upload(request)  # cleaned before the lock; a bad file stores nothing
        app = _editable_application(request)
        _drop_later(getattr(app, self.kind))
        getattr(app, self.kind).save(content.name, content, save=False)
        app.save(update_fields=[self.kind, "updated_at"])  # never the whole row: the status is not ours
        return Response(_data(request, app))

    @transaction.atomic
    def delete(self, request):
        app = _editable_application(request)
        _drop_later(getattr(app, self.kind))
        setattr(app, self.kind, "")
        app.save(update_fields=[self.kind, "updated_at"])
        return Response(_data(request, app))


class PortfolioView(PictureUploads, APIView):
    permission_classes = [IsCustomer]
    parser_classes = [BoundedMultiPartParser]

    @transaction.atomic
    def post(self, request):
        _portfolio_room(_editable_application(request, lock=False))  # refused before it is decoded
        content = _upload(request)
        app = _editable_application(request)
        _portfolio_room(app)
        item = PortfolioImage(application=app)
        item.image.save(content.name, content, save=False)
        try:
            item.save()
        except Exception:
            item.image.storage.delete(item.image.name)  # no file without a row
            raise
        return Response(_data(request, app), status=201)


class PortfolioItemView(APIView):
    permission_classes = [IsCustomer]

    def patch(self, request, pk):
        data = s.PortfolioToggleSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        # The owner may change visibility at any time, even after a decision.
        item = get_object_or_404(PortfolioImage, pk=pk, application__user=request.user)
        app = item.application
        item.is_public = data.validated_data["is_public"]
        item.save(update_fields=["is_public"])
        return Response(_data(request, app))

    @transaction.atomic
    def delete(self, request, pk):
        app = _editable_application(request)
        item = get_object_or_404(PortfolioImage, pk=pk, application=app)
        _drop_later(item.image)
        item.delete()
        return Response(_data(request, app))


class ImageFileView(APIView):
    """Streams a private picture to its owner or to a reviewer. Never cached."""

    permission_classes = [IsAuthenticated]

    def get(self, request, pk, kind, item=None):
        if kind not in ("logo", "cover", "portfolio"):
            raise NotFound()
        app = get_object_or_404(Application, pk=pk)
        user = request.user
        reviewer = user.is_active and user.is_staff and user.has_perm(MANAGE)
        owner = app.user_id == user.pk and user.is_active and not user.is_staff
        if not (owner or (reviewer and app.submitted_at is not None)):
            raise NotFound()  # no hint that the picture exists
        if kind == "portfolio":
            field = get_object_or_404(PortfolioImage, pk=item, application=app).image
        else:
            field = getattr(app, kind)
        if not field:
            raise NotFound()
        response = FileResponse(field.open("rb"), content_type=mimetypes.guess_type(field.name)[0] or "image/jpeg")
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class SpecialtiesView(APIView):
    permission_classes = [IsCustomer]

    def get(self, request):
        profile = get_object_or_404(BusinessProfile, user=request.user)
        return Response(s.profile_data(profile))


class SpecialtyRequestsView(APIView):
    permission_classes = [IsCustomer]

    def get(self, request):
        profile = get_object_or_404(BusinessProfile, user=request.user)
        rows = profile.requests.select_related("subcategory__category")
        return Response([s.request_data(r) for r in rows])

    def post(self, request):
        data = s.SpecialtyIdsSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        made = services.request_specialties(request.user, data.validated_data["subcategories"])
        return Response([s.request_data(r) for r in made], status=201)


SCOPES = {
    "orders": Q(kind__startswith="order_"), "shop_orders": Q(kind__startswith="shop_order_"),
    "custom": Q(kind__startswith="custom_"),  # the Customer's custom requests
    "shop_custom": Q(kind__startswith="shop_custom_"),  # custom requests to the shop owner's shop
}  # fmt: skip


def _scoped(user, scope):
    """`scope` is orders (the Customer's), shop_orders (the shop owner's), custom (the Customer's custom
    requests), shop_custom (those the shop received) or, by default, everything else but messages and the
    Driver's delivery notices (their own audience in the notification centre):
    application and specialty decisions, selling restriction and restoration, product removal and restoration.
    Review moderation and report notices (Phase 12.4) are the Customer audience and are in none of these scopes."""
    rows = Notification.objects.filter(user=user)
    if scope not in SCOPES:  # the default scope: decisions and moderation, never another app's kinds
        return rows.exclude(SCOPES["orders"] | SCOPES["shop_orders"] | SCOPES["custom"] | SCOPES["shop_custom"] | message_q() | driver_q() | moderation_q())
    return rows.filter(SCOPES[scope])


def _unread(user):
    return {
        "unread_notifications": _scoped(user, "").filter(read_at=None).count(),
        "unread_order_notices": _scoped(user, "orders").filter(read_at=None).count(),
        "unread_shop_order_notices": _scoped(user, "shop_orders").filter(read_at=None).count(),
        "unread_custom_notices": _scoped(user, "custom").filter(read_at=None).count(),
        "unread_shop_custom_notices": _scoped(user, "shop_custom").filter(read_at=None).count(),
    }


class NotificationsView(APIView):
    permission_classes = [IsCustomer]

    def get(self, request):
        rows = _scoped(request.user, request.query_params.get("scope", ""))[:50]
        return Response(
            [{"id": n.pk, "kind": n.kind, "message": n.message, "created_at": n.created_at, "read": bool(n.read_at)} for n in rows]
        )

    def post(self, request):
        _scoped(request.user, request.query_params.get("scope", "")).filter(read_at=None).update(read_at=timezone.now())
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- Reviewers -----------------------------------------------------------------------

# Reviewers see only what was once submitted: a draft withdrawn unsent stays private.
SUBMITTED = Q(submitted_at__isnull=False)


def _app_queryset():
    return Application.objects.select_related("user", "reviewed_by").prefetch_related(
        "specialties__subcategory__category", "portfolio", "history__actor"
    )


class AdminSummaryView(APIView):
    permission_classes = [CanReviewArtisans]

    def get(self, request):
        c = Application.objects.filter(SUBMITTED).aggregate(
            total=Count("id"),
            pending=Count("id", filter=Q(status="pending")),
            approved=Count("id", filter=Q(status="approved")),
            rejected=Count("id", filter=Q(status="rejected")),
            changes_requested=Count("id", filter=Q(status="changes_requested")),
        )
        c["pending_specialty_requests"] = SpecialtyRequest.objects.filter(status="pending").count()
        return Response(c)


class AdminApplicationListView(APIView):
    permission_classes = [CanReviewArtisans]

    def get(self, request):
        q = request.query_params
        rows = Application.objects.filter(SUBMITTED).select_related("user")
        if q.get("status"):
            rows = rows.filter(status=q["status"])
        if q.get("search"):
            term = q["search"].strip()
            rows = rows.filter(
                Q(business_name__icontains=term) | Q(user__full_name__icontains=term) | Q(user__email__icontains=term)
            )
        for param, lookup in (("category", "specialties__subcategory__category_id"), ("subcategory", "specialties__subcategory_id")):
            if q.get(param, "").isdecimal():
                rows = rows.filter(**{lookup: whole(q[param], param)})
        order = "submitted_at" if q.get("ordering") == "submitted_at" else "-submitted_at"
        rows = rows.distinct().order_by(order, "-id")
        paginator = Pagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        items = [
            {
                "id": a.pk, "status": a.status, "business_name": a.business_name,
                "applicant": {"full_name": a.user.full_name, "email": a.user.email},
                "submitted_at": a.submitted_at, "decided_at": a.decided_at,
            }
            for a in page
        ]  # fmt: skip
        return paginator.get_paginated_response(items)


class AdminApplicationView(APIView):
    permission_classes = [CanReviewArtisans]

    def get(self, request, pk):
        app = get_object_or_404(_app_queryset().filter(SUBMITTED), pk=pk)
        return Response(s.application_data(app, request, reviewer=True))


class AdminActionView(APIView):
    permission_classes = [CanReviewArtisans]
    action = None

    def post(self, request, pk):
        if self.action == "approve":
            data = s.ApproveSerializer(data=request.data)
            data.is_valid(raise_exception=True)
            v = data.validated_data
            services.approve(request.user, pk, v["specialties"], v["message"], v["note"])
        elif self.action == "note":
            data = s.NoteSerializer(data=request.data)
            data.is_valid(raise_exception=True)
            services.add_note(request.user, pk, data.validated_data["note"])
        else:
            data = s.ReviewSerializer(data=request.data)
            data.is_valid(raise_exception=True)
            v = data.validated_data
            getattr(services, self.action)(request.user, pk, v["message"], v["note"])
        app = get_object_or_404(_app_queryset(), pk=pk)
        return Response(s.application_data(app, request, reviewer=True))


class AdminRequestListView(APIView):
    permission_classes = [CanReviewArtisans]

    def get(self, request):
        rows = SpecialtyRequest.objects.select_related("profile__user", "subcategory__category")
        if request.query_params.get("status"):
            rows = rows.filter(status=request.query_params["status"])
        paginator = Pagination()
        page = paginator.paginate_queryset(rows.order_by("-id"), request, view=self)
        return paginator.get_paginated_response([s.request_data(r, reviewer=True) for r in page])


class AdminRequestActionView(APIView):
    permission_classes = [CanReviewArtisans]
    approve = True

    def post(self, request, pk):
        data = s.ReviewSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        req = services.decide_request(request.user, pk, self.approve, v["message"], v["note"])
        return Response(s.request_data(req, reviewer=True))


class AdminRestrictionView(APIView):
    permission_classes = [CanReviewArtisans]

    def _profile(self, pk):
        from . import shop  # late: shop imports this module's serializers

        profile = get_object_or_404(BusinessProfile.objects.select_related("user"), pk=pk)
        return {
            **s.restriction_data(profile),
            "availability": shop.shop_state(profile),
            "publicly_visible": shop.public_profiles().filter(pk=pk).exists(),
        }

    def get(self, request, pk):
        return Response(self._profile(pk))

    def post(self, request, pk):
        data = s.RestrictionSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.set_restriction(request.user, pk, data.validated_data["reason"])
        return Response(self._profile(pk))

    def delete(self, request, pk):
        services.set_restriction(request.user, pk, "")
        return Response(self._profile(pk))
