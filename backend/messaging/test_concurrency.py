"""Simultaneous transactions on separate PostgreSQL connections, deterministic: a transaction is held at a point
inside its locks (`Pause`), the competing real service is started, and the test waits until PostgreSQL itself
reports it blocked (`pg_stat_activity.wait_event_type = 'Lock'`) before it lets go. No sleeps decide anything.

These are the evidence for the lock sequences in `locking.py`: every scenario runs in each arrival order and must
finish with no deadlock, no lost update and the outcome the approved rules give."""

import itertools
import threading
import time
from datetime import timedelta
from unittest import mock

from django.db import OperationalError, connection, transaction
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.exceptions import APIException

from accounts import services as accounts
from accounts.models import AuditLog, User
from artisans import products
from artisans import services as artisan_services
from artisans.models import ApprovedSpecialty, BusinessProfile, Notification
from artisans.notices import MESSAGE_KINDS
from catalog import services as catalog
from catalog.models import Category, Subcategory
from customorders import services as custom
from customorders.models import CustomRequest
from customorders.test_concurrency import PICKUP
from orders import checkout, fulfillment
from orders.models import Order
from orders.services import Conflict

from . import locking, services
from .helpers import World, key
from .models import Conversation, Message

WAIT = 20


class Pause:
    """Holds the first call of `module.name` (inside whatever transaction made it) until released."""

    def __init__(self, module, name, after=False):
        self.module, self.name, self.after = module, name, after
        self.reached, self.release = threading.Event(), threading.Event()
        self._first = threading.Lock()
        self._used = False

    def __enter__(self):
        original = getattr(self.module, self.name)

        def held(*args, **kwargs):
            with self._first:
                mine = not self._used
                self._used = True
            if mine and not self.after:
                self.reached.set()
                self.release.wait(WAIT)
            result = original(*args, **kwargs)
            if mine and self.after:  # the function has taken its locks and returned: hold them
                self.reached.set()
                self.release.wait(WAIT)
            return result

        self._patch = mock.patch.object(self.module, self.name, held)
        self._patch.start()
        return self

    def __exit__(self, *exc):
        self.release.set()
        self._patch.stop()


class RaceCase(World, TransactionTestCase):
    def setUp(self):
        self.build()
        self.me = self.customer()
        self.boss_user = User.objects.get(pk=self.boss.pk)

    # -- orchestration
    def spawn(self, work):
        out = {}

        def run():
            try:
                out["value"] = work()
            except BaseException as error:  # noqa: BLE001 - reported to the test
                out["error"] = error
            finally:
                connection.close()

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        return thread, out

    def blocked(self, n):
        """Waits until PostgreSQL reports at least `n` backends waiting for a lock."""
        end = time.time() + WAIT
        while time.time() < end:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock' AND pid <> pg_backend_pid()"
                )
                if cursor.fetchone()[0] >= n:
                    return
            time.sleep(0.01)
        self.fail(f"expected {n} blocked backends")

    def reached(self, pause):
        self.assertTrue(pause.reached.wait(WAIT), "the held transaction was never reached")

    def finish(self, *spawned):
        outs = []
        for thread, out in spawned:
            thread.join(WAIT)
            self.assertFalse(thread.is_alive(), "a transaction never finished: a lock wait that does not end")
            error = out.get("error")
            self.assertFalse(isinstance(error, OperationalError), f"PostgreSQL aborted a transaction: {error!r}")
            outs.append(out)
        return outs

    def value(self, out):
        if "error" in out:
            raise out["error"]
        return out["value"]

    def code(self, out):
        error = out["error"]
        if isinstance(error, services.ReadOnly):
            return f"read_only:{error.reason}"
        codes = error.get_codes()
        return list(codes.values())[0][0] if isinstance(codes, dict) else codes

    def converse(self, customer=None):
        customer = customer or self.me
        return services.start(customer, {"kind": "shop", "shop": self.shop.slug, "body": "Hello"}, key()).conversation

    def reset_shop(self):
        BusinessProfile.objects.filter(pk=self.shop.pk).update(restricted_at=None, restriction_reason="")
        User.objects.filter(pk=self.owner.pk).update(is_active=True, suspended_at=None, is_artisan=True)
        Category.objects.filter(pk=self.sub.category_id).update(is_active=True)


