"""Product API: the Artisan's management endpoints, the public ones and the Super Admin's."""

import mimetypes

from django.db.models import Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsCustomer, IsSuperAdmin
from accounts.serializers import StrictSerializer
from accounts.views import Pagination
from catalog import attributes as attrs
from catalog.models import LANGUAGES
from dastkar.parsers import BoundedMultiPartParser
from dastkar.images import clean_image, reject
from dastkar.params import whole
from dastkar.throttling import PictureUploads
from reviews import ratings

from . import products as svc
from .eligibility import publishing_eligibility
from .models import Product, ProductImage
from .shop import my_profile, public_profiles

DETAIL = ("subcategory__category", "profile")


def _full(p):
    return Product.objects.select_related(*DETAIL).prefetch_related("images", "values__options").get(pk=p.pk)


def _upload(request):
    upload = request.FILES.get("image")
    if upload is None:
        reject("required", "Send an image.")
    return clean_image(upload)  # before any lock: a bad file stores nothing


def _stream(file):
    if not file:
        raise NotFound()
    response = FileResponse(file.open("rb"), content_type=mimetypes.guess_type(file.name)[0] or "image/jpeg")
    response["Cache-Control"] = "private, no-store"  # access is decided on every request
    response["X-Content-Type-Options"] = "nosniff"
    return response


# --- The Artisan ------------------------------------------------------------------------------------


class MineView(APIView):
    permission_classes = [IsCustomer]


class ProductListView(MineView):
    def get(self, request):
        profile = my_profile(request.user)
        rows = (
            Product.objects.filter(profile=profile).select_related(*DETAIL).prefetch_related("images", "values")
        )
        if request.query_params.get("status") in Product.Status.values:
            rows = rows.filter(status=request.query_params["status"])
        paginator = Pagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        visible = set(svc.public_products().filter(pk__in=[p.pk for p in page]).values_list("pk", flat=True))
        return paginator.get_paginated_response(
            [
                svc.owner_list_item(
                    p, request, visible, svc.listing_errors(p) if p.status in ("published", "hidden") else {}
                )
                for p in page
            ]
        )

    def post(self, request):
        data = svc.ProductSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        if "subcategory" not in data.validated_data:
            svc.fail("subcategory", "required", "Choose a subcategory.")
        product = svc.create_product(request.user, data.validated_data)
        return Response(svc.owner_product(_full(product), request), status=201)


class ProductView(MineView):
    def _mine(self, request, pk):
        return get_object_or_404(
            Product.objects.select_related(*DETAIL).prefetch_related("images", "values__options"),
            pk=pk, profile=my_profile(request.user),
        )  # fmt: skip

    def get(self, request, pk):
        self._mine(request, pk)
        _expire_holds(pk)
        return Response(svc.owner_product(self._mine(request, pk), request))

    def patch(self, request, pk):
        data = svc.ProductChangeSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        if not data.validated_data:
            raise ValidationError({"non_field_errors": ["Send at least one field to change."]})
        self._mine(request, pk)  # the owner only, before anything is touched
        _expire_holds(pk)
        svc.update_product(request.user, pk, data.validated_data)
        return Response(svc.owner_product(self._mine(request, pk), request))


class ProductActionView(MineView):
    action = None

    def post(self, request, pk):
        product = getattr(svc, self.action)(request.user, pk)
        return Response(svc.owner_product(_full(product), request), status=201 if self.action == "duplicate" else 200)


class ProductSchemaView(MineView):
    """What the editor needs: the subcategories this Artisan may sell in now, each with its
    effective attribute schema. No administrative access is involved."""

    def get(self, request):
        my_profile(request.user)
        subs = svc.eligible_subcategories(request.user)
        result = publishing_eligibility(request.user)
        return Response(
            {
                "eligible": bool(subs),
                "reasons": [] if subs else result.reasons,
                "subcategories": [
                    {**svc._sub(s), "schema": attrs.schema_data(attrs.effective_definitions(s))} for s in subs
                ],
                "max_images": svc.settings.PRODUCT_MAX_IMAGES,
            }
        )


class ImagesView(PictureUploads, MineView):
    parser_classes = [BoundedMultiPartParser]

    def post(self, request, pk):
        svc.check_picture_upload(request.user, pk)
        content = _upload(request)
        product = svc.add_image(request.user, pk, content)
        return Response(svc.owner_product(_full(product), request), status=201)


class _Order(StrictSerializer):
    ids = serializers.ListField(child=serializers.IntegerField(), max_length=50)


