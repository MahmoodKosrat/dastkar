from django.urls import path

from . import views as v


def act(view, **attrs):
    return type(view.__name__, (view,), attrs).as_view()


urlpatterns = [
    path("me/", v.MeView.as_view()),
    path("application/", v.ApplicationView.as_view()),
    path("application/submit/", act(v.ActionView, action="submit")),
    path("application/withdraw/", act(v.ActionView, action="withdraw")),
    path("application/logo/", act(v.SingleImageView, kind="logo")),
    path("application/cover/", act(v.SingleImageView, kind="cover")),
    path("application/portfolio/", v.PortfolioView.as_view()),
    path("application/portfolio/<int:pk>/", v.PortfolioItemView.as_view()),
    path("applications/", v.ApplicationListView.as_view()),
    path("applications/<int:pk>/", v.ApplicationDetailView.as_view()),
    path("applications/<int:pk>/<str:kind>/", v.ImageFileView.as_view()),
    path("applications/<int:pk>/<str:kind>/<int:item>/", v.ImageFileView.as_view()),
    path("specialties/", v.SpecialtiesView.as_view()),
    path("specialties/requests/", v.SpecialtyRequestsView.as_view()),
    path("notifications/", v.NotificationsView.as_view()),
]
