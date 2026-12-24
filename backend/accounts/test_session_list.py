"""Phase A.5a: one row per sign-in. A token is accepted only while its session has a row, so ending a session deletes
the row; a row is written only when a session starts, never from a token."""

import re
import threading
import uuid
from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt import tokens as library
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from dastkar.throttling import prune
from push import registration as push
from push.models import Device, EndedSession

from . import services
from . import test_sign_in_races as races  # a module import, so its tests are not collected again
from .models import AuditLog, User, UserSession
from .test_api import LOGIN, LOGOUT, REFRESH, REGISTER, ApiTestCase
from .test_rbac import PASSWORD, account
from .tokens import SESSION_CLAIM, VERSION_CLAIM, AccessToken, RefreshToken

ME = "/api/auth/me/"
SESSIONS = "/api/auth/sessions/"


def end_url(ref):
    return f"{SESSIONS}{ref}/end/"
PLATFORM = "HTTP_X_DASTKAR_PLATFORM"


def claim(token, name):
    return library.UntypedToken(str(token)).get(name)  # a redeemed token can still be read


class SessionCase(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.user = account("customer")

    def sign_in(self, user=None, platform=None):
        headers = {PLATFORM: platform} if platform is not None else {}
        r = self.client.post(LOGIN, {"email": (user or self.user).email, "password": PASSWORD}, format="json", **headers)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def me(self, access):
        return self.client.get(ME, **self.bearer(access))

    def refresh(self, token):
        return self.client.post(REFRESH, {"refresh": str(token)}, format="json")

    def row(self, session):
        return UserSession.objects.get(sid=claim(session["refresh"], SESSION_CLAIM))

    def assertDead(self, session):
        self.assertError(self.me(session["access"]), 401, "token_not_valid")
        self.assertError(self.refresh(session["refresh"]), 401, "token_not_valid")


class StartTests(SessionCase):
    def test_each_sign_in_has_its_own_row(self):
        first, second = self.sign_in(), self.sign_in()
        self.assertEqual(UserSession.objects.filter(user=self.user).count(), 2)
        row = self.row(first)
        self.assertEqual((row.user_id, row.auth_version, row.platform), (self.user.pk, 0, "unknown"))
        self.assertEqual(row.expires_at.timestamp(), claim(first["refresh"], "exp"))
        self.assertIsInstance(row.ref, uuid.UUID)
        self.assertNotEqual(row.ref, self.row(second).ref)
        self.assertEqual(claim(first["access"], SESSION_CLAIM), row.sid)

    def test_registering_starts_a_session(self):
        r = self.client.post(
            REGISTER, {"email": "new@example.test", "password": PASSWORD, "full_name": "New", "phone_number": "+9647500099999"},
            format="json", **{PLATFORM: "ios"},
        )  # fmt: skip
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(self.row(r.json()).platform, "ios")

    def test_only_the_three_platforms_are_recorded(self):
        for sent, stored in [
            ("android", "android"), ("ios", "ios"), ("web", "web"), ("Android", "unknown"), (" ios", "unknown"),
            ("windows", "unknown"), ("x" * 5000, "unknown"), ("", "unknown"), (None, "unknown"),
        ]:  # fmt: skip
            with self.subTest(sent=str(sent)[:12]):
                self.assertEqual(self.row(self.sign_in(platform=sent)).platform, stored)

    def test_a_refresh_keeps_the_row_and_moves_its_times(self):
        session = self.sign_in(platform="android")
        row = self.row(session)
        past = timezone.now() - timedelta(days=2)
        UserSession.objects.filter(pk=row.pk).update(last_used_at=past, signed_in_at=past, expires_at=timezone.now() + timedelta(days=1))
        renewed = self.refresh(session["refresh"])
        self.assertEqual(renewed.status_code, 200, renewed.content)
        after = self.row(renewed.json())
        self.assertEqual((UserSession.objects.count(), after.ref, after.platform), (1, row.ref, "android"))
        self.assertEqual(after.signed_in_at, past)
        self.assertGreater(after.last_used_at, past)
        self.assertEqual(after.expires_at.timestamp(), claim(renewed.json()["refresh"], "exp"))


class NoRowTests(SessionCase):
    """A correctly signed token is nothing without its row, and never brings one back."""

    def test_a_session_without_a_row_is_refused_and_not_recreated(self):
        session = self.sign_in()
        UserSession.objects.all().delete()
        self.assertDead(session)
        self.assertEqual(UserSession.objects.count(), 0)

    def test_a_token_from_before_sessions_were_recorded_is_refused(self):
        old = library.RefreshToken.for_user(self.user)  # signed, versioned, but never recorded
        old[VERSION_CLAIM] = self.user.auth_version
        for token in (old, RefreshToken(str(old))):
            self.assertNotIn(SESSION_CLAIM, token)
        self.assertError(self.me(str(old.access_token)), 401, "token_not_valid")
        self.assertError(self.refresh(old), 401, "token_not_valid")
        self.assertEqual(UserSession.objects.count(), 0)

    def test_an_access_token_made_in_code_is_a_real_session_that_can_be_ended(self):
        access = str(AccessToken.for_user(self.user))
        self.assertEqual(self.me(access).status_code, 200)
        self.assertEqual(UserSession.objects.filter(sid=claim(access, SESSION_CLAIM)).count(), 1)
        UserSession.objects.all().delete()
        self.assertError(self.me(access), 401, "token_not_valid")

    def test_when_a_token_runs_out_is_the_tokens_own_business(self):
        """The signed expiry decides. The row's is for listing and pruning: a second clock rule would only make
        authentication depend on the application's time."""
        session = self.sign_in()
        with patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(days=30)):
            self.assertEqual(self.me(session["access"]).status_code, 200)
            self.assertEqual(self.refresh(session["refresh"]).status_code, 200)

    def test_a_row_of_an_earlier_version_is_no_session(self):
        session = self.sign_in()
        UserSession.objects.update(auth_version=self.user.auth_version + 1)
        self.assertDead(session)


