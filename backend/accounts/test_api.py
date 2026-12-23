from datetime import timedelta
from unittest.mock import patch

from dastkar.throttling import prune
from django.db import IntegrityError
from rest_framework.test import APITestCase
from rest_framework.throttling import SimpleRateThrottle
from accounts.tokens import AccessToken, RefreshToken

from .models import User

PASSWORD = "Correct-Horse-91"
REGISTER = "/api/auth/register/"
LOGIN = "/api/auth/login/"
REFRESH = "/api/auth/refresh/"
LOGOUT = "/api/auth/logout/"
ME = "/api/auth/me/"
PROFILE_KEYS = {
    "id",
    "email",
    "full_name",
    "phone_number",
    "preferred_language",
    "roles",
    "permissions",
    "created_at",
    "updated_at",
    "email_status",  # these two: own profile only
    "recovery_open",
}


class ApiTestCase(APITestCase):
    def setUp(self):
        prune(everything=True)  # throttle counters live in the cache

    def post(self, url, data, **extra):
        return self.client.post(url, data, format="json", **extra)

    def registration(self, **overrides):
        return {
            "email": "sara@example.com",
            "full_name": "Sara Ahmed",
            "phone_number": "+9647501234567",
            "password": PASSWORD,
        } | overrides

    def make_user(self, **overrides):
        return User.objects.create_user(**self.registration(**overrides))

    def log_in(self, email="sara@example.com", password=PASSWORD):
        return self.post(LOGIN, {"email": email, "password": password})

    def bearer(self, token):
        return {"HTTP_AUTHORIZATION": f"Bearer {token}"}

    def assertError(self, response, status, code, fields=()):
        self.assertEqual(response.status_code, status, response.content)
        body = response.json()
        self.assertEqual(set(body), {"error"})
        error = body["error"]
        self.assertEqual(error["code"], code, error)
        self.assertTrue(error["message"])
        for field in fields:
            self.assertIn(field, error["fields"])
            self.assertIsInstance(error["fields"][field], list)


