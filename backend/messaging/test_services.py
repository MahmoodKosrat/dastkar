"""The rules of messaging, one by one, through `services.py` (no HTTP: Stage 10.3). Concurrency is in
test_concurrency.py and the lock sequences in test_lock_audit.py."""

from datetime import timedelta
from unittest import mock

from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from accounts.models import User
from accounts.test_rbac import account
from artisans.models import BusinessProfile, Notification
from artisans.notices import CONVERSATION
from catalog.models import Category
from customorders import services as custom
from orders import checkout, fulfillment
from orders.models import Order
from orders.services import Conflict

from . import access, services
from .helpers import World, key
from .models import Conversation, Message
from django.test import TestCase


class ServiceCase(TestCase, World):
    def setUp(self):
        self.build()
        self.me = self.customer()

    # -- helpers
    def shop_start(self, user=None, body="Hello", **extra):
        return services.start(user or self.me, {"kind": "shop", "shop": self.shop.slug, "body": body, **extra}, key())

    def talk(self, user=None):
        """A conversation the Customer started: returns its ref."""
        return self.shop_start(user).conversation.ref

    def say(self, user, ref, body="Text", **extra):
        return services.send(user, ref, {"body": body, **extra}, key())

    def code(self, work):
        """The code of the refusal `work` raises (a field's code for a 400, the code of a 409, `not_found`)."""
        with self.assertRaises((ValidationError, Conflict, NotFound, PermissionDenied)) as caught:
            work()
        error = caught.exception
        if isinstance(error, services.ReadOnly):
            return f"read_only:{error.reason}"
        codes = error.get_codes()
        return list(codes.values())[0][0] if isinstance(codes, dict) else codes

    def update_shop(self, **fields):
        BusinessProfile.objects.filter(pk=self.shop.pk).update(**fields)

    def update_owner(self, **fields):
        User.objects.filter(pk=self.owner.pk).update(**fields)

    def refresh(self):
        self.owner = User.objects.get(pk=self.owner.pk)
        self.me = User.objects.get(pk=self.me.pk)

    def notices(self, user):
        return list(Notification.objects.filter(user=user, target_type=CONVERSATION).order_by("id"))


class LimitsAreTheApprovedOnes(TestCase):
    def test_the_constants(self):
        self.assertEqual((services.DAILY_MESSAGES, services.UNANSWERED, services.DAILY_CREATIONS), (200, 10, 20))
        self.assertEqual(services.WINDOW, timedelta(hours=24))


class CreationTests(ServiceCase):
    def test_a_customer_starts_a_conversation_with_a_public_shop(self):
        sent = self.shop_start(body="Is the bowl blue?")
        c, m = sent.conversation, sent.message
        self.assertEqual((c.kind, c.origin, c.customer_id, c.shop_id, c.request_id), ("shop", "slug", self.me.pk, self.shop.pk, None))
        self.assertEqual((m.seq, m.side, m.sender_id, m.body, sent.prev_seq, sent.replayed), (1, "customer", self.me.pk, "Is the bowl blue?", 0, False))
        self.assertEqual((c.last_seq, c.last_customer_seq, c.last_shop_seq, c.customer_read_seq, c.shop_read_seq), (1, 1, 0, 0, 0))
        self.assertEqual(c.last_preview, "Is the bowl blue?")
        self.assertEqual(len(c.ref), 16)

    def test_starting_again_continues_the_same_conversation(self):
        first = self.shop_start()
        second = self.shop_start(body="Another")
        self.assertEqual((first.conversation.pk, second.message.seq), (second.conversation.pk, 2))
        self.assertEqual(Conversation.objects.count(), 1)

    def test_an_artisan_may_message_another_shop_but_not_their_own(self):
        owner, profile = self.other_shop()
        sent = services.start(owner, {"kind": "shop", "shop": self.shop.slug, "body": "Hi"}, key())  # as a Customer
        self.assertEqual(sent.conversation.customer_id, owner.pk)
        self.assertEqual(self.code(lambda: services.start(self.owner, {"kind": "shop", "shop": self.shop.slug, "body": "x"}, key())), "own_shop")

    def test_a_shop_that_is_not_public_is_not_there(self):
        self.update_shop(restricted_at=timezone.now(), restriction_reason="x")
        self.assertEqual(self.code(self.shop_start), "not_found")
        self.assertEqual(Conversation.objects.count(), 0)

    def test_closed_and_vacation_shops_stay_messageable(self):
        for availability in ("closed", "vacation"):
            self.update_shop(availability=availability)
            customer = self.customer()
            self.assertEqual(self.shop_start(customer).message.seq, 1)

    def test_staff_never_reach_messaging(self):
        for kind in ("admin", "super_admin"):
            staff = User.objects.get(pk=self.boss.pk) if kind == "super_admin" else account(kind)
            self.assertEqual(self.code(lambda s=staff: self.shop_start(s)), "permission_denied")
        ref = self.talk()
        staff = account("admin")
        for work in (lambda: services.send(staff, ref, {"body": "x"}, key()), lambda: services.acknowledge(staff, ref, 1),
                     lambda: services.close(staff, ref), lambda: services.conversation_state(staff, ref)):  # fmt: skip
            self.assertEqual(self.code(work), "not_found")
        self.assertIsNone(services.lookup_submission(staff, "key-0000000000000000"))

    def test_strangers_get_not_found_for_everything(self):
        ref = self.talk()
        stranger = self.customer()
        owner, _ = self.other_shop()  # another shop's owner
        for user in (stranger, owner):
            for work in (lambda u=user: services.send(u, ref, {"body": "x"}, key()), lambda u=user: services.acknowledge(u, ref, 1),
                         lambda u=user: services.close(u, ref), lambda u=user: services.reopen(u, ref),
                         lambda u=user: services.conversation_state(u, ref), lambda u=user: services.send(u, "no-such-reference", {"body": "x"}, key())):  # fmt: skip
                self.assertEqual(self.code(work), "not_found")

    def test_unknown_fields_and_bad_keys_are_refused(self):
        self.assertEqual(self.code(lambda: services.start(self.me, {"kind": "shop", "shop": "x", "body": "a", "status": "x"}, key())), "unknown")
        for bad in (None, "", "short", "has space 0123456789", "x" * 65, 12345678901234567):
            self.assertEqual(self.code(lambda b=bad: services.start(self.me, {"kind": "shop", "shop": "x", "body": "a"}, b)), "invalid")
        self.assertEqual(self.code(lambda: services.start(self.me, {"kind": "shop", "body": "a"}, key())), "invalid")
        self.assertEqual(self.code(lambda: services.start(self.me, {"kind": "shop", "shop": "x", "order": 1, "body": "a"}, key())), "invalid")

    def test_a_refused_message_leaves_no_conversation(self):
        self.assertEqual(self.code(lambda: self.shop_start(body="​")), "invalid_characters")
        self.assertEqual(Conversation.objects.count(), 0)


