from django.urls import path

from . import admin_views as v

urlpatterns = [
    path("requests/", v.AdminRequestListView.as_view()),
    path("requests/<int:pk>/", v.AdminRequestView.as_view()),
    path("statistics/", v.AdminStatisticsView.as_view()),
]
