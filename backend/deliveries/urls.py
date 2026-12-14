from django.urls import path

from . import views

urlpatterns = [
    path("driver/profile/", views.DriverProfileView.as_view()),
    path("artisans/pickup-point/", views.PickupPointView.as_view()),
]