class OrderSendTests(RaceCase):
    def test_an_order_referenced_send_against_a_confirmation_and_an_account_change(self):
        for first in ("confirm", "suspend"):
            self.reset_shop()
            me = self.customer()
            ref = self.converse(me).ref
            order = self.order(me)
            confirm = lambda: fulfillment.act(self.owner, order.pk, "confirm")  # noqa: E731
            suspend = lambda: accounts.change_account(self.boss_user, self.owner.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "suspended"})  # noqa: E731
            with Pause(services, "_judge") as held:
                sender = self.spawn(lambda: services.send(me, ref, {"body": "Where is it?", "order": order.pk}, key()))
                self.reached(held)  # the send holds order S, users S and shop S
                others = []
                for n, job in enumerate([confirm, suspend] if first == "confirm" else [suspend, confirm], 1):
                    others.append(self.spawn(job))
                    self.blocked(n)
                held.release.set()
            outs = self.finish(sender, *others)
            self.assertEqual(self.value(outs[0]).message.seq, 2)  # the send was first: it committed
            self.assertEqual(Message.objects.filter(conversation__ref=ref, order=order).count(), 1)

    def test_a_send_and_a_termination_in_both_lock_orders(self):
        self.reset_shop()
        me = self.customer()
        ref = self.converse(me).ref
        order = self.order(me)
        BusinessProfile.objects.filter(pk=self.shop.pk).update(restricted_at=self.shop.approved_at, restriction_reason="x")
        # messaging first: the order is active under its lock, the message is written, the cancellation waits and then runs
        with Pause(services, "_judge") as held:
            sender = self.spawn(lambda: services.send(me, ref, {"body": "Is it ready?", "order": order.pk}, key()))
            self.reached(held)
            cancel = self.spawn(lambda: checkout.cancel_pending(me, order.pk))
            self.blocked(1)
            held.release.set()
        outs = self.finish(sender, cancel)
        self.assertEqual(self.value(outs[0]).message.seq, 2)
        self.assertEqual(Order.objects.get(pk=order.pk).status, "cancelled")
        # the termination first: the send waits for it, then sees a finished order and a shop that is not public
        BusinessProfile.objects.filter(pk=self.shop.pk).update(restricted_at=None, restriction_reason="")
        other = self.order(me)
        BusinessProfile.objects.filter(pk=self.shop.pk).update(restricted_at=self.shop.approved_at, restriction_reason="x")
        with Pause(checkout, "record_event") as held:
            cancel = self.spawn(lambda: checkout.cancel_pending(me, other.pk))
            self.reached(held)  # the cancellation holds the order exclusively
            sender = self.spawn(lambda: services.send(me, ref, {"body": "Still there?", "order": other.pk}, key()))
            self.blocked(1)
            held.release.set()
        outs = self.finish(cancel, sender)
        self.assertEqual(Order.objects.get(pk=other.pk).status, "cancelled")
        self.assertEqual(self.code(outs[1]), "read_only:shop_not_public")
        self.assertEqual(Message.objects.filter(conversation__ref=ref).count(), 2)

    def test_the_deferred_foreign_key_check_at_commit_does_not_wait_behind_a_queued_writer(self):
        ref = self.converse().ref
        order = self.order(self.me)
        with Pause(services, "_notify") as held:  # after the message row exists, before the commit
            sender = self.spawn(lambda: services.send(self.me, ref, {"body": "Hi", "order": order.pk}, key()))
            self.reached(held)
            confirm = self.spawn(lambda: fulfillment.act(self.owner, order.pk, "confirm"))
            self.blocked(1)  # an exclusive request on the order now queues behind the sender's share
            held.release.set()
        outs = self.finish(sender, confirm)  # the sender's commit-time foreign-key check must not deadlock with it
        self.assertEqual(self.value(outs[0]).message.order_id, order.pk)
        self.assertEqual(Order.objects.get(pk=order.pk).status, "confirmed")


class ProductSendTests(RaceCase):
    def test_a_product_referenced_send_against_checkout_and_a_product_change(self):
        for first in ("place", "hide"):
            other_product = self.make_product()
            me, buyer = self.customer(), self.customer()
            ref = self.converse(me).ref
            from orders import services as cart

            cart.add_item(buyer, self.product.pk, 1)
            body = {"fulfillment": "pickup", "address": None, "payment_method": "cod", "delivery_fee_iqd": 0, "total_iqd": 100,
                    "items": [{"product": self.product.pk, "quantity": 1, "unit_price_iqd": 100}]}  # fmt: skip
            place = lambda: checkout.place(buyer, key(), body)  # noqa: E731
            hide = lambda: products.hide(self.owner, other_product.pk)  # noqa: E731
            with Pause(services, "_judge") as held:
                sender = self.spawn(lambda: services.send(me, ref, {"body": "Blue?", "product": self.product.pk}, key()))
                self.reached(held)  # shop S, product S, category S, subcategory S
                others = []
                for n, job in enumerate([place, hide] if first == "place" else [hide, place], 1):
                    others.append(self.spawn(job))
                    self.blocked(n)  # both need the shop exclusively
                held.release.set()
            outs = self.finish(sender, *others)
            self.assertEqual(self.value(outs[0]).message.product_id, self.product.pk)

    def test_a_product_hidden_first_is_refused(self):
        ref = self.converse().ref
        with Pause(products, "_locked", after=True) as held:  # the product change holds the shop and the product
            hiding = self.spawn(lambda: products.hide(self.owner, self.product.pk))
            self.reached(held)
            sender = self.spawn(lambda: services.send(self.me, ref, {"body": "Blue?", "product": self.product.pk}, key()))
            self.blocked(1)
            held.release.set()
        outs = self.finish(hiding, sender)
        self.assertEqual(self.code(outs[1]), "invalid_reference")
        self.assertEqual(Message.objects.filter(conversation__ref=ref).count(), 1)


