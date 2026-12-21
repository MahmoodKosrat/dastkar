"""Simultaneous requests and hostile input."""

import threading
from unittest.mock import patch

from dastkar.throttling import prune
from django.db import OperationalError, connection, transaction
from django.test import TransactionTestCase
from rest_framework.test import APIClient
from accounts.tokens import RefreshToken

from .models import User
from .test_api import LOGIN, REFRESH, ApiTestCase


def make_user():
    return User.objects.create_user(
        email="race@example.com", full_name="Race", phone_number="+9647500000009"
    )


class SimultaneousRefreshTests(TransactionTestCase):
    """Needs real commits, so each thread sees the others' work."""

    def refresh_in_thread(self, token, codes, start):
        def run():
            start.wait()
            try:
                response = APIClient().post(
                    REFRESH, {"refresh": token}, format="json"
                )
                codes.append(response.status_code)
            finally:
                connection.close()

        thread = threading.Thread(target=run)
        thread.start()
        return thread

    def test_one_refresh_token_is_redeemed_once(self):
        user = make_user()
        for _ in range(8):
            prune(everything=True)
            token = str(RefreshToken.for_user(user))
            codes, start = [], threading.Barrier(4)
            threads = [self.refresh_in_thread(token, codes, start) for _ in range(4)]
            for thread in threads:
                thread.join(timeout=30)
            self.assertEqual(sorted(codes), [200, 401, 401, 401])

    def test_refresh_waits_for_a_change_to_the_account(self):
        user = make_user()
        prune(everything=True)
        token = str(RefreshToken.for_user(user))
        codes, start = [], threading.Barrier(2)
        with transaction.atomic():
            # What suspending an account does: lock the row, then change it.
            locked = User.objects.select_for_update(no_key=True).get(pk=user.pk)
            thread = self.refresh_in_thread(token, codes, start)
            start.wait()
            thread.join(timeout=0.5)
            self.assertEqual(codes, [], "refresh did not wait for the change")
            locked.is_active = False
            locked.save(update_fields=["is_active"])
        thread.join(timeout=30)
        self.assertEqual(codes, [401])


class DatabaseOutageTests(ApiTestCase):
    def test_answers_quickly_with_json_and_logs_the_cause(self):
        error = OperationalError("secret connection detail")
        with patch("accounts.models.UserManager.get_by_natural_key", side_effect=error):
            with self.assertLogs("dastkar.errors", "ERROR"):
                response = self.client.post(
                    LOGIN, {"email": "a@b.com", "password": "x"}, format="json"
                )
        self.assertError(response, 503, "service_unavailable")
        self.assertNotIn(b"secret", response.content)


class HostileInputTests(ApiTestCase):
    def test_deeply_nested_json_is_a_bad_request(self):
        body = b"[" * 60_000 + b"]" * 60_000  # deeper than Python reads, within the size limit
        response = self.client.post(LOGIN, body, content_type="application/json")
        self.assertError(response, 400, "parse_error")
