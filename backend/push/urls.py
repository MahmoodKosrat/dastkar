from django.urls import path

from . import views

urlpatterns = [
    path("devices/", views.DeviceView.as_view()),
    path("release/", views.ReleaseView.as_view()),
    path("open/<uuid:ref>/", views.OpenView.as_view()),
]
