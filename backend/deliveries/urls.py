from django.urls import path

from . import views

urlpatterns = [
    path("driver/profile/", views.DriverProfileView.as_view()),
    path("driver/deliveries/", views.DriverDeliveryListView.as_view()),
    path("driver/deliveries/<int:pk>/", views.DriverDeliveryView.as_view()),
    path("driver/deliveries/<int:pk>/<str:action>/", views.DriverDeliveryActionView.as_view()),
    path("artisans/pickup-point/", views.PickupPointView.as_view()),
    path("artisans/orders/<int:pk>/drivers/", views.DirectoryView.as_view()),
    path("artisans/orders/<int:pk>/driver/", views.AssignmentView.as_view()),
    path("artisans/orders/<int:pk>/driver/withdraw/", views.WithdrawView.as_view()),
    path("admin/orders/<int:pk>/drivers/", views.AdminDirectoryView.as_view()),
    path("admin/orders/<int:pk>/driver/", views.AdminAssignmentView.as_view()),
    path("admin/orders/<int:pk>/driver/withdraw/", views.AdminWithdrawView.as_view()),
]