class AccessTests(ServiceCase):
    def test_suspension_and_role_loss(self):
        ref = self.talk()
        self.say(self.owner, ref, "Yes")
        # The shop owner loses the Artisan role: shop-side access ends, the Customer keeps reading.
        self.update_owner(is_artisan=False)
        self.refresh()
        self.assertEqual(self.code(lambda: self.say(self.owner, ref)), "not_found")
        self.assertEqual(self.code(lambda: services.acknowledge(self.owner, ref, 1)), "not_found")
        self.assertEqual(self.code(lambda: self.say(self.me, ref)), "read_only:participant_unavailable")
        self.assertEqual(services.conversation_state(self.me, ref)["last_seq"], 2)
        # ... and regains it: nothing was lost.
        self.update_owner(is_artisan=True)
        self.refresh()
        self.assertEqual(self.say(self.owner, ref).message.seq, 3)

    def test_a_suspended_account_is_gone_and_its_counterpart_keeps_history(self):
        ref = self.talk()
        self.update_owner(is_active=False)
        self.refresh()
        self.assertEqual(self.code(lambda: self.say(self.owner, ref)), "not_found")
        self.assertEqual(self.code(lambda: self.say(self.me, ref)), "read_only:participant_unavailable")
        self.assertEqual(Message.objects.filter(conversation__ref=ref).count(), 1)
        User.objects.filter(pk=self.owner.pk).update(is_active=True)
        self.update_owner(is_active=True)
        User.objects.filter(pk=self.me.pk).update(is_active=False)
        self.refresh()
        self.assertEqual(self.code(lambda: self.say(self.owner, ref)), "read_only:participant_unavailable")
        self.assertEqual(self.code(lambda: self.say(self.me, ref)), "not_found")

    def test_the_access_predicate_decides_the_counts(self):
        ref = self.talk()
        c = Conversation.objects.get(ref=ref)
        self.assertEqual(list(access.conversations(self.me, "customer")), [c])
        self.assertEqual(list(access.conversations(self.owner, "shop")), [c])
        self.assertEqual(list(access.conversations(self.owner, "customer")), [])
        self.assertEqual(list(access.conversations(self.me, "shop")), [])
        self.update_owner(is_artisan=False)
        self.refresh()
        self.assertEqual(list(access.conversations(self.owner, "shop")), [])
        self.assertEqual(access.unread_count(self.owner, "shop"), 0)

    def test_an_artisan_role_without_this_shop_is_not_shop_side(self):
        ref = self.talk()
        other_owner, _ = self.other_shop()
        self.assertEqual(self.code(lambda: self.say(other_owner, ref)), "not_found")


