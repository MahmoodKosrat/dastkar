import json

from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken

from .email_testing import EMAIL_ON
from .models import AuditLog, User
from .test_api import LOGIN, PASSWORD, REFRESH
from .test_rbac import ADMINS, ALL, AUDIT, USERS, RbacApiTestCase, account, granted


@EMAIL_ON  # an account an admin makes is set up by its holder, by email
class AdminTestCase(RbacApiTestCase):
    def setUp(self):
        super().setUp()
        self.root = account("super_admin")
        self.admin = account("admin")

    def create(self, actor=None, **overrides):
        data = {name: value for name, value in self.registration().items() if name != "password"} | overrides
        return self.call("post", USERS, actor or self.admin, data)

    def delete(self, target, actor=None):
        return self.call("delete", f"{USERS}{target.pk}/", actor or self.admin)

    def listed(self, query="", actor=None):
        response = self.call("get", USERS + query, actor or self.admin)
        self.assertEqual(response.status_code, 200, response.content)
        return [user["id"] for user in response.json()["results"]]

    def log_in_as(self, user):
        return self.post(LOGIN, {"email": user.email, "password": PASSWORD})


class CreateUserTests(AdminTestCase):
    def test_admin_creates_a_customer_who_sets_the_password(self):
        response = self.create(
            email="New@Example.com", phone_number="0750 111 2222"
        )
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual(body["email"], "new@example.com")
        self.assertEqual(body["phone_number"], "+9647501112222")
        self.assertEqual(body["roles"], ["customer"])
        self.assertEqual(body["status"], "active")
        user = User.objects.get(pk=body["id"])
        self.assertEqual(self.log_in_as(user).status_code, 401)  # until activated (test_email_staff)
        self.assertEqual((user.email_claim, user.has_usable_password()), ("invited", False))
        entry = AuditLog.objects.get()
        self.assertEqual(
            (entry.action, entry.actor, entry.target),
            ("account_created", self.admin, user),
        )
        self.assertEqual(entry.changes["email"], [None, "new@example.com"])

    def test_roles_can_be_assigned_at_creation(self):
        response = self.create(is_artisan=True, is_driver=True)
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["roles"], ["customer", "artisan", "driver"])

    def test_creation_permissions(self):
        for grants, data, allowed in [
            ([], {}, False),
            (["manage_artisans", "manage_drivers"], {}, False),
            (["manage_users"], {"is_artisan": True}, False),
            (["manage_users"], {"is_driver": True}, False),
            (["manage_users"], {"is_artisan": False}, True),
            (["manage_users", "manage_artisans"], {"is_artisan": True}, True),
        ]:
            with self.subTest(grants=grants, data=data):
                admin = account("admin", grants=grants)
                before = User.objects.count()
                number = f"+96477{before:08d}"
                response = self.create(
                    admin,
                    email=f"p{before}@example.com",
                    phone_number=number,
                    **data,
                )
                if allowed:
                    self.assertEqual(response.status_code, 201, response.content)
                else:
                    self.assertError(response, 403, "permission_denied")
                    self.assertEqual(User.objects.count(), before)

    def test_privileged_fields_are_refused(self):
        for actor in [self.admin, self.root]:
            for field in [
                "is_staff",
                "is_superuser",
                "is_active",
                "status",
                "permissions",
                "groups",
            ]:
                with self.subTest(actor=actor, field=field):
                    response = self.create(actor, **{field: True})
                    self.assertError(response, 400, "validation_error", [field])
        self.assertEqual(User.objects.count(), 2)

    def test_input_is_validated(self):
        for field, value in [
            ("email", "nope"),
            ("email", self.admin.email.upper()),
            ("phone_number", self.root.phone_number),
            ("full_name", " "),
            ("password", "password123"),  # not a field at all
            ("is_artisan", "maybe"),
        ]:
            with self.subTest(field=field, value=value):
                response = self.create(**{field: value})
                self.assertError(response, 400, "validation_error", [field])
        self.assertEqual(AuditLog.objects.count(), 0)


class EditUserTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.user = account()

    def test_edit_information(self):
        response = self.patch_user(
            self.admin,
            self.user,
            full_name="  New Name ",
            email="Changed@Example.com",
            phone_number="07509998877",
            preferred_language="ar",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.user.refresh_from_db()
        self.assertEqual(
            (self.user.full_name, self.user.email, self.user.phone_number),
            ("New Name", "changed@example.com", "+9647509998877"),
        )
        self.assertEqual(self.user.preferred_language, "ar")
        entry = AuditLog.objects.get()
        self.assertEqual(entry.changes["preferred_language"], ["en", "ar"])
        self.assertEqual(entry.changes["full_name"][1], "New Name")

    def test_sending_current_values_is_not_a_change(self):
        response = self.patch_user(
            self.admin,
            self.user,
            email=self.user.email,
            phone_number=self.user.phone_number,
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(AuditLog.objects.count(), 0)

    def test_edit_is_validated(self):
        for field, value in [
            ("email", "nope"),
            ("email", self.admin.email.upper()),
            ("phone_number", self.root.phone_number),
            ("phone_number", "123"),
            ("full_name", " "),
            ("full_name", None),
            ("preferred_language", "fr"),
            ("status", "deleted"),
            ("status", "banned"),
        ]:
            with self.subTest(field=field, value=value):
                response = self.patch_user(self.admin, self.user, **{field: value})
                self.assertError(response, 400, "validation_error", [field])
        self.assertEqual(AuditLog.objects.count(), 0)

    def test_passwords_and_flags_cannot_be_edited(self):
        for field in ["password", "current_password", "is_active", "is_staff", "deleted_at"]:
            with self.subTest(field=field):
                response = self.patch_user(self.admin, self.user, **{field: "x"})
                self.assertError(response, 400, "validation_error", [field])

    def test_editing_needs_manage_users(self):
        admin = account("admin", grants=["manage_artisans", "manage_drivers"])
        for changes in [{"full_name": "X"}, {"status": "suspended"}]:
            response = self.patch_user(admin, self.user, **changes)
            self.assertError(response, 403, "permission_denied")
        self.assertError(self.delete(self.user, admin), 403, "permission_denied")
        self.assertUnchanged(self.user)


class StatusTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.user = account("artisan")

    def test_status_changes_and_login(self):
        for status, can_log_in in [
            ("inactive", False),
            ("suspended", False),
            ("active", True),
            ("suspended", False),
            ("inactive", False),
            ("active", True),
        ]:
            with self.subTest(status=status):
                response = self.patch_user(self.admin, self.user, status=status)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(response.json()["status"], status)
                self.assertEqual(response.json()["is_active"], can_log_in)
                expected = 200 if can_log_in else 401
                self.assertEqual(self.log_in_as(self.user).status_code, expected)
        self.assertEqual(
            AuditLog.objects.first().changes, {"status": ["inactive", "active"]}
        )

    def test_reactivation_does_not_revive_old_sessions(self):
        first = self.log_in_as(self.user).json()["refresh"]
        rotated = self.post(REFRESH, {"refresh": first}).json()["refresh"]
        other = self.log_in_as(self.user).json()["refresh"]
        self.patch_user(self.admin, self.user, status="suspended")
        self.patch_user(self.admin, self.user, status="active")
        for token in [rotated, other]:
            response = self.post(REFRESH, {"refresh": token})
            self.assertError(response, 401, "token_not_valid")

    def test_editing_keeps_sessions(self):
        token = self.log_in_as(self.user).json()["refresh"]
        self.patch_user(self.admin, self.user, full_name="Renamed")
        self.assertEqual(self.post(REFRESH, {"refresh": token}).status_code, 200)
        self.assertEqual(BlacklistedToken.objects.count(), 1)  # the rotated one


class DeleteTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.user = account("artisan_driver")

    def test_delete_keeps_the_record_and_removes_access(self):
        tokens = self.log_in_as(self.user).json()
        response = self.delete(self.user)
        self.assertEqual(response.status_code, 204, response.content)
        self.user.refresh_from_db()
        self.assertEqual(self.user.status, "deleted")
        self.assertIsNotNone(self.user.deleted_at)
        self.assertFalse(self.user.is_active)
        self.assertFalse(self.user.has_usable_password())
        self.assertEqual(self.user.roles, ["customer"])
        self.assertEqual(self.log_in_as(self.user).status_code, 401)
        response = self.post(REFRESH, {"refresh": tokens["refresh"]})
        self.assertEqual(response.status_code, 401)
        response = self.client.get(
            "/api/auth/me/", **self.bearer(tokens["access"])
        )
        self.assertEqual(response.status_code, 401)
        entry = AuditLog.objects.get()
        self.assertEqual(entry.action, "account_deleted")
        self.assertEqual(entry.changes["status"], ["active", "deleted"])
        self.assertEqual(entry.changes["is_artisan"], [True, False])

    def test_deleted_accounts_are_final_and_hidden(self):
        self.delete(self.user)
        for response in [
            self.delete(self.user),
            self.patch_user(self.admin, self.user, status="active"),
            self.patch_user(self.root, self.user, full_name="Back"),
            self.call(
                "put",
                f"{ADMINS}{self.user.pk}/",
                self.root,
                {"permissions": []},
            ),
        ]:
            self.assertError(response, 400, "validation_error", ["non_field_errors"])
        self.assertEqual(AuditLog.objects.count(), 1)
        self.assertNotIn(self.user.pk, self.listed())
        self.assertEqual(self.listed("?status=deleted"), [self.user.pk])
        response = self.call("get", f"{USERS}{self.user.pk}/", self.admin)
        self.assertEqual(response.json()["status"], "deleted")

    def test_email_and_phone_stay_reserved(self):
        self.delete(self.user)
        response = self.create(email=self.user.email)
        self.assertError(response, 400, "validation_error", ["email"])

    def test_unknown_account(self):
        response = self.call("delete", f"{USERS}999999/", self.admin)
        self.assertError(response, 404, "not_found")


class RankTests(AdminTestCase):
    def test_admin_cannot_touch_self_admins_or_the_super_admin(self):
        for target in [self.admin, account("admin"), self.root]:
            with self.subTest(target=target):
                for response in [
                    self.patch_user(self.admin, target, full_name="X"),
                    self.patch_user(self.admin, target, status="suspended"),
                    self.delete(target),
                ]:
                    self.assertError(response, 403, "permission_denied")
                self.assertUnchanged(target)
        self.assertEqual(AuditLog.objects.count(), 0)

    def test_super_admin_manages_admins(self):
        data = self.registration(permissions=ALL)
        created = self.call("post", ADMINS, self.root, data).json()
        admin = User.objects.get(pk=created["id"])
        for changes in [
            {"full_name": "Renamed"},
            {"status": "suspended"},
            {"status": "active"},
        ]:
            response = self.patch_user(self.root, admin, **changes)
            self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.delete(admin, self.root).status_code, 204)
        admin.refresh_from_db()
        self.assertFalse(admin.is_staff)
        self.assertEqual(granted(admin), [])
        self.assertEqual(admin.status, "deleted")

    def test_nobody_changes_the_super_admin_through_the_api(self):
        url = f"{ADMINS}{self.root.pk}/"
        for response in [
            self.patch_user(self.root, self.root, status="inactive"),
            self.patch_user(self.root, self.root, status="suspended"),
            self.patch_user(self.root, self.root, email="x@example.com"),
            self.delete(self.root, self.root),
            self.call("put", url, self.root, {"permissions": []}),
            self.call("delete", url, self.root),
        ]:
            self.assertError(response, 403, "permission_denied")
        self.assertUnchanged(self.root)


class ListTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.sara = account(
            email="sara@example.com",
            full_name="Sara Ahmed",
            phone_number="+9647501234567",
        )
        self.artisan = account("artisan")
        self.driver = account("driver")
        self.inactive = account(is_active=False)
        self.suspended = account()
        self.patch_user(self.admin, self.suspended, status="suspended")

    def test_search_by_name_email_and_phone(self):
        for term in [
            "sara ahmed",
            "AHMED",
            "sara@exam",
            "+9647501234567",
            "07501234567",
            "0750123",
            "1234567",
        ]:
            with self.subTest(term=term):
                response = self.call("get", USERS, self.admin, {"search": term})
                ids = [u["id"] for u in response.json()["results"]]
                self.assertEqual(ids, [self.sara.pk])
        self.assertEqual(self.listed("?search=nobody"), [])
        response = self.call("get", f"{USERS}?search=%00nobody", self.admin)
        self.assertError(response, 400, "validation_error")

    def test_search_never_reveals_staff_to_admins(self):
        self.assertEqual(self.listed(f"?search={self.root.email}"), [])

    def test_filter_by_role(self):
        self.assertEqual(self.listed("?role=artisan"), [self.artisan.pk])
        self.assertEqual(self.listed("?role=driver"), [self.driver.pk])
        self.assertEqual(len(self.listed("?role=customer")), 5)
        self.assertEqual(self.listed("?role=admin"), [])
        self.assertEqual(self.listed("?role=super_admin"), [])
        self.assertEqual(self.listed("?role=admin", self.root), [self.admin.pk])
        self.assertEqual(self.listed("?role=super_admin", self.root), [self.root.pk])

    def test_filter_by_status_and_combined(self):
        self.assertEqual(self.listed("?status=inactive"), [self.inactive.pk])
        self.assertEqual(self.listed("?status=suspended"), [self.suspended.pk])
        self.assertEqual(
            self.listed("?status=active"),
            [self.sara.pk, self.artisan.pk, self.driver.pk],
        )
        self.assertEqual(
            self.listed("?status=active&role=artisan&search=artisan"), [self.artisan.pk]
        )

    def test_unknown_filter_values(self):
        for query, field in [("?role=boss", "role"), ("?status=banned", "status")]:
            response = self.call("get", USERS + query, self.admin)
            self.assertError(response, 400, "validation_error", [field])

    def test_pagination(self):
        first = self.call("get", f"{USERS}?page_size=2", self.admin).json()
        self.assertEqual((first["count"], len(first["results"])), (5, 2))
        self.assertIsNotNone(first["next"])
        self.assertEqual(len(self.listed("?page_size=2&page=3")), 1)
        response = self.call("get", f"{USERS}?page=9", self.admin)
        self.assertError(response, 404, "not_found")
        for number in range(101):
            account()
        self.assertEqual(len(self.listed("?page_size=1000")), 100)
        self.assertEqual(len(self.listed()), 25)


class NoSecretsTests(AdminTestCase):
    def test_responses_never_contain_passwords_or_tokens(self):
        created = self.create()
        user = User.objects.get(pk=created.json()["id"])
        self.log_in_as(user)
        responses = [
            created,
            self.call("get", USERS, self.root),
            self.call("get", f"{USERS}{user.pk}/", self.root),
            self.patch_user(self.admin, user, full_name="Renamed"),
            self.call(
                "post",
                ADMINS,
                self.root,
                self.registration(
                    email="a@example.com",
                    phone_number="+9647509990000",
                    permissions=[],
                ),
            ),
            self.call("get", ADMINS, self.root),
            self.delete(user),
            self.call("get", AUDIT, self.root),
        ]
        forbidden = {"password", "token", "access", "refresh"}
        hashes = list(User.objects.values_list("password", flat=True))

        def keys(value):
            if isinstance(value, dict):
                for key, inner in value.items():
                    yield key
                    yield from keys(inner)
            elif isinstance(value, list):
                for inner in value:
                    yield from keys(inner)

        for response in responses:
            self.assertLess(response.status_code, 300, response.content)
            if not response.content:
                continue
            text = response.content.decode()
            self.assertFalse(forbidden & set(keys(json.loads(text))), text)
            for secret in [PASSWORD, "pbkdf2", *hashes]:
                self.assertNotIn(secret, text)