class RegistrationTests(ApiTestCase):
    def test_creates_customer_and_returns_tokens(self):
        response = self.post(REGISTER, self.registration())
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual(set(body), {"user", "access", "refresh"})
        self.assertEqual(set(body["user"]), PROFILE_KEYS)
        self.assertEqual(body["user"]["roles"], ["customer"])
        user = User.objects.get()
        self.assertTrue(user.password.startswith("pbkdf2_sha256$"))
        self.assertTrue(user.check_password(PASSWORD))
        me = self.client.get(ME, **self.bearer(body["access"]))
        self.assertEqual(me.status_code, 200)

    def test_normalises_email_and_local_phone_number(self):
        response = self.post(
            REGISTER,
            self.registration(
                email=" Sara@Example.COM ",
                phone_number="0750 123-4567",
                preferred_language="ckb",
            ),
        )
        self.assertEqual(response.status_code, 201, response.content)
        user = response.json()["user"]
        self.assertEqual(user["email"], "sara@example.com")
        self.assertEqual(user["phone_number"], "+9647501234567")
        self.assertEqual(user["preferred_language"], "ckb")

    def test_password_spaces_are_kept(self):
        password = "  spaced Horse 91  "
        self.assertEqual(
            self.post(REGISTER, self.registration(password=password)).status_code, 201
        )
        self.assertEqual(self.log_in(password=password).status_code, 200)

    def test_privileged_fields_are_refused(self):
        for field in ["is_staff", "is_superuser", "is_artisan", "is_active", "roles"]:
            with self.subTest(field=field):
                response = self.post(REGISTER, self.registration(**{field: True}))
                self.assertError(response, 400, "validation_error", [field])
        self.assertEqual(User.objects.count(), 0)

    def test_required_fields(self):
        self.assertError(
            self.post(REGISTER, {}),
            400,
            "validation_error",
            ["email", "full_name", "phone_number", "password"],
        )

    def test_invalid_input(self):
        for field, value in [
            ("email", "not-an-email"),
            ("email", "a\u0000@example.com"),
            ("full_name", "   "),
            ("full_name", "x" * 151),
            ("phone_number", "12345"),
            ("preferred_language", "fr"),
            ("password", "x1!" * 50),
        ]:
            with self.subTest(field=field, value=value):
                prune(everything=True)
                response = self.post(REGISTER, self.registration(**{field: value}))
                self.assertError(response, 400, "validation_error", [field])
        self.assertEqual(User.objects.count(), 0)

    def test_weak_passwords(self):
        for password in [
            "Ab1!",
            "password123",
            "84736251940",
            "sara@example.com",
            "+9647501234567",
        ]:
            with self.subTest(password=password):
                prune(everything=True)
                response = self.post(REGISTER, self.registration(password=password))
                self.assertError(response, 400, "validation_error", ["password"])
        self.assertEqual(User.objects.count(), 0)

    def test_duplicate_email_ignores_case(self):
        self.make_user()
        response = self.post(
            REGISTER,
            self.registration(email="SARA@example.com", phone_number="+9647507654321"),
        )
        self.assertError(response, 400, "validation_error", ["email"])
        self.assertEqual(User.objects.count(), 1)

    def test_duplicate_phone_in_another_format(self):
        self.make_user()
        response = self.post(
            REGISTER,
            self.registration(email="other@example.com", phone_number="07501234567"),
        )
        self.assertError(response, 400, "validation_error", ["phone_number"])
        self.assertEqual(User.objects.count(), 1)

    def test_simultaneous_duplicate_is_not_a_server_error(self):
        with patch.object(User.objects, "create_user", side_effect=IntegrityError):
            response = self.post(REGISTER, self.registration())
        self.assertError(response, 400, "validation_error", ["non_field_errors"])

    def test_body_must_be_a_json_object(self):
        self.assertError(self.post(REGISTER, [1, 2]), 400, "validation_error")
        response = self.client.post(REGISTER, "{bad", content_type="application/json")
        self.assertError(response, 400, "parse_error")
        response = self.client.post(REGISTER, {"email": "a@b.com"})  # form data
        self.assertError(response, 415, "unsupported_media_type")

    def test_stale_token_header_is_ignored(self):
        response = self.post(REGISTER, self.registration(), **self.bearer("junk"))
        self.assertEqual(response.status_code, 201, response.content)


class LoginTests(ApiTestCase):
    def test_returns_tokens_and_profile(self):
        user = self.make_user()
        response = self.log_in(email="SARA@Example.com")
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(set(body), {"user", "access", "refresh"})
        self.assertEqual(body["user"]["id"], user.pk)
        self.assertEqual(str(AccessToken(body["access"])["user_id"]), str(user.pk))
        updated_at = user.updated_at
        user.refresh_from_db()
        self.assertIsNotNone(user.last_login)
        self.assertEqual(user.updated_at, updated_at)

    def test_token_lifetimes(self):
        self.make_user()
        body = self.log_in().json()
        for token, lifetime in [
            (AccessToken(body["access"]), timedelta(minutes=15)),
            (RefreshToken(body["refresh"]), timedelta(days=7)),
        ]:
            self.assertEqual(token["exp"] - token["iat"], lifetime.total_seconds())

    def test_bad_credentials_and_inactive_account_look_identical(self):
        self.make_user()
        self.make_user(
            email="off@example.com", phone_number="+9647507654321", is_active=False
        )
        responses = [
            self.log_in(password="wrong-password"),
            self.log_in(email="nobody@example.com"),
            self.log_in(email="off@example.com"),
        ]
        for response in responses:
            self.assertError(response, 401, "invalid_credentials")
            self.assertEqual(response.json(), responses[0].json())
            self.assertIn("Bearer", response["WWW-Authenticate"])

    def test_missing_fields(self):
        self.assertError(
            self.post(LOGIN, {}), 400, "validation_error", ["email", "password"]
        )

    def test_body_must_be_a_json_object(self):
        self.assertError(self.post(LOGIN, ["a"]), 400, "validation_error")
        self.assertError(self.post(LOGIN, {"email": 5}), 400, "validation_error")