class SelectedShopRulesTests(ServiceCase):
    def test_a_general_conversation_is_read_only_when_the_shop_is_not_public(self):
        ref = self.talk()
        self.update_shop(restricted_at=timezone.now(), restriction_reason="x")
        for user in (self.me, self.owner):
            self.assertEqual(self.code(lambda u=user: self.say(u, ref)), "read_only:shop_not_public")
        self.update_shop(restricted_at=None, restriction_reason="")
        self.assertEqual(self.say(self.me, ref).message.seq, 2)

    def test_losing_every_available_specialty_makes_it_read_only(self):
        ref = self.talk()
        Category.objects.filter(pk=self.sub.category_id).update(is_active=False)
        self.assertEqual(self.code(lambda: self.say(self.me, ref)), "read_only:shop_not_public")

    def test_an_active_order_keeps_the_conversation_usable_for_both_sides_while_restricted(self):
        ref = self.talk()
        order = self.order(self.me)
        self.update_shop(restricted_at=timezone.now(), restriction_reason="x")
        self.assertEqual(self.say(self.me, ref, "Where is it?", order=order.pk).message.order_id, order.pk)
        self.assertEqual(self.say(self.owner, ref, "On its way", order=order.pk).message.seq, 3)
        self.assertEqual(self.code(lambda: self.say(self.me, ref)), "read_only:shop_not_public")  # without the reference

    def test_a_finished_order_never_qualifies_for_the_exception(self):
        ref = self.talk()
        order = self.order(self.me)
        checkout.cancel_pending(self.me, order.pk)
        self.assertEqual(self.say(self.me, ref, "About it", order=order.pk).message.order_id, order.pk)  # a public shop: allowed
        self.update_shop(restricted_at=timezone.now(), restriction_reason="x")
        self.assertEqual(self.code(lambda: self.say(self.me, ref, "More", order=order.pk)), "read_only:shop_not_public")

    def test_a_conversation_can_start_from_an_active_order_by_either_side_only(self):
        order = self.order(self.me)
        sent = services.start(self.owner, {"kind": "shop", "order": order.pk, "body": "Ready soon"}, key())
        self.assertEqual((sent.conversation.origin, sent.conversation.customer_id, sent.message.side, sent.message.order_id), ("order", self.me.pk, "shop", order.pk))
        again = services.start(self.me, {"kind": "shop", "order": order.pk, "body": "Thanks"}, key())
        self.assertEqual((again.conversation.pk, again.message.seq), (sent.conversation.pk, 2))
        self.assertEqual(self.code(lambda: services.start(self.customer(), {"kind": "shop", "order": order.pk, "body": "x"}, key())), "not_found")
        self.assertEqual(self.code(lambda: services.start(self.me, {"kind": "shop", "order": 999999, "body": "x"}, key())), "not_found")

    def test_a_finished_order_cannot_start_a_conversation(self):
        order = self.order(self.me)
        checkout.cancel_pending(self.me, order.pk)
        self.assertEqual(self.code(lambda: services.start(self.me, {"kind": "shop", "order": order.pk, "body": "x"}, key())), "invalid_reference")
        self.assertEqual(Conversation.objects.count(), 0)

    def test_an_order_conversation_starts_even_when_the_shop_is_not_public(self):
        order = self.order(self.me)
        self.update_shop(restricted_at=timezone.now(), restriction_reason="x")
        self.assertEqual(self.code(self.shop_start), "not_found")  # by slug, the shop is hidden
        self.assertEqual(services.start(self.me, {"kind": "shop", "order": order.pk, "body": "x"}, key()).message.seq, 1)

    def test_references_are_checked(self):
        ref = self.talk()
        self.assertEqual(self.say(self.me, ref, "Look", product=self.product.pk).message.product_id, self.product.pk)
        owner, profile = self.other_shop()
        elsewhere = self.make_product(profile)
        for extra in ({"product": elsewhere.pk}, {"product": 999999}, {"order": self.order(self.customer()).pk}, {"order": 999999}):
            self.assertEqual(self.code(lambda e=extra: self.say(self.me, ref, **e)), "invalid_reference")
        self.assertEqual(self.code(lambda: self.say(self.me, ref, product=self.product.pk, order=self.order(self.me).pk)), "invalid_reference")
        Message.objects.get(conversation__ref=ref, seq=2)
        self.assertEqual(self.code(lambda: self.say(self.me, ref, product=True)), "invalid")

    def test_a_product_that_is_not_public_cannot_be_referenced(self):
        ref = self.talk()
        hidden = self.make_product()
        from artisans.models import Product

        Product.objects.filter(pk=hidden.pk).update(status="hidden")
        self.assertEqual(self.code(lambda: self.say(self.me, ref, product=hidden.pk)), "invalid_reference")

    def test_a_custom_order_is_never_referenced_in_a_general_conversation(self):
        buyer = self.customer()
        request, order = self.custom_order(buyer)
        ref = self.talk(buyer)
        self.assertEqual(self.code(lambda: self.say(buyer, ref, order=order.pk)), "invalid_reference")