class NoBypassTests(SessionCase):
    def test_no_product_code_issues_tokens_except_through_the_sign_in_gate(self):
        """`for_user` writes a session without any check of the account: only `LoginSerializer.get_token` (under the
        account's lock) may call it. Tests and scripts may."""
        root = Path(settings.BASE_DIR)
        calls = []
        for path in root.rglob("*.py"):
            parts = path.relative_to(root).parts
            if parts[0] in (".venv", "e2e") or path.name.startswith("test") or path.name in ("tokens.py", "testing.py", "email_testing.py", "helpers.py"):
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"(RefreshToken|AccessToken|token_class)\.for_user\(", line):
                    calls.append(f"{path.relative_to(root).as_posix()}:{line.strip()}")
        self.assertEqual(calls, ["accounts/serializers.py:return cls.token_class.for_user(fresh, platform=platform)"])


class EndingTests(SessionCase):
    def test_logging_out_ends_the_access_token_at_once_and_only_that_session(self):
        phone, other = self.sign_in(), self.sign_in()
        sid = claim(phone["refresh"], SESSION_CLAIM)
        self.assertEqual(self.client.post(LOGOUT, {"refresh": phone["refresh"]}, format="json").status_code, 204)
        self.assertDead(phone)
        self.assertFalse(UserSession.objects.filter(sid=sid).exists())
        self.assertEqual(self.me(other["access"]).status_code, 200)

    def test_sign_out_others_and_a_password_change_leave_one_session_that_keeps_its_platform_and_sign_in_time(self):
        for path, body in [
            ("/api/auth/logout-others/", {"current_password": PASSWORD}),
            ("/api/auth/password/", {"current_password": PASSWORD, "new_password": "Another-Horse-47"}),
        ]:
            with self.subTest(path):
                UserSession.objects.all().delete()
                mine, other = self.sign_in(platform="android"), self.sign_in(platform="web")
                since = timezone.now() - timedelta(days=3)
                UserSession.objects.filter(sid=claim(mine["refresh"], SESSION_CLAIM)).update(signed_in_at=since)
                r = self.client.post(path, body, format="json", **self.bearer(mine["access"]))
                self.assertEqual(r.status_code, 200, r.content)
                row = UserSession.objects.get()
                self.assertEqual(row.sid, claim(r.json()["refresh"], SESSION_CLAIM))
                self.assertEqual((row.platform, row.signed_in_at), ("android", since))
                self.assertEqual(self.me(r.json()["access"]).status_code, 200)
                for old in (mine, other):
                    self.assertEqual(self.refresh(old["refresh"]).status_code, 401)

    def test_every_way_of_ending_all_sessions_removes_the_rows(self):
        boss = account("super_admin")
        for status in ("suspended", "inactive", "deleted"):
            with self.subTest(status):
                person = account("customer")
                self.sign_in(person)
                actor = User.objects.get(pk=boss.pk)
                if status == "deleted":
                    services.delete_account(actor, person.pk)
                else:
                    services.change_account(actor, person.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": status})
                self.assertFalse(UserSession.objects.filter(user=person).exists())
        with self.subTest("recover_superadmin"):
            RefreshToken.for_user(boss)
            with patch("getpass.getpass", return_value="Another-Horse-92"), patch("sys.stdin.isatty", return_value=True):
                call_command("recover_superadmin", stdout=StringIO())
            self.assertFalse(UserSession.objects.filter(user=boss).exists())


class ListTests(SessionCase):
    def listed(self, session, query=""):
        r = self.client.get(SESSIONS + query, **self.bearer(session["access"]))
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_it_shows_your_own_live_sessions_and_marks_this_one(self):
        other = self.sign_in(platform="ios")
        here = self.sign_in(platform="android")
        self.sign_in(account("customer"))  # somebody else's
        UserSession.objects.filter(pk=claim(other["refresh"], SESSION_CLAIM)).update(last_used_at=timezone.now() - timedelta(days=1))
        body = self.listed(here)
        self.assertEqual(body["count"], 2)
        self.assertEqual([(s["platform"], s["current"]) for s in body["results"]], [("android", True), ("ios", False)])
        for shown in body["results"]:
            self.assertEqual(set(shown), {"ref", "platform", "signed_in_at", "last_used_at", "current"})
        text = str(body)
        for session in (here, other):
            self.assertNotIn(claim(session["refresh"], SESSION_CLAIM), text)  # the tokens' claim is never shown

    def test_an_ended_expired_or_outdated_session_is_not_listed(self):
        here, expired, outdated = self.sign_in(), self.sign_in(), self.sign_in()
        UserSession.objects.filter(pk=claim(expired["refresh"], SESSION_CLAIM)).update(expires_at=timezone.now())
        UserSession.objects.filter(pk=claim(outdated["refresh"], SESSION_CLAIM)).update(auth_version=7)
        self.assertEqual([s["current"] for s in self.listed(here)["results"]], [True])

    def test_it_is_paged_not_cut_and_costs_the_same_for_one_or_many(self):
        here = self.sign_in()
        with CaptureQueriesContext(connection) as one:
            self.listed(here)
        for _ in range(5):
            RefreshToken.for_user(self.user)
        with CaptureQueriesContext(connection) as many:
            body = self.listed(here)
        self.assertEqual((body["count"], len(body["results"])), (6, 6))
        self.assertEqual(len(one.captured_queries), len(many.captured_queries))
        first = self.listed(here, "?page_size=4")
        self.assertEqual((first["count"], len(first["results"])), (6, 4))
        self.assertIsNotNone(first["next"])

    def test_staff_see_their_own_and_a_stranger_sees_nothing(self):
        for role in ("admin", "super_admin"):
            with self.subTest(role):
                self.assertEqual(self.listed(self.sign_in(account(role)))["count"], 1)
        self.assertError(self.client.get(SESSIONS), 401, "not_authenticated")


class EndOneTests(SessionCase):
    def setUp(self):
        super().setUp()
        self.here, self.there = self.sign_in(), self.sign_in(platform="android")

    def ref(self, session):
        return self.row(session).ref

    def end(self, ref, password=PASSWORD, by=None):
        body = {} if password is None else {"current_password": password}
        return self.client.post(end_url(ref), body, format="json", **self.bearer((by or self.here)["access"]))

    def test_it_ends_that_session_and_no_other_at_once(self):
        r = self.end(self.ref(self.there))
        self.assertEqual(r.status_code, 204, r.content)
        self.assertDead(self.there)
        self.assertEqual(self.me(self.here["access"]).status_code, 200)
        self.assertEqual(self.refresh(self.here["refresh"]).status_code, 200)

    def test_its_phone_is_forgotten_and_cannot_be_registered_again(self):
        sid = claim(self.there["refresh"], SESSION_CLAIM)
        Device.objects.create(
            user=self.user, installation_id="fid-there", secret_hash="x" * 64, platform="android", ref="ref-there",
            session=sid, auth_version=0, expires_at=timezone.now() + timedelta(hours=1),
        )  # fmt: skip
        self.assertEqual(self.end(self.ref(self.there)).status_code, 204)
        self.assertFalse(Device.objects.filter(session=sid).exists())
        self.assertTrue(EndedSession.objects.filter(pk=sid).exists())

    def test_a_wrong_or_missing_password_ends_nothing(self):
        for password, codes in [("not-the-password", ["wrong_password"]), (None, ["required"])]:
            r = self.end(self.ref(self.there), password)
            self.assertError(r, 400, "validation_error", ["current_password"])
            self.assertEqual(r.json()["error"]["codes"]["current_password"], codes)
        self.assertEqual(self.me(self.there["access"]).status_code, 200)

    def test_someone_elses_session_is_not_found_whatever_the_password(self):
        stranger = account("customer")
        theirs = self.sign_in(stranger)
        ref = self.ref(theirs)
        for password in (PASSWORD, "not-the-password", None):
            self.assertError(self.end(ref, password), 404, "not_found")
        for unknown in (uuid.uuid4(), "1", "../me"):
            self.assertEqual(self.end(unknown).status_code, 404, unknown)
        self.assertEqual(self.me(theirs["access"]).status_code, 200)

    def test_the_session_in_use_is_refused_before_the_password(self):
        for password in (PASSWORD, "not-the-password", None):
            r = self.end(self.ref(self.here), password)
            self.assertError(r, 400, "validation_error", ["non_field_errors"])
            self.assertEqual(r.json()["error"]["codes"]["non_field_errors"], ["current_session"])
        self.assertEqual(self.me(self.here["access"]).status_code, 200)

    def test_the_super_admin_may_look_but_not_end_and_is_told_so_before_the_password(self):
        root = account("super_admin")
        here, there = self.sign_in(root), self.sign_in(root)
        for password in (PASSWORD, "not-the-password", None):
            self.assertError(self.end(self.ref(there), password, by=here), 403, "permission_denied")
        self.assertEqual(self.me(there["access"]).status_code, 200)

    def test_an_admin_ends_their_own(self):
        boss = account("admin")
        here, there = self.sign_in(boss), self.sign_in(boss)
        self.assertEqual(self.end(self.ref(there), by=here).status_code, 204)
        self.assertDead(there)

    def test_ending_it_twice_says_it_is_not_there(self):
        ref = self.ref(self.there)
        self.assertEqual(self.end(ref).status_code, 204)
        self.assertError(self.end(ref), 404, "not_found")

    def test_an_ended_session_ends_nothing_itself(self):
        self.assertEqual(self.end(self.ref(self.there)).status_code, 204)
        self.assertError(self.end(self.ref(self.here), by=self.there), 401, "token_not_valid")

    def test_password_guesses_are_limited(self):
        ref = self.ref(self.there)
        for _ in range(10):
            self.assertEqual(self.end(ref, "not-the-password").status_code, 400)
        self.assertError(self.end(ref), 429, "throttled")


class ChangePasswordCommandTests(SessionCase):
    """Django's `changepassword` ends every session, as a password reset does (`accounts` overrides the command)."""

    NEW = "Changed-Horse-57"

    def change(self, user=None, typed=None):
        with patch("getpass.getpass", side_effect=typed or [self.NEW, self.NEW]):
            call_command("changepassword", (user or self.user).email, stdout=StringIO(), stderr=StringIO())

    def version(self):
        return User.objects.values_list("auth_version", flat=True).get(pk=self.user.pk)

    def test_old_access_and_refresh_tokens_are_refused_and_the_sessions_removed(self):
        first, second, before = self.sign_in(), self.sign_in(), self.version()
        self.change()
        for session in (first, second):
            self.assertEqual(self.me(session["access"]).status_code, 401)
            self.assertError(self.refresh(session["refresh"]), 401, "token_not_valid")
        self.assertFalse(UserSession.objects.filter(user=self.user).exists())
        self.assertEqual(self.version(), before + 1)
        self.assertTrue(User.objects.get(pk=self.user.pk).check_password(self.NEW))

    def test_a_change_that_does_not_happen_ends_nothing(self):
        session, before = self.sign_in(), self.version()
        with self.assertRaises(CommandError):
            self.change(typed=[self.NEW, "Other-Horse-58"] * 3)
        self.assertEqual(self.me(session["access"]).status_code, 200)
        self.assertEqual((self.version(), UserSession.objects.filter(user=self.user).count()), (before, 1))

    def test_nobody_else_is_signed_out(self):
        other = self.sign_in(account("customer"))
        self.change()
        self.assertEqual(self.me(other["access"]).status_code, 200)

    def test_the_super_admin_s_sessions_end_too_and_the_role_stays(self):
        root = account("super_admin")
        session = self.sign_in(root)
        self.change(root)
        self.assertError(self.refresh(session["refresh"]), 401, "token_not_valid")
        root.refresh_from_db()
        self.assertTrue(root.is_superuser and root.is_staff and root.is_active)
        self.assertEqual(User.objects.filter(is_superuser=True).count(), 1)

    def test_a_password_change_in_the_app_still_raises_the_version_once_and_keeps_this_session(self):
        here, _, before = self.sign_in(), self.sign_in(), self.version()
        body = {"current_password": PASSWORD, "new_password": self.NEW}
        r = self.client.post("/api/auth/password/", body, format="json", **self.bearer(here["access"]))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.version(), before + 1)
        self.assertEqual(self.me(r.json()["access"]).status_code, 200)
        self.assertEqual(UserSession.objects.filter(user=self.user).count(), 1)


