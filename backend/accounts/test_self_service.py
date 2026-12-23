"""What people change about their own account: their details, their password, and signing out everywhere else."""

import json
import tempfile
from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.db import transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from dastkar.throttling import prune
from orders import checkout
from push.models import Device
from push.tests import FID, FID2, SECRET, register

from . import services
from . import test_sign_in_races as races  # a module import, so its tests are not collected again
from .models import AuditLog, User
from .serializers import LoginSerializer
from .test_api import LOGIN, ME, REFRESH, ApiTestCase
from .test_rbac import PASSWORD, account
from .tokens import SESSION_CLAIM, AccessToken, RefreshToken

PASSWORD_URL = "/api/auth/password/"
OTHERS = "/api/auth/logout-others/"
NEW = "Another-Horse-47"


def codes(response):
    return response.json()["error"].get("codes")


class Case(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.user = account("customer")

    def sign_in(self, user=None, password=PASSWORD):
        r = self.post(LOGIN, {"email": (user or self.user).email, "password": password})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def patch_me(self, session, **data):
        return self.client.patch(ME, data, format="json", **self.bearer(session["access"]))

    def send(self, url, session, **data):
        return self.post(url, data, **self.bearer(session["access"]))

    def assertDead(self, session):
        self.assertEqual(self.client.get(ME, **self.bearer(session["access"])).status_code, 401)
        self.assertEqual(self.post(REFRESH, {"refresh": session["refresh"]}).status_code, 401)

    def assertAlive(self, session):
        self.assertEqual(self.client.get(ME, **self.bearer(session["access"])).status_code, 200)
        r = self.post(REFRESH, {"refresh": session["refresh"]})
        self.assertEqual(r.status_code, 200, r.content)
        session["refresh"] = r.json()["refresh"]  # a refresh token works once

    def stored(self):
        return User.objects.get(pk=self.user.pk)


class DetailTests(Case):
    def test_a_name_changes_without_the_password_and_is_audited_without_reaching_the_off_server_record(self):
        session = self.sign_in()
        with self.assertLogs("dastkar.security", "INFO") as record, self.captureOnCommitCallbacks(execute=True):
            r = self.patch_me(session, full_name="  Sara Karim ")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["full_name"], "Sara Karim")
        entry = AuditLog.objects.get()
        self.assertEqual((entry.actor_id, entry.target_id, entry.action), (self.user.pk, self.user.pk, "account_updated"))
        self.assertEqual(entry.changes, {"full_name": [self.user.full_name, "Sara Karim"]})
        self.assertNotIn("Sara Karim", "\n".join(record.output))
        self.assertAlive(session)

    def test_email_and_phone_need_the_current_password(self):
        session = self.sign_in()
        for field, value in (("email", "new@example.com"), ("phone_number", "07501112233")):
            r = self.patch_me(session, **{field: value})
            self.assertError(r, 400, "validation_error", ["current_password"])
            self.assertEqual(codes(r), {"current_password": ["required"]})
        self.assertEqual((self.stored().email, self.stored().phone_number), (self.user.email, self.user.phone_number))
        self.assertFalse(AuditLog.objects.exists())

    def test_a_wrong_password_changes_nothing_reveals_nothing_and_signs_nobody_out(self):
        other = account("customer")
        session = self.sign_in()
        r = self.patch_me(session, email=other.email, current_password="wrong-password")
        self.assertError(r, 400, "validation_error")
        self.assertEqual(codes(r), {"current_password": ["wrong_password"]})  # nothing about the taken email
        self.assertAlive(session)

    def test_with_the_password_the_new_details_work_and_sessions_stay(self):
        here, there = self.sign_in(), self.sign_in()
        r = self.patch_me(here, email="New@Example.com", phone_number="0750 111 2233", current_password=PASSWORD)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["email"], r.json()["phone_number"]), ("new@example.com", "+9647501112233"))
        self.assertEqual(AuditLog.objects.get().changes, {
            "email": [self.user.email, "new@example.com"], "phone_number": [self.user.phone_number, "+9647501112233"],
        })  # fmt: skip
        self.assertAlive(there)
        self.assertEqual(self.post(LOGIN, {"email": "new@example.com", "password": PASSWORD}).status_code, 200)

    def test_someone_elses_email_or_phone_is_refused(self):
        other = account("customer")
        session = self.sign_in()
        for field in ("email", "phone_number"):
            r = self.patch_me(session, **{field: getattr(other, field)}, current_password=PASSWORD)
            self.assertError(r, 400, "validation_error", [field])
            self.assertEqual(codes(r), {field: ["unique"]})
        self.assertFalse(AuditLog.objects.exists())

    def test_a_value_sent_back_unchanged_is_not_a_change(self):
        session = self.sign_in()
        r = self.patch_me(session, email=self.user.email.upper(), full_name="Renamed")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(AuditLog.objects.get().changes), ["full_name"])

    def test_artisans_and_drivers_are_customers_too(self):
        for kind in ("artisan", "driver"):
            r = self.patch_me(self.sign_in(account(kind)), full_name="New Name")
            self.assertEqual(r.status_code, 200, r.content)

    def test_staff_change_only_their_language(self):
        for kind in ("admin", "super_admin"):
            session = self.sign_in(account(kind))
            for data in (
                {"full_name": "Other"},
                {"email": "x@example.com", "current_password": PASSWORD},
                {"phone_number": "07501234000", "current_password": PASSWORD},
                # A wrong password gets the same answer: a stolen staff session learns nothing about it.
                {"email": "x@example.com", "current_password": "wrong-password"},
                {"preferred_language": "ar", "current_password": "wrong-password"},
            ):
                self.assertError(self.patch_me(session, **data), 403, "permission_denied")
            self.assertEqual(self.patch_me(session, preferred_language="ar").status_code, 200)
        self.assertFalse(AuditLog.objects.exists())

    def test_a_name_can_change_only_so_often_because_every_rename_is_kept(self):
        session = self.sign_in()
        for number in range(10):
            self.assertEqual(self.patch_me(session, full_name=f"Name {number}").status_code, 200)
        self.assertEqual(self.patch_me(session, full_name="One Too Many").status_code, 429)
        self.assertEqual(self.patch_me(session, preferred_language="ar").status_code, 200)
        self.assertEqual(self.patch_me(session, email="n@example.com", current_password=PASSWORD).status_code, 200)
        self.assertEqual(self.patch_me(self.sign_in(account("customer")), full_name="Someone Else").status_code, 200)
        self.assertEqual(AuditLog.objects.filter(target=self.user, changes__has_key="full_name").count(), 10)

    def test_nothing_to_change_or_anything_else_is_refused(self):
        session = self.sign_in()
        self.assertError(self.patch_me(session), 400, "validation_error")
        self.assertError(self.patch_me(session, current_password=PASSWORD), 400, "validation_error")
        self.assertError(self.patch_me(session, full_name="X", is_staff=True), 400, "validation_error", ["is_staff"])
        self.assertError(self.patch_me(session, password=NEW), 400, "validation_error", ["password"])
        self.assertError(self.patch_me(session, full_name="   "), 400, "validation_error", ["full_name"])
        self.assertEqual(self.stored().full_name, self.user.full_name)