class ClosureTests(ServiceCase):
    def test_either_side_closing_blocks_everyone_including_active_orders(self):
        ref = self.talk()
        order = self.order(self.me)
        services.close(self.owner, ref)
        for user in (self.me, self.owner):
            self.assertEqual(self.code(lambda u=user: self.say(u, ref)), "conversation_closed")
            self.assertEqual(self.code(lambda u=user: self.say(u, ref, order=order.pk)), "conversation_closed")
        state = services.conversation_state(self.me, ref)
        self.assertEqual((state["closed_by_me"], state["closed_by_other"]), (False, True))

    def test_sending_resumes_only_when_both_flags_are_clear_and_each_clears_its_own(self):
        ref = self.talk()
        services.close(self.me, ref)
        services.close(self.owner, ref)
        services.reopen(self.me, ref)  # clears only the Customer's flag
        self.assertEqual(self.code(lambda: self.say(self.me, ref)), "conversation_closed")
        services.reopen(self.owner, ref)
        self.assertEqual(self.say(self.me, ref).message.seq, 2)

    def test_closing_is_repeatable_and_keeps_history_and_unread_state(self):
        ref = self.talk()
        self.say(self.owner, ref, "Reply")
        before = services.conversation_state(self.me, ref)
        services.close(self.me, ref)
        services.close(self.me, ref)
        after = services.conversation_state(self.me, ref)
        self.assertTrue(before["unread"] and after["unread"])
        self.assertEqual((before["read_seq"], before["first_unread_seq"]), (after["read_seq"], after["first_unread_seq"]))
        self.assertEqual(Message.objects.filter(conversation__ref=ref).count(), 2)
        self.assertEqual(services.acknowledge(self.me, ref, 2)["read_seq"], 2)  # still readable and acknowledgeable

    def test_closing_never_touches_an_order_action(self):
        ref = self.talk()
        order = self.order(self.me)
        services.close(self.me, ref)
        services.close(self.owner, ref)
        fulfillment.act(self.owner, order.pk, "confirm")
        self.assertEqual(Order.objects.get(pk=order.pk).status, "confirmed")