class CustomSendTests(RaceCase):
    def test_a_custom_send_against_quotation_acceptance_and_a_deadline(self):
        for first in ("accept", "lapse"):
            me = self.customer()
            request, quote = self.quoted(me)
            ref = services.start(me, {"kind": "custom", "request": request.pk, "body": "Size?"}, key()).conversation.ref
            accept = lambda: custom.accept_quote(me, request.pk, quote.pk, PICKUP)  # noqa: E731
            lapse = lambda: custom.lapse(request.pk)  # noqa: E731
            with Pause(services, "_judge") as held:
                sender = self.spawn(lambda: services.send(me, ref, {"body": "Ten centimetres"}, key()))
                self.reached(held)  # users, shop, category, subcategory, request: all shared
                others = []
                for n, job in enumerate([accept, lapse] if first == "accept" else [lapse, accept], 1):
                    others.append(self.spawn(job))
                    self.blocked(n)
                held.release.set()
            outs = self.finish(sender, *others)
            self.assertEqual(self.value(outs[0]).message.seq, 2)
            self.assertEqual(CustomRequest.objects.get(pk=request.pk).status, "ordered")

    def test_a_request_that_becomes_an_order_between_the_look_and_the_locks_is_planned_again(self):
        me = self.customer()
        request, quote = self.quoted(me)
        ref = services.start(me, {"kind": "custom", "request": request.pk, "body": "Hi"}, key()).conversation.ref
        real, calls = services._plan_send, []

        def stale_first(user, conversation_ref, data):
            plan = real(user, conversation_ref, data)  # the request is still open: S-C
            if not calls:
                calls.append(plan.sequence)
                custom.accept_quote(me, request.pk, quote.pk, PICKUP)  # it converts before the locks are taken
            else:
                calls.append(plan.sequence)
            return plan

        with mock.patch.object(services, "_plan_send", stale_first):
            sent = services.send(me, ref, {"body": "Still there?"}, key())
        self.assertEqual(calls, ["C", "O"])  # planned on S-C, found stale under the locks, planned again on S-O
        order = Order.objects.get(idempotency_key__startswith="custom:")
        self.assertEqual((sent.message.seq, sent.message.order_id), (2, order.pk))

    def test_a_plan_that_is_stale_twice_is_try_again(self):
        me = self.customer()
        request, quote = self.quoted(me)
        ref = services.start(me, {"kind": "custom", "request": request.pk, "body": "Hi"}, key()).conversation.ref
        custom.accept_quote(me, request.pk, quote.pk, PICKUP)
        real = services._plan_send

        def always_open(user, conversation_ref, data):
            plan = real(user, conversation_ref, data)
            plan.sequence = "C"
            return plan

        with mock.patch.object(services, "_plan_send", always_open):
            with self.assertRaises(Conflict) as caught:
                services.send(me, ref, {"body": "x"}, key())
        self.assertEqual(caught.exception.get_codes(), "try_again")
        self.assertEqual(Message.objects.filter(conversation__ref=ref).count(), 1)


class GeneralSendTests(RaceCase):
    def test_a_general_send_against_a_category_change_and_a_selling_restriction(self):
        for first in ("catalog", "restrict"):
            self.reset_shop()
            me = self.customer()
            ref = self.converse(me).ref
            change = lambda: catalog.update(self.boss_user, Category, self.sub.category_id, {"is_active": False})  # noqa: E731
            restrict = lambda: artisan_services.set_restriction(self.boss_user, self.shop.pk, "x")  # noqa: E731
            with Pause(services, "_judge") as held:
                sender = self.spawn(lambda: services.send(me, ref, {"body": "Hello again"}, key()))
                self.reached(held)
                others = []
                for n, job in enumerate([change, restrict] if first == "catalog" else [restrict, change], 1):
                    others.append(self.spawn(job))
                    self.blocked(n)
                held.release.set()
            outs = self.finish(sender, *others)
            self.assertEqual(self.value(outs[0]).message.seq, 2)  # the send was first
            for out in outs[1:]:
                self.assertNotIn("error", out, out)
            with self.assertRaises(services.ReadOnly):
                services.send(me, ref, {"body": "Too late"}, key())  # both changes committed before this one

    def test_a_catalog_change_or_restriction_that_commits_first_refuses_the_send(self):
        for name, change in (
            ("catalog", lambda: catalog.update(self.boss_user, Category, self.sub.category_id, {"is_active": False})),
            ("restrict", lambda: artisan_services.set_restriction(self.boss_user, self.shop.pk, "x")),
        ):  # fmt: skip
            self.reset_shop()
            me = self.customer()
            ref = self.converse(me).ref
            target = catalog if name == "catalog" else artisan_services
            hook = "_audit"
            with Pause(target, hook) as held:  # inside the change's own transaction, after its row lock
                writer = self.spawn(change)
                self.reached(held)
                sender = self.spawn(lambda: services.send(me, ref, {"body": "Hello again"}, key()))
                self.blocked(1)
                held.release.set()
            outs = self.finish(writer, sender)
            self.assertEqual(self.code(outs[1]), "read_only:shop_not_public", name)
            self.assertEqual(Message.objects.filter(conversation__ref=ref).count(), 1)


