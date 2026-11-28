from io import StringIO
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError
from django.utils import timezone

from .models import AuditLog, User
from .test_api import LOGIN, ME, PASSWORD, REFRESH, ApiTestCase

NEW_PASSWORD = "Different-Horse-47"
COMMAND = "accounts.management.commands.recover_superadmin"


def make_root(**overrides):
    fields = {
        "email": "root@example.com",
        "full_name": "Root",
        "phone_number": "+9647500000000",
        "password": PASSWORD,
    }
    return User.objects.create_superuser(**fields | overrides)


class SingleSuperAdminTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.root = make_root()

    def assertRootIntact(self):
        root = User.objects.get(pk=self.root.pk)
        self.assertTrue(root.is_superuser and root.is_staff and root.is_active)
        self.assertEqual(User.objects.filter(is_superuser=True).count(), 1)

    def test_a_second_one_cannot_be_created(self):
        with self.assertRaisesMessage(ValidationError, "recover_superadmin"):
            make_root(email="two@example.com", phone_number="+9647500000001")
        self.assertEqual(User.objects.count(), 1)

    def test_command_refuses_a_second_one(self):
        env = {
            "DJANGO_SUPERUSER_EMAIL": "two@example.com",
            "DJANGO_SUPERUSER_FULL_NAME": "Two",
            "DJANGO_SUPERUSER_PHONE_NUMBER": "+9647500000001",
            "DJANGO_SUPERUSER_PASSWORD": PASSWORD,
        }
        with patch.dict("os.environ", env):
            with self.assertRaisesMessage(CommandError, "already exists"):
                call_command("createsuperuser", interactive=False, verbosity=0)
        self.assertRootIntact()

    def test_ordinary_creation_path_cannot_add_one(self):
        with self.assertRaises(ValidationError):
            User.objects.create_user(
                email="two@example.com",
                full_name="Two",
                phone_number="+9647500000001",
                is_staff=True,
                is_superuser=True,
            )
        self.assertRootIntact()

    def test_database_refuses_a_second_one(self):
        other = User.objects.create_user(
            email="two@example.com", full_name="Two", phone_number="+9647500000001"
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.filter(pk=other.pk).update(is_staff=True, is_superuser=True)
        self.assertRootIntact()

    def test_database_refuses_removal(self):
        rows = User.objects.filter(pk=self.root.pk)
        for label, change in [
            ("deactivate", {"is_active": False}),
            ("suspend", {"is_active": False, "suspended_at": timezone.now()}),
            ("soft delete", {"is_active": False, "deleted_at": timezone.now()}),
            ("demote", {"is_superuser": False}),
            ("demote fully", {"is_superuser": False, "is_staff": False}),
        ]:
            with self.subTest(label):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    rows.update(**change)
        self.assertRootIntact()

    def test_it_cannot_be_deleted(self):
        with self.assertRaises(ProtectedError):
            self.root.delete()
        # Even without its audit history, and with plain SQL.
        AuditLog.objects.all().delete()
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.filter(pk=self.root.pk).delete()
        with self.assertRaises(IntegrityError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM accounts_user WHERE id = %s", [self.root.pk]
                )
        self.assertRootIntact()

    def test_ordinary_changes_still_work(self):
        self.root.full_name = "Renamed"
        self.root.save()
        self.assertRootIntact()


class RecoveryTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.root = make_root()

    def recover(self, *answers, terminal=True):
        output = StringIO()
        with patch(f"{COMMAND}.sys.stdin.isatty", return_value=terminal):
            with patch(f"{COMMAND}.getpass.getpass", side_effect=answers):
                call_command("recover_superadmin", stdout=output)
        return output.getvalue()

    def log_in_root(self, password):
        return self.post(LOGIN, {"email": self.root.email, "password": password})

    def test_sets_a_new_password_and_ends_sessions(self):
        tokens = self.log_in_root(PASSWORD).json()
        output = self.recover(NEW_PASSWORD, NEW_PASSWORD)
        self.assertIn(self.root.email, output)
        self.assertNotIn(NEW_PASSWORD, output)
        self.assertEqual(self.log_in_root(PASSWORD).status_code, 401)
        self.assertEqual(self.log_in_root(NEW_PASSWORD).status_code, 200)
        response = self.client.get(ME, **self.bearer(tokens["access"]))
        self.assertError(response, 401, "password_changed")
        response = self.post(REFRESH, {"refresh": tokens["refresh"]})
        self.assertError(response, 401, "token_not_valid")
        entry = AuditLog.objects.first()
        self.assertEqual(entry.action, "super_admin_password_recovered")
        self.assertIsNone(entry.actor)
        self.assertNotIn(NEW_PASSWORD, str(entry.changes))

    def test_refusals_change_nothing(self):
        for answers, message in [
            ((NEW_PASSWORD, "mismatch"), "match"),
            (("1234", "1234"), "short"),
            (("", ""), "short"),
        ]:
            with self.subTest(answers=answers):
                with self.assertRaisesMessage(CommandError, message):
                    self.recover(*answers)
        self.root.refresh_from_db()
        self.assertTrue(self.root.check_password(PASSWORD))
        self.assertEqual(AuditLog.objects.count(), 1)

    def test_needs_an_interactive_terminal(self):
        with self.assertRaisesMessage(CommandError, "terminal"):
            self.recover(NEW_PASSWORD, NEW_PASSWORD, terminal=False)

    def test_there_is_no_http_route(self):
        response = self.post("/api/auth/recover/", {})
        self.assertError(response, 404, "not_found")


class RecoveryWithoutAccountTests(ApiTestCase):
    def test_explains_how_to_create_one(self):
        with patch(f"{COMMAND}.sys.stdin.isatty", return_value=True):
            with self.assertRaisesMessage(CommandError, "createsuperuser"):
                call_command("recover_superadmin")