class CustomConversationTests(ServiceCase):
    def start(self, user, request):
        return services.start(user, {"kind": "custom", "request": request.pk, "body": "About the size"}, key())

    def test_either_side_starts_once_the_request_is_submitted(self):
        request = self.submitted(self.me)
        sent = self.start(self.owner, request)
        c = sent.conversation
        self.assertEqual((c.kind, c.origin, c.request_id, c.customer_id, sent.message.side), ("custom", "request", request.pk, self.me.pk, "shop"))
        self.assertEqual(self.start(self.me, request).conversation.pk, c.pk)

    def test_a_draft_a_stranger_and_a_wrong_target_are_not_there(self):
        draft = self.draft(self.me)
        self.assertEqual(self.code(lambda: self.start(self.me, draft)), "not_found")
        request = self.submitted(self.me)
        self.assertEqual(self.code(lambda: self.start(self.customer(), request)), "not_found")
        self.assertEqual(self.code(lambda: services.start(self.me, {"kind": "custom", "request": request.pk, "shop": "x", "body": "a"}, key())), "not_allowed")
        self.assertEqual(self.code(lambda: services.start(self.me, {"kind": "custom", "request": request.pk, "product": 1, "body": "a"}, key())), "not_allowed")

    def test_it_needs_publishing_eligibility_while_the_request_is_open(self):
        request = self.submitted(self.me)
        ref = self.start(self.me, request).conversation.ref
        self.update_shop(restricted_at=timezone.now(), restriction_reason="x")
        for user in (self.me, self.owner):
            self.assertEqual(self.code(lambda u=user: self.say(u, ref)), "read_only:not_eligible")
        self.update_shop(restricted_at=None, restriction_reason="", availability="closed")  # closed shops stay messageable
        self.assertEqual(self.say(self.me, ref).message.seq, 2)

    def test_it_is_read_only_once_the_request_is_over(self):
        request = self.submitted(self.me)
        ref = self.start(self.me, request).conversation.ref
        custom.withdraw(self.me, request.pk)
        for user in (self.me, self.owner):
            self.assertEqual(self.code(lambda u=user: self.say(u, ref)), "read_only:context_closed")

    def test_after_conversion_it_continues_until_the_order_is_over(self):
        buyer = self.customer()
        request, order = self.custom_order(buyer)
        # no conversation yet: starting from the custom order resolves to the request's, never a general one
        sent = services.start(buyer, {"kind": "shop", "order": order.pk, "body": "Any news?"}, key())
        self.assertEqual((sent.conversation.kind, sent.conversation.request_id), ("custom", request.pk))
        self.assertEqual(Conversation.objects.filter(kind="shop").count(), 0)
        self.assertEqual(services.start(self.owner, {"kind": "shop", "order": order.pk, "body": "Soon"}, key()).conversation.pk, sent.conversation.pk)
        # a restricted shop may still finish it: converted conversations ask only for role, profile and account
        self.update_shop(restricted_at=timezone.now(), restriction_reason="x")
        ref = sent.conversation.ref
        self.assertEqual(self.say(self.owner, ref, "Done").message.seq, 3)
        checkout.cancel_pending(buyer, order.pk) if Order.objects.get(pk=order.pk).status == "pending" else fulfillment.act(self.owner, order.pk, "cancel", "x")
        self.assertEqual(self.code(lambda: self.say(buyer, ref)), "read_only:context_closed")

    def test_custom_and_general_conversations_share_no_identifier(self):
        buyer = self.customer()
        request = self.submitted(buyer)
        general = self.shop_start(buyer).conversation
        custom_thread = self.start(buyer, request).conversation
        exposed = lambda c, side: {  # noqa: E731 - what a shop-side screen would be given
            **services.state(c, side), "ref": c.ref, "kind": c.kind,
        }  # fmt: skip
        a, b = exposed(general, "shop"), exposed(custom_thread, "shop")
        self.assertNotEqual(a["ref"], b["ref"])
        for value in (buyer.pk, buyer.email, buyer.full_name, buyer.phone_number):
            self.assertNotIn(str(value), (a["ref"], b["ref"]))
        self.assertNotIn("customer", {*a, *b})

    def test_a_custom_conversation_may_reference_only_its_own_order(self):
        buyer = self.customer()
        request, order = self.custom_order(buyer)
        ref = services.start(buyer, {"kind": "custom", "request": request.pk, "body": "Hi"}, key()).conversation.ref
        self.assertEqual(self.say(buyer, ref, "About it", order=order.pk).message.order_id, order.pk)
        self.assertEqual(self.code(lambda: self.say(buyer, ref, order=self.order(buyer).pk)), "invalid_reference")
        self.assertEqual(self.code(lambda: self.say(buyer, ref, product=self.product.pk)), "not_allowed")


