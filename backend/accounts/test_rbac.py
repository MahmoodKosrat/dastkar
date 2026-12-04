from django.contrib.auth.models import AnonymousUser, Permission
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import AccessToken

from . import permissions
from .models import AuditLog, User
from .test_api import PASSWORD, ApiTestCase

USERS = "/api/admin/users/"
ADMINS = "/api/admin/admins/"
AUDIT = "/api/admin/audit-logs/"
ALL = ["manage_artisans", "manage_categories", "manage_drivers", "manage_users"]

_counter = iter(range(10**6))


def account(kind="customer", grants=ALL, **flags):
    """Creates a user of one kind. `grants` are an admin's permissions."""
    number = next(_counter)
    kinds = {
        "customer": {},
        "artisan": {"is_artisan": True},
        "driver": {"is_driver": True},
        "artisan_driver": {"is_artisan": True, "is_driver": True},
        "inactive": {"is_active": False, "is_artisan": True, "is_driver": True},
        "admin": {"is_staff": True},
        "super_admin": {"is_staff": True, "is_superuser": True},
    }
    fields = {
        "email": f"{kind}{number}@example.com",
        "full_name": f"{kind} {number}",
        "phone_number": f"+96475{number:08d}",
        "password": PASSWORD,
    }
    user = User.objects.create_user(**fields | kinds[kind] | flags)
    if kind == "admin":
        user.user_permissions.set(
            Permission.objects.filter(
                content_type__app_label="accounts", codename__in=grants
            )
        )
    return user


def granted(user):
    return sorted(
        user.user_permissions.filter(content_type__app_label="accounts").values_list(
            "codename", flat=True
        )
    )


class DriverRoleModelTests(TestCase):
    def test_roles_combine_for_marketplace_accounts(self):
        self.assertEqual(account("driver").roles, ["customer", "driver"])
        self.assertEqual(
            account("artisan_driver").roles, ["customer", "artisan", "driver"]
        )

    def test_database_keeps_staff_out_of_marketplace_roles(self):
        admin = account("admin")
        for flag in ["is_artisan", "is_driver"]:
            with self.subTest(flag=flag):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    User.objects.filter(pk=admin.pk).update(**{flag: True})

    def test_super_admin_created_on_the_server_is_logged(self):
        user = User.objects.create_superuser(
            email="root@example.com",
            full_name="Root",
            phone_number="+9647500000000",
            password=PASSWORD,
        )
        entry = AuditLog.objects.get()
        self.assertIsNone(entry.actor)
        self.assertEqual(entry.target, user)
        self.assertEqual(entry.action, "super_admin_created")


# The matrix in docs/rbac.md. Columns follow KINDS: 1 allowed, 0 refused.
KINDS = [
    "guest",
    "customer",
    "artisan",
    "driver",
    "artisan_driver",
    "inactive",
    "admin",
    "super_admin",
]
MATRIX = {
    permissions.IsCustomer: [0, 1, 1, 1, 1, 0, 0, 0],
    permissions.IsApprovedArtisan: [0, 0, 1, 0, 1, 0, 0, 0],
    permissions.IsDriver: [0, 0, 0, 1, 1, 0, 0, 0],
    permissions.IsAdmin: [0, 0, 0, 0, 0, 0, 1, 1],
    permissions.IsSuperAdmin: [0, 0, 0, 0, 0, 0, 0, 1],
}


class PermissionClassTests(TestCase):
    def test_matrix(self):
        users = {kind: account(kind) for kind in KINDS if kind != "guest"}
        users["guest"] = AnonymousUser()
        factory = APIRequestFactory()
        for permission, expected in MATRIX.items():

            class View(APIView):
                permission_classes = [permission]

                def get(self, request):
                    return Response({})

            for kind, allowed in zip(KINDS, expected, strict=True):
                with self.subTest(permission=permission.__name__, kind=kind):
                    request = factory.get("/")
                    if kind != "guest":
                        force_authenticate(request, users[kind])
                    status = View.as_view()(request).status_code
                    if allowed:
                        self.assertEqual(status, 200)
                    else:
                        self.assertEqual(status, 401 if kind == "guest" else 403)


