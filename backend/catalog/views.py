from django.db.models import Count, Prefetch, Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.filters import SearchFilter
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdmin, IsApprovedArtisan
from accounts.views import Pagination

from dastkar.parsers import BoundedMultiPartParser
from dastkar.images import clean_image, reject
from dastkar.throttling import PictureUploads

from . import serializers as s, services
from .models import LANGUAGES, Category, CategorySuggestion, Subcategory

MANAGE = "accounts.manage_categories"
NAMES = [f"name_{lang}" for lang in LANGUAGES] + ["slug"]
VISIBLE = Q(is_active=True, archived_at=None)
# What each status filter means; archived records are never "active" or "inactive".
STATUS = {
    "active": VISIBLE,
    "inactive": Q(is_active=False, archived_at=None),
    "archived": Q(archived_at__isnull=False),
}


class CanManageCategories(IsAdmin):
    """Super Admin always; an Admin only with the manage_categories grant."""

    def allows(self, user):
        return user.is_staff and user.has_perm(MANAGE)


# --- Administration ------------------------------------------------------------


def _with_status(queryset, request):
    query = s.StatusFilterSerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    wanted = query.validated_data.get("status")
    return queryset.filter(STATUS[wanted]) if wanted else queryset


def _categories():
    # Meta.ordering is ignored once a query groups, so the order is spelled out.
    return Category.objects.annotate(
        subcategory_count=Count("subcategories")
    ).order_by("display_order", "id")


def _category_detail(pk):
    return get_object_or_404(
        _categories().prefetch_related(
            Prefetch("subcategories", Subcategory.objects.select_related("category"))
        ),
        pk=pk,
    )


class AdminView:
    permission_classes = [CanManageCategories]


class CategoryListView(AdminView, generics.ListAPIView):
    serializer_class = s.AdminCategorySerializer
    pagination_class = Pagination
    filter_backends = [SearchFilter]
    search_fields = NAMES

    def get_queryset(self):
        return _with_status(_categories(), self.request)

    def post(self, request):
        data = s.NodeCreateSerializer(data=request.data, model=Category)
        data.is_valid(raise_exception=True)
        made = services.create(request.user, Category, data.validated_data)
        return Response(
            s.AdminCategoryDetailSerializer(
                _category_detail(made.pk), context={"request": request}
            ).data,
            status=status.HTTP_201_CREATED,
        )


class CategoryDetailView(AdminView, APIView):
    def get(self, request, pk):
        return Response(
            s.AdminCategoryDetailSerializer(
                _category_detail(pk), context={"request": request}
            ).data
        )

    def patch(self, request, pk):
        record = get_object_or_404(Category, pk=pk)
        data = s.NodeWriteSerializer(data=request.data, model=Category, instance=record)
        data.is_valid(raise_exception=True)
        services.update(request.user, Category, pk, data.validated_data)
        return self.get(request, pk)


