"""Accounts made or changed by staff (Phase A.4a): no password is ever issued, and no address an Admin chooses becomes
a way into someone's account."""

from django.db import transaction
from django.test import TransactionTestCase
from rest_framework.test import APIClient

from dastkar.throttling import prune

from . import email_flows
from . import test_sign_in_races as races  # a module import, so its tests are not collected again
from .email_testing import (
    EMAIL_ON, FORGOT, NEW, RESET, SEND_CODE, MailCase, code_in, codes, fresh, outbox, verified, work,
)  # fmt: skip
from .models import AuditLog, User
from .test_api import LOGIN
from .test_rbac import ADMINS, PASSWORD, USERS, account

PERSON = {"email": "new@example.com", "full_name": "New Person", "phone_number": "07501230001"}


class StaffCase(MailCase):
    def setUp(self):
        super().setUp()
        self.boss = account("super_admin")
        self.session = self.sign_in(self.boss)

    def staff(self, method, url, data=None):
        return getattr(self.client, method)(url, data, format="json", **self.bearer(self.session["access"]))

    def invite(self, **fields):
        r = self.staff("post", USERS, PERSON | fields)
        self.assertEqual(r.status_code, 201, r.content)
        work()
        return User.objects.get(pk=r.json()["id"])

    def activate(self, address, password=NEW):
        prune(everything=True)
        request = self.forgot(address)
        return self.reset(request, code_in(outbox(address)[-1]), password)


@EMAIL_ON
class InvitationTests(StaffCase):
    def test_an_admin_sets_no_password_and_the_holder_sets_it_by_proving_the_address(self):
        user = self.invite()
        self.assertEqual((user.email_claim, user.has_usable_password(), user.email_verified_at), ("invited", False, None))
        invitation = outbox("new@example.com")[0]
        self.assertNotRegex(invitation.body, r"\d{8}")
        self.assertNotIn("New Person", invitation.body)
        self.assertEqual(self.post(LOGIN, {"email": user.email, "password": PASSWORD}).status_code, 401)
        r = self.activate(user.email)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn("Set up", outbox(user.email)[-1].subject)
        user = fresh(user)
        self.assertEqual((user.email_claim, user.email_status), ("", "verified"))
        self.assertEqual(self.sign_in(user, NEW)["user"]["email_status"], "verified")

    def test_a_password_cannot_be_sent(self):
        r = self.staff("post", USERS, PERSON | {"password": PASSWORD})
        self.assertError(r, 400, "validation_error", ["password"])
        self.assertFalse(User.objects.filter(email="new@example.com").exists())

    def test_changing_an_invited_address_moves_the_invitation_and_ends_the_old_code(self):
        user = self.invite()
        request = self.forgot("new@example.com")
        old_code = code_in(outbox("new@example.com")[-1])
        r = self.staff("patch", f"{USERS}{user.pk}/", {"email": "right@example.com"})
        self.assertEqual(r.status_code, 200, r.content)
        work()
        self.assertIn("account was made", outbox("right@example.com")[0].subject)
        self.assertInvalidCode(self.reset(request, old_code))
        sent = len(outbox())
        self.forgot("new@example.com")  # nobody's address now
        self.assertEqual(len(outbox()), sent)
        self.assertEqual(self.activate("right@example.com").status_code, 200)

    def test_an_account_waiting_for_activation_cannot_be_made_an_admin(self):
        user = self.invite()
        r = self.staff("put", f"{ADMINS}{user.pk}/", {"permissions": ["manage_users"]})
        self.assertEqual(codes(r), {"non_field_errors": ["activation_required"]})
        self.assertFalse(fresh(user).is_staff)
        self.activate(user.email)
        self.assertEqual(self.staff("put", f"{ADMINS}{user.pk}/", {"permissions": ["manage_users"]}).status_code, 200)

    def test_suspended_or_deleted_accounts_are_sent_nothing(self):
        user = self.invite()
        self.staff("patch", f"{USERS}{user.pk}/", {"status": "suspended"})
        sent = len(outbox())
        self.forgot(user.email)
        self.assertEqual(len(outbox()), sent)

    def test_admins_are_still_made_with_a_password_and_flagged_in_case_they_are_demoted(self):
        r = self.staff("post", ADMINS, PERSON | {"password": PASSWORD, "permissions": []})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(User.objects.get(pk=r.json()["id"]).email_claim, "unchecked")


