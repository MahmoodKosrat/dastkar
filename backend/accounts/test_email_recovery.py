"""The owner's manual recovery of an account (Phase A.4a): two kinds of evidence, 72 hours' notice, disputes, and no
password ever in the owner's hands."""

from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.db.models import F
from django.utils import timezone

from dastkar.throttling import prune
from push.models import Device

from . import mail_worker, services
from .audit_safe import safe_changes
from .email_testing import (
    DISPUTE, EMAIL_ON, NEW, SEND_CODE, VERIFY, MailCase, code_in, fresh, outbox, phone, verified, work,
)  # fmt: skip
from .models import AccountRecovery, AuditLog, EmailBudget, EmailRequest, User, UserSession
from .test_api import LOGIN, ME, REFRESH
from .test_rbac import PASSWORD, account

MOVED = "moved@example.com"
WARNING = "Recovery of your Dastkar account was asked for"


def pass_time(**delta):
    """As if that long had passed: every stored time of the queue and of the recoveries moves back."""
    step = timedelta(**delta)
    stamps = ("created_at", "due_at", "sent_at")
    EmailRequest.objects.update(**{name: F(name) - step for name in stamps})
    AccountRecovery.objects.update(created_at=F("created_at") - step, ready_at=F("ready_at") - step)


def warnings():
    return [m for m in outbox() if m.subject == WARNING]


def recover(*args):
    out = StringIO()
    call_command("recover_account", *args, stdout=out)
    return out.getvalue()


class RecoveryCase(MailCase):
    def setUp(self):
        super().setUp()
        self.user = self.customer()
        self.old = self.user.email

    def start(self, *evidence, email=None, new=MOVED, confirm=True):
        args = ["start", email or self.user.email, "--new-email", new, "--evidence", *(evidence or ("photo-id", "phone-call"))]
        recover(*args, *(["--confirm"] if confirm else []))
        return AccountRecovery.objects.order_by("id").last()

    def finish(self, row, *flags):
        work()  # the warning leaves
        pass_time(hours=72)
        recover("finish", str(row.pk), "--confirm", *flags)
        work()

    def assertRefused(self, words, *args):
        with self.assertRaisesMessage(CommandError, words):
            recover(*args)


@EMAIL_ON
class StartTests(RecoveryCase):
    def test_it_takes_a_photo_id_and_one_more_check_and_keeps_only_their_kinds(self):
        for evidence in (("photo-id",), ("phone-call",), ("phone-call", "order-facts")):
            with self.subTest(evidence=evidence), self.assertRaisesMessage(CommandError, "photo-id"):
                self.start(*evidence)
        with self.assertRaisesMessage(CommandError, "invalid choice"):
            self.start("photo-id", "passport-1234567")
        row = self.start("order-facts", "photo-id", "photo-id")
        self.assertEqual(row.evidence, "photo-id,order-facts")

    def test_it_needs_the_owners_confirmation(self):
        with self.assertRaisesMessage(CommandError, "--confirm"):
            self.start(confirm=False)
        self.assertFalse(AccountRecovery.objects.exists())

    def test_who_cannot_be_recovered(self):
        admin, boss, gone, asleep, other = (
            account("admin"), account("super_admin"), account("customer"), account("customer"), account("customer")
        )  # fmt: skip
        services.delete_account(boss, gone.pk)
        services.change_account(boss, asleep.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "suspended"})
        gone.refresh_from_db()
        for words, email, new in (
            ("recover_superadmin", boss.email, MOVED),
            ("Admin role", admin.email, MOVED),
            ("not active", gone.email, MOVED),
            ("not active", asleep.email, MOVED),
            ("No account", "nobody@example.com", MOVED),
            ("already has", self.old, other.email),
            ("email address", self.old, "not-an-address"),
        ):
            with self.subTest(words=words, email=email), self.assertRaisesMessage(CommandError, words):
                self.start(email=email, new=new)
        self.start()
        with self.assertRaisesMessage(CommandError, "already open"):
            self.start()

    def test_starting_changes_nothing_warns_the_old_address_and_is_recorded(self):
        before = fresh(self.user)
        with self.assertLogs("dastkar.security", "INFO") as record, self.captureOnCommitCallbacks(execute=True):
            row = self.start()
        work()
        after = fresh(self.user)
        self.assertEqual((after.email, after.password, after.email_verified_at), (before.email, before.password, before.email_verified_at))
        self.assertIsNone(row.ready_at)  # the hold has not started: see HoldTests
        self.assertEqual([m.to for m in outbox()], [[self.old]])
        self.assertNotIn(MOVED, outbox()[0].body)
        entry = AuditLog.objects.get()
        self.assertEqual((entry.actor, entry.changes), (None, {"recovery": [None, "started"], "evidence": ["photo-id", "phone-call"]}))
        self.assertIn('"recovery": [null, "started"]', "\n".join(record.output))
        self.assertNotIn(MOVED, "\n".join(record.output))

    def test_it_cannot_finish_before_72_hours(self):
        row = self.start()
        work()
        self.assertRefused("72 hours", "finish", str(row.pk), "--confirm")
        self.assertEqual(fresh(self.user).email, self.old)


