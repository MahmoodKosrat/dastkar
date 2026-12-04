import os
from datetime import timedelta
from io import StringIO
from unittest.mock import Mock, patch

from django.contrib.auth import authenticate, get_user_model
from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

User = get_user_model()
PASSWORD = "Correct-Horse-91"
SUPERUSER_ENV = {
    "DJANGO_SUPERUSER_EMAIL": "Root@Example.com",
    "DJANGO_SUPERUSER_FULL_NAME": "Root Admin",
    "DJANGO_SUPERUSER_PHONE_NUMBER": "+9647500000000",
    "DJANGO_SUPERUSER_PASSWORD": PASSWORD,
}


def make_user(**overrides):
    fields = {
        "email": "sara@example.com",
        "full_name": "Sara Ahmed",
        "phone_number": "+9647501234567",
        "password": PASSWORD,
    }
    return User.objects.create_user(**fields | overrides)


def make_superuser(**overrides):
    fields = {
        "email": "root@example.com",
        "full_name": "Root Admin",
        "phone_number": "+9647500000000",
        "password": PASSWORD,
    }
    return User.objects.create_superuser(**fields | overrides)


class UserCreationTests(TestCase):
    def test_new_account_is_an_active_customer(self):
        user = make_user()
        self.assertIsNotNone(user.pk)
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertEqual(user.roles, ["customer"])
        self.assertIsNotNone(user.created_at)
        self.assertIsNotNone(user.updated_at)

    def test_password_is_stored_hashed(self):
        user = make_user()
        user.refresh_from_db()
        self.assertNotIn(PASSWORD, user.password)
        self.assertTrue(user.password.startswith("pbkdf2_sha256$"))
        self.assertTrue(user.check_password(PASSWORD))

    def test_account_without_password_cannot_log_in(self):
        user = make_user(password=None)
        self.assertFalse(user.has_usable_password())

    def test_email_and_name_are_normalised(self):
        user = make_user(email="  Sara@Example.COM ", full_name="  Sara Ahmed  ")
        self.assertEqual(user.email, "sara@example.com")
        self.assertEqual(user.full_name, "Sara Ahmed")

    def test_invalid_values_are_rejected(self):
        for field, value in [
            ("email", ""),
            ("email", "not-an-email"),
            ("full_name", "   "),
            ("phone_number", ""),
            ("phone_number", "07501234567"),
            ("phone_number", "+964 750 123 4567"),
            ("phone_number", "+9647501234567\n"),
        ]:
            with self.subTest(field=field, value=value):
                with self.assertRaises(ValidationError) as caught:
                    make_user(**{field: value})
                self.assertIn(field, caught.exception.message_dict)
        self.assertEqual(User.objects.count(), 0)

    def test_email_is_unique_ignoring_case(self):
        make_user()
        with self.assertRaises(ValidationError) as caught:
            make_user(email="SARA@example.com", phone_number="+9647507654321")
        self.assertIn("email", caught.exception.message_dict)

    def test_phone_number_is_unique(self):
        make_user()
        with self.assertRaises(ValidationError) as caught:
            make_user(email="other@example.com")
        self.assertIn("phone_number", caught.exception.message_dict)

    def test_updated_at_changes_on_save_but_created_at_does_not(self):
        user = make_user()
        old = timezone.now() - timedelta(days=1)
        User.objects.filter(pk=user.pk).update(created_at=old, updated_at=old)
        user.refresh_from_db()

        user.full_name = "Sara A."
        user.save(update_fields=["full_name"])
        user.refresh_from_db()

        self.assertEqual(user.created_at, old)
        self.assertGreater(user.updated_at, old)

    def test_recording_a_login_does_not_change_updated_at(self):
        user = make_user()
        before = user.updated_at
        user.last_login = timezone.now()
        user.save(update_fields=["last_login"])
        user.refresh_from_db()
        self.assertEqual(user.updated_at, before)


class RoleTests(TestCase):
    def test_customer_becomes_artisan_on_the_same_account(self):
        user = make_user()
        user_id = user.pk
        user.is_artisan = True
        user.save(update_fields=["is_artisan"])
        user.refresh_from_db()
        self.assertEqual(user.pk, user_id)
        self.assertEqual(user.roles, ["customer", "artisan"])
        self.assertEqual(User.objects.count(), 1)

    def test_admin_role(self):
        self.assertEqual(make_user(is_staff=True).roles, ["admin"])

    def test_super_admin_role(self):
        user = make_superuser()
        self.assertTrue(user.is_staff and user.is_superuser)
        self.assertEqual(user.roles, ["super_admin"])