class AccessLossTests(RaceCase):
    """R-2: a participant who lost access between authentication and the locks changes nothing, not even once."""

    def test_close_reopen_and_acknowledge_after_access_is_lost(self):
        for who in ("customer", "shop"):
            for action in ("close", "reopen", "acknowledge"):
                self.reset_shop()
                buyer = self.customer()
                c = self.converse(buyer)
                services.send(self.owner, c.ref, {"body": "Reply"}, key())  # seq 2: unread for the Customer
                actor = buyer if who == "customer" else self.owner
                if action == "reopen":
                    services.close(actor, c.ref)  # a flag to clear
                held, release = threading.Event(), threading.Event()
                target = buyer if who == "customer" else self.owner

                def lose():  # commits the loss of access while holding the account
                    with transaction.atomic():
                        User.objects.select_for_update().get(pk=target.pk)
                        User.objects.filter(pk=target.pk).update(**({"is_active": False} if who == "customer" else {"is_artisan": False}))
                        held.set()
                        release.wait(WAIT)

                holder = self.spawn(lose)
                self.assertTrue(held.wait(WAIT))
                call = {
                    "close": lambda: services.close(actor, c.ref),
                    "reopen": lambda: services.reopen(actor, c.ref),
                    "acknowledge": lambda: services.acknowledge(actor, c.ref, 2 if who == "customer" else 1),
                }[action]
                racing = self.spawn(call)
                self.blocked(1)  # the account is locked by the change that removes the access
                release.set()
                outs = self.finish(holder, racing)
                self.assertEqual(self.code(outs[1]), "not_found", (who, action))
                c.refresh_from_db()
                mine = "customer" if who == "customer" else "shop"
                self.assertEqual(bool(getattr(c, f"{mine}_closed_at")), action == "reopen", (who, action))  # nothing changed
                self.assertEqual((c.customer_read_seq, c.shop_read_seq), (0, 0), (who, action))


