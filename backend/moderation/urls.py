from django.urls import path, register_converter

from . import views as v


class Ref:
    regex = "[0-9a-f]{24}"

    def to_python(self, value):
        return value

    def to_url(self, value):
        return value


register_converter(Ref, "reportref")  # anything else is not a route at all: the usual 404

urlpatterns = [
    path("", v.ReportsView.as_view()),
    path("mine/", v.MineView.as_view()),
    path("<reportref:ref>/withdraw/", v.WithdrawView.as_view()),
]
