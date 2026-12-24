"""Stage 13.1: push notifications. What is queued, who may register a phone, what the worker sends and refuses to
send, and that none of it can change the outcome of anything else. Firebase is simulated (`push.stub`)."""

import logging
import shutil
import tempfile
import threading
import time
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.db import connection, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts import services as accounts
from accounts.models import AuditLog, User, UserSession
from accounts.serializers import LoginSerializer
from accounts.tests import PASSWORD, make_superuser, make_user
from accounts.tokens import RefreshToken
from artisans import test_products as tp
from artisans.models import Notification
from dastkar import checks
from dastkar.throttling import prune
from messaging import services as messaging
from messaging.helpers import World, key

from . import registration, worker
from .fcm import Sender
from .models import Delivery, Device, EndedSession, Outbox
from .stub import PROJECT, Stub

ON = override_settings(PUSH_PROVIDER="fcm")
SECRET, OTHER_SECRET = "s" * 43, "t" * 43
FID, FID2 = "fid-aaaaaaaaaaaaaaaaaa", "fid-bbbbbbbbbbbbbbbbbb"


def phone(user):
    """A signed-in app: (API client, refresh token)."""
    refresh = LoginSerializer.get_token(user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh.access_token}")
    return client, refresh


def register(client, fid=FID, secret=SECRET, platform="android"):
    return client.post("/api/push/devices/", {"installation_id": fid, "secret": secret, "platform": platform}, format="json")


def person(n, **fields):
    return make_user(email=f"p{n}@example.test", phone_number=f"+96475{n:08d}", **fields)


def notice(user, kind="order_confirmed"):
    return Notification.objects.create(user=user, kind=kind, message="DK-1")


def code(response):
    return response.json()["error"]["code"]


@ON
class QueueTests(TestCase):
    def test_only_an_account_with_a_live_registration_is_queued_for(self):
        with_phone, without = person(1), person(2)
        register(phone(with_phone)[0])
        notice(with_phone), notice(without)
        self.assertEqual(list(Outbox.objects.values_list("user_id", flat=True)), [with_phone.pk])
        Device.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        notice(with_phone)
        self.assertEqual(Outbox.objects.count(), 1)

    def test_a_rolled_back_notice_queues_nothing(self):
        user = person(1)
        register(phone(user)[0])
        with self.assertRaises(RuntimeError), transaction.atomic():
            notice(user)
            raise RuntimeError
        self.assertEqual(Outbox.objects.count(), 0)


@ON
class ConversationTests(TestCase, World):
    def setUp(self):
        self.build()
        self.me = self.customer()
        register(phone(self.owner)[0])

    def test_one_push_for_an_unread_conversation_until_it_is_read(self):
        ref = messaging.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "Hello"}, key()).conversation.ref
        messaging.send(self.me, ref, {"body": "Again"}, key())
        self.assertEqual(Outbox.objects.count(), 1)
        messaging.acknowledge(self.owner, ref, 2)
        messaging.send(self.me, ref, {"body": "Once more"}, key())
        self.assertEqual(Outbox.objects.count(), 2)
        register(phone(self.me)[0], FID2)  # and the Customer's side of the same conversation
        messaging.send(self.owner, ref, {"body": "Yes"}, key())
        messaging.send(self.owner, ref, {"body": "We do"}, key())
        self.assertEqual(Outbox.objects.filter(user_id=self.me.pk).count(), 1)


