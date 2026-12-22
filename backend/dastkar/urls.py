from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path, re_path

from . import errors, views

urlpatterns = [
    path("api/health/", views.health),
    path("api/", include("deliveries.urls")),  # before `orders`, whose `orders/<pk>/<action>/` would take `driver/`
    path("api/", include("orders.urls")),
    path("api/auth/", include("accounts.urls")),
    path("api/admin/", include("accounts.admin_urls")),
    path("api/admin/", include("marketplace.admin_urls")),
    path("api/admin/catalog/", include("catalog.admin_urls")),
    path("api/admin/artisans/", include("artisans.admin_urls")),
    path("api/admin/custom/", include("customorders.admin_urls")),
    path("api/admin/", include("moderation.admin_urls")),
    path("api/artisans/", include("artisans.urls")),
    path("api/shops/", include("artisans.public_urls")),
    path("api/products/", include("marketplace.product_urls")),
    path("api/products/", include("artisans.product_public_urls")),
    path("api/products/", include("reviews.product_urls")),
    path("api/reviews/", include("reviews.urls")),
    path("api/reports/", include("moderation.urls")),
    path("api/favorites/", include("marketplace.favorite_urls")),
    path("api/catalog/", include("catalog.urls")),
    path("api/custom/", include("customorders.urls")),
    path("api/messages/", include("messaging.urls")),
    path("api/notifications/", include("notifications.urls")),
    path("api/push/", include("push.urls")),
    re_path(r"^api/", errors.not_found),
]
if settings.DEBUG:  # production: the web server serves MEDIA_URL
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

handler404 = errors.not_found
handler500 = errors.server_error
