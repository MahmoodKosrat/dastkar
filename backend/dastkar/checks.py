"""What a server without `DEBUG` must be given. `wsgi.py` refuses to start over any of these, and
`manage.py check --deploy` lists them. Messages name the variable and never its value."""

import ipaddress
import os
from pathlib import Path

from django.conf import settings
from django.core.checks import Error, register


def production_errors():
    if settings.DEBUG:
        return []
    errors = []
    key = settings.SECRET_KEY
    if len(key) < 50 or len(set(key)) < 5 or "change-me" in key or key.startswith("django-insecure"):
        errors.append("DJANGO_SECRET_KEY must be a random value of at least 50 characters.")
    if settings.DATABASES["default"]["PASSWORD"] in ("", "change-me"):
        errors.append("POSTGRES_PASSWORD (or DJANGO_DB_PASSWORD) must be a real password.")
    if not settings.ALLOWED_HOSTS or "*" in settings.ALLOWED_HOSTS:
        errors.append("DJANGO_ALLOWED_HOSTS must name the server's hosts, without `*`.")
    if not os.getenv("DJANGO_NUM_PROXIES"):
        errors.append("DJANGO_NUM_PROXIES must be set: how many reverse proxies stand in front (0 for none).")
    if settings.NUM_PROXIES < 0:
        errors.append("DJANGO_NUM_PROXIES cannot be negative.")
    elif settings.NUM_PROXIES and not _networks(settings.TRUSTED_PROXIES):
        errors.append("DJANGO_TRUSTED_PROXIES must list the proxies' addresses or networks, never everyone.")
    roots = []
    for variable, path in (("DJANGO_MEDIA_ROOT", settings.MEDIA_ROOT), ("DJANGO_PRIVATE_MEDIA_ROOT", settings.PRIVATE_MEDIA_ROOT)):
        if not os.getenv(variable) or not Path(path).is_absolute():
            errors.append(f"{variable} must be set to an absolute folder outside the program.")
        roots.append(Path(path).resolve())
    public, private = roots
    if public.is_relative_to(private) or private.is_relative_to(public):
        errors.append("The private media folder must not be inside the public one, or the public one inside it.")
    if not os.getenv("DJANGO_SECURITY_LOG") or not Path(settings.SECURITY_LOG).is_absolute():
        errors.append("DJANGO_SECURITY_LOG must be an absolute file path: the record of security actions that recovery needs.")
    # The web server needs the switch and the code key; the mail server's settings are the worker's (`send_email`).
    if settings.EMAIL_DELIVERY not in ("off", "smtp"):
        errors.append("DJANGO_EMAIL_DELIVERY must be off or smtp.")
    elif settings.EMAIL_DELIVERY == "smtp" and (len(settings.EMAIL_CODE_KEY) < 32 or settings.EMAIL_CODE_KEY == key):
        errors.append("DJANGO_EMAIL_CODE_KEY must be a random value of its own, at least 32 characters.")
    if any(budget < 0 for budget in settings.EMAIL_BUDGETS.values()):
        errors.append("The DJANGO_EMAIL_DAILY_* budgets cannot be negative.")
    if settings.EMAIL_DAILY_PER_ACCOUNT < 1:
        errors.append("DJANGO_EMAIL_DAILY_PER_ACCOUNT must be at least 1.")
    if settings.PUSH_PROVIDER not in ("off", "fcm"):
        errors.append("DJANGO_PUSH_PROVIDER must be off or fcm.")
    if settings.FCM_BASE_URL != settings.FCM_GOOGLE and not str(settings.DATABASES["default"]["NAME"]).startswith("dastkar_demo_"):
        errors.append("FCM_BASE_URL may name a stand-in only on a disposable database (dastkar_demo_*).")
    return errors


def _networks(entries):
    try:
        networks = [ipaddress.ip_network(entry) for entry in entries]
    except ValueError:
        return False
    return bool(networks) and all(network.prefixlen for network in networks)


@register(deploy=True)
def check_production(app_configs, **kwargs):
    return [Error(message, id=f"dastkar.E{number:03d}") for number, message in enumerate(production_errors(), 1)]
