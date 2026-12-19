from django.urls import path

from . import views as v

urlpatterns = [
    path("reports/", v.ReportListView.as_view()),
    path("reports/<int:pk>/", v.ReportView.as_view()),
    path("reports/<int:pk>/evidence/", v.EvidenceView.as_view()),
    path("reports/<int:pk>/resolve/", v.ResolveView.as_view()),
    path("reviews/", v.ReviewListView.as_view()),
    path("reviews/<int:pk>/", v.ReviewView.as_view()),
    path("reviews/<int:pk>/hide/", v.HideView.as_view()),
    path("reviews/<int:pk>/restore/", v.RestoreView.as_view()),
]