@ON
class FaultTests(TransactionTestCase, World):
    """A broken push table must not undo, or fail, anything that is not push."""

    def setUp(self):
        self.build()
        self.me = self.customer()

    def rename(self, table, to):
        with connection.cursor() as cursor:
            cursor.execute(f"ALTER TABLE {table} RENAME TO {to}")

    def broken(self, table):
        self.rename(table, f"{table}_away")
        self.addCleanup(self.rename, f"{table}_away", table)

    def test_an_order_and_a_message_still_commit_when_queueing_fails(self):
        register(phone(self.owner)[0])
        self.broken("push_outbox")
        order = self.order(self.me)
        sent = messaging.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "Hello"}, key())
        self.assertTrue(type(order).objects.filter(pk=order.pk).exists())
        self.assertTrue(type(sent.message).objects.filter(pk=sent.message.pk).exists())
        self.assertEqual(Notification.objects.filter(user=self.owner).count(), 2)

    def test_refresh_and_sign_out_still_work_when_the_registrations_cannot_be_touched(self):
        user = person(1)
        _, refresh = phone(user)
        self.broken("push_device")
        with self.assertLogs("push", "WARNING"):
            rotated = APIClient().post("/api/auth/refresh/", {"refresh": str(refresh)}, format="json")
            self.assertEqual(rotated.status_code, 200)
            signed_out = APIClient().post("/api/auth/logout/", {"refresh": rotated.json()["refresh"]}, format="json")
            self.assertEqual(signed_out.status_code, 204)
        again = APIClient().post("/api/auth/refresh/", {"refresh": rotated.json()["refresh"]}, format="json")
        self.assertEqual(again.status_code, 401)  # the sign-out itself took effect


