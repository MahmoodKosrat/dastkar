from django.urls import path

from . import product_views as pv, shop_views as sv, views as v


def act(view, **attrs):
    return type(view.__name__, (view,), attrs).as_view()


urlpatterns = [
    path("me/", v.MeView.as_view()),
    path("application/", v.ApplicationView.as_view()),
    path("application/submit/", act(v.ActionView, action="submit")),
    path("application/withdraw/", act(v.ActionView, action="withdraw")),
    path("application/logo/", act(v.SingleImageView, kind="logo")),
    path("application/cover/", act(v.SingleImageView, kind="cover")),
    path("application/portfolio/", v.PortfolioView.as_view()),
    path("application/portfolio/<int:pk>/", v.PortfolioItemView.as_view()),
    path("applications/", v.ApplicationListView.as_view()),
    path("applications/<int:pk>/", v.ApplicationDetailView.as_view()),
    path("applications/<int:pk>/<str:kind>/", v.ImageFileView.as_view()),
    path("applications/<int:pk>/<str:kind>/<int:item>/", v.ImageFileView.as_view()),
    path("specialties/", v.SpecialtiesView.as_view()),
    path("specialties/requests/", v.SpecialtyRequestsView.as_view()),
    path("notifications/", v.NotificationsView.as_view()),
    path("shop/", sv.MyShopView.as_view()),
    path("shop/logo/", act(sv.ShopPictureView, kind="logo")),
    path("shop/cover/", act(sv.ShopPictureView, kind="cover")),
    path("shop/portfolio/", sv.ShopImagesView.as_view()),
    path("shop/portfolio/order/", sv.ShopOrderView.as_view()),
    path("shop/portfolio/<int:pk>/", sv.ShopImageView.as_view()),
    path("shop/publish-application-picture/", sv.PublishApplicationPictureView.as_view()),
    path("products/", pv.ProductListView.as_view()),
    path("products/schema/", pv.ProductSchemaView.as_view()),
    path("products/<int:pk>/", pv.ProductView.as_view()),
    path("products/<int:pk>/publish/", act(pv.ProductActionView, action="publish")),
    path("products/<int:pk>/hide/", act(pv.ProductActionView, action="hide")),
    path("products/<int:pk>/archive/", act(pv.ProductActionView, action="archive")),
    path("products/<int:pk>/duplicate/", act(pv.ProductActionView, action="duplicate")),
    path("products/<int:pk>/images/", pv.ImagesView.as_view()),
    path("products/<int:pk>/images/order/", pv.ImageOrderView.as_view()),
    path("products/<int:pk>/images/<int:image_id>/", pv.ImageView.as_view()),
    path("products/<int:pk>/images/<int:image_id>/cover/", pv.ImageCoverView.as_view()),
    path("products/<int:pk>/images/<int:image_id>/file/", pv.OwnerImageFileView.as_view()),
]

product_urlpatterns = [
    path("<int:pk>/", pv.PublicProductView.as_view()),
    path("<int:pk>/images/<int:image_id>/", pv.PublicProductImageView.as_view()),
]

public_urlpatterns = [
    path("", sv.PublicShopListView.as_view()),
    path("<slug:slug>/", sv.PublicShopView.as_view()),
    path("<slug:slug>/portfolio/", sv.PublicPortfolioView.as_view()),
    path("<slug:slug>/products/", pv.ShopProductsView.as_view()),
]
