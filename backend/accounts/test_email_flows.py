"""Email verification and forgotten-password recovery (Phase A.4a), through the API and the mail worker."""

import json
from datetime import timedelta

from django.db import connection, transaction
from django.test import TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from dastkar.throttling import _digest, prune
from push.models import Device

from . import email_flows, services
from . import test_sign_in_races as races  # a module import, so its tests are not collected again
from .email_testing import (
    DISPUTE, EMAIL_ON, FORGOT, NEW, RESET, SEND_CODE, VERIFY, MailCase, code_in, codes, fresh, outbox, phone, verified,
    work,
)  # fmt: skip
from .models import AuditLog, EmailRequest, User, UserSession
from .test_api import LOGIN, ME
from .test_rbac import PASSWORD, account


@EMAIL_ON
class VerificationTests(MailCase):
    def setUp(self):
        super().setUp()
        self.user = self.customer(proven=False)
        self.session = self.sign_in(self.user)

    def ask(self):
        r = self.send(SEND_CODE, self.session)
        self.assertEqual(r.status_code, 200, r.content)
        work()
        return code_in(outbox(self.user.email)[-1])

    def verify(self, code, password=PASSWORD):
        return self.send(VERIFY, self.session, code=code, current_password=password)

    def status(self):
        return self.me(self.session).json()["email_status"]

    def test_a_code_sent_to_the_address_verifies_it_with_the_current_password(self):
        self.assertEqual(self.status(), "unverified")
        code = self.ask()
        r = self.verify(code, "wrong-password")
        self.assertEqual(codes(r), {"current_password": ["wrong_password"]})
        self.assertEqual(self.rows("verify").get().attempts, 0)  # a typing mistake in the password costs no try
        r = self.verify(code)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["email_status"], "verified")
        self.assertIsNotNone(fresh(self.user).email_verified_at)
        self.assertEqual(AuditLog.objects.get().changes, {"email_verified": [False, True]})
        self.assertFalse(self.rows("verify").exists())

    def test_five_wrong_tries_end_a_code_and_each_is_kept_although_the_request_fails(self):
        code = self.ask()
        wrong = "00000000" if code != "00000000" else "11111111"
        for tries in range(1, 6):
            self.assertInvalidCode(self.verify(wrong))
            self.assertEqual(self.rows("verify").get().attempts, tries)
        self.assertInvalidCode(self.verify(code))
        self.assertIsNone(fresh(self.user).email_verified_at)

    def test_a_code_expires(self):
        code = self.ask()
        self.rows("verify").update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertInvalidCode(self.verify(code))

    def test_a_code_dies_with_the_password_the_address_or_the_session_version(self):
        for name, change in (
            ("signed out elsewhere", lambda: User.objects.filter(pk=self.user.pk).update(auth_version=1)),
            ("password changed", lambda: self.changed_password()),
            ("address changed and changed back", lambda: self.there_and_back()),
        ):
            with self.subTest(name):
                prune(everything=True)
                self.session = self.sign_in(self.user)
                code = self.ask()
                change()
                self.session = self.sign_in(self.user)
                self.assertInvalidCode(self.verify(code))

    def changed_password(self):
        user = fresh(self.user)
        user.set_password(PASSWORD)  # a new hash of the same words is still a change
        user.save(update_fields=["password"])

    def there_and_back(self):
        original = self.user.email
        User.objects.filter(pk=self.user.pk).update(email="elsewhere@example.com")
        User.objects.filter(pk=self.user.pk).update(email=original)

    def test_a_newer_code_replaces_the_earlier_one(self):
        first = self.ask()
        second = self.ask()
        self.assertInvalidCode(self.verify(first))
        self.assertEqual(self.verify(second).status_code, 200)

    def test_who_may_ask(self):
        for kind in ("admin", "super_admin"):
            r = self.send(SEND_CODE, self.sign_in(account(kind)))
            self.assertError(r, 403, "permission_denied")
        unchecked = self.customer(proven=False)
        User.objects.filter(pk=unchecked.pk).update(email_claim="unchecked")
        session = self.sign_in(unchecked)
        self.assertEqual(self.me(session).json()["email_status"], "unchecked")
        self.assertError(self.send(SEND_CODE, session), 403, "recovery_required")
        self.assertError(self.send(VERIFY, session, code="12345678", current_password=PASSWORD), 403, "recovery_required")
        proven = self.sign_in(self.customer())
        self.assertEqual(codes(self.send(SEND_CODE, proven)), {"non_field_errors": ["already_verified"]})
        self.assertEqual(self.post(SEND_CODE, {}).status_code, 401)

    def test_a_code_can_be_asked_for_three_times_an_hour(self):
        for _ in range(3):
            self.assertEqual(self.send(SEND_CODE, self.session).status_code, 200)
        self.assertEqual(self.send(SEND_CODE, self.session).status_code, 429)


