"""No refresh token is stored: the application writes an empty text on every path, and a database trigger blanks
whatever else arrives. Revocation works by the token's id, so it is unaffected."""

from contextlib import contextmanager
from unittest.mock import patch

from django.utils import timezone
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from .test_api import LOGIN, LOGOUT, REFRESH, ApiTestCase
from .test_rbac import PASSWORD, account


@contextmanager
def written():
    """What the application hands the database for `OutstandingToken.token`, before any trigger."""
    values = []
    create, get_or_create = OutstandingToken.objects.create, OutstandingToken.objects.get_or_create

    def on_create(**fields):
        values.append(fields["token"])
        return create(**fields)

    def on_get_or_create(defaults=None, **lookup):
        values.append((defaults or {})["token"])
        return get_or_create(defaults=defaults, **lookup)

    with patch.object(OutstandingToken.objects, "create", on_create), patch.object(
        OutstandingToken.objects, "get_or_create", on_get_or_create
    ):
        yield values


class TokenStorageTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.user = account("customer")

    def sign_in(self):
        return self.post(LOGIN, {"email": self.user.email, "password": PASSWORD}).json()

    def stored(self):
        return list(OutstandingToken.objects.filter(user=self.user).values_list("token", flat=True))

    def test_sign_in_rotation_and_logout_never_hand_the_token_to_the_database(self):
        with written() as values:
            first = self.sign_in()
            second = self.post(REFRESH, {"refresh": first["refresh"]}).json()
            self.assertEqual(self.post(LOGOUT, {"refresh": second["refresh"]}).status_code, 204)
        self.assertEqual(set(values), {""})
        self.assertGreaterEqual(len(values), 3)
        self.assertEqual(set(self.stored()), {""})
        for dead in (first["refresh"], second["refresh"]):  # rotated away, and signed out
            self.assertEqual(self.post(REFRESH, {"refresh": dead}).status_code, 401)

    def test_logout_of_a_token_with_no_row_stores_nothing_and_still_revokes(self):
        tokens = self.sign_in()
        OutstandingToken.objects.all().delete()
        with written() as values:
            self.assertEqual(self.post(LOGOUT, {"refresh": tokens["refresh"]}).status_code, 204)
        self.assertEqual(values, [""])
        self.assertEqual(BlacklistedToken.objects.count(), 1)
        self.assertEqual(self.post(REFRESH, {"refresh": tokens["refresh"]}).status_code, 401)

    def test_the_database_blanks_whatever_else_is_written(self):
        row = OutstandingToken.objects.create(user=self.user, jti="a", token="raw.token.text", expires_at=timezone.now())
        row.refresh_from_db()
        self.assertEqual(row.token, "")
        OutstandingToken.objects.filter(pk=row.pk).update(token="raw.token.text")
        row.refresh_from_db()
        self.assertEqual(row.token, "")
