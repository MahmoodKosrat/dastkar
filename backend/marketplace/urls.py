from django.urls import path

from . import views as v

product_urlpatterns = [path("", v.ProductListView.as_view()), path("filters/", v.FilterSchemaView.as_view())]

favorite_urlpatterns = [
    path("ids/", v.FavoriteIdsView.as_view()),
    path("products/", v.FavoriteProductsView.as_view()),
    path("products/<int:pk>/", v.FavoriteProductView.as_view()),
    path("shops/", v.FavoriteShopsView.as_view()),
    path("shops/<slug:slug>/", v.FavoriteShopView.as_view()),
]
