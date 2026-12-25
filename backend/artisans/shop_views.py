"""Shop API: the owner's management endpoints, the public shops and the reviewers' view."""

from django.db.models import Count, Prefetch, Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsCustomer
from accounts.serializers import StrictSerializer
from accounts.views import Pagination
from dastkar.parsers import BoundedMultiPartParser
from dastkar.images import clean_image, reject
from dastkar.params import whole
from dastkar.search import search_q
from dastkar.throttling import PictureUploads

from . import serializers as s, shop
from .eligibility import publishing_eligibility
from .products import public_products
from .models import BusinessProfile
from .views import CanReviewArtisans


def _upload(request):
    upload = request.FILES.get("image")
    if upload is None:
        reject("required", "Send an image.")
    return clean_image(upload)  # before any lock: a bad file stores nothing


def _mine(request):
    return shop.my_profile(request.user)


def _owner(request, profile=None):
    return Response(shop.owner_shop(profile or _mine(request), request))


# --- The owner (Artisan Studio) -------------------------------------------------------


class MyShopView(APIView):
    permission_classes = [IsCustomer]

    def get(self, request):
        return _owner(request)

    def patch(self, request):
        data = shop.ShopSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return _owner(request, shop.update_shop(request.user, data.validated_data))


class ShopPictureView(PictureUploads, APIView):
    """Public logo or cover."""

    permission_classes = [IsCustomer]
    parser_classes = [BoundedMultiPartParser]
    kind = "logo"

    def put(self, request):
        _mine(request)  # no shop, no decoding
        return _owner(request, shop.set_picture(request.user, self.kind, _upload(request)))

    def delete(self, request):
        return _owner(request, shop.remove_picture(request.user, self.kind))


class _CaptionForm(StrictSerializer):
    caption = serializers.CharField(max_length=150, required=False, allow_blank=True)


class ShopImagesView(PictureUploads, APIView):
    permission_classes = [IsCustomer]
    parser_classes = [BoundedMultiPartParser]

    def post(self, request):
        shop.portfolio_room(_mine(request))  # refused before it is decoded
        form = _CaptionForm(data={k: v for k, v in request.data.items() if k != "image"})
        form.is_valid(raise_exception=True)
        content = _upload(request)
        profile = shop.add_shop_image(request.user, content, form.validated_data.get("caption", ""))
        return Response(shop.owner_shop(profile, request), status=201)