@ON
class RegistrationTests(TestCase):
    def setUp(self):
        self.user, self.other = person(1), person(2)

    def test_a_phone_is_registered_to_the_signed_in_account_and_its_session(self):
        client, refresh = phone(self.user)
        response = register(client)
        self.assertEqual(response.status_code, 200)
        device = Device.objects.get()
        self.assertEqual((device.user_id, device.session, device.auth_version), (self.user.pk, refresh["sid"], self.user.auth_version))
        self.assertEqual(response.json(), {"registration": device.ref})
        self.assertNotIn(SECRET, (device.secret_hash, device.ref))
        self.assertLess(abs((device.expires_at - timezone.now()) - timedelta(days=7)), timedelta(minutes=1))

    def test_refusals(self):
        client, _ = phone(self.user)
        with override_settings(PUSH_PROVIDER="off"):
            self.assertEqual((register(client).status_code, code(register(client))), (503, "push_unavailable"))
        self.assertEqual(register(APIClient()).status_code, 401)
        staff, _ = phone(make_superuser())
        self.assertEqual(register(staff).status_code, 403)
        body = {"installation_id": FID, "secret": SECRET, "platform": "android", "user": self.other.pk}
        self.assertEqual(client.post("/api/push/devices/", body, format="json").status_code, 400)
        for bad in ({"fid": "has space in it........"}, {"fid": "short"}, {"secret": "short"}, {"platform": "web"}):
            self.assertEqual(register(client, **bad).status_code, 400, bad)
        self.assertEqual(Device.objects.count(), 0)

    def test_a_token_without_a_session_neither_registers_nor_gets_one_by_refreshing(self):
        old = RefreshToken.for_user(self.user)
        del old.payload["sid"]
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {old.access_token}")
        self.assertEqual(register(client).status_code, 401)
        self.assertEqual(APIClient().post("/api/auth/refresh/", {"refresh": str(old)}, format="json").status_code, 401)
        self.assertEqual(Device.objects.count(), 0)

    def test_a_refresh_keeps_the_session_and_moves_the_expiry_with_it(self):
        client, refresh = phone(self.user)
        register(client)
        soon = timezone.now() + timedelta(hours=1)
        Device.objects.update(expires_at=soon)
        rotated = APIClient().post("/api/auth/refresh/", {"refresh": str(refresh)}, format="json").json()
        self.assertEqual(RefreshToken(rotated["refresh"])["sid"], refresh["sid"])
        self.assertGreater(Device.objects.get().expires_at, soon + timedelta(days=6))

    def test_another_account_needs_the_installation_s_secret(self):
        register(phone(self.user)[0])
        thief, _ = phone(self.other)
        response = register(thief, secret=OTHER_SECRET)
        self.assertEqual((response.status_code, code(response)), (403, "device_mismatch"))
        self.assertEqual(Device.objects.get().user_id, self.user.pk)

    def test_the_next_account_on_the_phone_takes_it_over_and_a_late_request_cannot_take_it_back(self):
        first, _ = phone(self.user)
        register(first)
        notice(self.user)
        worker.expand()
        second, _ = phone(self.other)  # signed in later
        self.assertEqual(register(second).status_code, 200)
        self.assertEqual(list(Device.objects.values_list("user_id", flat=True)), [self.other.pk])
        self.assertEqual(Delivery.objects.count(), 0)  # what was waiting for the first account went with its row
        late = register(first)  # the first account's request, arriving after the switch
        self.assertEqual((late.status_code, code(late)), (409, "stale_session"))
        self.assertEqual(Device.objects.get().user_id, self.other.pk)

    def test_the_same_account_signing_in_again_keeps_one_row_with_a_new_reference(self):
        first = register(phone(self.user)[0]).json()["registration"]
        notice(self.user)
        worker.expand()
        second = register(phone(self.user)[0]).json()["registration"]
        self.assertEqual((Device.objects.count(), Delivery.objects.count()), (1, 1))
        self.assertNotEqual(first, second)

    def test_one_phone_per_session_and_a_few_per_account(self):
        client, _ = phone(self.user)
        register(client, FID), register(client, FID2)
        self.assertEqual(list(Device.objects.values_list("installation_id", flat=True)), [FID2])
        for n in range(registration.MAX_PER_ACCOUNT + 2):
            register(phone(self.user)[0], f"fid-{n:018d}")
        self.assertEqual(Device.objects.count(), registration.MAX_PER_ACCOUNT)

    def test_signing_out_ends_the_registration_and_a_late_request_from_that_session_is_refused(self):
        client, refresh = phone(self.user)
        register(client)
        response = APIClient().post("/api/auth/logout/", {"refresh": str(refresh)}, format="json")  # no access token needed
        self.assertEqual((response.status_code, Device.objects.count()), (204, 0))
        self.assertEqual(register(client).status_code, 401)  # the access token ends with the session
        with self.assertRaises(registration.SessionEnded):  # and a request that had passed that check before
            registration.register(self.user, refresh.access_token, FID, SECRET, "android")
        self.assertEqual(register(phone(self.user)[0]).status_code, 200)  # a new sign-in is a new session

    def test_one_phone_s_refresh_and_sign_out_leave_the_account_s_other_phone_alone(self):
        (first, first_refresh), (second, _) = phone(self.user), phone(self.user)
        register(first, FID), register(second, FID2)
        soon = timezone.now() + timedelta(hours=1)
        Device.objects.update(expires_at=soon)
        rotated = APIClient().post("/api/auth/refresh/", {"refresh": str(first_refresh)}, format="json").json()
        self.assertGreater(Device.objects.get(installation_id=FID).expires_at, soon)
        self.assertEqual(Device.objects.get(installation_id=FID2).expires_at, soon)
        APIClient().post("/api/auth/logout/", {"refresh": rotated["refresh"]}, format="json")
        self.assertEqual(list(Device.objects.values_list("installation_id", flat=True)), [FID2])

    def test_release_removes_only_the_registration_it_names(self):
        first = register(phone(self.user)[0]).json()["registration"]
        second = register(phone(self.other)[0]).json()["registration"]  # the next account, same phone
        anonymous = APIClient()
        for body in ({"registration": first, "secret": SECRET}, {"registration": second, "secret": OTHER_SECRET}):
            self.assertEqual(anonymous.post("/api/push/release/", body, format="json").status_code, 204)
        self.assertEqual(Device.objects.get().user_id, self.other.pk)
        anonymous.post("/api/push/release/", {"registration": second, "secret": SECRET}, format="json")
        self.assertEqual(Device.objects.count(), 0)

    def test_a_suspended_account_cannot_register(self):
        client, _ = phone(self.user)
        accounts.change_account(make_superuser(), self.user.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "suspended"})
        self.assertIn(register(client).status_code, (401, 403))
        self.assertEqual(Device.objects.count(), 0)