class ProfileAndAccessTests(ApiTestCase):
    def test_returns_own_profile_only(self):
        self.make_user()
        self.make_user(email="other@example.com", phone_number="+9647507654321")
        access = self.log_in().json()["access"]
        response = self.client.get(ME, **self.bearer(access))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), PROFILE_KEYS)
        self.assertEqual(response.json()["email"], "sara@example.com")

    def test_requires_a_token(self):
        response = self.client.get(ME)
        self.assertError(response, 401, "not_authenticated")
        self.assertIn("Bearer", response["WWW-Authenticate"])

    def test_rejects_bad_tokens(self):
        user = self.make_user()
        expired = AccessToken.for_user(user)
        expired.set_exp(lifetime=-timedelta(seconds=1))
        refresh = self.log_in().json()["refresh"]
        for token in ["junk", str(expired), refresh]:
            with self.subTest(token=token[:20]):
                response = self.client.get(ME, **self.bearer(token))
                self.assertError(response, 401, "token_not_valid")
                self.assertNotIn("messages", response.json()["error"])

    def test_deactivated_account_loses_access(self):
        user = self.make_user()
        tokens = self.log_in().json()
        user.is_active = False
        user.save(update_fields=["is_active"])
        response = self.client.get(ME, **self.bearer(tokens["access"]))
        self.assertError(response, 401, "user_inactive")
        response = self.post(REFRESH, {"refresh": tokens["refresh"]})
        self.assertError(response, 401, "no_active_account")

    def test_deleted_account(self):
        user = self.make_user()
        tokens = self.log_in().json()
        user.delete()
        response = self.client.get(ME, **self.bearer(tokens["access"]))
        self.assertError(response, 401, "user_not_found")
        response = self.post(REFRESH, {"refresh": tokens["refresh"]})
        self.assertError(response, 401, "no_active_account")

    def test_wrong_method(self):
        self.make_user()
        access = self.log_in().json()["access"]
        response = self.client.delete(ME, **self.bearer(access))
        self.assertError(response, 405, "method_not_allowed")

    def test_unknown_route_is_json(self):
        self.assertError(self.client.get("/api/nope/"), 404, "not_found")

    def test_health_stays_public(self):
        response = self.client.get("/api/health/", **self.bearer("junk"))
        self.assertEqual(response.status_code, 200)


class LanguagePreferenceTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.make_user()
        self.auth = self.bearer(self.log_in().json()["access"])

    def patch_me(self, data, **extra):
        return self.client.patch(ME, data, format="json", **extra)

    def test_saves_the_language_to_the_account(self):
        for code in ["ckb", "ar", "en"]:
            with self.subTest(code=code):
                response = self.patch_me({"preferred_language": code}, **self.auth)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(set(response.json()), PROFILE_KEYS)
                self.assertEqual(response.json()["preferred_language"], code)
                prune(everything=True)
                login = self.log_in().json()
                self.assertEqual(login["user"]["preferred_language"], code)

    def test_privileges_cannot_be_changed(self):  # own name, email and phone: test_self_service
        for field in ["is_staff", "is_artisan", "roles", "password", "auth_version"]:
            with self.subTest(field=field):
                response = self.patch_me(
                    {"preferred_language": "ar", field: "x"}, **self.auth
                )
                self.assertError(response, 400, "validation_error", [field])
        self.user.refresh_from_db()
        self.assertEqual(self.user.preferred_language, "en")

    def test_invalid_input(self):
        self.assertError(self.patch_me({}, **self.auth), 400, "validation_error", ["non_field_errors"])
        for data in [{"preferred_language": "fr"}, {"preferred_language": None}]:
            with self.subTest(data=data):
                response = self.patch_me(data, **self.auth)
                self.assertError(
                    response, 400, "validation_error", ["preferred_language"]
                )

    def test_requires_a_token(self):
        response = self.patch_me({"preferred_language": "ar"})
        self.assertError(response, 401, "not_authenticated")


class RefreshAndLogoutTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.make_user()
        self.tokens = self.log_in().json()

    def refresh(self, token, **extra):
        return self.post(REFRESH, {"refresh": token}, **extra)

    def test_refresh_rotates_tokens(self):
        response = self.refresh(self.tokens["refresh"], **self.bearer("junk"))
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(set(body), {"access", "refresh"})
        self.assertNotEqual(body["refresh"], self.tokens["refresh"])
        me = self.client.get(ME, **self.bearer(body["access"]))
        self.assertEqual(me.status_code, 200)
        self.assertError(self.refresh(self.tokens["refresh"]), 401, "token_not_valid")
        self.assertEqual(self.refresh(body["refresh"]).status_code, 200)

    def test_refresh_rejects_bad_input(self):
        self.assertError(
            self.post(REFRESH, {}), 400, "validation_error", ["refresh"]
        )
        for token in ["junk", self.tokens["access"]]:
            self.assertError(self.refresh(token), 401, "token_not_valid")

    def test_logout_revokes_the_refresh_token(self):
        response = self.post(
            LOGOUT, {"refresh": self.tokens["refresh"]}, **self.bearer("expired")
        )
        self.assertEqual(response.status_code, 204, response.content)
        self.assertEqual(response.content, b"")
        self.assertError(self.refresh(self.tokens["refresh"]), 401, "token_not_valid")
        again = self.post(LOGOUT, {"refresh": self.tokens["refresh"]})
        self.assertError(again, 401, "token_not_valid")

    def test_logout_revokes_a_rotated_token(self):
        rotated = self.refresh(self.tokens["refresh"]).json()["refresh"]
        self.assertEqual(self.post(LOGOUT, {"refresh": rotated}).status_code, 204)
        self.assertError(self.refresh(rotated), 401, "token_not_valid")

    def test_logout_leaves_other_sessions_alone(self):
        other = self.log_in().json()["refresh"]
        self.post(LOGOUT, {"refresh": self.tokens["refresh"]})
        self.assertEqual(self.refresh(other).status_code, 200)

    def test_logout_rejects_bad_input(self):
        self.assertError(self.post(LOGOUT, {}), 400, "validation_error", ["refresh"])
        for token in ["junk", self.tokens["access"]]:
            self.assertError(
                self.post(LOGOUT, {"refresh": token}), 401, "token_not_valid"
            )


def rates(**changes):
    return patch.dict(SimpleRateThrottle.THROTTLE_RATES, changes)


class RateLimitTests(ApiTestCase):
    def assertThrottled(self, response):
        self.assertError(response, 429, "throttled")
        self.assertGreater(int(response["Retry-After"]), 0)

    def test_login_is_limited_per_address_even_with_forged_forwarding(self):
        with rates(login="2/min"):
            for number in range(2):
                response = self.post(
                    LOGIN,
                    {"email": f"u{number}@example.com", "password": "x"},
                    HTTP_X_FORWARDED_FOR=f"10.0.0.{number}",
                )
                self.assertEqual(response.status_code, 401)
            self.assertThrottled(
                self.post(
                    LOGIN,
                    {"email": "u9@example.com", "password": "x"},
                    HTTP_X_FORWARDED_FOR="10.0.0.9",
                )
            )

    def test_login_is_limited_per_account_across_addresses(self):
        with rates(login_account="2/min"):
            for number, email in enumerate(["sara@example.com", "SARA@example.com "]):
                response = self.post(
                    LOGIN,
                    {"email": email, "password": "x"},
                    REMOTE_ADDR=f"10.0.0.{number}",
                )
                self.assertEqual(response.status_code, 401)
            self.assertThrottled(
                self.post(
                    LOGIN,
                    {"email": "sara@example.com", "password": "x"},
                    REMOTE_ADDR="10.0.0.9",
                )
            )

    def test_register_refresh_and_logout_are_limited(self):
        for url, scope in [(REGISTER, "register"), (REFRESH, "token"), (LOGOUT, "token")]:
            with self.subTest(url=url), rates(**{scope: "1/min"}):
                prune(everything=True)
                self.assertEqual(self.post(url, {}).status_code, 400)
                self.assertThrottled(self.post(url, {}))

    def test_every_scope_has_a_real_limit(self):
        for scope in ["register", "login", "login_account", "token"]:
            self.assertTrue(SimpleRateThrottle.THROTTLE_RATES.get(scope), scope)