@EMAIL_ON
class ResetTests(MailCase):
    def test_every_address_gets_the_same_answer_for_the_same_work(self):
        people = {
            "verified": self.customer(),
            "unverified": self.customer(proven=False),
            "suspended": self.customer(),
            "admin": verified(account("admin")),
            "super admin": verified(account("super_admin")),
        }
        services.change_account(people["super admin"], people["suspended"].pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "suspended"})
        addresses = {name: user.email for name, user in people.items()} | {"unknown": "nobody@example.com"}
        seen = {}
        for name, address in addresses.items():
            prune(everything=True)
            with CaptureQueriesContext(connection) as queries:
                r = self.post(FORGOT, {"email": address})
            seen[name] = (r.status_code, sorted(r.json()), len(queries))
        self.assertEqual(len(set(map(str, seen.values()))), 1, seen)
        work()
        self.assertEqual([m.to for m in outbox()], [[people["verified"].email]])

    def test_a_reset_changes_the_password_ends_every_session_and_phone_and_says_so(self):
        user = self.customer()
        here, there = self.sign_in(user), self.sign_in(user)
        phone(user, "here"), phone(user, "there")
        for _ in range(3):
            self.post(LOGIN, {"email": user.email, "password": "wrong-password"})
        request = self.forgot(user.email)
        AuditLog.objects.all().delete()
        r = self.reset(request, code_in(outbox(user.email)[-1]))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json(), {})  # no tokens: the person signs in
        self.assertDead(here)
        self.assertDead(there)
        self.assertFalse(Device.objects.filter(user=user).exists())
        self.assertFalse(UserSession.objects.filter(user=user).exists())
        self.assertEqual(self.post(LOGIN, {"email": user.email, "password": PASSWORD}).status_code, 401)
        self.sign_in(user, NEW)
        self.assertEqual(AuditLog.objects.get().changes, {"credentials_reset": [False, True]})
        work()
        self.assertIn("password was changed", outbox(user.email)[-1].subject.lower())

    def test_the_address_limit_on_sign_in_is_lifted_by_a_reset(self):
        user = self.customer()
        for _ in range(20):
            forget_network_sign_in_limit()
            self.post(LOGIN, {"email": user.email, "password": "wrong-password"})
        forget_network_sign_in_limit()
        self.assertEqual(self.post(LOGIN, {"email": user.email, "password": PASSWORD}).status_code, 429)
        request = self.forgot(user.email)
        self.assertEqual(self.reset(request, code_in(outbox()[-1])).status_code, 200)
        forget_network_sign_in_limit()
        self.sign_in(user, NEW)

    def test_a_code_works_once(self):
        user = self.customer()
        request = self.forgot(user.email)
        code = code_in(outbox()[-1])
        self.assertEqual(self.reset(request, code).status_code, 200)
        self.assertInvalidCode(self.reset(request, code, "Third-Horse-23"))

    def test_the_request_id_is_needed_so_a_stranger_cannot_use_up_your_tries(self):
        user = self.customer()
        mine = self.forgot(user.email)
        my_code = code_in(outbox()[-1])
        theirs = self.forgot(user.email)  # anyone can ask for this address
        for _ in range(5):
            self.assertInvalidCode(self.reset(theirs, "00000000"))
        self.assertInvalidCode(self.reset("not-an-id", my_code))
        self.assertEqual(self.reset(mine, my_code).status_code, 200)

    def test_a_new_request_never_ends_an_earlier_code(self):
        user = self.customer()
        requests = []
        for _ in range(4):
            prune(everything=True)
            requests.append(self.forgot(user.email))
        self.assertEqual(len(outbox(user.email)), 4)
        self.assertEqual(self.reset(requests[0], code_in(outbox()[0])).status_code, 200)
        self.assertInvalidCode(self.reset(requests[1], code_in(outbox()[1])))  # one success ends the others

    def test_a_weak_password_keeps_the_code_and_says_nothing_to_someone_without_it(self):
        user = self.customer()
        request = self.forgot(user.email)
        code = code_in(outbox()[-1])
        self.assertInvalidCode(self.reset(request, "00000000", "123"))
        r = self.reset(request, code, "12345678")
        self.assertIn("password_too_common", codes(r)["new_password"])
        self.assertEqual(self.reset(request, code).status_code, 200)

    def test_whether_the_account_may_still_reset_is_judged_again_when_the_code_is_used(self):
        boss = account("super_admin")
        changes = (
            ("suspended", lambda u: services.change_account(boss, u.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "suspended"})),
            ("made an admin", lambda u: services.change_account(boss, u.pk, AuditLog.Action.ADMIN_ROLE_SET, {"is_staff": True}, [])),
            ("given another address", lambda u: User.objects.filter(pk=u.pk).update(email=f"moved-{u.email}")),
            ("unverified", lambda u: User.objects.filter(pk=u.pk).update(email_verified_at=None)),
        )
        for name, change in changes:
            with self.subTest(name):
                prune(everything=True)
                user = self.customer()
                request = self.forgot(user.email)
                code = code_in(outbox(user.email)[-1])
                change(user)
                self.assertInvalidCode(self.reset(request, code))

    def test_wrong_tries_count_even_for_an_address_nobody_has(self):
        request = self.forgot("nobody@example.com")
        for _ in range(3):
            self.assertInvalidCode(self.reset(request, "00000000"))
        self.assertEqual(self.rows("password").get().attempts, 3)

    def test_requests_are_limited_per_address_typed_and_per_network(self):
        for _ in range(3):
            self.assertEqual(self.post(FORGOT, {"email": "nobody@example.com"}).status_code, 200)
        self.assertEqual(self.post(FORGOT, {"email": "Nobody@Example.com"}).status_code, 429)
        for number in range(6):
            self.assertEqual(self.post(FORGOT, {"email": f"n{number}@example.com"}).status_code, 200)
        self.assertEqual(self.post(FORGOT, {"email": "another@example.com"}).status_code, 429)

    def test_no_code_is_stored_or_logged(self):
        user = self.customer()
        with self.assertLogs("dastkar.security", "INFO") as record, self.assertLogs("dastkar.mail", "INFO") as sent:
            with self.captureOnCommitCallbacks(execute=True):
                request = self.forgot(user.email)
                code = code_in(outbox()[-1])
                self.reset(request, "00000000")
                self.reset(request, code)
        everything = json.dumps(list(EmailRequest.objects.values()), default=str) + json.dumps(
            list(AuditLog.objects.values()), default=str
        ) + "\n".join(record.output + sent.output)
        self.assertNotIn(code, everything)
        self.assertNotIn(request, everything)
        self.assertNotIn(NEW, everything)


