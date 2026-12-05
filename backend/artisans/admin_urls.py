from django.urls import path

from . import shop_views as sv, views as v
from .urls import act

urlpatterns = [
    path("summary/", v.AdminSummaryView.as_view()),
    path("applications/", v.AdminApplicationListView.as_view()),
    path("applications/<int:pk>/", v.AdminApplicationView.as_view()),
    path("applications/<int:pk>/approve/", act(v.AdminActionView, action="approve")),
    path("applications/<int:pk>/reject/", act(v.AdminActionView, action="reject")),
    path("applications/<int:pk>/request-changes/", act(v.AdminActionView, action="request_changes")),
    path("applications/<int:pk>/note/", act(v.AdminActionView, action="note")),
    path("specialty-requests/", v.AdminRequestListView.as_view()),
    path("specialty-requests/<int:pk>/approve/", act(v.AdminRequestActionView, approve=True)),
    path("specialty-requests/<int:pk>/reject/", act(v.AdminRequestActionView, approve=False)),
    path("profiles/", sv.AdminProfileListView.as_view()),
    path("profiles/<int:pk>/", sv.AdminProfileView.as_view()),
    path("profiles/<int:pk>/restriction/", v.AdminRestrictionView.as_view()),
]
