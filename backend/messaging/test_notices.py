"""Grouped message notices (one unread row per recipient and conversation, written with the message), and that the
five legacy notification scopes, their counters and their bulk mark-read are exactly what they were."""

from datetime import timedelta
from unittest import mock

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework_simplejwt.tokens import AccessToken

from artisans.models import Notification
from artisans.notices import CONVERSATION, MESSAGE_KINDS

from . import services
from .helpers import key
from .models import Conversation, Message
from .test_services import ServiceCase

SECRET = "my private words 12345"


class NoticeTests(ServiceCase):
    def message_notices(self, user, **filters):
        return Notification.objects.filter(user=user, kind__in=MESSAGE_KINDS, **filters).order_by("id")

    def test_a_message_notifies_the_recipient_only_with_a_kind_and_a_target(self):
        c = self.shop_start(body=SECRET).conversation
        [notice] = self.message_notices(self.owner)
        self.assertEqual((notice.kind, notice.target_type, notice.target_id, notice.read_at), ("shop_message_new", CONVERSATION, c.pk, None))
        self.assertEqual(self.message_notices(self.me).count(), 0)  # nobody is told about their own message
        services.send(self.owner, c.ref, {"body": "Reply"}, key())
        self.assertEqual(self.message_notices(self.me).get().kind, "message_new")

    def test_a_notice_holds_no_private_text(self):
        c = self.shop_start(body=SECRET).conversation
        services.send(self.owner, c.ref, {"body": SECRET + " from the shop"}, key())
        for notice in Notification.objects.filter(kind__in=MESSAGE_KINDS):
            values = [str(getattr(notice, f.name)) for f in notice._meta.fields if f.name != "user"]  # who it is for is not content
            self.assertEqual(notice.message, "")
            self.assertFalse(any(SECRET in v or self.me.email in v or self.me.phone_number in v or self.me.full_name in v for v in values), values)

    def test_further_unread_messages_move_one_notice_instead_of_adding_more(self):
        c = self.shop_start().conversation
        first = self.message_notices(self.owner).get()
        for _ in range(3):
            services.send(self.me, c.ref, {"body": "More"}, key())
        later = self.message_notices(self.owner).get()  # still one
        self.assertEqual(later.pk, first.pk)
        self.assertGreater(later.activity_at, first.activity_at)
        self.assertEqual(later.created_at, first.created_at)

    def test_it_is_read_when_the_marker_catches_up_and_a_new_burst_is_a_new_row(self):
        c = self.shop_start().conversation
        services.send(self.me, c.ref, {"body": "Two"}, key())
        services.acknowledge(self.owner, c.ref, 1)  # not yet everything
        self.assertEqual(self.message_notices(self.owner, read_at=None).count(), 1)
        services.acknowledge(self.owner, c.ref, 2)
        self.assertEqual(self.message_notices(self.owner, read_at=None).count(), 0)
        read = self.message_notices(self.owner).get()
        self.assertIsNotNone(read.read_at)
        services.send(self.me, c.ref, {"body": "Three"}, key())
        rows = list(self.message_notices(self.owner))
        self.assertEqual([r.read_at is None for r in rows], [False, True])  # the old burst stays as history
        self.assertEqual(rows[0].pk, read.pk)

    def test_an_acknowledgement_touches_only_its_own_sides_notice(self):
        c = self.shop_start().conversation
        services.send(self.owner, c.ref, {"body": "Reply"}, key())  # the Customer has an unread notice, so has the shop
        services.acknowledge(self.owner, c.ref, 2)
        self.assertEqual(self.message_notices(self.owner, read_at=None).count(), 0)
        self.assertEqual(self.message_notices(self.me, read_at=None).count(), 1)

    def test_sending_does_not_read_the_senders_own_notice(self):
        c = self.shop_start().conversation
        services.send(self.owner, c.ref, {"body": "Reply"}, key())
        services.send(self.me, c.ref, {"body": "Another"}, key())
        self.assertEqual(self.message_notices(self.me, read_at=None).count(), 1)

    def test_a_replay_makes_no_notice_and_a_rollback_leaves_none(self):
        k = key()
        data = {"kind": "shop", "shop": self.shop.slug, "body": "Hello"}
        services.start(self.me, data, k)
        services.start(self.me, data, k)
        self.assertEqual(Notification.objects.filter(kind__in=MESSAGE_KINDS).count(), 1)
        ref = Conversation.objects.get().ref
        before = (Message.objects.count(), Notification.objects.count())
        with mock.patch.object(services, "_notify", side_effect=RuntimeError("fails after the message")):
            with self.assertRaises(RuntimeError):
                services.send(self.me, ref, {"body": "Lost"}, key())
        self.assertEqual((Message.objects.count(), Notification.objects.count()), before)
        self.assertEqual(Conversation.objects.get().last_seq, 1)

    def test_a_failed_first_message_leaves_no_conversation_and_no_notice(self):
        with mock.patch.object(services, "_notify", side_effect=RuntimeError("fails")):
            with self.assertRaises(RuntimeError):
                self.shop_start()
        self.assertEqual((Conversation.objects.count(), Message.objects.count(), Notification.objects.count()), (0, 0, 0))

    def test_the_database_allows_one_unread_notice_per_recipient_and_conversation(self):
        c = self.shop_start().conversation
        with self.assertRaises(IntegrityError), transaction.atomic():
            Notification.objects.create(user=self.owner, kind="shop_message_new", target_type=CONVERSATION, target_id=c.pk)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Notification.objects.create(user=self.owner, kind="message_new")  # a message notice needs its target
        Notification.objects.create(user=self.owner, kind="shop_message_new", target_type=CONVERSATION, target_id=c.pk + 1)  # another one