def forget_network_sign_in_limit():
    """Forgets the ten-a-minute limit of the test client's address, keeping the limit of the email."""
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM dastkar_throttlebucket WHERE key = %s", [_digest("throttle_login_127.0.0.1")])


class OffTests(MailCase):
    def test_without_email_everyone_gets_the_same_refusal(self):
        user = self.customer()
        session = self.sign_in(user)
        for send in (
            lambda: self.post(FORGOT, {"email": user.email}),
            lambda: self.post(FORGOT, {"email": "nobody@example.com"}),
            lambda: self.reset("x" * 43, "12345678"),
            lambda: self.send(SEND_CODE, session),
            lambda: self.send(VERIFY, session, code="12345678", current_password=PASSWORD),
        ):
            self.assertError(send(), 503, "email_unavailable")
        self.assertFalse(EmailRequest.objects.exists())

    @override_settings(EMAIL_DELIVERY="smtp", EMAIL_CODE_KEY="too-short")
    def test_without_a_code_key_email_stays_off(self):
        self.assertError(self.post(FORGOT, {"email": "nobody@example.com"}), 503, "email_unavailable")


@EMAIL_ON
class ConcurrencyTests(TransactionTestCase):
    """Real connections: each operation starts while the other holds the account locked."""

    thread = races.SignInAgainstSuspensionTests.thread
    waiting = races.SignInAgainstSuspensionTests.waiting

    def setUp(self):
        prune(everything=True)
        self.user = verified(account("customer"))

    def call(self, url, data):
        return APIClient().post(url, data, format="json")

    def requested(self):
        request = self.call(FORGOT, {"email": self.user.email}).json()["request"]
        work()
        return request, code_in(outbox(self.user.email)[-1])

    def reset(self, request, code, password=NEW):
        return self.call(RESET, {"request": request, "code": code, "new_password": password})

    def overlap(self, first, second):
        with transaction.atomic():
            one = first()
            thread, result = self.thread(second)
            self.assertTrue(self.waiting(thread), result)
        thread.join(20)
        return one, result[0]

    def test_of_two_confirmations_at_once_only_one_happens(self):
        request, code = self.requested()
        # The first without HTTP: inside the open transaction its rate-limit row would be what the second waits for.
        _, two = self.overlap(
            lambda: email_flows.set_password_by_code(request, code, NEW), lambda: self.reset(request, code, "Third-Horse-23")
        )
        self.assertEqual(two.status_code, 400)
        self.assertTrue(fresh(self.user).check_password(NEW))

    def test_a_suspension_first_stops_the_reset(self):
        request, code = self.requested()
        boss = account("super_admin")
        _, answer = self.overlap(
            lambda: services.change_account(boss, self.user.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "suspended"}),
            lambda: self.reset(request, code),
        )
        self.assertEqual(answer.status_code, 400)
        self.assertTrue(fresh(self.user).check_password(PASSWORD))

    def test_an_address_change_first_stops_the_reset(self):
        request, code = self.requested()
        boss = account("super_admin")
        _, answer = self.overlap(
            lambda: services.change_account(boss, self.user.pk, AuditLog.Action.ACCOUNT_UPDATED, {"email": "new@example.com"}),
            lambda: self.reset(request, code),
        )
        self.assertEqual(answer.status_code, 400)
        self.assertTrue(fresh(self.user).check_password(PASSWORD))