class PasswordTests(Case):
    def change(self, session, current=PASSWORD, new=NEW):
        return self.send(PASSWORD_URL, session, current_password=current, new_password=new)

    def test_this_phone_stays_signed_in_and_every_other_session_ends(self):
        here, there = self.sign_in(), self.sign_in()
        r = self.change(here)
        self.assertEqual(r.status_code, 200, r.content)
        fresh = r.json()
        self.assertEqual(set(fresh), {"user", "access", "refresh"})
        self.assertDead(there)
        self.assertDead(here)
        self.assertAlive(fresh)
        self.assertEqual(self.post(LOGIN, {"email": self.user.email, "password": PASSWORD}).status_code, 401)
        self.sign_in(password=NEW)

    def test_the_audit_and_the_off_server_record_say_so_without_the_password(self):
        session = self.sign_in()
        with self.assertLogs("dastkar.security", "INFO") as record, self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.change(session).status_code, 200)
        entry = AuditLog.objects.get()
        self.assertEqual(
            (entry.actor_id, entry.target_id, entry.changes), (self.user.pk, self.user.pk, {"credentials_reset": [False, True]})
        )
        line = "\n".join(record.output)
        self.assertEqual(json.loads(line.split("audit ", 1)[1])["changes"], {"credentials_reset": [False, True]})
        for secret in (PASSWORD, NEW, "pbkdf2"):
            self.assertNotIn(secret, line)
        with tempfile.TemporaryDirectory() as folder:  # what an operator sees after a restore
            copy, listed = Path(folder, "security.log"), StringIO()
            copy.write_text(f"INFO dastkar.security {record.records[0].getMessage()}\n", encoding="utf-8")
            call_command("list_security_actions", str(copy), "--since", "2000-01-01T00:00:00+00:00", stdout=listed)
        self.assertIn("credentials_reset [False, True]", listed.getvalue())

    def test_refusals_change_nothing(self):
        here, there = self.sign_in(), self.sign_in()
        for data, expected in (
            ({"current_password": "wrong-password", "new_password": NEW}, {"current_password": ["wrong_password"]}),
            ({"current_password": PASSWORD, "new_password": PASSWORD}, {"new_password": ["password_unchanged"]}),
            ({"current_password": PASSWORD, "new_password": "x" * 129}, {"new_password": ["max_length"]}),
            ({"new_password": NEW}, {"current_password": ["required"]}),
        ):
            r = self.send(PASSWORD_URL, here, **data)
            self.assertError(r, 400, "validation_error")
            self.assertEqual(codes(r), expected)
        r = self.change(here, new="12345678")
        self.assertIn("password_too_common", codes(r)["new_password"])
        self.assertAlive(here)
        self.assertAlive(there)
        self.assertFalse(AuditLog.objects.exists())

    def test_admins_change_their_own_password_the_super_admin_does_not(self):
        admin, boss = account("admin"), account("super_admin")
        self.assertEqual(self.change(self.sign_in(admin)).status_code, 200)
        session = self.sign_in(boss)
        for password in (PASSWORD, "wrong-password"):  # no answer about the password either
            self.assertError(self.change(session, current=password), 403, "permission_denied")
            self.assertError(self.send(OTHERS, session, current_password=password), 403, "permission_denied")
        self.assertAlive(session)
        self.assertTrue(User.objects.get(pk=boss.pk).check_password(PASSWORD))

    def test_needs_a_session(self):
        for url, data in ((PASSWORD_URL, {"current_password": PASSWORD, "new_password": NEW}), (OTHERS, {"current_password": PASSWORD})):
            self.assertEqual(self.post(url, data).status_code, 401)

    def test_the_current_password_can_be_tried_only_so_often_per_account(self):
        session = self.sign_in()
        for _ in range(4):
            self.change(session, current="no")
        for _ in range(3):
            self.send(OTHERS, session, current_password="no")
        for _ in range(3):
            self.patch_me(session, email="x@example.com", current_password="no")
        self.assertEqual(self.send(OTHERS, session, current_password=PASSWORD).status_code, 429)
        self.assertEqual(self.patch_me(session, email="x@example.com", current_password=PASSWORD).status_code, 429)
        self.assertEqual(self.patch_me(session, full_name="Still Allowed").status_code, 200)
        other = account("customer")
        self.assertEqual(self.send(OTHERS, self.sign_in(other), current_password=PASSWORD).status_code, 200)


