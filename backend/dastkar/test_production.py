"""What a server without `DEBUG` must have before it starts, what it logs, and the record of security actions."""

import json
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.db import transaction
from django.test import SimpleTestCase, TransactionTestCase, override_settings

from accounts.models import AuditLog
from accounts.test_rbac import account
from dastkar.checks import production_errors

ROOT = Path(__file__).resolve().parent.parent
MEDIA, PRIVATE = str(Path.cwd().anchor + "srv/media"), str(Path.cwd().anchor + "srv/private")

SECURITY_LOG = str(Path.cwd().anchor + "var/log/dastkar-security.log")

GOOD = {
    "DEBUG": False,
    "SECRET_KEY": "k" * 30 + "0123456789abcdefghij",
    "ALLOWED_HOSTS": ["pilot.example.org"],
    "TRUSTED_PROXIES": ["10.0.0.0/24"],
    "NUM_PROXIES": 1,
}


class EnvironmentTests(SimpleTestCase):
    def errors(self, env=None, **changes):
        env = {"DJANGO_NUM_PROXIES": "1", "DJANGO_MEDIA_ROOT": MEDIA, "DJANGO_PRIVATE_MEDIA_ROOT": PRIVATE,
               "DJANGO_SECURITY_LOG": SECURITY_LOG, **(env or {})}  # fmt: skip
        database = {"default": {**settings.DATABASES["default"], "PASSWORD": changes.pop("password", "a-long-password")}}
        values = {**GOOD, "DATABASES": database, "MEDIA_ROOT": Path(env["DJANGO_MEDIA_ROOT"] or "."),
                  "PRIVATE_MEDIA_ROOT": Path(env["DJANGO_PRIVATE_MEDIA_ROOT"] or "."), "SECURITY_LOG": env["DJANGO_SECURITY_LOG"],
                  **changes}  # fmt: skip
        with override_settings(**values), patch.dict(os.environ, env):
            return " | ".join(production_errors())

    def test_a_complete_environment_passes_and_development_is_not_judged(self):
        self.assertEqual(self.errors(), "")
        self.assertEqual(self.errors(DEBUG=True, SECRET_KEY="x", ALLOWED_HOSTS=["*"]), "")

    def test_each_unsafe_value_is_named(self):
        for name, kwargs in [
            ("DJANGO_SECRET_KEY", {"SECRET_KEY": "change-me" + "x" * 60}),
            ("DJANGO_SECRET_KEY", {"SECRET_KEY": "short"}),
            ("POSTGRES_PASSWORD", {"password": "change-me"}),
            ("DJANGO_ALLOWED_HOSTS", {"ALLOWED_HOSTS": []}),
            ("DJANGO_ALLOWED_HOSTS", {"ALLOWED_HOSTS": ["*"]}),
            ("DJANGO_NUM_PROXIES", {"env": {"DJANGO_NUM_PROXIES": ""}}),
            ("DJANGO_TRUSTED_PROXIES", {"TRUSTED_PROXIES": []}),
            ("DJANGO_TRUSTED_PROXIES", {"TRUSTED_PROXIES": ["0.0.0.0/0"]}),
            ("DJANGO_TRUSTED_PROXIES", {"TRUSTED_PROXIES": ["proxy"]}),
            ("DJANGO_MEDIA_ROOT", {"env": {"DJANGO_MEDIA_ROOT": ""}}),
            ("DJANGO_PRIVATE_MEDIA_ROOT", {"env": {"DJANGO_PRIVATE_MEDIA_ROOT": "private"}}),
            ("inside", {"env": {"DJANGO_PRIVATE_MEDIA_ROOT": str(Path(MEDIA) / "private")}}),
            ("DJANGO_SECURITY_LOG", {"env": {"DJANGO_SECURITY_LOG": ""}}),
            ("DJANGO_SECURITY_LOG", {"env": {"DJANGO_SECURITY_LOG": "security.log"}}),
            ("DJANGO_EMAIL_DELIVERY", {"EMAIL_DELIVERY": "sendmail"}),
            ("DJANGO_EMAIL_CODE_KEY", {"EMAIL_DELIVERY": "smtp", "EMAIL_CODE_KEY": "short"}),
            ("DJANGO_EMAIL_CODE_KEY", {"EMAIL_DELIVERY": "smtp", "EMAIL_CODE_KEY": GOOD["SECRET_KEY"]}),
            ("DJANGO_EMAIL_DAILY", {"EMAIL_BUDGETS": {"notices": -1, "resets": 1, "codes": 1}}),
            ("DJANGO_EMAIL_DAILY_PER_ACCOUNT", {"EMAIL_DAILY_PER_ACCOUNT": 0}),
        ]:
            with self.subTest(name, **{k: str(v)[:30] for k, v in kwargs.items()}):
                self.assertIn(name, self.errors(**kwargs))

    def start(self, **env):
        """Imports the WSGI application in a fresh interpreter, as a server does."""
        base = {
            "DJANGO_DEBUG": "false", "DJANGO_SECRET_KEY": GOOD["SECRET_KEY"], "DJANGO_ALLOWED_HOSTS": "pilot.example.org",
            "DJANGO_NUM_PROXIES": "1", "DJANGO_TRUSTED_PROXIES": "10.0.0.0/24", "DJANGO_MEDIA_ROOT": MEDIA,
            "DJANGO_PRIVATE_MEDIA_ROOT": PRIVATE, "POSTGRES_PASSWORD": "a-long-password",
            "DJANGO_SECURITY_LOG": str(Path(tempfile.gettempdir()) / "dastkar-start-test-security.log"),
        }  # fmt: skip
        code = (
            "import dastkar.wsgi; from django.conf import settings as s;"
            "print(s.SECURE_SSL_REDIRECT, s.SECURE_HSTS_SECONDS > 0, s.SECURE_PROXY_SSL_HEADER[0])"
        )
        return subprocess.run(
            [sys.executable, "-c", code], cwd=ROOT, env={**os.environ, **base, **env}, capture_output=True, text=True,
            timeout=120,
        )  # fmt: skip

    def test_the_server_starts_hardened_or_not_at_all(self):
        good = self.start()
        self.assertEqual((good.returncode, good.stdout.split()), (0, ["True", "True", "HTTP_X_FORWARDED_PROTO"]), good.stderr)
        bad = self.start(DJANGO_ALLOWED_HOSTS="*")
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("DJANGO_ALLOWED_HOSTS", bad.stderr)
        self.assertNotIn(GOOD["SECRET_KEY"], bad.stderr)