class SequenceTests(RaceCase):
    def test_a_send_and_an_acknowledgement_in_both_orders(self):
        c = self.converse()  # seq 1 by the Customer
        for _ in range(7):
            services.send(self.owner, c.ref, {"body": "Reply"}, key())  # seq 2..8: all unread for the Customer
        notice = Notification.objects.get(user=self.me, kind__in=MESSAGE_KINDS)
        # (1) the shop's seq 9 is first: acknowledging through 8 is not caught up, so the notice stays unread
        with Pause(services, "_notify") as held:
            sender = self.spawn(lambda: services.send(self.owner, c.ref, {"body": "Nine"}, key()))
            self.reached(held)
            ack = self.spawn(lambda: services.acknowledge(self.me, c.ref, 8))
            self.blocked(1)
            held.release.set()
        outs = self.finish(sender, ack)
        self.assertEqual((self.value(outs[0]).message.seq, self.value(outs[1])["read_seq"], self.value(outs[1])["unread"]), (9, 8, True))
        notice.refresh_from_db()
        self.assertIsNone(notice.read_at)
        # (2) the acknowledgement through 9 first: caught up, the notice is read; then seq 10 makes a new notice
        with Pause(services, "state") as held:
            ack = self.spawn(lambda: services.acknowledge(self.me, c.ref, 9))
            self.reached(held)
            sender = self.spawn(lambda: services.send(self.owner, c.ref, {"body": "Ten"}, key()))
            self.blocked(1)
            held.release.set()
        outs = self.finish(ack, sender)
        self.assertEqual(self.value(outs[1]).message.seq, 10)
        notice.refresh_from_db()
        self.assertIsNotNone(notice.read_at)
        rows = list(Notification.objects.filter(user=self.me, kind__in=MESSAGE_KINDS).order_by("id"))
        self.assertEqual([r.read_at is None for r in rows], [False, True])
        self.assertEqual(Conversation.objects.get(pk=c.pk).customer_read_seq, 9)

    def test_sends_closes_reopens_and_acknowledgements_together(self):
        c = self.converse()
        jobs = [lambda i=i: services.send(self.me if i % 2 else self.owner, c.ref, {"body": f"m{i}"}, key()) for i in range(8)]
        jobs += [lambda: services.close(self.owner, c.ref), lambda: services.reopen(self.owner, c.ref), lambda: services.close(self.me, c.ref),
                 lambda: services.reopen(self.me, c.ref), lambda: services.acknowledge(self.owner, c.ref, 1),
                 lambda: services.acknowledge(self.me, c.ref, 1)]  # fmt: skip
        results = self.run_threads(*jobs)
        for r in results:
            if isinstance(r, Exception):
                self.assertIsInstance(r, (Conflict, services.ReadOnly), r)
                self.assertEqual(r.get_codes() in ("conversation_closed", "awaiting_reply", "read_only"), True, r.get_codes())
        c.refresh_from_db()
        seqs = list(Message.objects.filter(conversation=c).order_by("seq").values_list("seq", flat=True))
        self.assertEqual(seqs, list(range(1, len(seqs) + 1)))  # gapless, one per message
        self.assertEqual(c.last_seq, len(seqs))
        self.assertLessEqual(max(c.customer_read_seq, c.shop_read_seq), c.last_seq)

    def test_the_same_conversation_created_at_once_is_one_conversation(self):
        order = self.order(self.me)
        jobs = [lambda: services.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "a"}, key()),
                lambda: services.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "b"}, key()),
                lambda: services.start(self.owner, {"kind": "shop", "order": order.pk, "body": "c"}, key())]  # fmt: skip
        results = self.run_threads(*jobs)
        self.assertEqual(self.failures(results), [], results)
        self.assertEqual(Conversation.objects.count(), 1)
        self.assertEqual(sorted(Message.objects.values_list("seq", flat=True)), [1, 2, 3])

    def test_one_key_sent_at_once_makes_one_message(self):
        k = key()
        data = {"kind": "shop", "shop": self.shop.slug, "body": "Hello"}
        results = self.run_threads(*[lambda: services.start(self.me, data, k) for _ in range(5)])
        self.assertEqual(self.failures(results), [], results)
        self.assertEqual(len({r.message.pk for r in results}), 1)
        self.assertEqual(sorted(r.replayed for r in results), [False, True, True, True, True])
        self.assertEqual((Conversation.objects.count(), Message.objects.count(), Notification.objects.filter(kind__in=MESSAGE_KINDS).count()), (1, 1, 1))

    def test_one_key_used_for_two_conversations_makes_one_and_leaves_no_empty_one(self):
        owner, profile = self.other_shop()
        k = key()
        results = self.run_threads(
            lambda: services.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "Hello"}, k),
            lambda: services.start(self.me, {"kind": "shop", "shop": profile.slug, "body": "Hello"}, k),
        )
        failed = self.failures(results)
        self.assertEqual([f.get_codes() for f in failed], ["idempotency_conflict"], results)
        self.assertEqual((Conversation.objects.count(), Message.objects.count()), (1, 1))

    def test_the_creation_cap_is_exact_under_concurrent_creation(self):
        shops = [self.other_shop()[1] for _ in range(6)]
        with mock.patch.object(services, "DAILY_CREATIONS", 3):
            results = self.run_threads(*[lambda p=p: services.start(self.me, {"kind": "shop", "shop": p.slug, "body": "Hi"}, key()) for p in shops])
        self.assertEqual(Conversation.objects.filter(customer=self.me).count(), 3, results)
        self.assertEqual([f.get_codes() for f in self.failures(results)], ["conversation_limit"] * 3)


class Cause(Exception):
    """What psycopg puts under Django's OperationalError: an exception that carries a SQLSTATE."""

    def __init__(self, sqlstate):
        super().__init__(sqlstate)
        self.sqlstate = sqlstate


class RetryTests(RaceCase):
    """The deadlock backstop: PostgreSQL's own deadlock error is retried once, then answered as try_again."""

    def deadlock(self):
        error = OperationalError("deadlock detected")
        error.__cause__ = Cause("40P01")
        return error

    def test_one_deadlock_is_retried_and_two_are_try_again(self):
        c = self.converse()
        calls = []
        real = services._write

        def once(plan, *args):
            calls.append(1)
            if len(calls) == 1:
                raise self.deadlock()
            return real(plan, *args)

        with mock.patch.object(services, "_write", once):
            self.assertEqual(services.send(self.me, c.ref, {"body": "x"}, key()).message.seq, 2)
        self.assertEqual(len(calls), 2)
        calls.clear()
        with mock.patch.object(services, "_write", side_effect=self.deadlock()) as always:
            with self.assertRaises(Conflict) as caught:
                services.send(self.me, c.ref, {"body": "y"}, key())
        self.assertEqual((caught.exception.get_codes(), always.call_count), ("try_again", 2))
        self.assertEqual(Message.objects.filter(conversation=c).count(), 2)

    def test_other_database_errors_are_not_retried(self):
        c = self.converse()
        boom = OperationalError("connection lost")
        boom.__cause__ = Cause("08006")
        with mock.patch.object(services, "_write", side_effect=boom) as write:
            with self.assertRaises(OperationalError):
                services.send(self.me, c.ref, {"body": "x"}, key())
        self.assertEqual(write.call_count, 1)

    def test_only_a_postgresql_deadlock_counts(self):
        self.assertTrue(locking.is_deadlock(self.deadlock()))
        self.assertFalse(locking.is_deadlock(OperationalError("x")))