class IdempotencyTests(ServiceCase):
    def test_replaying_a_message_writes_nothing(self):
        k = key()
        first = services.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "Hello"}, k)
        counts = (Conversation.objects.count(), Message.objects.count(), Notification.objects.count())
        again = services.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "Hello"}, k)
        self.assertEqual((again.replayed, again.message.pk, again.conversation.pk), (True, first.message.pk, first.conversation.pk))
        self.assertEqual((Conversation.objects.count(), Message.objects.count(), Notification.objects.count()), counts)
        sent = services.send(self.me, first.conversation.ref, {"body": "More"}, (k2 := key()))
        again = services.send(self.me, first.conversation.ref, {"body": "More"}, k2)
        self.assertEqual((again.replayed, again.message.pk, again.prev_seq), (True, sent.message.pk, 1))

    def test_the_same_text_after_normalising_is_the_same_submission(self):
        k = key()
        a = services.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "Hello"}, k)
        b = services.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "  Hello \n\n\n\n"}, k)
        self.assertEqual((b.replayed, b.message.pk), (True, a.message.pk))

    def test_a_key_with_anything_else_is_a_conflict(self):
        k = key()
        first = services.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "Hello"}, k)
        other = self.make_product()
        for data in ({"kind": "shop", "shop": self.shop.slug, "body": "Different"},
                     {"kind": "shop", "shop": self.shop.slug, "body": "Hello", "product": other.pk},
                     {"kind": "shop", "shop": "elsewhere", "body": "Hello"}):  # fmt: skip
            self.assertEqual(self.code(lambda d=data: services.start(self.me, d, k)), "idempotency_conflict")
        ref = first.conversation.ref
        self.assertEqual(self.code(lambda: services.send(self.me, ref, {"body": "Hello"}, k)), "idempotency_conflict")  # another operation
        sent = services.send(self.me, ref, {"body": "One"}, (k2 := key()))
        for extra in ({"body": "Two"}, {"body": "One", "product": other.pk}, {"body": "One", "order": 5}):
            self.assertEqual(self.code(lambda e=extra: services.send(self.me, ref, e, k2)), "idempotency_conflict")
        self.assertEqual(Message.objects.filter(conversation=first.conversation).count(), 2)
        self.assertEqual(sent.message.seq, 2)

    def test_a_key_cannot_be_reused_for_another_conversation(self):
        k = key()
        owner, profile = self.other_shop()
        services.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "Hello"}, k)
        self.assertEqual(self.code(lambda: services.start(self.me, {"kind": "shop", "shop": profile.slug, "body": "Hello"}, k)), "idempotency_conflict")
        self.assertEqual(Conversation.objects.count(), 1)

    def test_keys_belong_to_their_sender(self):
        k = key()
        ref = self.talk()
        services.send(self.me, ref, {"body": "Mine"}, k)
        self.assertEqual(services.send(self.owner, ref, {"body": "Theirs"}, k).message.sender_id, self.owner.pk)  # no clash

    def test_a_replay_needs_read_access_not_write_access(self):
        k = key()
        first = services.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "Hello"}, k)
        services.close(self.owner, first.conversation.ref)
        self.update_shop(restricted_at=timezone.now(), restriction_reason="x")
        again = services.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "Hello"}, k)  # shop hidden, thread closed
        self.assertEqual((again.replayed, again.message.pk), (True, first.message.pk))
        self.assertEqual(self.code(lambda: self.say(self.me, first.conversation.ref)), "conversation_closed")  # a new key is refused

    def test_a_replay_never_bypasses_read_access(self):
        k = key()
        ref = self.talk()
        services.send(self.owner, ref, {"body": "Shop reply"}, k)
        self.update_owner(is_artisan=False)
        self.refresh()
        self.assertEqual(self.code(lambda: services.send(self.owner, ref, {"body": "Shop reply"}, k)), "not_found")
        self.assertIsNone(services.lookup_submission(self.owner, k))
        stranger_replay = lambda: services.send(self.customer(), ref, {"body": "Shop reply"}, k)  # noqa: E731
        self.assertEqual(self.code(stranger_replay), "not_found")

    def test_lookup_finds_only_the_senders_own_submission(self):
        k = key()
        first = services.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "Hello"}, k)
        found = services.lookup_submission(self.me, k)
        self.assertEqual(found.pk, first.message.pk)
        for user in (self.owner, self.customer()):
            self.assertIsNone(services.lookup_submission(user, k))
        self.assertIsNone(services.lookup_submission(self.me, key()))
        self.assertIsNone(services.lookup_submission(self.me, None))
        self.assertEqual(Message.objects.count(), 1)  # a lookup creates nothing

    def test_the_first_message_retried_before_the_conversation_is_known(self):
        k = key()
        data = {"kind": "shop", "shop": self.shop.slug, "body": "Hello"}
        ids = {services.start(self.me, data, k).conversation.pk for _ in range(3)}
        self.assertEqual((len(ids), Message.objects.count(), Conversation.objects.count()), (1, 1, 1))

    def test_a_failed_send_with_a_key_can_be_sent_again_with_the_same_key(self):
        ref = self.talk()
        k = key()
        services.close(self.owner, ref)
        self.assertEqual(self.code(lambda: services.send(self.me, ref, {"body": "x"}, k)), "conversation_closed")
        services.reopen(self.owner, ref)
        self.assertEqual(services.send(self.me, ref, {"body": "x"}, k).message.seq, 2)


