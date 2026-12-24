"""The account's authentication version: a suspension, deactivation or deletion ends every session for good, so
reactivating the account never brings one back."""

from unittest.mock import patch

from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework_simplejwt import tokens as library
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken

from . import services
from .models import AuditLog, User
from .test_api import LOGIN, LOGOUT, REFRESH, REGISTER, ApiTestCase
from .test_rbac import PASSWORD, account
from .tokens import VERSION_CLAIM, AccessToken, RefreshToken

ME = "/api/auth/me/"


class SessionCase(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.boss = account("super_admin")
        self.user = account("customer")

    def change(self, status):
        boss = User.objects.get(pk=self.boss.pk)
        if status == "deleted":
            services.delete_account(boss, self.user.pk)
        else:
            services.change_account(boss, self.user.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": status})

    def sign_in(self):
        r = self.client.post(LOGIN, {"email": self.user.email, "password": PASSWORD}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def me(self, access):
        return self.client.get(ME, **self.bearer(access))

    def refresh(self, token):
        return self.client.post(REFRESH, {"refresh": str(token)}, format="json")

    def version(self):
        return User.objects.values_list("auth_version", flat=True).get(pk=self.user.pk)

    def assertDead(self, session):
        self.assertError(self.me(session["access"]), 401, "token_not_valid")
        r = self.refresh(session["refresh"])
        self.assertEqual(r.status_code, 401, r.content)


class InvalidationTests(SessionCase):
    def test_suspension_and_deactivation_end_sessions_for_good(self):
        for status in ("suspended", "inactive"):
            with self.subTest(status):
                old = self.sign_in()
                self.assertEqual(self.me(old["access"]).status_code, 200)
                before = self.version()
                self.change(status)
                self.assertEqual(self.version(), before + 1)
                self.assertEqual(self.me(old["access"]).status_code, 401)
                self.change("active")
                self.assertEqual(self.version(), before + 1)  # reactivation never gives an old version back
                self.assertDead(old)
                new = self.sign_in()
                self.assertEqual(self.me(new["access"]).status_code, 200)
                self.assertEqual(self.refresh(new["refresh"]).status_code, 200)

    def test_deletion_ends_sessions(self):
        old = self.sign_in()
        self.change("deleted")
        self.assertEqual(self.me(old["access"]).status_code, 401)
        self.assertEqual(self.refresh(old["refresh"]).status_code, 401)
        self.assertEqual(self.version(), 1)

    def test_the_database_raises_the_version_and_never_lowers_it(self):
        old = self.sign_in()
        stale = User.objects.get(pk=self.user.pk)
        User.objects.filter(pk=self.user.pk).update(is_active=False)  # a path that is not change_account
        self.assertEqual(self.version(), 1)
        User.objects.filter(pk=self.user.pk).update(is_active=True, auth_version=0)
        self.assertEqual(self.version(), 1)
        stale.save()  # an old copy written whole
        self.assertEqual(self.version(), 1)
        self.assertDead(old)

    def test_other_changes_keep_sessions(self):
        old = self.sign_in()
        boss = User.objects.get(pk=self.boss.pk)
        for changes in ({"full_name": "New Name"}, {"is_artisan": True}, {"is_driver": True}, {"is_driver": False}):
            services.change_account(boss, self.user.pk, AuditLog.Action.ACCOUNT_UPDATED, changes)
        self.assertEqual(self.version(), 0)
        self.assertEqual(self.me(old["access"]).status_code, 200)
        renewed = self.refresh(old["refresh"])
        self.assertEqual(renewed.status_code, 200)
        self.assertEqual(self.refresh(old["refresh"]).status_code, 401)  # still redeemed once
        self.assertEqual(self.client.post(LOGOUT, {"refresh": renewed.json()["refresh"]}, format="json").status_code, 204)
        self.assertEqual(self.refresh(renewed.json()["refresh"]).status_code, 401)


class ClaimTests(SessionCase):
    def claim(self, token):
        return library.UntypedToken(token).get(VERSION_CLAIM)  # a redeemed token can still be read

    def test_every_issued_token_carries_the_accounts_version(self):
        self.change("suspended")
        self.change("active")
        first = self.sign_in()
        renewed = self.refresh(first["refresh"]).json()
        for session in (first, renewed):
            self.assertEqual(self.claim(session["access"]), 1)
            self.assertEqual(self.claim(session["refresh"]), 1)
        r = self.client.post(
            REGISTER, {"email": "new@example.test", "password": PASSWORD, "full_name": "New", "phone_number": "+9647500099999"}, format="json"
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(self.claim(r.json()["access"]), 0)

    def test_tokens_from_before_the_version_existed_are_refused(self):
        legacy = library.RefreshToken.for_user(self.user)
        self.assertNotIn(VERSION_CLAIM, legacy)
        self.assertError(self.me(str(legacy.access_token)), 401, "token_not_valid")
        self.assertError(self.me(str(library.AccessToken.for_user(self.user))), 401, "token_not_valid")
        self.assertError(self.refresh(legacy), 401, "token_not_valid")
        self.assertEqual(self.me(str(AccessToken.for_user(self.user))).status_code, 200)
        self.assertEqual(self.refresh(RefreshToken.for_user(self.user)).status_code, 200)

    def test_checking_the_version_adds_no_query_and_checking_the_session_one(self):
        access = str(AccessToken.for_user(self.user))
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.me(access).status_code, 200)
        lookups = [q for q in queries.captured_queries if 'FROM "accounts_user"' in q["sql"]]
        self.assertEqual(len(lookups), 1, [q["sql"][:80] for q in lookups])
        sessions = [q for q in queries.captured_queries if 'FROM "accounts_usersession"' in q["sql"]]
        self.assertEqual(len(sessions), 1, [q["sql"][:80] for q in sessions])
        self.assertFalse([q for q in queries.captured_queries if "accounts_auditlog" in q["sql"]])


class RecoveryTests(SessionCase):
    def test_recovering_the_super_admin_password_ends_its_sessions(self):
        root = self.boss
        old = RefreshToken.for_user(root)
        with patch("getpass.getpass", return_value="Another-Horse-92"), patch("sys.stdin.isatty", return_value=True):
            from django.core.management import call_command
            from io import StringIO

            call_command("recover_superadmin", stdout=StringIO())
        root.refresh_from_db()
        self.assertEqual(root.auth_version, 1)
        self.assertEqual(self.refresh(old).status_code, 401)
        self.assertEqual(self.me(str(old.access_token)).status_code, 401)


class OutstandingTests(SessionCase):
    def test_sign_in_still_records_and_revokes_its_refresh_tokens(self):
        self.sign_in()
        self.assertEqual(OutstandingToken.objects.filter(user=self.user, blacklistedtoken__isnull=True).count(), 1)
        self.change("suspended")
        self.assertEqual(OutstandingToken.objects.filter(user=self.user, blacklistedtoken__isnull=True).count(), 0)