class FinalVerificationRaces(RaceCase):
    """The scenarios Stage 10.2's final review named that the first round had read but not run."""

    def second_specialty(self):
        """The shop is also approved in a second category, so a lock on every specialty has two categories to take."""
        category = Category.objects.create(slug="c2", name_en="C2", name_ckb="c2", name_ar="c2", is_active=True)
        sub = Subcategory.objects.create(category=category, slug="s2", name_en="S2", name_ckb="s2", name_ar="s2", is_active=True)
        ApprovedSpecialty.objects.create(profile=self.shop, subcategory=sub, approved_by=self.boss, source="application")
        return category, sub

    def test_a_finished_order_reference_against_a_catalog_change_in_both_orders(self):
        self.reset_shop()
        me = self.customer()
        ref = self.converse(me).ref
        finished = self.order(me)
        checkout.cancel_pending(me, finished.pk)
        change = lambda: catalog.update(self.boss_user, Category, self.sub.category_id, {"is_active": False})  # noqa: E731
        with Pause(services, "_judge") as held:  # the send first: order S, users, shop, then the catalog, all held
            sender = self.spawn(lambda: services.send(me, ref, {"body": "About it", "order": finished.pk}, key()))
            self.reached(held)
            writer = self.spawn(change)
            self.blocked(1)
            held.release.set()
        outs = self.finish(sender, writer)
        self.assertEqual(self.value(outs[0]).message.order_id, finished.pk)
        self.assertNotIn("error", outs[1], outs[1])
        self.reset_shop()
        with Pause(catalog, "_audit") as held:  # the catalog change first: the send waits for the category, then is refused
            writer = self.spawn(change)
            self.reached(held)
            sender = self.spawn(lambda: services.send(me, ref, {"body": "Again", "order": finished.pk}, key()))
            self.blocked(1)
            held.release.set()
        outs = self.finish(writer, sender)
        self.assertEqual(self.code(outs[1]), "read_only:shop_not_public")
        self.assertEqual(Message.objects.filter(conversation__ref=ref).count(), 2)

    def test_a_finished_order_reference_against_a_restriction_that_commits_first(self):
        self.reset_shop()
        me = self.customer()
        ref = self.converse(me).ref
        finished = self.order(me)
        checkout.cancel_pending(me, finished.pk)
        with Pause(artisan_services, "_audit") as held:
            writer = self.spawn(lambda: artisan_services.set_restriction(self.boss_user, self.shop.pk, "x"))
            self.reached(held)
            sender = self.spawn(lambda: services.send(me, ref, {"body": "About it", "order": finished.pk}, key()))
            self.blocked(1)
            held.release.set()
        outs = self.finish(writer, sender)
        self.assertEqual(self.code(outs[1]), "read_only:shop_not_public")  # a finished order never rescues a restricted shop

    def test_catalog_reorders_against_a_general_send_in_both_orders(self):
        category, sub = self.second_specialty()
        extra = Subcategory.objects.create(category_id=self.sub.category_id, slug="s3", name_en="S3", name_ckb="s3", name_ar="s3", is_active=True)
        me = self.customer()
        ref = self.converse(me).ref
        def current(model, **filters):
            return list(model.objects.filter(**filters).order_by("display_order", "pk").values_list("pk", flat=True))

        parent = Category.objects.get(pk=self.sub.category_id)
        categories, subs = current(Category), current(Subcategory, category=parent)
        jobs = {  # each one reverses the order as it is when it runs, so it always has something to write
            "categories": lambda: catalog.reorder(self.boss_user, Category, current(Category)[::-1]),
            "subcategories": lambda: catalog.reorder(self.boss_user, Subcategory, current(Subcategory, category=parent)[::-1], parent=parent),
        }
        self.assertGreaterEqual(len(categories), 2)
        self.assertEqual(len(subs), 2)
        self.assertIsNotNone(extra)
        for name, reorder in jobs.items():
            with Pause(services, "_judge") as held:  # the send holds both categories and every specialty subcategory
                sender = self.spawn(lambda: services.send(me, ref, {"body": f"Hi {name}"}, key()))
                self.reached(held)
                writer = self.spawn(reorder)
                self.blocked(1)
                held.release.set()
            outs = self.finish(sender, writer)
            self.assertNotIn("error", outs[1], (name, outs[1]))
            self.assertTrue(self.value(outs[0]).message.pk)
            with Pause(catalog, "_save") as held:  # the reorder holds every sibling, in ascending id, and has written one
                writer = self.spawn(jobs[name])
                self.reached(held)
                sender = self.spawn(lambda: services.send(me, ref, {"body": f"Again {name}"}, key()))
                self.blocked(1)
                held.release.set()
            outs = self.finish(writer, sender)
            self.assertNotIn("error", outs[1], (name, outs[1]))
            self.assertEqual(self.value(outs[1]).message.side, "customer")
            self.assertEqual(sorted(categories), sorted(Category.objects.values_list("pk", flat=True)))

    def test_a_specialty_approved_during_a_send_neither_waits_nor_deadlocks(self):
        category, sub = self.second_specialty()
        third = Subcategory.objects.create(category=category, slug="s4", name_en="S4", name_ckb="s4", name_ar="s4", is_active=True)
        me = self.customer()
        ref = self.converse(me).ref
        asked = artisan_services.request_specialties(self.owner, [third.pk])[0]
        with Pause(services, "_judge") as held:  # the send holds the shop's categories and subcategories
            sender = self.spawn(lambda: services.send(me, ref, {"body": "Hi"}, key()))
            self.reached(held)
            approving = self.spawn(lambda: artisan_services.decide_request(self.boss_user, asked.pk, True))
            approving[0].join(WAIT)  # it needs none of the rows the send holds: it finishes while the send is held
            self.assertFalse(approving[0].is_alive(), "approving a specialty waited for a send")
            held.release.set()
        outs = self.finish(sender, approving)
        self.assertEqual(self.value(outs[0]).message.seq, 2)
        self.assertTrue(ApprovedSpecialty.objects.filter(profile=self.shop, subcategory=third).exists())


