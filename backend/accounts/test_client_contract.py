"""What the Flutter app relies on: own permissions, error codes and CORS headers."""

from django.conf import settings
from django.test import override_settings

from .test_api import LOGIN, ME, REGISTER, ApiTestCase
from .test_rbac import ADMINS, ALL, USERS, RbacApiTestCase, account


class OwnPermissionsTests(RbacApiTestCase):
    def permissions_of(self, user):
        return self.call("get", ME, user).json()["permissions"]

    def test_admin_sees_assigned_permissions(self):
        admin = account("admin", grants=["manage_drivers"])
        self.assertEqual(self.permissions_of(admin), ["manage_drivers"])

    def test_super_admin_has_all_without_assignment(self):
        self.assertEqual(self.permissions_of(account("super_admin")), ALL)

    def test_marketplace_accounts_have_none(self):
        self.assertEqual(self.permissions_of(account("artisan")), [])

    def test_login_includes_them(self):
        admin = account("admin", grants=["manage_users"])
        body = self.post(
            LOGIN, {"email": admin.email, "password": "Correct-Horse-91"}
        ).json()
        self.assertEqual(body["user"]["permissions"], ["manage_users"])


class ErrorCodeTests(RbacApiTestCase):
    def codes(self, response):
        self.assertEqual(response.status_code, 400, response.content)
        return response.json()["error"]["codes"]

    def test_duplicates_are_marked_unique(self):
        self.make_user()
        codes = self.codes(self.post(REGISTER, self.registration()))
        self.assertEqual(codes["email"], ["unique"])
        self.assertEqual(codes["phone_number"], ["unique"])

    def test_password_validator_codes_are_kept(self):
        response = self.post(REGISTER, self.registration(password="1234"))
        self.assertIn("password_too_short", self.codes(response)["password"])
        self.assertIn("password_entirely_numeric", self.codes(response)["password"])

    def test_field_codes(self):
        response = self.post(REGISTER, self.registration(email="x", full_name=""))
        codes = self.codes(response)
        self.assertEqual(codes["email"], ["invalid"])
        self.assertEqual(codes["full_name"], ["blank"])

    def test_editing_to_a_taken_email_is_unique(self):
        root, first, second = account("super_admin"), account(), account()
        response = self.call(
            "patch", f"{USERS}{first.pk}/", root, {"email": second.email}
        )
        self.assertEqual(self.codes(response)["email"], ["unique"])

    def test_role_conflict_and_deleted_account(self):
        root, artisan = account("super_admin"), account("artisan")
        response = self.call("put", f"{ADMINS}{artisan.pk}/", root, {"permissions": []})
        self.assertEqual(self.codes(response)["non_field_errors"], ["role_conflict"])
        self.call("delete", f"{USERS}{artisan.pk}/", root)
        response = self.call("delete", f"{USERS}{artisan.pk}/", root)
        self.assertEqual(self.codes(response)["non_field_errors"], ["account_deleted"])


class CorsTests(ApiTestCase):
    @override_settings(
        CORS_ALLOWED_ORIGIN_REGEXES=[r"^http://localhost(:\d+)?$"],
    )
    def test_web_app_may_read_retry_after(self):
        self.assertIn("Retry-After", settings.CORS_EXPOSE_HEADERS)
        response = self.client.get("/api/health/", HTTP_ORIGIN="http://localhost:5055")
        self.assertIn("Retry-After", response["Access-Control-Expose-Headers"])