class WithoutEmailTests(StaffCase):
    def test_an_admin_cannot_make_an_account_nobody_could_activate(self):
        r = self.staff("post", USERS, PERSON)
        self.assertError(r, 503, "email_unavailable")
        self.assertFalse(User.objects.filter(email="new@example.com").exists())


@EMAIL_ON
class AdminTakeoverTests(StaffCase):
    def test_an_admin_who_moves_a_verified_address_cannot_reset_into_the_account(self):
        user = verified(account("customer"))
        original = user.email
        self.staff("patch", f"{USERS}{user.pk}/", {"email": "admins-own@example.com"})
        work()
        self.assertEqual([m.to for m in outbox()], [[original]])  # the holder is told
        self.forgot("admins-own@example.com")
        self.assertEqual(len(outbox()), 1)
        self.assertEqual(fresh(user).email_status, "unverified")
        self.assertEqual(self.post(LOGIN, {"email": "admins-own@example.com", "password": "guess-guess-1"}).status_code, 401)

    def test_moving_an_address_away_and_back_leaves_it_unverified(self):
        user = verified(account("customer"))
        for address in ("elsewhere@example.com", user.email):
            self.staff("patch", f"{USERS}{user.pk}/", {"email": address})
        self.assertEqual(fresh(user).email_status, "unverified")

    def test_an_account_the_owner_recovered_cannot_be_moved_before_its_holder_activates_it(self):
        user = account("customer")
        User.objects.filter(pk=user.pk).update(email_claim="recovered", password="!gone")
        r = self.staff("patch", f"{USERS}{user.pk}/", {"email": "admins-own@example.com"})
        self.assertEqual(codes(r), {"email": ["recovery_pending"]})
        self.assertEqual(fresh(user).email, user.email)
        self.assertEqual(self.staff("patch", f"{USERS}{user.pk}/", {"full_name": "Still Editable"}).status_code, 200)

    def test_an_account_an_admin_made_before_cannot_verify_or_reset(self):
        user = account("customer")
        User.objects.filter(pk=user.pk).update(email_claim="unchecked")
        self.forgot(user.email)
        self.assertEqual(outbox(), [])
        self.assertError(self.send(SEND_CODE, self.sign_in(user)), 403, "recovery_required")


@EMAIL_ON
class ActivationRaceTests(TransactionTestCase):
    thread = races.SignInAgainstSuspensionTests.thread
    waiting = races.SignInAgainstSuspensionTests.waiting

    def setUp(self):
        prune(everything=True)

    def test_of_two_activations_at_once_only_one_happens(self):
        user = account("customer")
        User.objects.filter(pk=user.pk).update(email_claim="invited", password="!none")
        request = APIClient().post(FORGOT, {"email": user.email}, format="json").json()["request"]
        work()
        code = code_in(outbox(user.email)[-1])
        with transaction.atomic():
            email_flows.set_password_by_code(request, code, NEW)
            thread, result = self.thread(
                lambda: APIClient().post(RESET, {"request": request, "code": code, "new_password": "Third-Horse-23"}, format="json")
            )
            self.assertTrue(self.waiting(thread), result)
        thread.join(20)
        self.assertEqual(result[0].status_code, 400)
        self.assertTrue(fresh(user).check_password(NEW))
        self.assertEqual(AuditLog.objects.filter(target=user, changes__has_key="email_verified").count(), 1)
