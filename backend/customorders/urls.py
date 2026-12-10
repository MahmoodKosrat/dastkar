from django.urls import path

from . import shop_views as sv
from . import views as v

urlpatterns = [
    path("requests/", v.RequestListView.as_view()),
    path("requests/<int:pk>/", v.RequestView.as_view()),
    path("requests/<int:pk>/submit/", v.SubmitView.as_view()),
    path("requests/<int:pk>/withdraw/", v.WithdrawView.as_view()),
    path("requests/<int:pk>/quotes/<int:quote_id>/decline/", v.DeclineQuoteView.as_view()),
    path("requests/<int:pk>/quotes/<int:quote_id>/accept/preview/", v.AcceptPreviewView.as_view()),
    path("requests/<int:pk>/quotes/<int:quote_id>/accept/", v.AcceptView.as_view()),
    path("requests/<int:pk>/images/", v.ImageUploadView.as_view()),
    path("requests/<int:pk>/images/<int:image_id>/", v.ImageView.as_view()),
    path("shop/requests/", sv.ShopRequestListView.as_view()),
    path("shop/requests/<int:pk>/", sv.ShopRequestView.as_view()),
    path("shop/requests/<int:pk>/quote/", sv.QuoteView.as_view()),
    path("shop/requests/<int:pk>/quotes/<int:quote_id>/withdraw/", sv.WithdrawQuoteView.as_view()),
    path("shop/requests/<int:pk>/decline/", sv.DeclineView.as_view()),
]
