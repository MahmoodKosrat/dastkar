"""Discovery and favorites endpoints. Visibility always comes from `public_products()` and
`public_profiles()`; a favorite only adds who bookmarked what."""

from django.shortcuts import get_object_or_404
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsCustomer
from accounts.views import Pagination
from artisans.models import Product
from artisans.product_views import PublicView
from artisans.products import public_products
from artisans.shop import public_list_item as shop_item, public_profiles, with_specialties

from reviews import ratings

from . import discovery
from .models import FavoriteProduct, FavoriteShop


class ProductListView(PublicView):
    def get(self, request):
        lang = self.lang()
        rows = discovery.discover(request.query_params)
        paginator = Pagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([discovery.discovery_item(p, request, lang) for p in page])


class FilterSchemaView(PublicView):
    """The category-specific filters to draw for the chosen category or subcategory."""

    def get(self, request):
        category, subcategory = discovery._scope(request.query_params)
        return Response({"attributes": discovery.filter_schema(category, subcategory, self.lang())})


# --- Favorites --------------------------------------------------------------------------------------


class FavoritesView(APIView):
    permission_classes = [IsCustomer]  # active, non-staff accounts; Artisans and Drivers keep it


def _page(request, view, rows):
    paginator = Pagination()
    return paginator, paginator.paginate_queryset(rows, request, view=view)


class FavoriteIdsView(FavoritesView):
    """Which currently public products and shops this account has saved, for the heart icons."""

    def get(self, request):
        mine = FavoriteProduct.objects.filter(user=request.user, product__in=public_products().values("pk"))
        shops = FavoriteShop.objects.filter(user=request.user, profile__in=public_profiles().values("pk"))
        return Response({
            "products": list(mine.order_by("-created_at", "-id").values_list("product_id", flat=True)[:2000]),
            "shops": list(shops.order_by("-created_at", "-id").values_list("profile__slug", flat=True)[:2000]),
        })  # fmt: skip


class FavoriteProductsView(FavoritesView):
    def get(self, request):
        lang = request.query_params.get("lang", "en")
        lang = lang if lang in ("en", "ckb", "ar") else "en"
        paginator, page = _page(request, self, FavoriteProduct.objects.filter(user=request.user).order_by("-created_at", "-id"))
        live = {
            p.pk: p
            for p in ratings.annotate(public_products().filter(pk__in=[f.product_id for f in page]))
            .select_related("subcategory__category", "profile").prefetch_related("images")
        }  # fmt: skip
        return paginator.get_paginated_response([
            {"available": True, "saved_at": f.created_at, **discovery.discovery_item(live[f.product_id], request, lang)}
            if f.product_id in live
            else {"available": False, "id": f.product_id, "saved_at": f.created_at}  # nothing else is revealed
            for f in page
        ])  # fmt: skip


class FavoriteProductView(FavoritesView):
    def put(self, request, pk):
        if not public_products().filter(pk=pk).exists():
            raise NotFound()
        FavoriteProduct.objects.bulk_create([FavoriteProduct(user=request.user, product_id=pk)], ignore_conflicts=True)
        return Response({"saved": True})

    def delete(self, request, pk):
        FavoriteProduct.objects.filter(user=request.user, product_id=pk).delete()  # also when the target is hidden
        return Response(status=204)


class FavoriteShopsView(FavoritesView):
    def get(self, request):
        paginator, page = _page(request, self, FavoriteShop.objects.filter(user=request.user).order_by("-created_at", "-id"))
        live = {p.pk: p for p in with_specialties(public_profiles().filter(pk__in=[f.profile_id for f in page]))}
        slugs = dict(FavoriteShop.objects.filter(pk__in=[f.pk for f in page]).values_list("pk", "profile__slug"))
        return paginator.get_paginated_response([
            {"available": True, "saved_at": f.created_at, **shop_item(live[f.profile_id], request)}
            if f.profile_id in live
            else {"available": False, "slug": slugs[f.pk], "saved_at": f.created_at}
            for f in page
        ])  # fmt: skip


class FavoriteShopView(FavoritesView):
    def put(self, request, slug):
        shop = get_object_or_404(public_profiles(), slug=slug)
        FavoriteShop.objects.bulk_create([FavoriteShop(user=request.user, profile=shop)], ignore_conflicts=True)
        return Response({"saved": True})

    def delete(self, request, slug):
        FavoriteShop.objects.filter(user=request.user, profile__slug=slug).delete()
        return Response(status=204)