class ThreeTransactionRaces(RaceCase):
    """A send and the two writers it can meet, in all six arrival orders (Stage 10.7). The first is held inside its
    locks; each of the others starts and either blocks behind it or runs to its end. Nothing may deadlock: a
    deadlock PostgreSQL found and messaging retried would be counted and fails the test."""

    def waiting(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock' AND pid <> pg_backend_pid()"
            )
            return cursor.fetchone()[0]

    def settled(self, thread, before):
        end = time.time() + WAIT
        while time.time() < end:
            if not thread.is_alive() or self.waiting() > before:
                return
            time.sleep(0.01)
        self.fail("a transaction neither finished nor waited for a lock")

    def check_conversation(self, pk):
        c = Conversation.objects.get(pk=pk)
        seqs = list(Message.objects.filter(conversation=c).order_by("seq").values_list("seq", flat=True))
        self.assertEqual((seqs, c.last_seq), (list(range(1, len(seqs) + 1)), len(seqs)))
        for user_id, latest, marker in ((c.shop.user_id, c.last_customer_seq, c.shop_read_seq), (c.customer_id, c.last_shop_seq, c.customer_read_seq)):
            unread = Notification.objects.filter(user_id=user_id, target_type="conversation", target_id=c.pk, read_at=None).count()
            self.assertEqual(unread, int(latest > marker))

    def race(self, scenario):
        for order in itertools.permutations(("send", "first", "second")):
            self.reset_shop()
            conversation, jobs = scenario()
            names = [{"send": "send", "first": list(jobs)[1], "second": list(jobs)[2]}[n] for n in order]
            with self.subTest(order=names):
                deadlocks, real = [], locking.is_deadlock

                def spy(error):
                    deadlocks.append(real(error))
                    return real(error)

                work, hook = jobs[names[0]]
                with mock.patch.object(locking, "is_deadlock", spy), Pause(*hook) as held:
                    spawned = [self.spawn(work)]
                    self.reached(held)
                    for name in names[1:]:
                        before = self.waiting()
                        spawned.append(self.spawn(jobs[name][0]))
                        self.settled(spawned[-1][0], before)
                    held.release.set()
                    outs = dict(zip(names, self.finish(*spawned)))
                self.assertEqual(deadlocks, [])
                for name, out in outs.items():
                    if "error" in out:  # a business refusal with a code is a legitimate end; anything else is not
                        self.assertIsInstance(out["error"], APIException, (names, name, out["error"]))
                        self.assertNotIn("try_again", str(out["error"].get_codes()), (names, name))
                self.check_conversation(conversation.pk)
                sent = "error" not in outs["send"]
                self.assertEqual(Message.objects.filter(conversation=conversation, body="During").count(), int(sent))
                if names[0] == "send":
                    self.assertTrue(sent, outs["send"])  # it held its locks before either writer arrived

    def test_an_order_send_a_confirmation_and_a_suspension(self):
        def scenario():
            me = self.customer()
            c = self.converse(me)
            order = self.order(me)
            status = {"status": "suspended"}
            return c, {
                "send": (lambda: services.send(me, c.ref, {"body": "During", "order": order.pk}, key()), (services, "_judge")),
                "confirm": (lambda: fulfillment.act(self.owner, order.pk, "confirm"), (checkout, "record_event")),
                "suspend": (lambda: accounts.change_account(self.boss_user, self.owner.pk, AuditLog.Action.ACCOUNT_UPDATED, status), (AuditLog.objects, "create")),
            }

        self.race(scenario)

    def test_a_product_send_a_checkout_and_a_product_change(self):
        from orders import services as cart

        def scenario():
            me, buyer, product = self.customer(), self.customer(), self.make_product()
            c = self.converse(me)
            cart.add_item(buyer, product.pk, 1)
            body = {"fulfillment": "pickup", "address": None, "payment_method": "cod", "delivery_fee_iqd": 0, "total_iqd": 100,
                    "items": [{"product": product.pk, "quantity": 1, "unit_price_iqd": 100}]}  # fmt: skip
            return c, {
                "send": (lambda: services.send(me, c.ref, {"body": "During", "product": product.pk}, key()), (services, "_judge")),
                "place": (lambda: checkout.place(buyer, key(), body), (checkout, "record_event")),
                "hide": (lambda: products.hide(self.owner, product.pk), (products, "_locked", True)),
            }

        self.race(scenario)

    def test_a_custom_send_a_conversion_and_a_lapse(self):
        def scenario():
            me = self.customer()
            request, quote = self.quoted(me)
            c = services.start(me, {"kind": "custom", "request": request.pk, "body": "Hi"}, key()).conversation
            later = timezone.now() + timedelta(days=60)  # past every deadline, so the lapse really ends the request
            return c, {
                "send": (lambda: services.send(me, c.ref, {"body": "During"}, key()), (services, "_judge")),
                "accept": (lambda: custom.accept_quote(me, request.pk, quote.pk, PICKUP), (custom, "_record")),
                "lapse": (lambda: custom.lapse(request.pk, now=later), (custom, "_apply_deadlines", True)),
            }

        self.race(scenario)

    def test_a_general_send_a_category_change_and_a_restriction(self):
        def scenario():
            me = self.customer()
            c = self.converse(me)
            return c, {
                "send": (lambda: services.send(me, c.ref, {"body": "During"}, key()), (services, "_judge")),
                "catalog": (lambda: catalog.update(self.boss_user, Category, self.sub.category_id, {"is_active": False}), (catalog, "_audit")),
                "restrict": (lambda: artisan_services.set_restriction(self.boss_user, self.shop.pk, "x"), (artisan_services, "_audit")),
            }

        self.race(scenario)

    def test_a_general_send_a_reorder_and_a_restriction(self):
        Subcategory.objects.create(category_id=self.sub.category_id, slug="s9", name_en="S9", name_ckb="s9", name_ar="s9", is_active=True)

        def scenario():
            me = self.customer()
            c = self.converse(me)
            parent = Category.objects.get(pk=self.sub.category_id)
            ids = list(Subcategory.objects.filter(category=parent).order_by("display_order", "pk").values_list("pk", flat=True))
            return c, {
                "send": (lambda: services.send(me, c.ref, {"body": "During"}, key()), (services, "_judge")),
                "reorder": (lambda: catalog.reorder(self.boss_user, Subcategory, ids[::-1], parent=parent), (catalog, "_save")),
                "restrict": (lambda: artisan_services.set_restriction(self.boss_user, self.shop.pk, "x"), (artisan_services, "_audit")),
            }

        self.race(scenario)


class ClosureRaceTests(RaceCase):
    def test_a_send_and_a_closure_in_both_orders(self):
        c = self.converse()
        send = lambda: services.send(self.me, c.ref, {"body": "Racing"}, key())  # noqa: E731
        close = lambda: services.close(self.owner, c.ref)  # noqa: E731
        with Pause(services, "_judge") as held:  # the send first: it commits, then the closure
            sender = self.spawn(send)
            self.reached(held)
            closer = self.spawn(close)
            self.blocked(1)
            held.release.set()
        outs = self.finish(sender, closer)
        self.assertEqual((self.value(outs[0]).message.seq, self.value(outs[1])["closed_by_me"]), (2, True))
        services.reopen(self.owner, c.ref)
        with Pause(services, "state") as held:  # the closure first: the send waits for it and is refused
            closer = self.spawn(close)
            self.reached(held)
            sender = self.spawn(send)
            self.blocked(1)
            held.release.set()
        outs = self.finish(closer, sender)
        self.assertEqual(self.code(outs[1]), "conversation_closed")
        self.assertEqual(Message.objects.filter(conversation=c).count(), 2)
