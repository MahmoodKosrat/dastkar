from django.urls import path

from .overview import OverviewView

urlpatterns = [path("overview/", OverviewView.as_view())]