class SequenceAndUnreadTests(ServiceCase):
    def test_sequences_are_gapless_and_a_send_never_moves_the_senders_marker(self):
        ref = self.talk()
        seqs = [self.say(self.me, ref).message.seq for _ in range(3)] + [self.say(self.owner, ref).message.seq]
        self.assertEqual(seqs, [2, 3, 4, 5])
        c = Conversation.objects.get(ref=ref)
        self.assertEqual((c.last_seq, c.last_customer_seq, c.last_shop_seq, c.customer_read_seq, c.shop_read_seq), (5, 4, 5, 0, 0))

    def test_an_incoming_message_stays_unread_until_acknowledged_even_after_sending(self):
        ref = self.talk()
        self.say(self.owner, ref, "Reply")  # seq 2, unread for the Customer
        sent = self.say(self.me, ref, "Another")  # sending is not reading
        self.assertEqual(sent.prev_seq, 2)
        state = services.conversation_state(self.me, ref)
        self.assertEqual((state["unread"], state["read_seq"], state["first_unread_seq"]), (True, 0, 2))
        self.assertEqual(services.acknowledge(self.me, ref, 1)["unread"], True)
        done = services.acknowledge(self.me, ref, 3)
        self.assertEqual((done["unread"], done["read_seq"], done["first_unread_seq"]), (False, 3, None))

    def test_acknowledgement_validation(self):
        ref = self.talk()
        for bad in (0, -1, 2, 99, True, "1", None, 1.0):
            self.assertEqual(self.code(lambda b=bad: services.acknowledge(self.me, ref, b)), "invalid_cursor")
        self.assertEqual(services.acknowledge(self.me, ref, 1)["read_seq"], 1)
        self.assertEqual(self.code(lambda: services.acknowledge(self.me, "no-such-reference", 1)), "not_found")

    def test_a_marker_never_moves_backwards_and_belongs_to_the_actors_side(self):
        ref = self.talk()
        self.say(self.owner, ref)
        self.say(self.owner, ref)
        services.acknowledge(self.me, ref, 3)
        self.assertEqual(services.acknowledge(self.me, ref, 1)["read_seq"], 3)  # a smaller number changes nothing
        c = Conversation.objects.get(ref=ref)
        self.assertEqual((c.customer_read_seq, c.shop_read_seq), (3, 0))
        services.acknowledge(self.owner, ref, 1)
        c.refresh_from_db()
        self.assertEqual((c.customer_read_seq, c.shop_read_seq), (3, 1))

    def test_the_badge_counts_conversations_not_messages(self):
        owner, profile = self.other_shop()
        ref = self.talk()
        other = services.start(self.me, {"kind": "shop", "shop": profile.slug, "body": "Hi"}, key()).conversation.ref
        for _ in range(3):
            self.say(self.owner, ref)
        self.assertEqual((access.unread_count(self.me, "customer"), access.unread_count(self.owner, "shop")), (1, 1))
        self.say(owner, other)
        self.assertEqual(access.unread_count(self.me, "customer"), 2)
        services.acknowledge(self.me, ref, 4)
        self.assertEqual(access.unread_count(self.me, "customer"), 1)

    def test_unread_state_survives_losing_and_regaining_access(self):
        ref = self.talk()
        self.assertEqual(access.unread_count(self.owner, "shop"), 1)
        self.update_owner(is_artisan=False)
        self.refresh()
        self.assertEqual(access.unread_count(self.owner, "shop"), 0)  # not counted while inaccessible
        self.update_owner(is_artisan=True)
        self.refresh()
        self.assertEqual(access.unread_count(self.owner, "shop"), 1)
        self.assertEqual(services.conversation_state(self.owner, ref)["first_unread_seq"], 1)


class LimitTests(ServiceCase):
    def test_the_daily_limit_is_per_sender_and_rolls(self):
        ref = self.talk()
        with mock.patch.object(services, "DAILY_MESSAGES", 3):
            self.say(self.me, ref)
            self.say(self.me, ref)  # the third of the day, with the first
            self.assertEqual(self.code(lambda: self.say(self.me, ref)), "message_limit")
            self.assertEqual(self.say(self.owner, ref).message.seq, 4)  # the other side has its own
            with mock.patch.object(services.timezone, "now", return_value=timezone.now() + timedelta(hours=24, seconds=1)):
                self.assertEqual(self.say(self.me, ref).message.seq, 5)  # the first two have left the window

    def test_ten_unanswered_messages_stop_a_side_and_an_answer_resets_it(self):
        ref = self.talk()
        for _ in range(9):
            self.say(self.me, ref)
        self.assertEqual(self.code(lambda: self.say(self.me, ref)), "awaiting_reply")
        self.assertEqual(self.say(self.owner, ref).message.seq, 11)  # the other side is not limited
        self.assertEqual(self.say(self.me, ref).message.seq, 12)

    def test_an_active_order_message_bypasses_the_unanswered_limit_but_not_the_daily_one(self):
        ref = self.talk()
        order = self.order(self.me)
        for _ in range(9):
            self.say(self.me, ref)
        self.assertEqual(self.code(lambda: self.say(self.me, ref)), "awaiting_reply")
        self.assertEqual(self.say(self.me, ref, "Order?", order=order.pk).message.seq, 11)
        with mock.patch.object(services, "DAILY_MESSAGES", 11):
            self.assertEqual(self.code(lambda: self.say(self.me, ref, "Again", order=order.pk)), "message_limit")

    def test_the_creation_cap_counts_only_conversations_started_by_slug_in_a_rolling_day(self):
        owners = [self.other_shop_n(i) for i in range(3)]
        with mock.patch.object(services, "DAILY_CREATIONS", 2):
            for profile in owners[:2]:
                services.start(self.me, {"kind": "shop", "shop": profile.slug, "body": "Hi"}, key())
            self.assertEqual(self.code(lambda: services.start(self.me, {"kind": "shop", "shop": owners[2].slug, "body": "Hi"}, key())), "conversation_limit")
            order = self.order(self.me)  # a conversation from an order is exempt
            self.assertEqual(services.start(self.me, {"kind": "shop", "order": order.pk, "body": "Hi"}, key()).conversation.origin, "order")
            with mock.patch.object(services.timezone, "now", return_value=timezone.now() + timedelta(hours=25)):
                self.assertEqual(services.start(self.me, {"kind": "shop", "shop": owners[2].slug, "body": "Hi"}, key()).message.seq, 1)
            self.assertEqual(services.start(self.me, {"kind": "shop", "shop": owners[0].slug, "body": "Again"}, key()).message.seq, 2)  # an existing one

    def other_shop_n(self, i):
        from artisans.models import Application, ApprovedSpecialty

        owner = account("artisan")
        app = Application.objects.create(user=owner, status="approved", business_name=f"S{i}", slug=f"s{i}")
        profile = BusinessProfile.objects.create(
            user=owner, application=app, slug=f"s{i}", business_name=f"S{i}", description="d", operates_from="home", city="E", district="D",
            public_phone="07501234569", public_phone_consent_version="v", public_phone_consent_at=timezone.now(), approved_at=timezone.now(),
        )  # fmt: skip
        ApprovedSpecialty.objects.create(profile=profile, subcategory=self.sub, approved_by=self.boss, source="application")
        return profile

    def test_there_is_no_lifetime_cap(self):
        ref = self.talk()
        for i in range(30):
            self.say(self.owner if i % 2 else self.me, ref)  # answered each time: well over the unanswered limit in total
        self.assertEqual(Conversation.objects.get(ref=ref).last_seq, 31)