class AccountStatusTests(TestCase):
    def test_login_ignores_email_case(self):
        user = make_user()
        self.assertEqual(
            authenticate(username="SARA@Example.com", password=PASSWORD), user
        )

    def test_inactive_account_cannot_authenticate_until_reactivated(self):
        user = make_user(is_active=False)
        credentials = {"username": user.email, "password": PASSWORD}
        self.assertIsNone(authenticate(**credentials))
        user.is_active = True
        user.save()
        self.assertEqual(authenticate(**credentials), user)


class PreferredLanguageTests(TestCase):
    def test_defaults_to_english(self):
        self.assertEqual(make_user().preferred_language, "en")

    def test_kurdish_arabic_and_english_can_be_chosen(self):
        user = make_user()
        for code in ["ckb", "ar", "en"]:
            with self.subTest(code=code):
                user.preferred_language = code
                user.full_clean()
                user.save(update_fields=["preferred_language"])
                user.refresh_from_db()
                self.assertEqual(user.preferred_language, code)

    def test_unsupported_language_is_rejected(self):
        for code in ["", "fr", "EN"]:
            with self.subTest(code=code):
                with self.assertRaises(ValidationError) as caught:
                    make_user(preferred_language=code)
                self.assertIn("preferred_language", caught.exception.message_dict)


class DatabaseConstraintTests(TestCase):
    """queryset.update() skips model validation, so PostgreSQL must refuse these."""

    def test_database_rejects_invalid_rows(self):
        user = make_user()
        make_user(email="other@example.com", phone_number="+9647507654321")
        for changes in [
            {"email": "Sara@example.com"},
            {"email": "no-at-sign"},
            {"email": "other@example.com"},
            {"full_name": "  "},
            {"phone_number": "07501234567"},
            {"phone_number": "+9647507654321"},
            {"is_superuser": True},
            {"is_staff": True, "is_artisan": True},
            {"preferred_language": "fr"},
        ]:
            with self.subTest(changes=changes):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    User.objects.filter(pk=user.pk).update(**changes)


class InitialSuperAdminTests(TestCase):
    def test_password_is_required_and_must_be_strong(self):
        for password in [None, "", "short", "password123", "root@example.com"]:
            with self.subTest(password=password):
                with self.assertRaises(ValidationError):
                    make_superuser(password=password)
        self.assertEqual(User.objects.count(), 0)

    def test_privilege_flags_cannot_be_turned_off(self):
        for flag in ["is_staff", "is_superuser", "is_active"]:
            with self.subTest(flag=flag):
                with self.assertRaises(ValueError):
                    make_superuser(**{flag: False})

    def test_createsuperuser_command_reads_environment(self):
        with patch.dict(os.environ, SUPERUSER_ENV):
            call_command("createsuperuser", interactive=False, verbosity=0)
        user = User.objects.get()
        self.assertEqual(user.email, "root@example.com")
        self.assertEqual(user.roles, ["super_admin"])
        self.assertTrue(user.check_password(PASSWORD))

    def test_createsuperuser_command_refuses_a_weak_password(self):
        env = SUPERUSER_ENV | {"DJANGO_SUPERUSER_PASSWORD": "1234"}
        with patch.dict(os.environ, env), self.assertRaises(CommandError):
            call_command("createsuperuser", interactive=False, verbosity=0)
        self.assertEqual(User.objects.count(), 0)

    def test_prompt_refuses_a_weak_password_even_when_bypass_is_accepted(self):
        terminal = Mock(isatty=Mock(return_value=True))
        with patch("getpass.getpass", return_value="1234"):
            with patch("builtins.input", return_value="y") as answer:
                with self.assertRaises(CommandError):
                    call_command(
                        "createsuperuser",
                        email="root@example.com",
                        full_name="Root Admin",
                        phone_number="+9647500000000",
                        stdin=terminal,
                        stderr=StringIO(),
                        verbosity=0,
                    )
        answer.assert_called_once()
        self.assertEqual(User.objects.count(), 0)