class SignOutOthersTests(Case):
    def test_only_this_phone_stays_and_nothing_says_a_password_changed(self):
        here, there = self.sign_in(), self.sign_in()
        r = self.send(OTHERS, here, current_password=PASSWORD)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertDead(there)
        self.assertDead(here)
        self.assertAlive(r.json())
        self.sign_in()  # the password is unchanged
        self.assertFalse(AuditLog.objects.exists())

    def test_a_wrong_password_ends_nothing(self):
        here, there = self.sign_in(), self.sign_in()
        r = self.send(OTHERS, here, current_password="wrong-password")
        self.assertEqual(codes(r), {"current_password": ["wrong_password"]})
        self.assertAlive(here)
        self.assertAlive(there)


class PushRegistrationTests(Case):
    def device(self, user, session, name):
        return Device.objects.create(
            user=user, installation_id=f"fid-{name}", secret_hash="x" * 64, platform="android", ref=f"ref-{name}",
            session=AccessToken(session["access"])[SESSION_CLAIM], auth_version=user.auth_version,
            expires_at=timezone.now() + timedelta(hours=1),
        )  # fmt: skip

    def test_only_this_phones_registration_moves_to_the_new_session(self):
        stranger = account("customer")
        self.device(stranger, self.sign_in(stranger), "stranger")
        for url, body in (
            (PASSWORD_URL, {"current_password": PASSWORD, "new_password": NEW}),
            (OTHERS, {"current_password": NEW}),
        ):
            password = PASSWORD if url == PASSWORD_URL else NEW
            here, there = self.sign_in(password=password), self.sign_in(password=password)
            Device.objects.filter(user=self.user).delete()
            mine = self.device(self.stored(), here, "mine")
            self.device(self.stored(), there, "theirs")
            fresh = self.send(url, here, **body).json()
            self.assertEqual(list(Device.objects.filter(user=self.user).values_list("pk", flat=True)), [mine.pk])
            before = mine.expires_at
            mine.refresh_from_db()
            self.assertEqual(
                (mine.session, mine.auth_version, mine.ref),
                (RefreshToken(fresh["refresh"])[SESSION_CLAIM], self.stored().auth_version, "ref-mine"),
            )
            self.assertGreater(mine.expires_at, before)  # it lasts as long as the new session
        self.assertEqual(Device.objects.filter(user=stranger).count(), 1)

    def test_a_push_failure_never_undoes_the_change(self):
        here, there = self.sign_in(), self.sign_in()
        with patch("push.registration.Device.objects.filter", side_effect=RuntimeError), self.assertLogs("push", "WARNING"):
            r = self.send(PASSWORD_URL, here, current_password=PASSWORD, new_password=NEW)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertDead(there)
        self.assertAlive(r.json())


