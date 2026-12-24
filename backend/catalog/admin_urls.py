from django.urls import path

from . import attribute_views as av, views as v
from .models import Category, Subcategory


def view(base, **attrs):
    return type(base.__name__, (base,), attrs).as_view()


urlpatterns = [
    path("summary/", v.SummaryView.as_view()),
    path("suggestions/", v.AdminSuggestionListView.as_view()),
    path("suggestions/<int:pk>/decide/", v.AdminSuggestionDecisionView.as_view()),
    path("categories/", v.CategoryListView.as_view()),
    path("categories/reorder/", view(v.ReorderView, model=Category)),
    path("categories/<int:pk>/", v.CategoryDetailView.as_view()),
    path("categories/<int:pk>/archive/", view(v.ArchiveView, model=Category)),
    path(
        "categories/<int:pk>/restore/",
        view(v.ArchiveView, model=Category, archived=False),
    ),
    path("categories/<int:pk>/image/", view(v.ImageView, model=Category)),
    path("categories/<int:pk>/subcategories/", v.SubcategoryListView.as_view()),
    path(
        "categories/<int:pk>/subcategories/reorder/",
        view(v.ReorderView, model=Subcategory),
    ),
    path("subcategories/<int:pk>/", v.SubcategoryDetailView.as_view()),
    path("subcategories/<int:pk>/archive/", view(v.ArchiveView, model=Subcategory)),
    path(
        "subcategories/<int:pk>/restore/",
        view(v.ArchiveView, model=Subcategory, archived=False),
    ),
    path("subcategories/<int:pk>/image/", view(v.ImageView, model=Subcategory)),
    path("attributes/", av.DefinitionListView.as_view()),
    path("attributes/<int:pk>/", av.DefinitionView.as_view()),
    path("attributes/<int:pk>/archive/", view(av.DefinitionArchiveView)),
    path("attributes/<int:pk>/restore/", view(av.DefinitionArchiveView, archived=False)),
    path("attributes/<int:pk>/options/", av.OptionListView.as_view()),
    path("attribute-options/<int:pk>/", av.OptionView.as_view()),
    path("attribute-options/<int:pk>/archive/", view(av.OptionArchiveView)),
    path("attribute-options/<int:pk>/restore/", view(av.OptionArchiveView, archived=False)),
]
