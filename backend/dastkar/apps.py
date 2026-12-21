from django.apps import AppConfig


class DastkarConfig(AppConfig):
    name = "dastkar"

    def ready(self):
        from . import checks  # noqa: F401 - registers the deployment check
