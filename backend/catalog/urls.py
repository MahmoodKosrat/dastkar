from django.urls import path

from . import views

urlpatterns = [
    path("categories/", views.PublicCategoryListView.as_view()),
    path("suggestions/", views.SuggestionListView.as_view()),
    path("categories/<int:pk>/", views.PublicCategoryDetailView.as_view()),
    path("categories/<int:pk>/subcategories/", views.PublicSubcategoryListView.as_view()),
    path("subcategories/<int:pk>/", views.PublicSubcategoryDetailView.as_view()),
]