@EMAIL_ON
class OwnProfileTests(MailCase):
    def test_only_the_person_sees_whether_their_address_is_verified(self):
        user = self.customer()
        session = self.sign_in(user)
        self.assertEqual(session["user"]["email_status"], "verified")
        boss = self.sign_in(account("super_admin"))
        seen = self.client.get(f"/api/admin/users/{user.pk}/", **self.bearer(boss["access"])).json()
        self.assertNotIn("email_status", seen)

    def test_a_password_change_or_signing_out_elsewhere_keeps_the_address_verified(self):
        user = self.customer()
        session = self.sign_in(user)
        r = self.send("/api/auth/logout-others/", session, current_password=PASSWORD)
        self.assertEqual(r.json()["user"]["email_status"], "verified")
        r = self.send("/api/auth/password/", r.json(), current_password=PASSWORD, new_password=NEW)
        self.assertEqual(r.json()["user"]["email_status"], "verified")

    def test_changing_your_own_address_unverifies_it_and_tells_the_old_one(self):
        user = self.customer()
        old = user.email
        session = self.sign_in(user)
        r = self.client.patch(ME, {"email": "new@example.com", "current_password": PASSWORD}, format="json", **self.bearer(session["access"]))
        self.assertEqual(r.json()["email_status"], "unverified")
        work()
        self.assertEqual([m.to for m in outbox()], [[old]])
        self.assertNotIn(user.full_name, outbox()[0].body)

    def test_disputing_needs_the_password(self):
        session = self.sign_in(self.customer())
        r = self.send(DISPUTE, session, current_password="wrong-password")
        self.assertEqual(codes(r), {"current_password": ["wrong_password"]})
        self.assertEqual(self.send(DISPUTE, session, current_password=PASSWORD).json(), {"disputed": False})