class ImageOrderView(MineView):
    def post(self, request, pk):
        data = _Order(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(svc.owner_product(_full(svc.reorder_images(request.user, pk, data.validated_data["ids"])), request))


class ImageView(PictureUploads, MineView):
    parser_classes = [BoundedMultiPartParser]

    def put(self, request, pk, image_id):
        svc.check_picture_upload(request.user, pk, image_id)
        content = _upload(request)
        return Response(svc.owner_product(_full(svc.replace_image(request.user, pk, image_id, content)), request))

    def delete(self, request, pk, image_id):
        return Response(svc.owner_product(_full(svc.delete_image(request.user, pk, image_id)), request))


class ImageCoverView(MineView):
    def post(self, request, pk, image_id):
        return Response(svc.owner_product(_full(svc.set_cover(request.user, pk, image_id)), request))


class OwnerImageFileView(MineView):
    """The owner's picture in any status, so drafts and retained listings stay inspectable."""

    def get(self, request, pk, image_id):
        product = get_object_or_404(Product, pk=pk, profile=my_profile(request.user))
        return _stream(get_object_or_404(ProductImage, pk=image_id, product=product).image)


# --- Everyone: only what `public_products` allows ------------------------------------------------------


class PublicView(APIView):
    authentication_classes = []  # a stale token must not block browsing
    permission_classes = [AllowAny]

    def lang(self):
        lang = self.request.query_params.get("lang", "en")
        if lang not in LANGUAGES:
            raise ValidationError({"lang": ["Use ckb, ar or en."]})
        return lang


def _expire_holds(pk):
    """Overdue orders must not keep this product looking sold out (local import: `orders` is the
    app that depends on this one)."""
    from orders.checkout import expire_overdue

    expire_overdue(product_ids=[pk])


class PublicProductView(PublicView):
    def get(self, request, pk):
        _expire_holds(pk)
        p = get_object_or_404(svc.public_products().select_related(*DETAIL).prefetch_related("images"), pk=pk)
        return Response({**svc.public_product(p, request, self.lang()), "rating": ratings.distribution(p.pk)})


class PublicProductImageView(PublicView):
    def get(self, request, pk, image_id):
        p = get_object_or_404(svc.public_products(), pk=pk)
        return _stream(get_object_or_404(ProductImage, pk=image_id, product=p).image)


class ShopProductsView(PublicView):
    def get(self, request, slug):
        shop = get_object_or_404(public_profiles(), slug=slug)
        lang = self.lang()
        rows = (
            ratings.annotate(svc.public_products().filter(profile=shop))
            .select_related("subcategory__category").prefetch_related("images").order_by("-published_at", "-id")
        )  # fmt: skip
        paginator = Pagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([{**svc.public_list_item(p, request, lang), "rating": ratings.summary(p)} for p in page])


# --- Super Admin ----------------------------------------------------------------------------------------


class AdminView(APIView):
    permission_classes = [IsSuperAdmin]


def _admin_item(p, request, visible):
    return {
        "id": p.pk, "status": p.status, "title": p.title, "updated_at": p.updated_at,
        "shop": {"id": p.profile_id, "slug": p.profile.slug, "business_name": p.profile.business_name},
        "subcategory": svc._sub(p.subcategory), "effective_price_iqd": p.effective_price_iqd,
        "publicly_visible": p.pk in visible, "is_available": p.is_available,
        "in_stock": p.in_stock,
        "removed_reason": p.removed_reason, "removed_at": p.removed_at,
    }  # fmt: skip


class AdminProductListView(AdminView):
    def get(self, request):
        q = request.query_params
        rows = Product.objects.select_related(*DETAIL)
        if q.get("status") in Product.Status.values:
            rows = rows.filter(status=q["status"])
        for param, lookup in (("shop", "profile_id"), ("category", "subcategory__category_id"), ("subcategory", "subcategory_id")):
            if q.get(param, "").isdecimal():
                rows = rows.filter(**{lookup: whole(q[param], param)})
        if q.get("search", "").strip():
            term = q["search"].strip()
            rows = rows.filter(Q(title__icontains=term) | Q(profile__business_name__icontains=term))
        if q.get("visible", "") not in ("", "true", "false"):
            raise ValidationError({"visible": ["Use true or false."]})
        if q.get("visible") in ("true", "false"):
            live = svc.public_products().values("pk")
            rows = rows.filter(pk__in=live) if q["visible"] == "true" else rows.exclude(pk__in=live)
        paginator = Pagination()
        page = paginator.paginate_queryset(rows.order_by("-updated_at", "-id"), request, view=self)
        visible = set(svc.public_products().filter(pk__in=[p.pk for p in page]).values_list("pk", flat=True))
        return paginator.get_paginated_response([_admin_item(p, request, visible) for p in page])


class AdminProductView(AdminView):
    def get(self, request, pk):
        p = get_object_or_404(Product.objects.select_related(*DETAIL).prefetch_related("images", "values__options"), pk=pk)
        data = svc.owner_product(p, request)
        data.pop("preview")
        data["images"] = [{**i, "url": request.build_absolute_uri(f"/api/admin/artisans/products/{p.pk}/images/{i['id']}/")} for i in data["images"]]
        data["cover"] = data["images"][0]["url"] if data["images"] else None
        data["shop"] = {"id": p.profile_id, "slug": p.profile.slug, "business_name": p.profile.business_name}
        data["removed_at"] = p.removed_at
        lang = request.query_params.get("lang", "en")
        data["attribute_view"] = attrs.public_attributes(p, lang if lang in LANGUAGES else "en")  # what customers see, labelled
        data["is_available"], data["in_stock"] = p.is_available, p.in_stock
        # Moderation history: who removed or restored it and why, from the audit log (never edited).
        from accounts.models import AuditLog

        entries = AuditLog.objects.filter(object_type="product", object_id=p.pk, action__in=["product_removed", "product_restored"]).select_related("actor")
        data["moderation_history"] = [
            {"id": e.pk, "action": e.action, "reason": (e.changes or {}).get("reason", ""),
             "actor": e.actor.email if e.actor else None, "created_at": e.created_at}
            for e in entries
        ]  # fmt: skip
        return Response(data)


class AdminProductImageView(AdminView):
    def get(self, request, pk, image_id):
        p = get_object_or_404(Product, pk=pk)
        return _stream(get_object_or_404(ProductImage, pk=image_id, product=p).image)


class _Reason(StrictSerializer):
    reason = serializers.CharField(max_length=500)


class AdminRemoveView(AdminView):
    def post(self, request, pk):
        data = _Reason(data=request.data)
        data.is_valid(raise_exception=True)
        svc.remove_product(request.user, pk, data.validated_data["reason"])
        return AdminProductView().get(request, pk)


class AdminRestoreView(AdminView):
    def post(self, request, pk):
        svc.restore_product(request.user, pk)
        return AdminProductView().get(request, pk)