class RbacApiTestCase(ApiTestCase):
    def call(self, method, url, user=None, data=None):
        extra = {}
        if user is not None:
            extra = self.bearer(AccessToken.for_user(user))
        return getattr(self.client, method)(url, data, format="json", **extra)

    def patch_user(self, actor, target, **changes):
        return self.call("patch", f"{USERS}{target.pk}/", actor, changes)

    def assertUnchanged(self, user):
        fields = ["is_active", "is_artisan", "is_driver", "is_staff", "is_superuser"]
        before = [getattr(user, field) for field in fields]
        grants = granted(user)
        user.refresh_from_db()
        self.assertEqual([getattr(user, field) for field in fields], before)
        self.assertEqual(granted(user), grants)


class EndpointAccessTests(RbacApiTestCase):
    def test_only_the_right_roles_reach_each_endpoint(self):
        target, other_admin = account(), account("admin")
        endpoints = [
            ("get", USERS, "admin"),
            ("get", f"{USERS}{target.pk}/", "admin"),
            ("patch", f"{USERS}{target.pk}/", "admin"),
            ("get", ADMINS, "super"),
            ("post", ADMINS, "super"),
            ("put", f"{ADMINS}{other_admin.pk}/", "super"),
            ("delete", f"{ADMINS}{other_admin.pk}/", "super"),
            ("get", AUDIT, "super"),
        ]
        outsiders = [account(k) for k in ["customer", "artisan", "driver"]]
        admin = account("admin")
        for method, url, level in endpoints:
            with self.subTest(method=method, url=url):
                self.assertError(self.call(method, url), 401, "not_authenticated")
                refused = outsiders + ([admin] if level == "super" else [])
                for user in refused:
                    response = self.call(method, url, user, {})
                    self.assertError(response, 403, "permission_denied")
        self.assertUnchanged(target)
        self.assertUnchanged(other_admin)
        self.assertEqual(AuditLog.objects.count(), 0)

    def test_registration_cannot_grant_driver(self):
        response = self.post("/api/auth/register/", self.registration(is_driver=True))
        self.assertError(response, 400, "validation_error", ["is_driver"])

    def test_public_endpoint_needs_no_account(self):
        self.assertEqual(self.client.get("/api/health/").status_code, 200)


