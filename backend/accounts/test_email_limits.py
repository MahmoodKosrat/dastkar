"""Email limits (A.4a hardening): what one stranger, one account or a used-up budget can and cannot do to others."""

import threading
import time
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.db import connection
from django.db.models import F
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.throttling import SimpleRateThrottle

from dastkar.throttling import prune

from . import mail_worker
from .email_testing import EMAIL_ON, FORGOT, SEND_CODE, MailCase, code_in, outbox, verified, work
from .models import EmailBudget, EmailRequest, User
from .test_rbac import account

BUDGETS = {"notices": 50, "resets": 80, "codes": 70}
STRANGER, VICTIM, THIRD = "203.0.113.5", "198.51.100.7", "192.0.2.9"


def hours_later(hours):
    """The rate limiter's clock, moved on."""
    return patch.object(SimpleRateThrottle, "timer", staticmethod(lambda: time.time() + hours * 3600))


def next_day():
    """As if the day of the counters were over and what waits for it were due."""
    EmailBudget.objects.all().delete()
    day = timedelta(days=1)
    EmailRequest.objects.update(due_at=F("due_at") - day, created_at=F("created_at") - day)


def notice(user, address=None, kind="email_changed"):
    return EmailRequest.objects.create(kind=kind, user=user, address=address or user.email)


def used(key):
    return sum(EmailBudget.objects.filter(key=key).values_list("used", flat=True))


@EMAIL_ON
class AddressLimitTests(MailCase):
    """"Forgot password" is open to anyone who types an address: a stranger must not be able to shut its owner out."""

    def ask(self, network, email):
        return self.post(FORGOT, {"email": email}, REMOTE_ADDR=network)

    def test_a_strangers_requests_do_not_block_the_owner_on_another_network(self):
        user = self.customer()
        answers = [self.ask(STRANGER, user.email).status_code for _ in range(12)]
        self.assertEqual(answers, [200] * 3 + [429] * 9)
        work()
        mine = self.ask(VICTIM, user.email)
        self.assertEqual(mine.status_code, 200, mine.content)
        work()
        self.assertEqual(len(outbox(user.email)), 4)  # the stranger's three live codes did not crowd mine out
        self.assertEqual(self.reset(mine.json()["request"], code_in(outbox(user.email)[-1])).status_code, 200)

    def test_new_requests_never_end_a_code_already_sent(self):
        user = self.customer()
        mine = self.ask(VICTIM, user.email).json()["request"]
        work()
        code = code_in(outbox(user.email)[-1])
        for network in (STRANGER, THIRD, "192.0.2.77"):
            for _ in range(3):
                self.ask(network, user.email)
            work()
        self.assertEqual(len(outbox(user.email)), 10)
        self.assertEqual(self.ask("192.0.2.200", user.email).status_code, 429)  # the address's day
        self.assertEqual(self.reset(mine, code).status_code, 200)

    def test_one_network_gets_at_most_half_of_an_addresss_day(self):
        accepted = 0
        for hour in range(8):
            with hours_later(hour * 1.01):
                accepted += sum(self.ask(STRANGER, "someone@example.com").status_code == 200 for _ in range(3))
        self.assertEqual(accepted, 5)
        with hours_later(9):
            self.assertEqual(self.ask(VICTIM, "someone@example.com").status_code, 200)

    def test_an_address_has_a_daily_limit_across_networks_the_same_whether_or_not_it_exists(self):
        answers = {}
        for name, address in (("known", self.customer().email), ("unknown", "nobody@example.com")):
            prune(everything=True)
            seen = answers[name] = []
            for hour, count in ((0, 3), (1.1, 2)):
                for network in (STRANGER, VICTIM):
                    with hours_later(hour):
                        seen += [self.ask(network, address).status_code for _ in range(count)]
            with hours_later(3):
                seen.append(self.ask(THIRD, address).status_code)
        self.assertEqual(answers["known"], [200] * 10 + [429])
        self.assertEqual(answers["unknown"], answers["known"])

    @override_settings(EMAIL_DAILY_PER_ACCOUNT=1)
    def test_verification_requests_follow_the_same_setting(self):
        session = self.sign_in(self.customer(proven=False))
        self.assertEqual([self.send(SEND_CODE, session).status_code for _ in range(2)], [200, 429])