class WithoutEmailTests(RecoveryCase):
    def test_it_needs_email_for_the_warning_and_the_activation(self):
        with self.assertRaisesMessage(CommandError, "Email is not set up"):
            self.start()


@EMAIL_ON
class FinishTests(RecoveryCase):
    def test_the_account_moves_to_an_address_only_its_holder_can_use(self):
        session = self.sign_in(self.user)
        phone(self.user, "old")
        row = self.start()
        AuditLog.objects.all().delete()
        self.finish(row)
        user = fresh(self.user)
        self.assertEqual((user.email, user.email_claim, user.has_usable_password(), user.email_verified_at), (MOVED, "recovered", False, None))
        self.assertDead(session)
        self.assertFalse(Device.objects.filter(user=user).exists())
        self.assertFalse(UserSession.objects.filter(user=user).exists())
        closed = AccountRecovery.objects.get()
        self.assertEqual((closed.status, closed.new_email), ("done", ""))
        self.assertEqual(
            AuditLog.objects.get().changes,
            {"recovery": ["pending", "finished"], "email": [self.old, MOVED], "credentials_reset": [False, True]},
        )
        self.assertIn("moved to this address", outbox(MOVED)[-1].subject)
        self.assertEqual(outbox(self.old)[-1].subject, "Your Dastkar email address was changed")
        prune(everything=True)
        request = self.forgot(MOVED)
        self.assertEqual(self.reset(request, code_in(outbox(MOVED)[-1])).status_code, 200)
        self.assertEqual(fresh(user).email_status, "verified")
        self.sign_in(fresh(user), NEW)

    def test_an_account_an_admin_made_becomes_usable_by_email_only_this_way(self):
        User.objects.filter(pk=self.user.pk).update(email_claim="unchecked", email_verified_at=None)
        row = self.start(new=self.old)  # the address is right; who holds it had to be checked
        self.finish(row)
        prune(everything=True)
        request = self.forgot(self.old)
        self.assertEqual(self.reset(request, code_in(outbox(self.old)[-1])).status_code, 200)
        self.assertEqual((fresh(self.user).email_claim, fresh(self.user).email_status), ("", "verified"))

    def test_background_activity_and_signing_in_do_not_touch_a_recovery(self):
        session = self.sign_in(self.user)
        row = self.start()
        self.assertEqual(self.me(session).status_code, 200)
        r = self.post(REFRESH, {"refresh": session["refresh"]})
        self.assertEqual(r.status_code, 200)
        self.sign_in(self.user)
        self.assertEqual(self.post(LOGIN, {"email": self.old, "password": "wrong-password"}).status_code, 401)
        self.assertEqual(AccountRecovery.objects.get().status, "pending")
        self.finish(row)
        self.assertEqual(fresh(self.user).email, MOVED)

    def test_the_holder_can_dispute_it_with_the_password(self):
        session = self.sign_in(self.user)
        row = self.start()
        self.assertEqual(self.send(DISPUTE, session, current_password=PASSWORD).json(), {"disputed": True})
        self.assertEqual(AccountRecovery.objects.get().status, "disputed")
        with self.assertRaisesMessage(CommandError, "disputed"):
            self.finish(row)
        self.assertEqual(fresh(self.user).email, self.old)
        AuditLog.objects.all().delete()
        self.finish(row, "--dispute-reviewed")
        self.assertEqual(fresh(self.user).email, MOVED)
        self.assertEqual(AuditLog.objects.get().changes["dispute_reviewed"], True)

    def test_a_dispute_the_owner_hears_of_holds_it_too(self):
        row = self.start()
        recover("dispute", str(row.pk))
        with self.assertRaisesMessage(CommandError, "disputed"):
            self.finish(row)

    def test_a_change_to_the_account_meanwhile_holds_it_for_review(self):
        session = self.sign_in(self.user)
        row = self.start()
        self.assertEqual(self.send("/api/auth/password/", session, current_password=PASSWORD, new_password=NEW).status_code, 200)
        with self.assertRaisesMessage(CommandError, "changed since"):
            self.finish(row)
        self.finish(row, "--dispute-reviewed")
        self.assertEqual(fresh(self.user).email, MOVED)

    def test_it_is_refused_once_the_account_may_no_longer_be_recovered(self):
        boss = account("super_admin")
        row = self.start()
        services.change_account(boss, self.user.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "suspended"})
        with self.assertRaisesMessage(CommandError, "not active"):
            self.finish(row, "--dispute-reviewed")

    def test_it_is_refused_if_the_new_address_was_taken_meanwhile(self):
        row = self.start()
        account("customer", email=MOVED)
        with self.assertRaisesMessage(CommandError, "already has"):
            self.finish(row)

    def test_a_cancelled_recovery_cannot_be_finished_and_the_list_shows_the_open_ones(self):
        row = self.start()
        self.assertIn(f"recovery {row.pk}", recover("list"))
        recover("cancel", str(row.pk))
        self.assertEqual(AccountRecovery.objects.get().new_email, "")
        with self.assertRaisesMessage(CommandError, "closed"):
            self.finish(row)
        self.assertNotIn(f"recovery {row.pk}", recover("list"))
        self.start()  # a new request, with a new check and a new 72 hours

    def test_finishing_needs_the_confirmation_too(self):
        row = self.start()
        work()
        pass_time(hours=73)
        self.assertRefused("--confirm", "finish", str(row.pk))
        self.assertEqual(fresh(self.user).email, self.old)

    def test_a_verified_account_recovered_to_its_own_address_is_unverified_until_activated(self):
        verified(self.user)
        row = self.start(new=self.old)
        self.finish(row)
        self.assertEqual(fresh(self.user).email_status, "unverified")
        work()


