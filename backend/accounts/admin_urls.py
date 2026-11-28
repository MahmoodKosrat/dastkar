from django.urls import path

from . import views

urlpatterns = [
    path("users/", views.UserListView.as_view()),
    path("users/<int:pk>/", views.UserDetailView.as_view()),
    path("admins/", views.AdminListView.as_view()),
    path("admins/<int:pk>/", views.AdminDetailView.as_view()),
    path("audit-logs/", views.AuditLogListView.as_view()),
]
