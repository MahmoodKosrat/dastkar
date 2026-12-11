"""What PostgreSQL itself refuses (migration 0001), whatever the code does: the constraints, the triggers and the
foreign keys. The services check the same things first and give readable codes; these are the last line."""

from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from .helpers import World, key
from .models import Conversation, Message


class ModelCase(TestCase, World):
    def setUp(self):
        self.build()
        self.me = self.customer()

    def refused(self, work):
        """The database refuses `work` (a savepoint keeps the test's transaction usable)."""
        with self.assertRaises(IntegrityError), transaction.atomic():
            work()

    def conversation(self, customer=None, shop=None, request=None, messages=1):
        """A conversation with its first message(s), as the service writes them."""
        customer = customer or self.me
        conversation = Conversation.objects.create(
            kind="custom" if request else "shop", origin="request" if request else "slug", customer=customer,
            shop=shop or self.shop, request=request,
        )  # fmt: skip
        for seq in range(1, messages + 1):
            self.message(conversation, seq, "customer", customer)
        return Conversation.objects.get(pk=conversation.pk)

    def message(self, conversation, seq, side, sender, **fields):
        message = Message.objects.create(
            conversation=conversation, seq=seq, side=side, sender=sender, body="hi", idempotency_key=key(), fingerprint="f" * 64, **fields
        )
        column = f"last_{side}_seq"
        Conversation.objects.filter(pk=conversation.pk).update(**{"last_seq": seq, column: seq})
        return message

    def at_commit(self):
        """Runs the checks PostgreSQL defers to the end of a transaction, now."""
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")


