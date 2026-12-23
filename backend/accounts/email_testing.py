"""Shared by the email tests: settings that switch email on, the worker run inline, and reading what it sent."""

import re

from django.core import mail
from django.test import override_settings
from django.utils import timezone

from push.models import Device

from .models import EmailRequest, User
from .test_api import LOGIN, ME, REFRESH, ApiTestCase
from .test_rbac import PASSWORD, account

SEND_CODE = "/api/auth/email/send-code/"
VERIFY = "/api/auth/email/verify/"
FORGOT = "/api/auth/password/forgot/"
RESET = "/api/auth/password/reset/"
DISPUTE = "/api/auth/recovery/dispute/"
NEW = "Another-Horse-47"

EMAIL_ON = override_settings(
    EMAIL_DELIVERY="smtp", EMAIL_CODE_KEY="test-code-key-" * 4, DEFAULT_FROM_EMAIL="Dastkar <mail@example.com>"
)


def work():
    """Runs the mail worker until nothing is due."""
    from . import mail_worker

    while mail_worker.run_once():
        pass


def outbox(to=None):
    return [m for m in mail.outbox if to is None or m.to == [to]]


def code_in(message):
    return re.search(r"(?m)^(\d{8})$", message.body).group(1)


def fresh(user):
    return User.objects.get(pk=user.pk)


def verified(user):
    User.objects.filter(pk=user.pk).update(email_verified_at=timezone.now())
    return fresh(user)


def phone(user, name):
    return Device.objects.create(
        user=user, installation_id=f"fid-{name}", secret_hash="x" * 64, platform="android", ref=f"ref-{name}",
        session=f"sid-{name}", auth_version=user.auth_version, expires_at=timezone.now() + timezone.timedelta(hours=1),
    )  # fmt: skip


def codes(response):
    return response.json()["error"].get("codes")


class MailCase(ApiTestCase):
    def customer(self, proven=True):
        user = account("customer")
        return verified(user) if proven else user

    def sign_in(self, user, password=PASSWORD):
        r = self.post(LOGIN, {"email": user.email, "password": password})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def send(self, url, session, **data):
        return self.post(url, data, **self.bearer(session["access"]))

    def me(self, session):
        return self.client.get(ME, **self.bearer(session["access"]))

    def assertDead(self, session):
        self.assertEqual(self.me(session).status_code, 401)
        self.assertEqual(self.post(REFRESH, {"refresh": session["refresh"]}).status_code, 401)

    def forgot(self, email):
        r = self.post(FORGOT, {"email": email})
        self.assertEqual(r.status_code, 200, r.content)
        work()
        return r.json()["request"]

    def reset(self, request, code, password=NEW):
        return self.post(RESET, {"request": request, "code": code, "new_password": password})

    def assertInvalidCode(self, response):
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(codes(response), {"code": ["invalid_code"]})

    def rows(self, kind=None):
        rows = EmailRequest.objects.order_by("id")
        return rows.filter(kind=kind) if kind else rows