class QueryCountTests(ServiceCase):
    """No query per row: the cost of a send, a state read and the badge does not grow with the conversation or the
    number of conversations."""

    def count(self, work):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as captured:
            work()
        return len(captured)

    def test_a_send_costs_the_same_in_a_long_conversation(self):
        ref = self.talk()
        self.say(self.owner, ref)  # the first message to a side also makes its notice: one more insert, once
        small = self.count(lambda: self.say(self.owner, ref))
        for i in range(30):
            self.say(self.me if i % 2 else self.owner, ref)
        self.assertEqual(self.count(lambda: self.say(self.owner, ref)), small)

    def test_the_state_and_the_badge_do_not_grow_with_the_conversations(self):
        ref = self.talk()
        one_state = self.count(lambda: services.conversation_state(self.me, ref))
        one_badge = self.count(lambda: access.unread_count(self.owner, "shop"))
        for _ in range(4):
            customer = self.customer()
            self.say(self.owner, self.shop_start(customer).conversation.ref)
            self.say(customer, self.shop_start(customer).conversation.ref)
        self.assertEqual(self.count(lambda: services.conversation_state(self.me, ref)), one_state)
        self.assertEqual((one_badge, self.count(lambda: access.unread_count(self.owner, "shop"))), (1, 1))
        self.assertEqual(access.unread_count(self.owner, "shop"), 5)


class FinalVerificationTests(ServiceCase):
    def test_a_replay_and_a_lookup_judge_access_from_the_account_as_it_is_now(self):
        k = key()
        ref = self.talk()
        services.send(self.owner, ref, {"body": "Shop reply"}, k)
        stale = User.objects.get(pk=self.owner.pk)  # authenticated while the role was still held
        self.update_owner(is_artisan=False)
        self.assertTrue(stale.is_artisan)  # the object in hand has not noticed
        self.assertEqual(self.code(lambda: services.send(stale, ref, {"body": "Shop reply"}, k)), "not_found")
        self.assertIsNone(services.lookup_submission(stale, k))
        self.update_owner(is_artisan=True)  # the shop side is usable again, for the Customer's half of the check
        buyer_key = key()
        services.send(self.me, ref, {"body": "Customer reply"}, buyer_key)
        stale_buyer = User.objects.get(pk=self.me.pk)
        User.objects.filter(pk=self.me.pk).update(is_active=False)
        self.assertEqual(self.code(lambda: services.send(stale_buyer, ref, {"body": "Customer reply"}, buyer_key)), "not_found")
        self.assertIsNone(services.lookup_submission(stale_buyer, buyer_key))

    def test_a_finished_order_reference_is_not_exempt_from_the_unanswered_limit(self):
        ref = self.talk()
        active, finished = self.order(self.me), self.order(self.me)
        checkout.cancel_pending(self.me, finished.pk)
        for _ in range(9):
            self.say(self.me, ref)  # ten unanswered in all, with the first
        self.assertEqual(self.code(lambda: self.say(self.me, ref, order=finished.pk)), "awaiting_reply")
        self.assertEqual(self.say(self.me, ref, order=active.pk).message.seq, 11)

    def test_a_finished_order_reference_with_a_restricted_shop_is_read_only_for_both_sides(self):
        ref = self.talk()
        finished = self.order(self.me)
        checkout.cancel_pending(self.me, finished.pk)
        self.update_shop(restricted_at=timezone.now(), restriction_reason="x")
        for user in (self.me, self.owner):
            self.assertEqual(self.code(lambda u=user: self.say(u, ref, order=finished.pk)), "read_only:shop_not_public")
        self.assertEqual(Message.objects.filter(conversation__ref=ref).count(), 1)
