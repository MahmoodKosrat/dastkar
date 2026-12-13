from django.urls import path

from . import views as v

urlpatterns = [
    path("", v.ListView.as_view()),
    path("summary/", v.SummaryView.as_view()),
    path("read/", v.ReadAllView.as_view()),
    path("<int:pk>/read/", v.ReadOneView.as_view()),
]