@EMAIL_ON
class AccountLimitTests(MailCase):
    def ask(self, user):
        prune(everything=True)
        self.post(FORGOT, {"email": user.email})
        work()

    @override_settings(EMAIL_DAILY_PER_ACCOUNT=2)
    def test_one_account_cannot_use_up_the_days_reset_mail(self):
        greedy, other = self.customer(), self.customer()
        for _ in range(5):
            self.ask(greedy)
        self.ask(other)
        self.assertEqual([len(outbox(greedy.email)), len(outbox(other.email))], [2, 1])
        self.assertEqual((used(f"resets:{greedy.pk}"), used("resets")), (2, 3))

    @override_settings(EMAIL_DAILY_PER_ACCOUNT=2)
    def test_a_request_over_the_accounts_limit_sends_nothing_and_ends_nothing(self):
        user = self.customer()
        requests = []
        for _ in range(3):
            prune(everything=True)
            requests.append(self.forgot(user.email))
        self.assertEqual(len(outbox(user.email)), 2)
        self.assertEqual(self.reset(requests[0], code_in(outbox(user.email)[0])).status_code, 200)

    @override_settings(EMAIL_DAILY_PER_ACCOUNT=2, EMAIL_BUDGETS=BUDGETS | {"codes": 3})
    def test_one_waiting_account_cannot_use_up_activation_and_verification_mail(self):
        waiting = self.customer(proven=False)
        User.objects.filter(pk=waiting.pk).update(email_claim="invited", password="!none")
        for _ in range(5):
            self.ask(waiting)
        newcomer = self.customer(proven=False)
        self.send(SEND_CODE, self.sign_in(newcomer))
        work()
        self.assertEqual([len(outbox(waiting.email)), len(outbox(newcomer.email))], [2, 1])

    def test_a_refused_shared_budget_charges_the_account_nothing(self):
        user = self.customer()
        with self.settings(EMAIL_BUDGETS=BUDGETS | {"resets": 0, "notices": 0}):
            self.ask(user)
            notice(user)
            work()
        self.assertEqual(list(EmailBudget.objects.all()), [])


@EMAIL_ON
class NoticeTests(MailCase):
    def test_a_notice_waits_out_a_used_up_budget_however_long(self):
        user = self.customer()
        with self.settings(EMAIL_BUDGETS=BUDGETS | {"notices": 0}):
            row = notice(user)
            work()
            for _ in range(3):
                next_day()
                work()
            EmailRequest.objects.update(created_at=timezone.now() - timedelta(days=30))
            call_command("prune_email", stdout=StringIO())
        row.refresh_from_db()
        self.assertEqual((row.state, outbox()), ("queued", []))
        next_day()
        work()
        self.assertEqual([m.to for m in outbox()], [[user.email]])

    def test_a_notice_over_the_accounts_own_cap_waits_too(self):
        user = self.customer()
        for number in range(5):
            notice(user, f"old{number}@example.com")
        work()
        self.assertEqual(len(outbox()), 3)
        self.assertEqual(EmailRequest.objects.filter(state="queued").count(), 2)
        next_day()
        work()
        self.assertEqual(len(outbox()), 5)

    @override_settings(EMAIL_BUDGETS=BUDGETS | {"notices": 3})
    def test_one_accounts_backlog_does_not_delay_anothers_first_notice(self):
        busy, other = self.customer(), self.customer()
        for number in range(3):
            notice(busy, f"old{number}@example.com")
        notice(other)
        work()
        self.assertIn([other.email], [m.to for m in outbox()])

    def test_waiting_notices_do_not_hold_up_codes(self):
        user = self.customer()
        with self.settings(EMAIL_BUDGETS=BUDGETS | {"notices": 0}):
            for number in range(5):
                notice(user, f"old{number}@example.com")
            self.post(FORGOT, {"email": user.email})
            work()
        self.assertEqual([m.to for m in outbox()], [[user.email]])
        self.assertEqual(EmailRequest.objects.filter(kind="email_changed", state="queued").count(), 5)

    def test_a_recovery_warning_goes_first_and_has_an_allowance_of_its_own(self):
        user = self.customer()
        EmailBudget.objects.create(day=timezone.now().date(), key="notices", used=BUDGETS["notices"])
        notice(user, "first@example.com")
        warning = notice(user, "warned@example.com", "recovery_started")
        self.assertEqual(mail_worker.claim().pk, warning.pk)
        EmailRequest.objects.update(due_at=timezone.now())
        work()
        self.assertEqual([m.to for m in outbox()], [["warned@example.com"]])


def together(count, task):
    """`task(n)` on `count` connections at once; what each returned."""
    results, gate = [], threading.Barrier(count)

    def run(number):
        try:
            gate.wait(20)
            results.append(task(number))
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(number,)) for number in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    return results


@EMAIL_ON
class LimitConcurrencyTests(TransactionTestCase):
    def setUp(self):
        prune(everything=True)

    @override_settings(EMAIL_DAILY_PER_ACCOUNT=3)
    def test_workers_at_once_stop_exactly_at_the_accounts_limit(self):
        user = verified(account("customer"))
        for number in range(8):
            EmailRequest.objects.create(kind="password", address=user.email, request_hash=f"hash-{number}")

        def drain(_):
            while mail_worker.run_once():
                pass

        together(4, drain)
        self.assertEqual(len(outbox(user.email)), 3)
        self.assertEqual((used(f"resets:{user.pk}"), used("resets")), (3, 3))

    @override_settings(EMAIL_DAILY_PER_ACCOUNT=4)
    def test_requests_at_once_from_many_networks_stop_exactly_at_the_address_limit(self):
        def ask(number):
            client = APIClient()
            return client.post(FORGOT, {"email": "a@example.com"}, format="json", REMOTE_ADDR=f"203.0.113.{number + 1}").status_code

        self.assertEqual(sorted(together(8, ask)), [200] * 4 + [429] * 4)