class SubcategoryListView(AdminView, generics.ListAPIView):
    serializer_class = s.AdminSubcategorySerializer
    pagination_class = Pagination
    filter_backends = [SearchFilter]
    search_fields = NAMES

    def get_queryset(self):
        get_object_or_404(Category, pk=self.kwargs["pk"])
        rows = Subcategory.objects.filter(category=self.kwargs["pk"])
        return _with_status(rows.select_related("category"), self.request)

    def post(self, request, pk):
        parent = get_object_or_404(Category, pk=pk)
        data = s.NodeCreateSerializer(data=request.data, model=Subcategory, parent=parent)
        data.is_valid(raise_exception=True)
        made = services.create(request.user, Subcategory, data.validated_data, parent)
        return Response(
            s.AdminSubcategorySerializer(made, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )


class SubcategoryDetailView(AdminView, APIView):
    def get(self, request, pk):
        row = get_object_or_404(Subcategory.objects.select_related("category"), pk=pk)
        return Response(
            s.AdminSubcategorySerializer(row, context={"request": request}).data
        )

    def patch(self, request, pk):
        record = get_object_or_404(Subcategory, pk=pk)
        data = s.NodeWriteSerializer(
            data=request.data,
            model=Subcategory,
            parent=record.category,
            instance=record,
        )
        data.is_valid(raise_exception=True)
        services.update(request.user, Subcategory, pk, data.validated_data)
        return self.get(request, pk)


class _Action(AdminView, APIView):
    model = None

    def respond(self, request, pk):
        if self.model is Category:
            return CategoryDetailView().get(request, pk)
        return SubcategoryDetailView().get(request, pk)


class ArchiveView(_Action):
    archived = True

    def post(self, request, pk):
        services.set_archived(request.user, self.model, pk, self.archived)
        return self.respond(request, pk)


class ImageView(PictureUploads, _Action):
    parser_classes = [BoundedMultiPartParser]  # the rest of the API is JSON only

    def put(self, request, pk):
        services.check_image_target(get_object_or_404(self.model, pk=pk))  # refused before it is decoded
        upload = request.FILES.get("image")
        if upload is None:
            reject("required", "Send an image.")
        services.set_image(request.user, self.model, pk, clean_image(upload))
        return self.respond(request, pk)

    def delete(self, request, pk):
        services.set_image(request.user, self.model, pk, None)
        return self.respond(request, pk)


class ReorderView(AdminView, APIView):
    model = None

    def post(self, request, pk=None):
        parent = get_object_or_404(Category, pk=pk) if pk else None
        data = s.ReorderSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.reorder(request.user, self.model, data.validated_data["ids"], parent)
        return Response(status=status.HTTP_204_NO_CONTENT)


class SummaryView(AdminView, APIView):
    """Totals for the dashboard; counting a page of rows in the app would be wrong."""

    def get(self, request):
        def counts(model):
            return {
                "total": model.objects.count(),
                **{n: model.objects.filter(q).count() for n, q in STATUS.items()},
            }

        return Response(
            {"categories": counts(Category), "subcategories": counts(Subcategory)}
        )


# --- Public: guests, no sign-in ------------------------------------------------


class PublicView:
    authentication_classes = []  # a stale token must not block browsing
    permission_classes = [AllowAny]
    pagination_class = Pagination

    def get_serializer_context(self):
        lang = self.request.query_params.get("lang", "en")
        if lang not in LANGUAGES:
            raise ValidationError({"lang": ["Use ckb, ar or en."]})
        return {**super().get_serializer_context(), "lang": lang}


def public_categories():
    return Category.objects.filter(VISIBLE)


def public_subcategories():
    return Subcategory.objects.filter(
        VISIBLE, category__is_active=True, category__archived_at=None
    )


class PublicCategoryListView(PublicView, generics.ListAPIView):
    serializer_class = s.PublicCategorySerializer
    queryset = public_categories()


class PublicCategoryDetailView(PublicView, generics.RetrieveAPIView):
    serializer_class = s.PublicCategoryDetailSerializer
    queryset = public_categories().prefetch_related("subcategories")


class PublicSubcategoryListView(PublicView, generics.ListAPIView):
    serializer_class = s.PublicSubcategorySerializer

    def get_queryset(self):
        get_object_or_404(public_categories(), pk=self.kwargs["pk"])
        return public_subcategories().filter(category=self.kwargs["pk"])


class PublicSubcategoryDetailView(PublicView, generics.RetrieveAPIView):
    serializer_class = s.PublicSubcategorySerializer
    queryset = public_subcategories()


# --- Category suggestions ------------------------------------------------------


class SuggestionListView(generics.ListAPIView):
    """The Artisan's own suggestions, and a new one."""

    permission_classes = [IsApprovedArtisan]
    serializer_class = s.SuggestionSerializer
    pagination_class = Pagination

    def get_queryset(self):
        return CategorySuggestion.objects.filter(artisan=self.request.user)

    def post(self, request):
        data = s.SuggestionWriteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        row = services.suggest(request.user, **data.validated_data)
        return Response(s.SuggestionSerializer(row).data, status=status.HTTP_201_CREATED)


class AdminSuggestionListView(AdminView, generics.ListAPIView):
    serializer_class = s.AdminSuggestionSerializer
    pagination_class = Pagination

    def get_queryset(self):
        rows = CategorySuggestion.objects.select_related("artisan")
        wanted = self.request.query_params.get("status")
        if wanted:
            if wanted not in CategorySuggestion.Status.values:
                raise ValidationError({"status": ["Unknown status."]})
            rows = rows.filter(status=wanted)
        return rows


class AdminSuggestionDecisionView(AdminView, APIView):
    def post(self, request, pk):
        data = s.SuggestionDecisionSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        row = services.decide_suggestion(request.user, pk, **data.validated_data)
        return Response(s.AdminSuggestionSerializer(row).data)
