from django.urls import include, path, re_path

from . import errors, views

urlpatterns = [
    path("api/health/", views.health),
    path("api/auth/", include("accounts.urls")),
    path("api/admin/", include("accounts.admin_urls")),
    re_path(r"^api/", errors.not_found),
]

handler404 = errors.not_found
handler500 = errors.server_error