class UserManagementTests(RbacApiTestCase):
    def setUp(self):
        super().setUp()
        self.admin = account("admin")
        self.root = account("super_admin")
        self.customer = account()

    def test_admin_lists_ordinary_users_only(self):
        body = self.call("get", USERS, self.admin).json()
        self.assertEqual([u["id"] for u in body["results"]], [self.customer.pk])
        self.assertEqual(body["count"], 1)
        for hidden in [self.root, self.admin]:
            response = self.call("get", f"{USERS}{hidden.pk}/", self.admin)
            self.assertError(response, 404, "not_found")

    def test_super_admin_sees_everyone(self):
        body = self.call("get", USERS, self.root).json()
        self.assertEqual(body["count"], 3)
        self.assertNotIn("password", body["results"][0])

    def test_admin_manages_ordinary_user(self):
        for changes, roles in [
            ({"is_artisan": True}, ["customer", "artisan"]),
            ({"is_driver": True}, ["customer", "artisan", "driver"]),
            ({"is_artisan": False}, ["customer", "driver"]),
            ({"status": "inactive"}, ["customer", "driver"]),
        ]:
            with self.subTest(changes=changes):
                response = self.patch_user(self.admin, self.customer, **changes)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(response.json()["roles"], roles)
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.is_active)
        self.assertEqual(AuditLog.objects.count(), 4)

    def test_change_is_audited_once(self):
        before = self.customer.updated_at
        self.patch_user(self.admin, self.customer, is_driver=True)
        self.patch_user(self.admin, self.customer, is_driver=True)  # no change
        entry = AuditLog.objects.get()
        self.assertEqual(entry.actor, self.admin)
        self.assertEqual(entry.target, self.customer)
        self.assertEqual(entry.action, "account_updated")
        self.assertEqual(entry.changes, {"is_driver": [False, True]})
        self.customer.refresh_from_db()
        self.assertGreater(self.customer.updated_at, before)

    def test_each_field_needs_its_permission(self):
        for grant, field, value in [
            ("manage_users", "status", "inactive"),
            ("manage_artisans", "is_artisan", True),
            ("manage_drivers", "is_driver", True),
        ]:
            with self.subTest(grant=grant):
                without = account("admin", grants=[g for g in ALL if g != grant])
                target = account()
                response = self.patch_user(without, target, **{field: value})
                self.assertError(response, 403, "permission_denied")
                self.assertUnchanged(target)
                only = account("admin", grants=[grant])
                response = self.patch_user(only, target, **{field: value})
                self.assertEqual(response.status_code, 200, response.content)

    def test_one_missing_permission_refuses_the_whole_change(self):
        admin = account("admin", grants=["manage_artisans"])
        response = self.patch_user(
            admin, self.customer, is_artisan=True, is_driver=True
        )
        self.assertError(response, 403, "permission_denied")
        self.assertUnchanged(self.customer)
        self.assertEqual(AuditLog.objects.count(), 0)

    def test_admin_cannot_modify_self_admins_or_super_admins(self):
        for target in [self.admin, account("admin"), self.root]:
            with self.subTest(target=target):
                response = self.patch_user(self.admin, target, status="inactive")
                self.assertError(response, 403, "permission_denied")
                self.assertUnchanged(target)
        self.assertEqual(AuditLog.objects.count(), 0)

    def test_super_admin_accounts_cannot_be_changed_through_the_api(self):
        response = self.patch_user(self.root, self.root, status="inactive")
        self.assertError(response, 403, "permission_denied")
        self.assertUnchanged(self.root)

    def test_super_admin_can_deactivate_an_admin(self):
        response = self.patch_user(self.root, self.admin, status="inactive")
        self.assertEqual(response.status_code, 200, response.content)
        response = self.call("get", USERS, self.admin)
        self.assertError(response, 401, "user_inactive")

    def test_privileged_and_unknown_fields_are_refused(self):
        for actor in [self.admin, self.root]:
            for field, value in [
                ("is_staff", True),
                ("is_superuser", True),
                ("roles", ["admin"]),
                ("groups", [1]),
                ("user_permissions", [1]),
                ("password", "x"),
            ]:
                with self.subTest(actor=actor, field=field):
                    response = self.patch_user(
                        actor, self.customer, is_artisan=True, **{field: value}
                    )
                    self.assertError(response, 400, "validation_error", [field])
        self.assertUnchanged(self.customer)

    def test_bad_requests(self):
        response = self.patch_user(self.admin, self.customer)
        self.assertError(response, 400, "validation_error", ["non_field_errors"])
        response = self.patch_user(self.admin, self.customer, is_artisan="maybe")
        self.assertError(response, 400, "validation_error", ["is_artisan"])
        for pk in [999999, 10**30]:
            response = self.call(
                "patch", f"{USERS}{pk}/", self.admin, {"status": "inactive"}
            )
            self.assertError(response, 404, "not_found")

    def test_old_seller_names_are_refused(self):
        response = self.patch_user(self.admin, self.customer, is_seller=True)
        self.assertError(response, 400, "validation_error", ["is_seller"])
        response = self.call("get", f"{USERS}?role=seller", self.admin)
        self.assertError(response, 400, "validation_error", ["role"])
        self.assertUnchanged(self.customer)

    def test_admin_cannot_be_made_an_artisan(self):
        response = self.patch_user(self.root, self.admin, is_artisan=True)
        self.assertError(response, 400, "validation_error", ["non_field_errors"])
        self.assertUnchanged(self.admin)

    def test_removed_role_applies_to_the_existing_token(self):
        driver = account("driver")
        self.patch_user(self.admin, driver, is_driver=False)
        response = self.call("get", "/api/auth/me/", driver)
        self.assertEqual(response.json()["roles"], ["customer"])


