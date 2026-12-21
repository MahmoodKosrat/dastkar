import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "dastkar.settings")
application = get_wsgi_application()

# A WSGI server runs no system checks, so the production ones are applied here.
from django.core.exceptions import ImproperlyConfigured  # noqa: E402

from .checks import production_errors  # noqa: E402

if problems := production_errors():
    raise ImproperlyConfigured(" ".join(problems))