class Stubbed:
    """A stand-in for Firebase for a test class, and a sender that signs in to it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.folder = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.folder, True)
        cls.stub = Stub().start()
        cls.addClassCleanup(cls.stub.stop)
        cls.credentials = cls.stub.credentials(cls.folder)

    def setUp(self):
        self.stub.sent.clear(), self.stub.replies.clear()
        self.stub.token_status = 200
        self.sender = Sender(PROJECT, self.credentials, self.stub.url)


@ON
class WorkerTests(Stubbed, TestCase):
    def setUp(self):
        super().setUp()
        self.user = person(1, preferred_language="en")
        client, _ = phone(self.user)
        register(client)
        self.client_ = client

    def queued(self):
        row = notice(self.user)
        return row, Outbox.objects.get(notice_id=row.pk)

    def delivery(self):
        return Delivery.objects.get()

    def later(self):
        Delivery.objects.filter(status="pending").update(next_at=timezone.now())

    def test_one_generic_sentence_in_the_account_s_language_and_an_opaque_reference(self):
        sentences = {
            "en": "You have a new notification.", "ckb": "ئاگادارکردنەوەیەکی نوێت هەیە.", "ar": "لديك إشعار جديد.",
        }  # fmt: skip
        self.assertEqual(set(sentences), set(User.Language.values))
        for language, sentence in sentences.items():
            User.objects.filter(pk=self.user.pk).update(preferred_language=language)
            row, queued = self.queued()
            worker.run_once(self.sender)
            message = self.stub.sent[-1]
            self.assertEqual(message, {
                "fid": FID,
                "notification": {"title": "Dastkar", "body": sentence},
                "data": {"ref": str(queued.ref)},
                "android": {"ttl": "3600s", "notification": {"tag": str(queued.ref)}},
            })  # fmt: skip
        self.assertEqual(list(Delivery.objects.values_list("status", flat=True)), ["sent"] * 3)
        worker.run_once(self.sender)
        self.assertEqual(len(self.stub.sent), 3)  # sent once

    def test_nothing_is_sent_once_the_account_may_no_longer_get_it(self):
        def suspended():
            User.objects.filter(pk=self.user.pk).update(is_active=False, suspended_at=timezone.now())

        cases = {
            "read": lambda row: Notification.objects.filter(pk=row.pk).update(read_at=timezone.now()),
            "expired session": lambda row: Device.objects.update(expires_at=timezone.now() - timedelta(seconds=1)),
            "old account version": lambda row: Device.objects.update(auth_version=self.user.auth_version + 1),
            "staff now": lambda row: User.objects.filter(pk=self.user.pk).update(is_staff=True),
            "suspended": lambda row: suspended(),
            "old notice": lambda row: Outbox.objects.update(expires_at=timezone.now() - timedelta(seconds=1)),
            "session ended, its phone not yet removed": lambda row: UserSession.objects.all().delete(),
            "session past its end": lambda row: UserSession.objects.update(expires_at=timezone.now()),
            "session of an earlier version": lambda row: UserSession.objects.update(auth_version=self.user.auth_version + 1),
        }
        for name, change in cases.items():
            with self.subTest(name), transaction.atomic():
                row, _ = self.queued()
                worker.expand()
                change(row)
                worker.run_once(self.sender)
                self.assertEqual(self.stub.sent, [], name)
                self.assertFalse(Delivery.objects.filter(status="pending", outbox__expires_at__gt=timezone.now()).exists())
                transaction.set_rollback(True)

    def test_a_shop_notice_needs_the_artisan_role_at_send_time(self):
        User.objects.filter(pk=self.user.pk).update(is_artisan=True)
        notice(self.user, "shop_order_placed")
        worker.expand()
        User.objects.filter(pk=self.user.pk).update(is_artisan=False)
        worker.run_once(self.sender)
        self.assertEqual((self.stub.sent, self.delivery().status), ([], "dropped"))

    def test_a_driver_s_notice_is_sent_to_a_driver(self):
        User.objects.filter(pk=self.user.pk).update(is_driver=True)
        notice(self.user, "delivery_offered")
        worker.run_once(self.sender)
        self.assertEqual(len(self.stub.sent), 1)

    def test_an_unregistered_phone_is_forgotten(self):
        for status, error in ((404, "UNREGISTERED"), (403, "SENDER_ID_MISMATCH")):
            with self.subTest(error), transaction.atomic():
                self.queued()
                self.stub.reply(status, error)
                worker.run_once(self.sender)
                self.assertEqual((Device.objects.count(), Delivery.objects.count()), (0, 0))
                transaction.set_rollback(True)

    def test_but_not_when_the_phone_registered_again_meanwhile(self):
        self.queued()
        worker.expand()
        claimed = worker.claim()
        Device.objects.update(updated_at=timezone.now())  # renewed while the send was on its way
        self.stub.reply(404, "UNREGISTERED")
        worker.deliver(self.sender, claimed[0])
        self.assertEqual(Device.objects.count(), 1)

    def test_refused_credentials_stop_all_sending_and_delete_nothing(self):
        self.queued()
        self.stub.reply(401)
        with self.assertRaises(worker.Paused):
            worker.run_once(self.sender)
        self.assertEqual((Device.objects.count(), self.delivery().status, self.delivery().attempts), (1, "pending", 0))
        self.stub.token_status, sender = 400, Sender(PROJECT, self.credentials, self.stub.url)
        self.later()
        with self.assertRaises(worker.Paused):
            worker.run_once(sender)

    def test_no_one_phone_can_stop_everyone_s_pushes(self):
        # Apple's key missing (an iPhone), and answers about one installation that name no FCM error.
        for status, error, outcome in ((401, "THIRD_PARTY_AUTH_ERROR", "failed"), (403, None, "pending"), (404, None, "pending")):
            with self.subTest(status=status, error=error), transaction.atomic():
                self.queued()
                self.stub.reply(status, error)
                worker.run_once(self.sender)  # no pause
                self.assertEqual((self.delivery().status, Device.objects.count()), (outcome, 1))
                transaction.set_rollback(True)

    def test_a_bad_request_fails_that_push_only(self):
        self.queued()
        self.stub.reply(400, "INVALID_ARGUMENT")
        worker.run_once(self.sender)
        self.assertEqual((self.delivery().status, self.delivery().code, Device.objects.count()), ("failed", "INVALID_ARGUMENT", 1))

    def test_busy_answers_are_retried_later_and_not_for_ever(self):
        self.queued()
        self.stub.reply(429, "QUOTA_EXCEEDED", 90)
        worker.run_once(self.sender)
        wait = self.delivery().next_at - timezone.now()
        self.assertTrue(timedelta(seconds=85) < wait <= timedelta(seconds=90), wait)
        worker.run_once(self.sender)
        self.assertEqual(len(self.stub.sent), 1)  # not before its time
        for _ in range(worker.MAX_ATTEMPTS + 2):
            self.later()
            self.stub.reply(503, "UNAVAILABLE")
            worker.run_once(self.sender)
        self.assertEqual((self.delivery().status, self.delivery().attempts), ("failed", worker.MAX_ATTEMPTS))

    def test_a_retry_that_would_come_after_the_push_is_too_old_is_not_made(self):
        _, queued = self.queued()
        self.stub.reply(503, "UNAVAILABLE", 7200)
        worker.run_once(self.sender)
        self.assertEqual(self.delivery().status, "failed")

    def test_a_worker_that_dies_after_sending_sends_again_with_the_same_tag(self):
        self.queued()
        worker.expand()
        [claimed] = worker.claim()
        self.assertEqual(worker.claim(), [])  # held
        self.sender.send(worker.message(claimed, "en", 3600))  # sent, and the worker dies before recording it
        self.later()
        worker.run_once(self.sender)
        self.assertEqual(len({sent["android"]["notification"]["tag"] for sent in self.stub.sent}), 1)
        self.assertEqual((len(self.stub.sent), self.delivery().status), (2, "sent"))

    def test_a_late_answer_does_not_overwrite_a_newer_claim(self):
        self.queued()
        worker.expand()
        [old] = worker.claim()
        self.later()
        [new] = worker.claim()
        worker.deliver(self.sender, new)
        self.stub.reply(400, "INVALID_ARGUMENT")
        worker.deliver(self.sender, old)
        self.assertEqual(self.delivery().status, "sent")

    def test_the_time_to_live_is_no_longer_than_the_session(self):
        Device.objects.update(expires_at=timezone.now() + timedelta(seconds=100))
        self.queued()
        worker.run_once(self.sender)
        self.assertTrue(90 <= int(self.stub.sent[0]["android"]["ttl"][:-1]) <= 100)

    def test_logs_name_no_installation(self):
        self.queued()
        self.stub.reply(400, "INVALID_ARGUMENT")
        with self.assertLogs("push", logging.INFO) as logs:
            worker.run_once(self.sender)
        self.assertNotIn(FID, "".join(logs.output))

    def test_the_reference_opens_the_notice_for_its_own_account_only(self):
        row, queued = self.queued()
        url = f"/api/push/open/{queued.ref}/"
        response = self.client_.get(url)
        self.assertEqual((response.status_code, response.json()["id"], response.json()["audience"]), (200, row.pk, "customer"))
        other, _ = phone(person(2))
        self.assertEqual(other.get(url).status_code, 404)
        self.assertEqual(self.client_.get("/api/push/open/00000000-0000-0000-0000-000000000000/").status_code, 404)


@ON
class RaceTests(Stubbed, TransactionTestCase):
    """Real connections at once. Each race runs a few times: whatever the order, the outcome must hold."""

    run_threads = tp.ProductConcurrencyTests.run_threads

    def test_registering_while_signing_out_leaves_no_registration(self):
        for n in range(5):
            client, refresh = phone(person(n))
            raw = str(refresh)
            results = self.run_threads(lambda: register(client, f"fid-{n:018d}").status_code,
                                       lambda: APIClient().post("/api/auth/logout/", {"refresh": raw}, format="json").status_code)
            self.assertEqual(Device.objects.count(), 0, results)

    def test_registering_while_being_suspended_leaves_nothing_to_send_to(self):
        boss = make_superuser()
        for n in range(5):
            user = person(n + 10)
            client, _ = phone(user)
            change = lambda: accounts.change_account(boss, user.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "suspended"}).pk
            results = self.run_threads(lambda: register(client, f"fid-{n:018d}").status_code, change)
            user.refresh_from_db()
            self.assertFalse(Device.objects.filter(user=user, auth_version=user.auth_version).exists(), results)

    def test_two_accounts_registering_one_phone_leave_it_with_the_later_sign_in(self):
        for n in range(8):
            first, _ = phone(person(2 * n))
            later = person(2 * n + 1)
            second, _ = phone(later)
            fid = f"fid-{n:018d}"
            results = self.run_threads(lambda: register(first, fid).status_code, lambda: register(second, fid).status_code)
            self.assertEqual(Device.objects.get(installation_id=fid).user_id, later.pk, results)

    def test_two_workers_send_each_push_once(self):
        user = person(1)
        register(phone(user)[0])
        for _ in range(25):
            notice(user)
        worker.expand()

        def work():
            sender, total = Sender(PROJECT, self.credentials, self.stub.url), 0
            while claimed := worker.run_once(sender):
                total += claimed
            return total

        results = self.run_threads(work, work)
        tags = [sent["android"]["notification"]["tag"] for sent in self.stub.sent]
        self.assertEqual((len(tags), len(set(tags))), (25, 25), results)

    def test_a_phone_that_is_registering_again_is_not_forgotten_meanwhile(self):
        user = person(1)
        register(phone(user)[0])
        notice(user)
        worker.expand()
        [claimed] = worker.claim()
        held = threading.Event()

        def renew():  # a registration under way: it holds the row, and commits after the answer has arrived
            try:
                with transaction.atomic():
                    device = Device.objects.select_for_update().get()
                    held.set()
                    time.sleep(1.5)
                    device.save()
            finally:
                connection.close()

        other = threading.Thread(target=renew)
        other.start()
        held.wait()
        self.stub.reply(404, "UNREGISTERED")
        worker.deliver(self.sender, claimed)
        other.join()
        self.assertEqual(Device.objects.count(), 1)


class CommandTests(TestCase):
    @ON
    def test_cleanup_removes_what_is_over_and_keeps_what_is_not(self):
        user = person(1)
        register(phone(user)[0])
        notice(user)
        worker.expand()
        EndedSession.objects.create(session="gone", until=timezone.now() - timedelta(seconds=1))
        EndedSession.objects.create(session="recent", until=timezone.now() + timedelta(hours=1))
        call_command("prune_push", stdout=StringIO())
        self.assertEqual((list(EndedSession.objects.values_list("session", flat=True)), Outbox.objects.count(), Device.objects.count()),
                         (["recent"], 1, 1))  # fmt: skip
        Outbox.objects.update(created_at=timezone.now() - timedelta(days=2))
        Device.objects.update(expires_at=timezone.now() - timedelta(days=31))
        call_command("prune_push", stdout=StringIO())
        self.assertEqual((Outbox.objects.count(), Delivery.objects.count(), Device.objects.count()), (0, 0, 0))

    @ON
    def test_purge_forgets_every_phone_and_unsent_push(self):
        user = person(1)
        register(phone(user)[0])
        notice(user)
        worker.expand()
        call_command("purge_push", stdout=StringIO())
        self.assertEqual([m.objects.count() for m in (Device, Outbox, Delivery, EndedSession)], [0, 0, 0, 0])

    def test_a_server_sends_to_google_only(self):
        with override_settings(DEBUG=False, FCM_BASE_URL="http://somewhere.example"):
            self.assertTrue(any("FCM_BASE_URL" in e for e in checks.production_errors()))
        with override_settings(DEBUG=False, PUSH_PROVIDER="carrier-pigeon"):
            self.assertTrue(any("DJANGO_PUSH_PROVIDER" in e for e in checks.production_errors()))


@ON
class SessionPushTests(Stubbed, TransactionTestCase):
    """Phase A.5: a phone gets pushes only while its session is recorded."""

    run_threads = tp.ProductConcurrencyTests.run_threads

    def setUp(self):
        super().setUp()
        self.user = person(1)
        self.phone_, self.refresh = phone(self.user)
        self.other, _ = phone(self.user)
        self.assertEqual(register(self.phone_).status_code, 200)

    def end_the_phones_session(self, by=None):
        ref = UserSession.objects.get(sid=self.refresh["sid"]).ref
        return (by or self.other).post(f"/api/auth/sessions/{ref}/end/", {"current_password": PASSWORD}, format="json")

    def sent_after_a_notice(self):
        self.stub.sent.clear()
        notice(self.user)
        worker.run_once(self.sender)
        return [message["fid"] for message in self.stub.sent]

    def test_a_failed_cleanup_still_sends_the_ended_phone_nothing(self):
        def rename(table, to):
            with connection.cursor() as cursor:
                cursor.execute(f"ALTER TABLE {table} RENAME TO {to}")

        rename("push_endedsession", "push_endedsession_away")
        try:
            with self.assertLogs("push", "WARNING"):
                self.assertEqual(self.end_the_phones_session().status_code, 204)
        finally:
            rename("push_endedsession_away", "push_endedsession")
        self.assertTrue(Device.objects.exists())  # the step beside the ending failed
        self.assertEqual(self.sent_after_a_notice(), [])

    def test_a_password_changed_on_the_server_forgets_the_account_s_phones_and_nobody_else_s(self):
        stranger, _ = phone(person(2))
        self.assertEqual(register(stranger, FID2, OTHER_SECRET).status_code, 200)
        with patch("getpass.getpass", return_value="Changed-Horse-57"):
            call_command("changepassword", self.user.email, stdout=StringIO())
        self.assertEqual(self.sent_after_a_notice(), [])
        self.assertEqual(list(Device.objects.values_list("installation_id", flat=True)), [FID2])
        self.assertEqual(register(self.phone_).status_code, 401)

    def test_the_phone_that_changes_its_password_keeps_its_registration_and_its_pushes(self):
        r = self.phone_.post(
            "/api/auth/password/", {"current_password": PASSWORD, "new_password": "Another-Horse-47"}, format="json"
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Device.objects.get().session, RefreshToken(r.json()["refresh"])["sid"])
        self.assertEqual(self.sent_after_a_notice(), [FID])

    def test_registering_while_the_session_is_ended_leaves_nothing_to_send_to(self):
        for n in range(8):
            phone_, refresh = phone(self.user)
            fid = f"fid-{n:018d}"
            ref = UserSession.objects.get(sid=refresh["sid"]).ref
            results = self.run_threads(
                lambda: register(phone_, fid).status_code,
                lambda: self.other.post(f"/api/auth/sessions/{ref}/end/", {"current_password": PASSWORD}, format="json").status_code,
            )  # fmt: skip
            self.assertFalse(Device.objects.filter(installation_id=fid).exists(), results)
            prune(everything=True)  # password checks are limited per account