@EMAIL_ON
class HolderTests(RecoveryCase):
    def test_staff_get_one_refusal_before_the_password_is_looked_at(self):
        for kind in ("admin", "super_admin"):
            session = self.sign_in(account(kind))
            for password in (PASSWORD, "wrong-password"):  # no answer about the password either
                with self.subTest(kind=kind, password=password):
                    self.assertError(self.send(DISPUTE, session, current_password=password), 403, "permission_denied")

    def test_the_holder_sees_that_a_recovery_is_open_and_admins_do_not(self):
        session = self.sign_in(self.user)
        self.assertIs(session["user"]["recovery_open"], False)
        row = self.start()
        self.assertIs(self.me(session).json()["recovery_open"], True)
        self.send(DISPUTE, session, current_password=PASSWORD)
        self.assertIs(self.me(session).json()["recovery_open"], True)  # disputed, still open
        boss = self.sign_in(account("super_admin"))
        seen = self.client.get(f"/api/admin/users/{self.user.pk}/", **self.bearer(boss["access"])).json()
        self.assertNotIn("recovery_open", seen)
        recover("cancel", str(row.pk))
        self.assertIs(self.me(session).json()["recovery_open"], False)


class Killed(BaseException):
    """The worker's process ending: not something it can catch."""


@EMAIL_ON
class HoldTests(RecoveryCase):
    """The 72 hours run from the moment the mail server takes the warning, never from the request."""

    NOT_SENT = "not reached the mail server"

    def blocked(self, row, words):
        self.assertRefused(words, "finish", str(row.pk), "--confirm")
        self.assertRefused(words, "finish", str(row.pk), "--confirm", "--dispute-reviewed")
        self.assertEqual(fresh(self.user).email, self.old)

    def done(self, row):
        recover("finish", str(row.pk), "--confirm")
        self.assertEqual(fresh(self.user).email, MOVED)

    def test_a_worker_that_is_down_starts_no_hold_and_a_late_warning_starts_a_full_one(self):
        row = self.start()
        pass_time(hours=80)
        call_command("prune_email", stdout=StringIO())
        self.blocked(row, self.NOT_SENT)
        self.assertIn("warning not sent", recover("list"))
        work()  # the worker is back
        self.assertEqual([m.to for m in warnings()], [[self.old]])
        self.assertNotIn("warning not sent", recover("list"))
        pass_time(hours=71, minutes=59)
        call_command("prune_email", stdout=StringIO())  # must not take the proof that it was sent
        self.blocked(row, "72 hours")
        pass_time(minutes=1)
        self.done(row)

    def test_a_warning_the_mail_server_does_not_take_is_never_given_up(self):
        for name, failure in (("error", {"side_effect": OSError}), ("nothing sent", {"return_value": 0})):
            with self.subTest(name):
                AccountRecovery.objects.all().delete()
                row = self.start()
                with patch.object(mail_worker, "deliver", **failure):
                    for _ in range(mail_worker.MAX_SENDS + 2):
                        pass_time(hours=2)
                        work()
                        self.blocked(row, self.NOT_SENT)
                self.assertEqual(EmailRequest.objects.get().state, "queued")
                pass_time(hours=2)
                work()
                self.blocked(row, "72 hours")

    def test_a_used_up_daily_budget_only_delays_the_warning(self):
        with self.settings(EMAIL_BUDGETS={"notices": 0, "resets": 80, "codes": 70}):
            row = self.start()
            work()
            pass_time(hours=100)
            work()
            self.assertEqual(warnings(), [])
            self.blocked(row, self.NOT_SENT)
        pass_time(hours=2)
        work()
        self.assertEqual(len(warnings()), 1)

    def test_a_warning_that_keeps_failing_does_not_use_up_other_peoples_notices(self):
        with self.settings(EMAIL_BUDGETS={"notices": 3, "resets": 80, "codes": 70}):
            self.start()
            with patch.object(mail_worker, "deliver", side_effect=OSError):
                for _ in range(5):
                    pass_time(hours=2)
                    work()
            other = account("customer")
            EmailRequest.objects.create(kind="email_changed", user=other, address=other.email)
            work()
            self.assertEqual([m.to for m in outbox()], [[other.email]])
            pass_time(hours=2)
            work()
            self.assertEqual(len(warnings()), 1)

    def test_a_warning_outlives_any_number_of_failures_and_the_daily_cleanup(self):
        row = self.start()
        with patch.object(mail_worker, "deliver", side_effect=OSError):
            for _ in range(60):
                pass_time(hours=2)
                call_command("prune_email", stdout=StringIO())
                work()
        self.assertEqual(EmailRequest.objects.get().state, "queued")
        self.assertFalse(EmailBudget.objects.filter(key="warnings", used__gt=0).exists())  # each gave its charge back
        self.blocked(row, self.NOT_SENT)
        pass_time(hours=2)
        work()
        self.blocked(row, "72 hours")
        pass_time(hours=72)
        self.done(row)

    def test_the_count_of_attempts_can_never_stop_a_warning(self):
        row = self.start()
        EmailRequest.objects.update(sends=32767)  # the most the column holds
        with patch.object(mail_worker, "deliver", side_effect=OSError):
            work()
        pass_time(hours=2)
        work()
        self.assertEqual(len(warnings()), 1)
        self.blocked(row, "72 hours")

    def test_an_account_that_used_its_notices_today_is_still_warned(self):
        EmailBudget.objects.create(day=timezone.now().date(), key=f"account:{self.user.pk}", used=99)
        self.start()
        work()
        self.assertEqual(len(warnings()), 1)

    def test_a_worker_killed_after_sending_starts_the_hold_only_when_it_sends_again(self):
        def sent_then_killed(message):
            message.send()
            raise Killed

        row = self.start()
        with patch.object(mail_worker, "deliver", sent_then_killed), self.assertRaises(Killed):
            work()
        pass_time(hours=100)
        self.blocked(row, self.NOT_SENT)
        work()
        self.blocked(row, "72 hours")
        pass_time(hours=72)
        self.done(row)

    def test_a_cancelled_recovery_sends_nothing_later(self):
        row = self.start()
        recover("cancel", str(row.pk))
        work()
        self.assertEqual(outbox(), [])
        self.assertFalse(EmailRequest.objects.exists())

    def test_the_warning_of_an_earlier_recovery_does_not_start_the_next_ones_hold(self):
        first = self.start()
        work()
        pass_time(hours=100)
        recover("cancel", str(first.pk))
        self.blocked(self.start(), self.NOT_SENT)