class ConversationTests(ModelCase):
    def test_a_conversation_with_its_message_is_valid_at_commit(self):
        self.conversation()
        self.at_commit()

    def test_one_general_conversation_per_customer_and_shop(self):
        self.conversation()
        self.refused(lambda: Conversation.objects.create(kind="shop", origin="order", customer=self.me, shop=self.shop))

    def test_one_conversation_per_request_and_it_must_belong_to_that_customer_and_shop(self):
        request = self.submitted(self.me)
        self.conversation(request=request)
        self.refused(lambda: Conversation.objects.create(kind="custom", origin="request", customer=self.me, shop=self.shop, request=request))
        other = self.customer()
        self.refused(lambda: Conversation.objects.create(kind="custom", origin="request", customer=other, shop=self.shop, request=self.submitted(self.me)))
        owner, profile = self.other_shop()
        self.refused(lambda: Conversation.objects.create(kind="custom", origin="request", customer=self.me, shop=profile, request=self.submitted(self.me)))

    def test_a_draft_request_has_no_conversation(self):
        draft = self.draft(self.me)
        self.refused(lambda: Conversation.objects.create(kind="custom", origin="request", customer=self.me, shop=self.shop, request=draft))

    def test_kind_origin_and_request_must_agree(self):
        request = self.submitted(self.me)
        self.refused(lambda: Conversation.objects.create(kind="shop", origin="slug", customer=self.me, shop=self.shop, request=request))
        self.refused(lambda: Conversation.objects.create(kind="custom", origin="request", customer=self.me, shop=self.shop))
        self.refused(lambda: Conversation.objects.create(kind="custom", origin="slug", customer=self.me, shop=self.shop, request=request))
        self.refused(lambda: Conversation.objects.create(kind="group", origin="slug", customer=self.me, shop=self.shop))

    def test_nobody_messages_their_own_shop(self):
        self.refused(lambda: Conversation.objects.create(kind="shop", origin="slug", customer=self.owner, shop=self.shop))

    def test_a_new_conversation_starts_empty_and_open(self):
        for fields in ({"last_seq": 1}, {"customer_read_seq": 1}, {"customer_closed_at": "2026-01-01T00:00:00Z"}):
            self.refused(lambda f=fields: Conversation.objects.create(kind="shop", origin="slug", customer=self.me, shop=self.shop, **f))

    def test_identity_and_ownership_never_change(self):
        conversation = self.conversation()
        other = self.customer()
        owner, profile = self.other_shop()
        for fields in ({"customer": other}, {"shop": profile}, {"ref": "another-reference"}, {"origin": "order"}, {"kind": "custom"}):
            self.refused(lambda f=fields: Conversation.objects.filter(pk=conversation.pk).update(**f))

    def test_a_conversation_is_never_deleted(self):
        conversation = self.conversation()
        with self.assertRaises((IntegrityError, ProtectedError)), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM messaging_conversation WHERE id = %s", [conversation.pk])

    def test_counters_and_markers_never_move_backwards(self):
        conversation = self.conversation(messages=3)
        Conversation.objects.filter(pk=conversation.pk).update(customer_read_seq=2, shop_read_seq=1)
        for fields in ({"last_seq": 2}, {"last_customer_seq": 2}, {"customer_read_seq": 1}, {"shop_read_seq": 0}):
            self.refused(lambda f=fields: Conversation.objects.filter(pk=conversation.pk).update(**f))

    def test_a_marker_cannot_pass_the_last_sequence_and_the_counters_must_agree(self):
        conversation = self.conversation(messages=2)
        self.refused(lambda: Conversation.objects.filter(pk=conversation.pk).update(customer_read_seq=3))
        self.refused(lambda: Conversation.objects.filter(pk=conversation.pk).update(last_shop_seq=3))
        self.refused(lambda: Conversation.objects.filter(pk=conversation.pk).update(last_seq=5, last_customer_seq=2))

    def test_a_conversation_never_exists_without_a_message_at_commit(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Conversation.objects.create(kind="shop", origin="slug", customer=self.me, shop=self.shop)
            self.at_commit()

    def test_the_counters_must_match_the_messages_at_commit(self):
        conversation = self.conversation(messages=2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Message.objects.create(
                conversation=conversation, seq=3, side="shop", sender=self.owner, body="x", idempotency_key=key(), fingerprint="f" * 64
            )  # the counters were not updated with it
            self.at_commit()


class MessageTests(ModelCase):
    def test_messages_are_never_changed_or_deleted(self):
        conversation = self.conversation()
        message = Message.objects.get(conversation=conversation)
        self.refused(lambda: Message.objects.filter(pk=message.pk).update(body="changed"))
        with self.assertRaises(IntegrityError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM messaging_message WHERE id = %s", [message.pk])

    def test_a_message_takes_the_next_sequence_number(self):
        conversation = self.conversation()
        for seq in (1, 3):  # a repeat and a gap
            self.refused(lambda s=seq: self.message(conversation, s, "customer", self.me))
        self.message(conversation, 2, "customer", self.me)

    def test_the_sender_must_be_that_side_of_the_conversation(self):
        conversation = self.conversation()
        self.refused(lambda: self.message(conversation, 2, "customer", self.owner))
        self.refused(lambda: self.message(conversation, 2, "shop", self.me))
        self.refused(lambda: self.message(conversation, 2, "shop", self.customer()))
        self.message(conversation, 2, "shop", self.owner)

    def test_a_key_makes_one_message_per_sender(self):
        conversation = self.conversation()
        first = Message.objects.get(conversation=conversation)
        self.refused(
            lambda: Message.objects.create(
                conversation=conversation, seq=2, side="customer", sender=self.me, body="x", idempotency_key=first.idempotency_key, fingerprint="f" * 64
            )
        )
        reply = self.message(conversation, 2, "shop", self.owner)
        self.assertNotEqual(reply.idempotency_key, first.idempotency_key)

    def test_the_text_has_between_one_and_two_thousand_characters(self):
        conversation = self.conversation()
        for body in ("", "a" * 2001):
            self.refused(
                lambda b=body: Message.objects.create(
                    conversation=conversation, seq=2, side="customer", sender=self.me, body=b, idempotency_key=key(), fingerprint="f" * 64
                )
            )
        self.message(conversation, 2, "customer", self.me)

    def test_a_product_reference_is_a_product_of_the_shop_in_a_shop_conversation(self):
        conversation = self.conversation()
        owner, profile = self.other_shop()
        elsewhere = self.make_product(profile)
        self.refused(lambda: self.message(conversation, 2, "customer", self.me, product=elsewhere))
        self.message(conversation, 2, "customer", self.me, product=self.product)
        request = self.submitted(self.customer())
        custom = self.conversation(customer=request.customer, request=request)
        self.refused(lambda: self.message(custom, 2, "customer", request.customer, product=self.product))

    def test_an_order_reference_is_an_order_of_this_customer_and_shop(self):
        conversation = self.conversation()
        mine = self.order(self.me)
        self.refused(lambda: self.message(conversation, 2, "customer", self.me, order=self.order(self.customer())))
        self.message(conversation, 2, "customer", self.me, order=mine)

    def test_a_custom_order_is_discussed_only_in_its_requests_conversation(self):
        buyer = self.customer()
        request, order = self.custom_order(buyer)
        shop_thread = self.conversation(customer=buyer)
        self.refused(lambda: self.message(shop_thread, 2, "customer", buyer, order=order))
        custom = self.conversation(customer=buyer, request=request)
        self.message(custom, 2, "customer", buyer, order=order)
        other_request, other_order = self.custom_order(buyer)
        self.refused(lambda: self.message(custom, 3, "customer", buyer, order=other_order))
        self.refused(lambda: self.message(custom, 3, "customer", buyer, order=self.order(buyer)))

    def test_a_message_has_at_most_one_reference(self):
        conversation = self.conversation()
        self.refused(lambda: self.message(conversation, 2, "customer", self.me, product=self.product, order=self.order(self.me)))


class IntegrityTests(ModelCase):
    def test_the_foreign_keys_are_real(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT a.attname FROM pg_constraint c JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey) "
                "WHERE c.contype = 'f' AND c.conrelid = 'messaging_message'::regclass"
            )
            message = {row[0] for row in cursor.fetchall()}
            cursor.execute(
                "SELECT a.attname FROM pg_constraint c JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey) "
                "WHERE c.contype = 'f' AND c.conrelid = 'messaging_conversation'::regclass"
            )
            conversation = {row[0] for row in cursor.fetchall()}
        self.assertEqual(message, {"conversation_id", "sender_id", "product_id", "order_id"})
        self.assertEqual(conversation, {"customer_id", "shop_id", "request_id"})

    def test_referenced_rows_cannot_be_deleted(self):
        conversation = self.conversation()
        product, order = self.product, self.order(self.me)
        self.message(conversation, 2, "customer", self.me, product=product)
        for row in (product, self.me, self.shop, conversation):
            with self.assertRaises(ProtectedError), transaction.atomic():
                row.delete()
        request = self.submitted(self.customer())
        custom = self.conversation(customer=request.customer, request=request)
        with self.assertRaises(ProtectedError), transaction.atomic():
            request.delete()
        self.assertTrue(custom.pk)
        self.assertTrue(order.pk)

    def test_every_foreign_key_is_protect_in_django_and_never_cascades_in_postgresql(self):
        from django.db import models

        for model, names in ((Message, ("conversation", "sender", "product", "order")), (Conversation, ("customer", "shop", "request"))):
            for name in names:
                self.assertIs(model._meta.get_field(name).remote_field.on_delete, models.PROTECT, f"{model.__name__}.{name}")
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT conrelid::regclass::text, confdeltype FROM pg_constraint WHERE contype = 'f' "
                "AND conrelid IN ('messaging_message'::regclass, 'messaging_conversation'::regclass)"
            )
            rules = cursor.fetchall()
        self.assertEqual(len(rules), 7)  # four on Message, three on Conversation
        self.assertTrue(all(rule in ("a", "r") for _, rule in rules), rules)  # no cascade, no set null

    def test_an_order_referenced_by_a_message_cannot_be_deleted(self):
        order = self.order(self.me)
        conversation = self.conversation()
        self.message(conversation, 2, "customer", self.me, order=order)
        with self.assertRaises(ProtectedError) as caught, transaction.atomic():
            order.delete()
        self.assertTrue(any(isinstance(row, Message) for row in caught.exception.protected_objects))
        with self.assertRaises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("DELETE FROM orders_order WHERE id = %s", [order.pk])  # PostgreSQL itself refuses it too
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
