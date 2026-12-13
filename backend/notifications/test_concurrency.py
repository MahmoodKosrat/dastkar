"""Mark all read against a message arriving at the same moment, on separate PostgreSQL connections. The harness
is messaging's: one transaction is held where it has done its writing, the other runs against it."""

import threading

from django.db import transaction
from django.utils import timezone

from artisans.models import Notification
from artisans.notices import SHOP_MESSAGE
from messaging import services
from messaging import test_concurrency as mc  # a module import, so its tests are not collected again
from messaging.helpers import key
from messaging.models import Conversation

from .audience import SHOP, markable


class MarkAllTests(mc.RaceCase):
    def prepare(self):
        """The shop owner has one unread ordinary notice and (unless `ref` is new) one unread message notice."""
        ref = self.converse(self.me).ref
        Notification.objects.create(user=self.owner, kind="product_restored")
        return ref

    def mark_all(self):
        return markable(self.owner, SHOP).update(read_at=timezone.now())

    def check(self, messages):
        message = Notification.objects.get(user=self.owner, kind=SHOP_MESSAGE)
        self.assertIsNone(message.read_at, "a message notice is never read by mark all")
        self.assertEqual(message.target_type, "conversation")
        self.assertFalse(Notification.objects.filter(user=self.owner, kind="product_restored", read_at=None).exists())
        self.assertEqual(Conversation.objects.get(pk=message.target_id).last_seq, messages)

    def test_a_send_that_bumps_the_notice_is_held_while_all_are_marked(self):
        ref = self.prepare()
        with mc.Pause(services, "_notify", after=True) as held:  # the notice row is updated and locked, not committed
            sender = self.spawn(lambda: services.send(self.me, ref, {"body": "Again"}, key()))
            self.reached(held)
            marker = self.spawn(self.mark_all)
            marked = self.finish(marker)[0]  # it ends while the send still holds its row: it does not touch it
            held.release.set()
        self.finish(sender)
        self.assertEqual(self.value(marked), 1)
        self.check(messages=2)

    def test_a_send_that_creates_the_notice_is_held_while_all_are_marked(self):
        ref = self.prepare()
        services.acknowledge(self.owner, ref, 1)  # the next message starts a new notice
        with mc.Pause(services, "_notify", after=True) as held:
            sender = self.spawn(lambda: services.send(self.me, ref, {"body": "Again"}, key()))
            self.reached(held)
            marked = self.finish(self.spawn(self.mark_all))[0]
            held.release.set()
        self.finish(sender)
        self.assertEqual(self.value(marked), 1)
        self.assertEqual(Notification.objects.filter(user=self.owner, kind=SHOP_MESSAGE, read_at=None).count(), 1)

    def test_mark_all_holds_its_rows_while_a_message_arrives(self):
        ref = self.prepare()
        written, release = threading.Event(), threading.Event()

        def held_mark():
            with transaction.atomic():
                count = self.mark_all()
                written.set()
                release.wait(mc.WAIT)
            return count

        marker = self.spawn(held_mark)
        self.assertTrue(written.wait(mc.WAIT))
        sent = self.finish(self.spawn(lambda: services.send(self.me, ref, {"body": "Again"}, key())))[0]
        release.set()  # the send committed while mark all was still open
        marked = self.finish(marker)[0]
        self.assertEqual(self.value(sent).message.seq, 2)
        self.assertEqual(self.value(marked), 1)
        self.check(messages=2)