@EMAIL_ON
class ProvenAddressTests(RecoveryCase):
    """Who is warned: the address the holder proved last, whatever happened to the account since."""

    def prove(self, user):
        session = self.sign_in(user)
        self.assertEqual(self.send(SEND_CODE, session).status_code, 200)
        work()
        r = self.send(VERIFY, session, code=code_in(outbox(user.email)[-1]), current_password=PASSWORD)
        self.assertEqual(r.status_code, 200, r.content)
        return session

    def by_holder(self, user, session, address):
        data = {"email": address, "current_password": PASSWORD}
        r = self.client.patch(ME, data, format="json", **self.bearer(session["access"]))
        self.assertEqual(r.status_code, 200, r.content)

    def by_admin(self, user, session, address):
        services.change_account(account("super_admin"), user.pk, AuditLog.Action.ACCOUNT_UPDATED, {"email": address})

    def restored(self, user, session, address):
        mail_worker.purge()

    def test_the_address_proven_before_a_change_or_a_restore_is_warned(self):
        for n, change in enumerate((self.by_holder, self.by_admin, self.restored)):
            with self.subTest(change.__name__):
                user = self.customer(proven=False)
                proven = user.email
                session = self.prove(user)
                change(user, session, f"changed{n}@example.com")
                self.assertIsNone(fresh(user).email_verified_at)
                work()
                before = len(warnings())
                row = self.start(email=fresh(user).email, new=f"moved{n}@example.com")
                self.assertIsNone(row.ready_at)
                work()
                self.assertEqual([m.to for m in warnings()[before:]], [[proven]])
                pass_time(hours=72)
                recover("finish", str(row.pk), "--confirm")
                work()
                self.assertEqual(outbox(proven)[-1].subject, "Your Dastkar email address was changed")

    def test_with_no_address_ever_proven_the_hold_runs_from_the_request_and_the_exception_is_recorded(self):
        user = self.customer(proven=False)
        out = recover("start", user.email, "--new-email", MOVED, "--evidence", "photo-id", "order-facts", "--confirm")
        self.assertIn("NO WARNING", out)
        row = AccountRecovery.objects.get()
        self.assertAlmostEqual((row.ready_at - timezone.now()).total_seconds(), 72 * 3600, delta=60)
        entry = AuditLog.objects.get()
        self.assertEqual(entry.changes["no_verified_address"], True)
        self.assertEqual(safe_changes(entry.changes)["no_verified_address"], True)
        work()
        self.assertEqual(outbox(), [])
        pass_time(hours=71, minutes=59)
        self.assertRefused("72 hours", "finish", str(row.pk), "--confirm")
        pass_time(minutes=1)
        recover("finish", str(row.pk), "--confirm")
        self.assertEqual(fresh(user).email, MOVED)

    def test_an_address_proven_during_the_hold_stops_a_recovery_that_never_warned_it(self):
        for name, proven_first in (("no address before", False), ("another address before", True)):
            with self.subTest(name):
                user = self.customer(proven=False)
                session = self.prove(user) if proven_first else self.sign_in(user)
                row = self.start(email=user.email, new=f"taken{user.pk}@example.com")
                work()
                if proven_first:
                    self.by_holder(user, session, f"second{user.pk}@example.com")
                session = self.prove(fresh(user))
                pass_time(hours=73)
                for flags in ((), ("--dispute-reviewed",)):
                    self.assertRefused("never warned", "finish", str(row.pk), "--confirm", *flags)
                recover("cancel", str(row.pk))
                before = len(warnings())
                self.start(email=fresh(user).email, new=f"taken{user.pk}@example.com")
                work()
                self.assertEqual([m.to for m in warnings()[before:]], [[fresh(user).email]])