class RaceTests(TransactionTestCase):
    """Real connections. Each operation is started while the other holds the account locked."""

    thread = races.SignInAgainstSuspensionTests.thread
    waiting = races.SignInAgainstSuspensionTests.waiting

    def setUp(self):
        prune(everything=True)
        self.user = account("customer")

    def session(self, user=None):
        refresh = LoginSerializer.get_token(User.objects.get(pk=(user or self.user).pk))
        return {"access": str(refresh.access_token), "refresh": str(refresh)}

    def call(self, method, url, data, session=None):
        extra = {"HTTP_AUTHORIZATION": f"Bearer {session['access']}"} if session else {}
        return getattr(APIClient(), method)(url, data, format="json", **extra)

    def change(self, session, new=NEW):
        return self.call("post", PASSWORD_URL, {"current_password": PASSWORD, "new_password": new}, session)

    def suspend(self):
        boss = account("super_admin")
        return lambda: services.change_account(boss, self.user.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "suspended"})

    def overlap(self, first, second):
        """`second` starts while `first` is done but not committed; both results."""
        with transaction.atomic():
            one = first()
            thread, result = self.thread(second)
            self.assertTrue(self.waiting(thread), result)
        thread.join(20)
        return one, result[0]

    def alive(self, session):
        return (
            self.call("get", ME, None, session).status_code == 200
            or self.call("post", REFRESH, {"refresh": session["refresh"]}).status_code == 200
        )

    def test_a_refresh_before_the_change_does_not_survive_it(self):
        here, there = self.session(), self.session()
        refreshed, changed = self.overlap(
            lambda: self.call("post", REFRESH, {"refresh": there["refresh"]}), lambda: self.change(here)
        )
        self.assertEqual((refreshed.status_code, changed.status_code), (200, 200))
        self.assertFalse(self.alive(refreshed.json()))
        self.assertTrue(self.alive(changed.json()))

    def test_a_refresh_after_the_change_gets_nothing(self):
        here, there = self.session(), self.session()
        changed, refreshed = self.overlap(
            lambda: self.change(here), lambda: self.call("post", REFRESH, {"refresh": there["refresh"]})
        )
        self.assertEqual((changed.status_code, refreshed.status_code), (200, 401))

    def test_a_sign_in_with_the_old_password_does_not_survive_the_change(self):
        login = lambda: self.call("post", LOGIN, {"email": self.user.email, "password": PASSWORD})  # noqa: E731
        here = self.session()
        signed, changed = self.overlap(login, lambda: self.change(here))
        self.assertEqual((signed.status_code, changed.status_code), (200, 200))
        self.assertFalse(self.alive(signed.json()))

    def test_a_sign_in_with_the_old_password_gets_nothing_after_the_change(self):
        here = self.session()
        changed, signed = self.overlap(
            lambda: self.change(here),
            lambda: self.call("post", LOGIN, {"email": self.user.email, "password": PASSWORD}),
        )
        self.assertEqual((changed.status_code, signed.status_code), (200, 401))

    def test_of_two_changes_at_once_only_the_first_happens(self):
        here, there = self.session(), self.session()
        one, two = self.overlap(lambda: self.change(here), lambda: self.change(there, new="Third-Horse-23"))
        self.assertEqual((one.status_code, two.status_code), (200, 401))
        self.assertTrue(User.objects.get(pk=self.user.pk).check_password(NEW))

    def test_a_suspension_first_leaves_the_password_alone(self):
        here = self.session()
        _, changed = self.overlap(self.suspend(), lambda: self.change(here))
        self.assertEqual(changed.status_code, 401)
        self.assertTrue(User.objects.get(pk=self.user.pk).check_password(PASSWORD))

    def test_a_suspension_after_the_change_ends_the_new_session(self):
        here = self.session()
        changed, _ = self.overlap(lambda: self.change(here), self.suspend())
        self.assertEqual(changed.status_code, 200)
        self.assertFalse(self.alive(changed.json()))

    @override_settings(PUSH_PROVIDER="fcm")
    def test_an_old_sessions_late_push_registration_is_refused(self):
        here, there = self.session(), self.session()

        def late():
            client = APIClient()
            client.credentials(HTTP_AUTHORIZATION=f"Bearer {there['access']}")
            return register(client, FID2, SECRET)

        changed, registered = self.overlap(lambda: self.change(here), late)
        self.assertEqual((changed.status_code, registered.status_code), (200, 401))
        self.assertFalse(Device.objects.exists())

    @override_settings(PUSH_PROVIDER="fcm")
    def test_a_registration_just_before_the_change_is_forgotten(self):
        here, there = self.session(), self.session()

        def early():
            client = APIClient()
            client.credentials(HTTP_AUTHORIZATION=f"Bearer {there['access']}")
            return register(client, FID, SECRET)

        registered, changed = self.overlap(early, lambda: self.change(here))
        self.assertEqual((registered.status_code, changed.status_code), (200, 200))
        self.assertFalse(Device.objects.exists())

    def test_two_accounts_cannot_take_the_same_email(self):
        other = account("customer")
        take = lambda session: self.call(  # noqa: E731
            "patch", ME, {"email": "wanted@example.com", "current_password": PASSWORD}, session
        )
        mine, theirs = self.session(), self.session(other)
        one, two = self.overlap(lambda: take(mine), lambda: take(theirs))
        self.assertEqual((one.status_code, two.status_code), (200, 400), two.content)

    def test_someone_made_an_admin_meanwhile_keeps_their_details(self):
        here = self.session()
        boss = account("super_admin")
        _, renamed = self.overlap(
            lambda: services.change_account(boss, self.user.pk, AuditLog.Action.ADMIN_ROLE_SET, {"is_staff": True}, []),
            lambda: self.call("patch", ME, {"full_name": "Too Late"}, here),
        )
        self.assertEqual(renamed.status_code, 403, renamed.content)

    def test_a_rename_waits_for_an_order_being_placed(self):
        """What keeps a past order's name right: checkout shares the account's row, a rename takes it."""
        here = self.session()
        with transaction.atomic():
            checkout._share(User, [self.user.pk])
            thread, result = self.thread(lambda: self.call("patch", ME, {"full_name": "After The Order"}, here))
            self.assertTrue(self.waiting(thread), result)
        thread.join(20)
        self.assertEqual(result[0].status_code, 200)