class AdminManagementTests(RbacApiTestCase):
    def setUp(self):
        super().setUp()
        self.root = account("super_admin")

    def set_admin(self, target, grants, actor=None):
        return self.call(
            "put",
            f"{ADMINS}{target.pk}/",
            actor or self.root,
            {"permissions": grants},
        )

    def new_admin(self, **overrides):
        data = self.registration(permissions=["manage_artisans"]) | overrides
        return self.call("post", ADMINS, self.root, data)

    def test_create_admin_account(self):
        response = self.new_admin()
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["roles"], ["admin"])
        self.assertEqual(response.json()["permissions"], ["manage_artisans"])
        self.assertNotIn("password", response.json())
        user = User.objects.get(pk=response.json()["id"])
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.check_password(PASSWORD))
        entry = AuditLog.objects.get()
        self.assertEqual(entry.action, "admin_created")
        self.assertEqual(entry.changes["is_staff"], [False, True])
        self.assertNotIn("password", str(entry.changes))

    def test_create_admin_validates_input(self):
        for field, value in [
            ("password", "password123"),
            ("permissions", ["add_user"]),
            ("is_superuser", True),
        ]:
            with self.subTest(field=field):
                response = self.new_admin(**{field: value})
                self.assertError(response, 400, "validation_error", [field])
        data = self.registration()
        response = self.call("post", ADMINS, self.root, data)
        self.assertError(response, 400, "validation_error", ["permissions"])
        self.assertEqual(User.objects.count(), 1)

    def test_list_admins(self):
        admin = account("admin", grants=["manage_users"])
        account()
        body = self.call("get", ADMINS, self.root).json()
        self.assertEqual([u["id"] for u in body["results"]], [admin.pk])
        self.assertEqual(body["results"][0]["permissions"], ["manage_users"])

    def test_promote_change_and_revoke(self):
        user = account()
        token = AccessToken.for_user(user)
        as_user = lambda: self.client.get(USERS, **self.bearer(token))

        response = self.set_admin(user, ["manage_users", "manage_drivers"])
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(as_user().status_code, 200)

        self.set_admin(user, [])
        user.refresh_from_db()
        self.assertEqual(granted(user), [])
        target = account()
        response = self.patch_user(user, target, status="inactive")
        self.assertError(response, 403, "permission_denied")

        response = self.call("delete", f"{ADMINS}{user.pk}/", self.root)
        self.assertEqual(response.status_code, 204, response.content)
        user.refresh_from_db()
        self.assertFalse(user.is_staff)
        self.assertEqual(user.roles, ["customer"])
        self.assertError(as_user(), 403, "permission_denied")
        self.assertEqual(
            list(AuditLog.objects.order_by("id").values_list("action", flat=True)),
            ["admin_role_set", "admin_role_set", "admin_role_revoked"],
        )

    def test_revoke_removes_every_permission_and_group(self):
        admin = account("admin")
        admin.groups.create(name="extra")
        self.call("delete", f"{ADMINS}{admin.pk}/", self.root)
        admin.refresh_from_db()
        self.assertEqual(admin.user_permissions.count(), 0)
        self.assertEqual(admin.groups.count(), 0)

    def test_marketplace_roles_must_be_removed_before_promotion(self):
        for kind in ["artisan", "driver"]:
            with self.subTest(kind=kind):
                user = account(kind)
                response = self.set_admin(user, ALL)
                self.assertError(
                    response, 400, "validation_error", ["non_field_errors"]
                )
                self.assertUnchanged(user)
        self.assertEqual(AuditLog.objects.count(), 0)

    def test_super_admins_are_protected(self):
        for response in [
            self.set_admin(self.root, []),
            self.call("delete", f"{ADMINS}{self.root.pk}/", self.root),
        ]:
            self.assertError(response, 403, "permission_denied")
        self.assertUnchanged(self.root)

    def test_admin_cannot_promote_self_or_others(self):
        admin = account("admin", grants=[])
        for target in [admin, account()]:
            response = self.set_admin(target, ALL, actor=admin)
            self.assertError(response, 403, "permission_denied")
            self.assertUnchanged(target)

    def test_revoking_a_non_admin_or_unknown_account(self):
        for pk in [account().pk, 999999]:
            response = self.call("delete", f"{ADMINS}{pk}/", self.root)
            self.assertError(response, 404, "not_found")

    def test_audit_log_is_readable_and_protects_accounts(self):
        user = account()
        self.set_admin(user, ["manage_users"])
        body = self.call("get", AUDIT, self.root).json()
        self.assertEqual(body["count"], 1)
        entry = body["results"][0]
        self.assertEqual(entry["actor"]["email"], self.root.email)
        self.assertEqual(entry["target"]["id"], user.pk)
        self.assertEqual(entry["changes"]["permissions"], [[], ["manage_users"]])
        for method in ["post", "delete", "patch"]:
            response = self.call(method, AUDIT, self.root, {})
            self.assertError(response, 405, "method_not_allowed")
        with self.assertRaises(ProtectedError):
            user.delete()


class ServerCreatedAuditTests(RbacApiTestCase):
    def test_audit_log_shows_an_entry_without_an_actor(self):
        root = User.objects.create_superuser(
            email="first@example.com",
            full_name="First",
            phone_number="+9647500000001",
            password=PASSWORD,
        )
        response = self.call("get", AUDIT, root)
        self.assertEqual(response.status_code, 200, response.content)
        entry = response.json()["results"][0]
        self.assertIsNone(entry["actor"])
        self.assertEqual(entry["action"], "super_admin_created")
