from django.urls import path

from . import views as v

urlpatterns = [
    path("addresses/", v.AddressListView.as_view()),
    path("addresses/<int:pk>/", v.AddressView.as_view()),
    path("cart/", v.CartView.as_view()),
    path("cart/items/", v.CartItemsView.as_view()),
    path("cart/items/<int:product_id>/", v.CartItemView.as_view()),
    path("orders/preview/", v.PreviewView.as_view()),
    path("orders/", v.OrdersView.as_view()),
    path("orders/lookup/", v.LookupView.as_view()),
    path("orders/abandon/", v.AbandonView.as_view()),
    path("orders/<int:pk>/", v.OrderView.as_view()),
    path("orders/<int:pk>/pay/", v.PayView.as_view()),
    path("orders/<int:pk>/cancel/", v.CancelView.as_view()),
    path("artisans/orders/", v.ShopOrderListView.as_view()),
    path("artisans/orders/<int:pk>/", v.ShopOrderView.as_view()),
    path("artisans/orders/<int:pk>/<str:action>/", v.ShopOrderActionView.as_view()),
]
