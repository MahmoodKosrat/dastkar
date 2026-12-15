from django.urls import path, register_converter

from . import views as v


class Ref:
    regex = "[0-9a-f]{24}"

    def to_python(self, value):
        return value

    def to_url(self, value):
        return value


register_converter(Ref, "reviewref")  # anything else is not a route at all: the usual 404


def step(name):
    return type(f"{name.title()}View", (v.StepView,), {"step": name}).as_view()


urlpatterns = [
    path("", v.ReviewsView.as_view()),
    path("pending/", v.PendingView.as_view()),
    path("mine/", v.MineView.as_view()),
    path("<reviewref:ref>/", v.ReviewView.as_view()),
    path("<reviewref:ref>/withdraw/", step("withdraw")),
    path("<reviewref:ref>/republish/", step("republish")),
]

product_urlpatterns = [path("<int:pk>/reviews/", v.ProductReviewsView.as_view())]