class ChangePasswordPromptTests(TransactionTestCase):
    """Real transactions: the command must not hold any open while a person types."""

    NEW = "Changed-Horse-57"

    def change(self, user, while_typing):
        def typed(*args, **kwargs):
            while_typing()
            return self.NEW

        with patch("getpass.getpass", side_effect=typed):
            call_command("changepassword", user.email, stdout=StringIO(), stderr=StringIO())

    def test_no_transaction_and_no_lock_on_the_accounts_is_held_at_either_prompt(self):
        user, seen = account("customer"), []

        def look():
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT count(*) FROM pg_locks WHERE pid = pg_backend_pid() AND relation = 'accounts_user'::regclass"
                )
                seen.append((connection.in_atomic_block, cursor.fetchone()[0]))

        self.change(user, look)
        self.assertEqual(seen, [(False, 0), (False, 0)])

    def test_what_was_changed_while_the_password_was_typed_is_not_undone(self):
        user = account("customer")
        self.change(user, lambda: User.objects.filter(pk=user.pk).update(is_active=False))
        user.refresh_from_db()
        self.assertEqual((user.is_active, user.check_password(self.NEW)), (False, True))


class CleanupTests(SessionCase):
    def sessions(self):
        return set(UserSession.objects.values_list("sid", flat=True))

    def test_expired_sessions_are_pruned_and_all_of_them_after_a_restore(self):
        live, old = self.sign_in(), self.sign_in()
        UserSession.objects.filter(pk=claim(old["refresh"], SESSION_CLAIM)).update(expires_at=timezone.now())
        call_command("prune_sessions", stdout=StringIO())
        self.assertEqual(self.sessions(), {claim(live["refresh"], SESSION_CLAIM)})
        call_command("prune_sessions", "--all", stdout=StringIO())
        self.assertEqual(self.sessions(), set())
        self.assertDead(live)

    def test_a_database_from_before_the_table_is_left_alone(self):
        self.sign_in()
        out = StringIO()
        with patch.object(connection.introspection, "table_names", return_value=[]):
            call_command("prune_sessions", "--all", stdout=out)
        self.assertIn("No session table", out.getvalue())
        self.assertEqual(len(self.sessions()), 1)

    def test_a_browser_may_send_the_platform_header(self):
        self.assertIn("x-dastkar-platform", settings.CORS_ALLOW_HEADERS)


