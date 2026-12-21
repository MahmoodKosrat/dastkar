"""Sign-in overlapping a suspension, deactivation or deletion, in both arrival orders. A session issued across that
change must not survive it, so reactivating the account brings nothing back."""

import threading
import time
from unittest.mock import patch

from django.contrib.auth import authenticate
from dastkar.throttling import prune
from django.db import connection, transaction
from django.test import TransactionTestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken

from . import services
from .models import AuditLog, User
from .test_api import LOGIN, REFRESH
from .test_rbac import PASSWORD, account

PROFILE = "/api/auth/me/"


class SignInAgainstSuspensionTests(TransactionTestCase):
    def setUp(self):
        prune(everything=True)  # sign-in is rate limited per address and per email
        self.boss = account("super_admin")
        self.user = account("customer")

    def change(self, status="suspended"):
        boss = User.objects.get(pk=self.boss.pk)
        if status == "deleted":
            services.delete_account(boss, self.user.pk)
        else:
            services.change_account(boss, self.user.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": status})

    def sign_in(self, client=None):
        return (client or APIClient()).post(LOGIN, {"email": self.user.email, "password": PASSWORD}, format="json")

    def thread(self, job):
        result = []

        def run():
            try:
                result.append(job())
            except Exception as e:  # noqa: BLE001
                result.append(e)
            finally:
                connection.close()

        t = threading.Thread(target=run)
        t.start()
        return t, result

    def waiting(self, thread):
        """Whether the thread is now waiting on a database lock (False if it finished instead)."""
        for _ in range(200):
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_stat_clear_snapshot()")  # else a transaction keeps seeing its first look
                cursor.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'")
                if cursor.fetchone()[0]:
                    return True
            if not thread.is_alive():
                return False
            time.sleep(0.05)
        return False

    def assertNothingSurvives(self, response):
        """While suspended and after reactivation: no live refresh token, and whatever was answered opens nothing."""
        if response.status_code != 200:
            self.assertEqual((response.status_code, response.json()["error"]["code"]), (401, "invalid_credentials"), response.content)
        if not User.objects.get(pk=self.user.pk).deleted_at:
            self.change("active")
        if response.status_code == 200:
            r = APIClient().post(REFRESH, {"refresh": response.json()["refresh"]}, format="json")
            self.assertEqual(r.status_code, 401, "reactivation resurrected a refresh token")
        if response.status_code != 200 or User.objects.get(pk=self.user.pk).deleted_at:
            self.assertEqual(OutstandingToken.objects.filter(user=self.user, blacklistedtoken__isnull=True).count(), 0)

    def test_a_password_check_that_finished_before_the_change_issues_nothing(self):
        """Sign-in arrives first and is between checking the password and issuing the tokens."""
        for status in ("suspended", "inactive", "deleted"):
            with self.subTest(status):
                prune(everything=True)
                self.user = account("customer")
                checked, go = threading.Event(), threading.Event()

                def paused(*args, **kwargs):
                    user = authenticate(*args, **kwargs)
                    checked.set()
                    go.wait(20)
                    return user

                with patch("rest_framework_simplejwt.serializers.authenticate", paused):
                    t, result = self.thread(self.sign_in)
                    self.assertTrue(checked.wait(20))
                    self.change(status)  # commits while the sign-in is held
                    go.set()
                    t.join(30)
                self.assertNothingSurvives(result[0])

    def test_a_sign_in_during_an_uncommitted_suspension_issues_nothing(self):
        """The suspension arrives first: it has written and revoked, but not committed."""
        with transaction.atomic():
            self.change()
            t, result = self.thread(self.sign_in)
            self.assertTrue(self.waiting(t), f"the sign-in did not wait: {result}")
        t.join(30)
        self.assertNothingSurvives(result[0])

    def test_a_suspension_waits_for_tokens_being_issued_and_then_revokes_them(self):
        """The sign-in holds the account while it issues: the suspension must wait, then see the new token."""
        issued, go = threading.Event(), threading.Event()
        create = OutstandingToken.objects.create

        def paused(**fields):
            row = create(**fields)
            issued.set()
            go.wait(20)
            return row

        with patch.object(OutstandingToken.objects, "create", paused):
            t, result = self.thread(self.sign_in)
            self.assertTrue(issued.wait(20))
            s, changed = self.thread(self.change)
            blocked = self.waiting(s)
            go.set()
            t.join(30)
            s.join(30)
        self.assertTrue(blocked, f"the suspension did not wait: {changed}")
        self.assertEqual((result[0].status_code, changed), (200, [None]))
        self.assertNothingSurvives(result[0])

    def test_existing_sessions_end_with_the_suspension(self):
        client = APIClient()
        first = self.sign_in(client).json()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {first['access']}")
        self.assertEqual(client.get(PROFILE).status_code, 200)
        self.change()
        self.assertEqual(client.get(PROFILE).status_code, 401)
        self.assertEqual(APIClient().post(REFRESH, {"refresh": first["refresh"]}, format="json").status_code, 401)
        self.assertEqual(self.sign_in().status_code, 401)
        self.change("active")
        self.assertEqual(APIClient().post(REFRESH, {"refresh": first["refresh"]}, format="json").status_code, 401)
        self.assertEqual(self.sign_in().status_code, 200)

    def test_an_access_token_from_before_the_suspension_stays_dead_after_reactivation(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.sign_in().json()['access']}")
        self.assertEqual(client.get(PROFILE).status_code, 200)
        self.change()
        self.change("active")
        self.assertEqual(client.get(PROFILE).status_code, 401)

    def test_a_refresh_in_progress_cannot_carry_a_session_past_a_suspension(self):
        """The refresh holds the account while it rotates: the suspension waits, then ends the new session too."""
        first = self.sign_in().json()
        rotated, go = threading.Event(), threading.Event()
        create = OutstandingToken.objects.get_or_create

        def paused(*args, **fields):
            row = create(*args, **fields)
            rotated.set()
            go.wait(20)
            return row

        def refresh():
            return APIClient().post(REFRESH, {"refresh": first["refresh"]}, format="json")

        with patch.object(OutstandingToken.objects, "get_or_create", paused):
            t, result = self.thread(refresh)
            self.assertTrue(rotated.wait(20))
            s, changed = self.thread(self.change)
            blocked = self.waiting(s)
            go.set()
            t.join(30)
            s.join(30)
        self.assertTrue(blocked, f"the suspension did not wait: {changed}")
        self.assertEqual((result[0].status_code, changed), (200, [None]))
        self.change("active")
        session = result[0].json()
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {session['access']}")
        self.assertEqual(client.get(PROFILE).status_code, 401)
        self.assertEqual(APIClient().post(REFRESH, {"refresh": session["refresh"]}, format="json").status_code, 401)
