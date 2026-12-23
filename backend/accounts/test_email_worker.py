"""The mail worker (Phase A.4a): stale requests, budgets, failures, and what a restore must forget."""

import smtplib
from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.core.management import CommandError, call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from dastkar.throttling import prune

from . import mail_worker, services
from .email_testing import EMAIL_ON, FORGOT, SEND_CODE, MailCase, code_in, fresh, outbox, verified, work
from .models import AccountRecovery, AuditLog, EmailBudget, EmailRequest, User
from .test_rbac import account

SEND = "accounts.mail_worker.deliver"
BUDGETS = {"notices": 50, "resets": 80, "codes": 70}


def due_now():
    EmailRequest.objects.update(due_at=timezone.now())


@EMAIL_ON
class StaleTests(MailCase):
    def test_a_request_older_than_ten_minutes_is_never_sent(self):
        user = self.customer()
        self.post(FORGOT, {"email": user.email})
        self.rows().update(created_at=timezone.now() - timedelta(minutes=11))
        work()
        self.assertEqual((outbox(), self.rows().get().state, self.rows().get().address), ([], "dropped", ""))

    def test_a_request_made_before_the_account_changed_is_never_sent(self):
        def there_and_back(user):
            User.objects.filter(pk=user.pk).update(email="elsewhere@example.com")
            User.objects.filter(pk=user.pk).update(email=user.email, email_verified_at=timezone.now())

        for name, change in (
            ("signed out elsewhere", lambda u: User.objects.filter(pk=u.pk).update(auth_version=9)),
            ("address changed and changed back", there_and_back),
            ("deactivated and reactivated", lambda u: (User.objects.filter(pk=u.pk).update(is_active=False),
                                                       User.objects.filter(pk=u.pk).update(is_active=True))),
        ):  # fmt: skip
            with self.subTest(name):
                prune(everything=True)
                mail.outbox.clear()
                user = self.customer()
                self.post(FORGOT, {"email": user.email})
                change(user)
                work()
                self.assertEqual(outbox(), [])

    def test_a_verification_asked_before_a_change_is_never_sent(self):
        user = self.customer(proven=False)
        self.assertEqual(self.send(SEND_CODE, self.sign_in(user)).status_code, 200)
        User.objects.filter(pk=user.pk).update(auth_version=3)
        work()
        self.assertEqual(outbox(), [])


@EMAIL_ON
class BudgetTests(MailCase):
    def ask(self, user):
        prune(everything=True)
        r = self.post(FORGOT, {"email": user.email})
        work()
        return r

    @override_settings(EMAIL_BUDGETS=BUDGETS | {"resets": 2})
    def test_a_flood_of_reset_requests_leaves_notices_and_verification_their_budgets(self):
        people = [self.customer() for _ in range(5)]
        answers = {(r.status_code, tuple(r.json())) for r in map(self.ask, people)}
        self.assertEqual(answers, {(200, ("request",))})  # used up or not, the answer is the same
        self.assertEqual(len(outbox()), 2)
        services.change_account(account("super_admin"), people[0].pk, AuditLog.Action.ACCOUNT_UPDATED, {"email": "new@example.com"})
        newcomer = self.customer(proven=False)
        self.send(SEND_CODE, self.sign_in(newcomer))
        work()
        self.assertEqual([m.to[0] for m in outbox()[2:]], [people[0].email, newcomer.email])

    @override_settings(EMAIL_BUDGETS=BUDGETS | {"resets": 2})
    def test_every_attempt_is_charged(self):
        user, other = self.customer(), self.customer()
        self.post(FORGOT, {"email": user.email})
        with patch(SEND, side_effect=smtplib.SMTPException), self.assertLogs("dastkar.mail", "WARNING"):
            work()
        due_now()
        work()  # the second attempt, and the last of the budget
        self.ask(other)
        self.assertEqual([m.to for m in outbox()], [[user.email]])

    def test_an_account_gets_at_most_three_notices_a_day(self):
        boss, user = account("super_admin"), self.customer()
        for number in range(5):
            verified(user)
            services.change_account(boss, user.pk, AuditLog.Action.ACCOUNT_UPDATED, {"email": f"moved{number}@example.com"})
            work()
        self.assertEqual(len(outbox()), 3)

    @override_settings(EMAIL_BUDGETS=BUDGETS | {"resets": 0})
    def test_a_budget_of_nothing_sends_nothing(self):
        self.ask(self.customer())
        self.assertEqual(outbox(), [])

    def test_notices_go_first(self):
        user, moved = self.customer(), self.customer()
        self.post(FORGOT, {"email": user.email})
        services.change_account(account("super_admin"), moved.pk, AuditLog.Action.ACCOUNT_UPDATED, {"email": "new@example.com"})
        mail_worker.run_once()
        self.assertEqual([m.to for m in outbox()], [[moved.email]])