class _EditImage(StrictSerializer):
    caption = serializers.CharField(max_length=150, required=False, allow_blank=True)
    is_published = serializers.BooleanField(required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Send at least one field to change.")
        return attrs


class ShopImageView(APIView):
    permission_classes = [IsCustomer]

    def patch(self, request, pk):
        data = _EditImage(data=request.data)
        data.is_valid(raise_exception=True)
        return _owner(request, shop.edit_shop_image(request.user, pk, data.validated_data))

    def delete(self, request, pk):
        return _owner(request, shop.delete_shop_image(request.user, pk))


class _Order(StrictSerializer):
    ids = serializers.ListField(child=serializers.IntegerField(), max_length=100)


class ShopOrderView(APIView):
    permission_classes = [IsCustomer]

    def post(self, request):
        data = _Order(data=request.data)
        data.is_valid(raise_exception=True)
        return _owner(request, shop.reorder_shop_images(request.user, data.validated_data["ids"]))


class _Publish(StrictSerializer):
    kind = serializers.ChoiceField(choices=("logo", "cover", "portfolio"))
    id = serializers.IntegerField(required=False)
    confirm = serializers.BooleanField(required=False, default=False)


class PublishApplicationPictureView(PictureUploads, APIView):
    permission_classes = [IsCustomer]

    def post(self, request):
        data = _Publish(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        if v["kind"] == "portfolio" and "id" not in v:
            shop.fail("id", "required", "Choose a picture.")
        profile = shop.publish_application_picture(request.user, v["kind"], v.get("id"), v["confirm"])
        return _owner(request, profile)


# --- Everyone (no sign-in) --------------------------------------------------------------


class PublicShopListView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        q = request.query_params
        rows = shop.with_specialties(shop.public_profiles())
        text = search_q(q.get("search"), ["business_name", "description", "bio"])
        if text is not None:
            rows = rows.filter(text)
        if q.get("city", "").strip():
            rows = rows.filter(Q(city__icontains=q["city"].strip()) | Q(district__icontains=q["city"].strip()))
        for param, lookup in (("specialty", "subcategory_id"), ("category", "subcategory__category_id")):
            if q.get(param, "").isdecimal():  # only specialties that are available now count
                rows = rows.filter(
                    specialties__in=shop.ApprovedSpecialty.objects.filter(
                        **{lookup: whole(q[param], param)},
                        subcategory__is_active=True, subcategory__archived_at=None,
                        subcategory__category__is_active=True, subcategory__category__archived_at=None,
                    )
                )  # fmt: skip
        paginator = Pagination()
        page = paginator.paginate_queryset(rows.distinct().order_by("business_name", "id"), request, view=self)
        return paginator.get_paginated_response([shop.public_list_item(p, request) for p in page])


def _public(slug):
    return get_object_or_404(shop.public_profiles(), slug=slug)


class PublicShopView(APIView):
    permission_classes = [AllowAny]

    def get(self, request, slug):
        return Response(shop.public_shop(_public(slug), request))


class PublicPortfolioView(APIView):
    permission_classes = [AllowAny]

    def get(self, request, slug):
        return Response(shop._images(_public(slug), request))


# --- Reviewers ------------------------------------------------------------------------


def _eligibility(profile):
    profile.user.business_profile = profile  # already loaded: no query for the reverse relation
    return publishing_eligibility(profile.user, specialties=profile.loaded_specialties)


class AdminProfileListView(APIView):
    """Approved shops for reviewers: filters `search`, `restricted`, `public` (true or false),
    `state` (open, temporarily_closed, vacation, restricted) and `category` or `specialty`
    (an approved, currently usable one). Counts come from one annotated query."""

    permission_classes = [CanReviewArtisans]

    def get(self, request):
        q = request.query_params
        rows = BusinessProfile.objects.select_related("user").prefetch_related(
            Prefetch("specialties", queryset=shop.ApprovedSpecialty.objects.select_related("subcategory__category"), to_attr="loaded_specialties")
        ).annotate(
            product_total=Count("products", distinct=True),
            product_published=Count("products", filter=Q(products__status="published"), distinct=True),
        )
        if q.get("search", "").strip():
            term = q["search"].strip()
            rows = rows.filter(Q(business_name__icontains=term) | Q(user__full_name__icontains=term) | Q(user__email__icontains=term))
        for param in ("restricted", "public"):
            if q.get(param, "") not in ("", "true", "false"):
                raise serializers.ValidationError({param: [ErrorDetail("Use true or false.", code="invalid")]})
        if q.get("restricted") in ("true", "false"):
            rows = rows.filter(restricted_at__isnull=q["restricted"] == "false")
        if q.get("public") in ("true", "false"):
            visible = shop.public_profiles().values("pk")
            rows = rows.filter(pk__in=visible) if q["public"] == "true" else rows.exclude(pk__in=visible)
        for param, lookup in (("specialty", "subcategory_id"), ("category", "subcategory__category_id")):
            if q.get(param, "").isdecimal():
                rows = rows.filter(specialties__in=shop.ApprovedSpecialty.objects.filter(**{lookup: whole(q[param], param)}))
        state = q.get("state", "")
        if state and state not in ("open", "temporarily_closed", "vacation", "restricted"):
            raise serializers.ValidationError({"state": [ErrorDetail("Unknown state.", code="invalid")]})
        paginator = Pagination()
        if state:
            rows = rows.filter(shop.state_q(state))  # SQL, so counts and pages are exact
        ordered = rows.distinct().order_by("business_name", "id")
        page = paginator.paginate_queryset(ordered, request, view=self)
        public = set(shop.public_profiles().filter(pk__in=[p.pk for p in page]).values_list("pk", flat=True))
        visible_products = dict(
            public_products().filter(profile_id__in=[p.pk for p in page]).values_list("profile_id").annotate(n=Count("id"))
        )
        return paginator.get_paginated_response(
            [
                {"id": p.pk, "slug": p.slug, "business_name": p.business_name, "application_id": p.application_id,
                 "applicant": {"id": p.user_id, "full_name": p.user.full_name, "email": p.user.email},
                 "approved_at": p.approved_at, "city": p.city, "district": p.district,
                 "state": shop.shop_state(p)["state"], "publicly_visible": p.pk in public,
                 "restricted": bool(p.restricted_at),
                 "eligible_to_publish": (e := _eligibility(p)).eligible, "ineligible_reasons": e.reasons,
                 "specialties": [r["names"]["en"] for r in shop._specialties(p, p.loaded_specialties)],
                 "products": {"total": p.product_total, "published": p.product_published, "publicly_visible": visible_products.get(p.pk, 0)}}
                for p in page
            ]
        )  # fmt: skip


class AdminProfileView(APIView):
    """The profile as a reviewer sees it: private fields, eligibility, restriction
    history and what the public sees. Restricting stays in the restriction endpoint."""

    permission_classes = [CanReviewArtisans]

    def get(self, request, pk):
        profile = get_object_or_404(BusinessProfile.objects.select_related("user", "application"), pk=pk)
        visible = shop.public_profiles().filter(pk=pk).exists()
        return Response(
            {
                **s.restriction_data(profile),
                "shop": shop.owner_shop(profile, request),
                "public_preview": shop.public_shop(profile, request) if visible else None,
                "applicant": {"id": profile.user_id, "full_name": profile.user.full_name, "email": profile.user.email},
            }
        )