class SecurityLogFileTests(SimpleTestCase):
    def test_the_record_also_goes_to_the_named_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "security.log")
            code = "import django, logging; django.setup(); logging.getLogger('dastkar.security').info('audit {\"id\": 1}')"
            run = subprocess.run(
                [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120,
                env={**os.environ, "DJANGO_SETTINGS_MODULE": "dastkar.settings", "DJANGO_SECURITY_LOG": str(path)},
            )  # fmt: skip
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn('INFO dastkar.security audit {"id": 1}', path.read_text(encoding="utf-8"))


class LoggingTests(SimpleTestCase):
    def test_a_server_error_is_printed_without_debug(self):
        logger, found = logging.getLogger("django.request"), []
        self.assertTrue(logger.isEnabledFor(logging.ERROR))
        while logger:
            found += [h for h in logger.handlers if type(h) is logging.StreamHandler and not h.filters]
            logger = logger.parent if logger.propagate else None
        self.assertTrue(found)


class SecurityRecordTests(TransactionTestCase):
    """A line outside the database for each audited action, so a restore can be followed by doing them again."""

    def entry(self, boss, target):
        return AuditLog.objects.create(
            actor=boss, target=target, action=AuditLog.Action.ACCOUNT_UPDATED,
            changes={"status": ["active", "suspended"], "email": ["old@x.example", "new@x.example"], "reason": "private words"},
        )  # fmt: skip

    def test_a_committed_action_leaves_one_line_without_personal_data(self):
        boss, target = account("super_admin"), account("customer")
        with self.assertLogs("dastkar.security", "INFO") as logs:
            entry = self.entry(boss, target)
        line = json.loads(logs.records[0].getMessage().split(" ", 1)[1])
        self.assertEqual(
            (line["id"], line["action"], line["actor"], line["target"], line["changes"]),
            (entry.pk, "account_updated", boss.pk, target.pk, {"status": ["active", "suspended"]}),
        )

    def test_an_action_that_is_rolled_back_leaves_none(self):
        boss, target = account("super_admin"), account("customer")
        with self.assertNoLogs("dastkar.security"):
            with self.assertRaises(RuntimeError), transaction.atomic():
                self.entry(boss, target)
                raise RuntimeError