@EMAIL_ON
class FailureTests(MailCase):
    def ask(self):
        user = self.customer()
        request = self.post(FORGOT, {"email": user.email}).json()["request"]
        return user, request

    def failing(self, error=smtplib.SMTPException):
        kept = []

        def refuse(message):
            kept.append(message)
            raise error

        return kept, patch(SEND, side_effect=refuse)

    def test_a_failed_send_is_tried_again_later_with_a_new_code(self):
        user, request = self.ask()
        kept, broken = self.failing()
        with broken, self.assertLogs("dastkar.mail", "WARNING"):
            work()
        row = self.rows().get()
        self.assertEqual((row.state, row.code_mac), ("queued", ""))
        self.assertGreater(row.due_at, timezone.now())
        self.assertInvalidCode(self.reset(request, code_in(kept[0])))
        due_now()
        work()
        self.assertEqual(self.reset(request, code_in(outbox()[-1])).status_code, 200)

    def test_after_three_failures_the_request_is_given_up(self):
        self.ask()
        kept, broken = self.failing(ConnectionRefusedError)
        with broken, self.assertLogs("dastkar.mail", "WARNING"):
            for _ in range(5):
                work()
                due_now()
        row = self.rows().get()
        self.assertEqual((len(kept), row.state, row.address, row.code_mac), (3, "failed", "", ""))

    def test_a_worker_stopped_after_saving_the_code_sends_a_new_one(self):
        user, request = self.ask()
        kept, stopped = self.failing(KeyboardInterrupt)
        with stopped, self.assertRaises(KeyboardInterrupt):
            work()
        self.assertEqual(self.rows().get().state, "sending")
        work()
        self.assertEqual(outbox(), [])  # not before the first attempt's time is up
        due_now()
        work()
        self.assertEqual(self.reset(request, code_in(outbox()[-1])).status_code, 200)

    def test_a_code_works_as_soon_as_its_email_can_have_arrived(self):
        user, request = self.ask()
        kept, stopped = self.failing(KeyboardInterrupt)
        with stopped, self.assertRaises(KeyboardInterrupt):
            work()
        self.assertEqual(self.reset(request, code_in(kept[0])).status_code, 200)

    def test_the_log_says_only_what_kind_of_failure(self):
        user, _ = self.ask()
        with patch(SEND, side_effect=smtplib.SMTPRecipientsRefused({user.email: (550, b"no such mailbox")})):
            with self.assertLogs("dastkar.mail", "WARNING") as logged:
                work()
        text = "\n".join(logged.output)
        self.assertIn("SMTPRecipientsRefused", text)
        self.assertNotIn(user.email, text)


@EMAIL_ON
class ForgettingTests(MailCase):
    def test_a_purge_forgets_codes_queued_mail_verification_and_open_recoveries(self):
        user = self.customer()
        self.post(FORGOT, {"email": user.email})
        work()
        AccountRecovery.objects.create(
            user=user, new_email="n@example.com", evidence="photo-id,phone-call", recovery_version=0, ready_at=timezone.now()
        )
        call_command("purge_email")
        self.assertFalse(EmailRequest.objects.exists())
        self.assertIsNone(fresh(user).email_verified_at)
        self.assertEqual(AccountRecovery.objects.get().status, "cancelled")

    def test_a_prune_removes_only_what_is_over(self):
        user = self.customer()
        self.post(FORGOT, {"email": user.email})
        work()
        self.post(FORGOT, {"email": "nobody@example.com"})
        work()
        EmailBudget.objects.create(day=timezone.now().date() - timedelta(days=3), key="resets", used=1)
        call_command("prune_email")
        self.assertEqual(self.rows().count(), 2)
        self.rows().update(created_at=timezone.now() - timedelta(days=2), expires_at=timezone.now() - timedelta(days=2))
        call_command("prune_email")
        self.assertFalse(self.rows().exists())
        self.assertFalse(EmailBudget.objects.filter(day__lt=timezone.now().date() - timedelta(days=2)).exists())

    def test_the_worker_does_not_start_without_email_or_without_tls(self):
        with override_settings(EMAIL_DELIVERY="off"), self.assertRaisesMessage(CommandError, "DJANGO_EMAIL_DELIVERY"):
            call_command("send_email", once=True)
        with override_settings(EMAIL_HOST=""), self.assertRaisesMessage(CommandError, "DJANGO_EMAIL_HOST"):
            call_command("send_email", once=True)
        with override_settings(EMAIL_HOST="mail.example.com", EMAIL_USE_TLS=False, DEBUG=False):
            with patch.dict(connection.settings_dict, {"NAME": "dastkar"}), self.assertRaisesMessage(CommandError, "TLS"):
                call_command("send_email", once=True)


class OldDatabaseTests(TransactionTestCase):
    """`rotate-key` purges before `migrate`: a restored set from before this migration has none of these tables."""

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_a_purge_does_nothing_on_a_database_from_before_email(self):
        MigrationExecutor(connection).migrate([("accounts", "0015_blank_outstanding_tokens")])
        call_command("purge_email")
