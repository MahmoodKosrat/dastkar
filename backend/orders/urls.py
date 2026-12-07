from django.urls import path

from . import views as v

urlpatterns = [
    path("addresses/", v.AddressListView.as_view()),
    path("addresses/<int:pk>/", v.AddressView.as_view()),
    path("cart/", v.CartView.as_view()),
    path("cart/items/", v.CartItemsView.as_view()),
    path("cart/items/<int:product_id>/", v.CartItemView.as_view()),
]