class RaceTests(TransactionTestCase):
    """Ending a session against what that session, or another, is doing at the same moment. Each order is forced by
    holding the first one open inside its transaction, after it has taken the account's lock."""

    thread = races.SignInAgainstSuspensionTests.thread
    waiting = races.SignInAgainstSuspensionTests.waiting

    def setUp(self):
        prune(everything=True)
        self.user = account("customer")
        self.here, self.there = self.sign_in(), self.sign_in()

    def sign_in(self):
        r = APIClient().post(LOGIN, {"email": self.user.email, "password": PASSWORD}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def as_(self, session):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {session['access']}")
        return client

    def refresh(self, session):
        return APIClient().post(REFRESH, {"refresh": session["refresh"]}, format="json")

    def logout(self, session):
        return APIClient().post(LOGOUT, {"refresh": session["refresh"]}, format="json")

    def end(self, by, target):
        ref = UserSession.objects.get(sid=claim(target["refresh"], SESSION_CLAIM)).ref
        return lambda: self.as_(by).post(end_url(ref), {"current_password": PASSWORD}, format="json")

    def change_password(self, session):
        body = {"current_password": PASSWORD, "new_password": "Another-Horse-47"}
        return self.as_(session).post("/api/auth/password/", body, format="json")

    def alive(self, session):
        return self.as_(session).get(ME).status_code == 200

    def in_order(self, first, second, owner, name):
        """Runs `first` up to the call of `owner.name` inside its transaction, then `second`, which must wait for it.
        Returns both answers."""
        held, go = threading.Event(), threading.Event()
        real = getattr(owner, name)

        def paused(*args, **kwargs):
            result = real(*args, **kwargs)
            if not held.is_set():
                held.set()
                go.wait(20)
            return result

        with patch.object(owner, name, paused):
            a, one = self.thread(first)
            self.assertTrue(held.wait(20), f"the first did not get there: {one}")
            b, two = self.thread(second)
            blocked = self.waiting(b)
            go.set()
            a.join(30)
            b.join(30)
        self.assertTrue(blocked, f"the second did not wait: {two}")
        return one[0], two[0]

    def test_a_refresh_first_and_the_new_tokens_end_with_the_session(self):
        end = self.end(self.here, self.there)
        refreshed, ended = self.in_order(lambda: self.refresh(self.there), end, OutstandingToken.objects, "get_or_create")
        self.assertEqual((refreshed.status_code, ended.status_code), (200, 204), (refreshed.content, ended.content))
        self.assertFalse(self.alive(refreshed.json()))
        self.assertEqual(self.refresh(refreshed.json()).status_code, 401)

    def test_an_ending_first_and_the_refresh_gets_nothing(self):
        end = self.end(self.here, self.there)
        ended, refreshed = self.in_order(end, lambda: self.refresh(self.there), push, "session_ended")
        self.assertEqual((ended.status_code, refreshed.status_code), (204, 401), (ended.content, refreshed.content))
        self.assertEqual(UserSession.objects.count(), 1)

    def test_an_ending_first_and_the_ended_sessions_password_change_is_refused(self):
        """The change passed authentication while the ending had not committed; it is judged again under the lock."""
        end = self.end(self.here, self.there)
        ended, changed = self.in_order(end, lambda: self.change_password(self.there), push, "session_ended")
        self.assertEqual((ended.status_code, changed.status_code), (204, 401), (ended.content, changed.content))
        self.assertTrue(User.objects.get(pk=self.user.pk).check_password(PASSWORD))
        self.assertTrue(self.alive(self.here))

    def test_a_password_change_first_and_the_ending_is_refused(self):
        end = self.end(self.here, self.there)
        changed, ended = self.in_order(lambda: self.change_password(self.there), end, push, "restarted")
        self.assertEqual((changed.status_code, ended.status_code), (200, 401), (changed.content, ended.content))
        self.assertTrue(self.alive(changed.json()))
        self.assertFalse(self.alive(self.here))
        self.assertEqual(UserSession.objects.count(), 1)

    def test_two_sessions_ending_each_other_leave_the_first(self):
        for name, first, second in [("here first", "here", "there"), ("there first", "there", "here")]:
            with self.subTest(name):
                prune(everything=True)
                UserSession.objects.all().delete()
                self.here, self.there = self.sign_in(), self.sign_in()
                one, two = getattr(self, first), getattr(self, second)
                won, lost = self.in_order(self.end(one, two), self.end(two, one), push, "session_ended")
                self.assertEqual((won.status_code, lost.status_code), (204, 401), (won.content, lost.content))
                self.assertEqual((self.alive(one), self.alive(two)), (True, False))

    def test_a_refresh_first_and_logging_out_the_old_token_is_refused(self):
        refreshed, out = self.in_order(
            lambda: self.refresh(self.there), lambda: self.logout(self.there), OutstandingToken.objects, "get_or_create"
        )  # fmt: skip
        self.assertEqual((refreshed.status_code, out.status_code), (200, 401), (refreshed.content, out.content))
        self.assertTrue(self.alive(refreshed.json()))

    def test_logging_out_first_and_the_refresh_gets_nothing_back(self):
        out, refreshed = self.in_order(
            lambda: self.logout(self.there), lambda: self.refresh(self.there), BlacklistedToken.objects, "get_or_create"
        )  # fmt: skip
        self.assertEqual((out.status_code, refreshed.status_code), (204, 401), (out.content, refreshed.content))
        self.assertEqual(UserSession.objects.count(), 1)