class LegacyScopeTests(ServiceCase):
    """The five scopes and their counters are unchanged, and message notices belong to none of them."""

    def call(self, method, url, user, **extra):
        token = AccessToken.for_user(user)
        return getattr(self.client, method)(url, HTTP_AUTHORIZATION=f"Bearer {token}", **extra)

    def me_counts(self, user):
        data = self.call("get", "/api/artisans/me/", user).json()
        return {k: v for k, v in data.items() if k.startswith("unread")}

    def setUp(self):
        super().setUp()
        # one legacy notice of every audience for the shop owner
        for kind in ("application_approved", "order_confirmed", "shop_order_placed", "custom_quoted", "shop_custom_new", "product_removed"):
            Notification.objects.create(user=self.owner, kind=kind, message="DK-000001")
        self.legacy = {
            "unread_notifications": 2, "unread_order_notices": 1, "unread_shop_order_notices": 1,
            "unread_custom_notices": 1, "unread_shop_custom_notices": 1,
        }  # fmt: skip

    def test_the_five_counters_ignore_message_notices(self):
        self.assertEqual(self.me_counts(self.owner), self.legacy)
        c = self.shop_start().conversation
        services.send(self.me, c.ref, {"body": "More"}, key())
        self.assertEqual(Notification.objects.filter(user=self.owner, kind__in=MESSAGE_KINDS, read_at=None).count(), 1)
        self.assertEqual(self.me_counts(self.owner), self.legacy)  # nothing moved
        self.assertNotIn("unread_messages", self.call("get", "/api/artisans/me/", self.owner).json())  # artisans/me is unchanged

    def test_no_scope_lists_a_message_notice(self):
        self.shop_start()
        for scope in ("", "orders", "shop_orders", "custom", "shop_custom", "messages", "shop_messages", "message_new", "shop_message_new"):
            rows = self.call("get", f"/api/artisans/notifications/?scope={scope}", self.owner).json()
            self.assertFalse([r for r in rows if "message_new" in r["kind"]], scope)

    def test_legacy_bulk_mark_read_never_touches_a_message_notice(self):
        self.shop_start()
        for scope in ("", "orders", "shop_orders", "custom", "shop_custom", "messages", "shop_messages", "message_new", "shop_message_new"):
            self.assertEqual(self.call("post", f"/api/artisans/notifications/?scope={scope}", self.owner).status_code, 204)
            self.assertEqual(Notification.objects.filter(user=self.owner, kind__in=MESSAGE_KINDS, read_at=None).count(), 1, scope)
        self.assertEqual(self.me_counts(self.owner), {k: 0 for k in self.legacy})  # the legacy ones were read as before

    def test_every_kind_belongs_to_exactly_one_scope(self):
        from artisans.notices import message_q
        from artisans.views import SCOPES, _scoped

        self.shop_start()
        legacy = Notification.objects.filter(user=self.owner).exclude(kind__in=MESSAGE_KINDS)
        for notice in [*legacy, *Notification.objects.filter(user=self.owner, kind__in=MESSAGE_KINDS)]:
            owners = [name for name in ("", *SCOPES) if _scoped(self.owner, name).filter(pk=notice.pk).exists()]
            self.assertEqual(len(owners), 0 if notice.kind in MESSAGE_KINDS else 1, (notice.kind, owners))
        self.assertTrue(Notification.objects.filter(message_q()).exists())

    def test_the_new_columns_and_indexes_leave_old_rows_alone(self):
        old = Notification.objects.get(user=self.owner, kind="order_confirmed")
        self.assertEqual((old.target_type, old.target_id, old.activity_at), (None, None, None))
        self.assertIsNone(old.read_at)
