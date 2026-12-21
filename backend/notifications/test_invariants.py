"""Seeded random walks through messaging and the notification centre (Stage 10.7): conversations, sends and
replays, acknowledgements, closing, account and role changes, restrictions, orders, custom requests and notice
marking, in an order nobody wrote down. The invariants are checked after every step.

A walk is evidence, not proof. A failure names its seed and step; `MESSAGING_WALK=<seed>:<steps>` repeats or
extends one."""

import os
import random
from collections import Counter
from datetime import timedelta

from dastkar.throttling import prune
from django.db.models import Max
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import APIException

from accounts import services as accounts
from accounts.models import AuditLog, User
from artisans import services as artisan_services
from artisans.models import BusinessProfile, Notification, Product
from artisans.notices import CONVERSATION, MESSAGE_KINDS
from customorders import services as custom
from customorders.models import CustomRequest, Quote
from customorders.test_concurrency import PICKUP
from messaging import access, reading, services
from messaging.helpers import key
from messaging.models import Conversation, Message
from messaging.test_api import ApiCase
from orders import checkout, fulfillment
from orders.models import Order

from . import audience

SEEDS = (1, 2, 3, 4)
STEPS = 400


class RandomWalkTests(ApiCase):
    def setUp(self):
        super().setUp()
        second_owner, self.second = self.other_shop()
        Product.objects.filter(pk=self.product.pk).update(stock_quantity=1000)
        self.customers = [self.me, self.customer(), self.customer()]
        self.owners = [self.owner, second_owner]
        self.shops = [self.shop, self.second]
        self.sent = []  # (user, conversation ref, data, key, message pk)
        self.markers = {}  # conversation pk -> (customer_read_seq, shop_read_seq)
        self.seen, self.refusals = Counter(), Counter()

    # --- steps: each is a real service or endpoint; a refusal with a code is a legitimate outcome ----------------

    def now(self, user):
        return User.objects.get(pk=user.pk)

    def attempt(self, label, work):
        try:
            result = work()
        except (APIException, Http404) as error:
            self.seen[f"{label}_refused"] += 1
            codes = getattr(error, "get_codes", lambda: "not_found")()
            self.refusals[str(list(codes.values())[0][0] if isinstance(codes, dict) else codes)] += 1
            return error
        self.seen[label] += 1
        return result

    def conversation(self, rng):
        return self.pick(rng, Conversation.objects.select_related("shop__user", "customer"))

    def side_user(self, rng, c):
        return self.now(rng.choice([c.customer, c.shop.user]))

    def step_start(self, rng):
        who, shop = self.now(rng.choice(self.customers)), rng.choice(self.shops)
        data = {"kind": "shop", "shop": shop.slug, "body": "Hello"}
        if shop == self.shop and rng.random() < 0.3:
            data["product"] = self.product.pk
        self.attempt("start", lambda: self.remember(who, None, data, key()))

    def step_start_from_order(self, rng):
        order = self.pick(rng, Order.objects.all())
        if order:
            who = self.now(rng.choice([order.customer, order.shop.user]))
            self.attempt("start_order", lambda: self.remember(who, None, {"kind": "shop", "order": order.pk, "body": "About it"}, key()))

    def step_start_custom(self, rng):
        request = self.pick(rng, CustomRequest.objects.exclude(status="draft"))
        if request:
            who = self.now(rng.choice([request.customer, request.shop.user]))
            self.attempt("start_custom", lambda: self.remember(who, None, {"kind": "custom", "request": request.pk, "body": "About it"}, key()))

    def pick(self, rng, queryset):
        rows = list(queryset.order_by("pk"))
        return rng.choice(rows) if rows else None

    def remember(self, user, ref, data, k):
        conversation = Conversation.objects.filter(ref=ref).first() if ref else None
        closed = conversation and (conversation.customer_closed_at or conversation.shop_closed_at)
        result = services.send(user, ref, data, k) if ref else services.start(user, data, k)
        if not result.replayed:
            self.assertFalse(closed, "a message was written into a closed conversation")
            self.assertTrue(access.may_use(self.now(user), result.message.side), "written by an account that may not")
            self.sent.append((user, ref, data, k, result.message.pk))
        return result

    def step_send(self, rng):
        c = self.conversation(rng)
        if not c:
            return
        data = {"body": rng.choice(["ok", "سڵاو", "مرحبا", "👍 thanks"])}
        roll = rng.random()
        if c.kind == "shop" and roll < 0.2:
            order = self.pick(rng, Order.objects.filter(customer_id=c.customer_id, shop_id=c.shop_id))
            if order:
                data["order"] = order.pk
        elif c.kind == "shop" and roll < 0.3 and c.shop_id == self.shop.pk:
            data["product"] = self.product.pk
        self.attempt("send", lambda: self.remember(self.side_user(rng, c), c.ref, data, key()))

    def step_replay(self, rng):
        if not self.sent:
            return
        user, ref, data, k, pk = rng.choice(self.sent)
        before = (Message.objects.count(), Notification.objects.count())
        call = (lambda: services.send(self.now(user), ref, data, k)) if ref else (lambda: services.start(self.now(user), data, k))
        result = self.attempt("replay", call)
        if not isinstance(result, Exception):
            self.assertEqual((result.replayed, result.message.pk), (True, pk))
        self.assertEqual((Message.objects.count(), Notification.objects.count()), before, "a replay wrote something")

    def step_conflict(self, rng):
        if not self.sent:
            return
        user, ref, data, k, _ = rng.choice(self.sent)
        changed = {**data, "body": data["body"] + " changed"}
        before = Message.objects.count()
        result = self.attempt("conflict", lambda: services.send(self.now(user), ref, changed, k) if ref else services.start(self.now(user), changed, k))
        self.assertIsInstance(result, Exception)
        self.assertEqual(Message.objects.count(), before)

    def step_acknowledge(self, rng):
        c = self.conversation(rng)
        if c:
            through = c.last_seq if rng.random() < 0.6 else rng.randint(1, c.last_seq)
            self.attempt("acknowledge", lambda: services.acknowledge(self.side_user(rng, c), c.ref, through))

    def step_close(self, rng):
        c = self.conversation(rng)
        if c:
            action = services.close if rng.random() < 0.35 else services.reopen  # mostly open, so the walk keeps talking
            self.attempt(action.__name__, lambda: action(self.side_user(rng, c), c.ref))

    def step_account(self, rng):
        who = self.now(rng.choice(self.customers + self.owners))
        boss = self.now(self.boss)
        if who.status != "active":
            changes = {"status": "active"}
        elif who in self.owners and not who.is_artisan:
            changes = {"is_artisan": True}
        elif rng.random() < 0.3:
            changes = {"is_artisan": False} if who in self.owners and rng.random() < 0.5 else {"status": "suspended"}
        else:
            return
        self.attempt("account", lambda: accounts.change_account(boss, who.pk, AuditLog.Action.ACCOUNT_UPDATED, changes))

    def step_shop(self, rng):
        shop = BusinessProfile.objects.get(pk=rng.choice(self.shops).pk)
        if shop.restricted_at or rng.random() < 0.4:
            self.attempt("restriction", lambda: artisan_services.set_restriction(self.now(self.boss), shop.pk, "" if shop.restricted_at else "walk"))

    def step_order(self, rng):
        order = self.pick(rng, Order.objects.exclude(status__in=Order.TERMINAL))
        if order is None or rng.random() < 0.35:
            who = self.now(rng.choice(self.customers))
            self.attempt("order", lambda: self.order(who))
            return
        roll = rng.random()
        if roll < 0.15:
            self.attempt("cancel", lambda: checkout.cancel_pending(self.now(order.customer), order.pk))
        else:
            action = rng.choice(["confirm", "prepare", "ready", "complete", "reject", "cancel"])
            self.attempt("fulfil", lambda: fulfillment.act(self.now(order.shop.user), order.pk, action, "walk"))

    def step_request(self, rng):
        request = self.pick(rng, CustomRequest.objects.filter(status__in=CustomRequest.OPEN))
        if request is None or rng.random() < 0.3:
            who = self.now(rng.choice(self.customers))
            self.attempt("request", lambda: self.quoted(who) if rng.random() < 0.7 else self.submitted(who))
            return
        roll = rng.random()
        quote = Quote.objects.filter(request=request, status="offered").first()
        if quote and roll < 0.5:
            self.attempt("convert", lambda: custom.accept_quote(self.now(request.customer), request.pk, quote.pk, PICKUP))
        elif roll < 0.65:
            self.attempt("withdraw", lambda: custom.withdraw(self.now(request.customer), request.pk))
        elif roll < 0.8:
            self.attempt("decline", lambda: custom.decline_request(self.now(request.shop.user), request.pk, "walk"))
        else:
            self.attempt("lapse", lambda: custom.lapse(request.pk, now=timezone.now() + timedelta(days=60)))

    def step_notices(self, rng):
        who = self.now(rng.choice(self.customers + self.owners))
        if not who.is_active:
            return
        prune(everything=True)
        messages = lambda: list(Notification.objects.filter(kind__in=MESSAGE_KINDS).order_by("pk").values_list("pk", "read_at"))  # noqa: E731
        before = messages()
        side = rng.choice((audience.CUSTOMER, audience.SHOP))  # messaging has no Driver side
        if rng.random() < 0.5:
            self.assertEqual(self.api("post", "/api/notifications/read/", who, {"audience": side}).status_code, 200)
            self.assertFalse(audience.markable(who, side).exists())
            self.seen["mark_all"] += 1
        else:
            row = audience.visible(who, side).order_by("-pk").first()
            if row:
                status = self.api("post", f"/api/notifications/{row.pk}/read/", who).status_code
                self.assertEqual(status, 409 if row.kind in MESSAGE_KINDS else 200)
                self.seen["mark_one"] += 1
        self.assertEqual(messages(), before, "marking notices changed a message notice")

    # --- invariants ------------------------------------------------------------------------------------------------

    def check(self, label):
        sides = {r["conversation_id"]: {} for r in Message.objects.values("conversation_id")}
        for row in Message.objects.values("conversation_id", "side").annotate(high=Max("seq")):
            sides[row["conversation_id"]][row["side"]] = row["high"]
        seqs = {}
        for pk, seq in Message.objects.order_by("conversation_id", "seq").values_list("conversation_id", "seq"):
            seqs.setdefault(pk, []).append(seq)
        unread = Counter(Notification.objects.filter(target_type=CONVERSATION, read_at=None).values_list("user_id", "target_id"))
        for c in Conversation.objects.select_related("shop"):
            self.assertEqual(seqs.get(c.pk), list(range(1, c.last_seq + 1)), label)
            self.assertEqual((c.last_customer_seq, c.last_shop_seq), (sides[c.pk].get("customer", 0), sides[c.pk].get("shop", 0)), label)
            marks = (c.customer_read_seq, c.shop_read_seq)
            earlier = self.markers.get(c.pk, (0, 0))
            self.assertTrue(all(0 <= was <= now <= c.last_seq for was, now in zip(earlier, marks)), (label, earlier, marks))
            self.markers[c.pk] = marks
            # one unread notice for a side exactly while the other side has written above its marker
            self.assertEqual(unread.pop((c.customer_id, c.pk), 0), int(c.last_shop_seq > c.customer_read_seq), (label, c.ref, "customer"))
            self.assertEqual(unread.pop((c.shop.user_id, c.pk), 0), int(c.last_customer_seq > c.shop_read_seq), (label, c.ref, "shop"))
        self.assertEqual(unread, Counter(), f"a notice for nobody, {label}")

    def check_counts(self, label):
        """What each account is told: the centre, the messaging badge and the inbox agree, per audience."""
        for who in map(self.now, self.customers + self.owners):
            figures = audience.unread_counts(who)
            for side in (audience.CUSTOMER, audience.SHOP):
                badge = access.unread_count(who, side)
                page, _ = reading.inbox(who, side, None, 50)
                listed = sum(row.unread_count > 0 for row in page)
                self.assertEqual((figures[side]["unread_messages"], listed), (badge, badge), (label, who.pk, side))

    def walk(self, seed, steps):
        rng = random.Random(seed)
        actions = [
            (self.step_send, 26), (self.step_start, 6), (self.step_start_from_order, 4), (self.step_start_custom, 5),
            (self.step_replay, 6), (self.step_conflict, 3), (self.step_acknowledge, 12), (self.step_close, 6),
            (self.step_account, 6), (self.step_shop, 4), (self.step_order, 11), (self.step_request, 11), (self.step_notices, 8),
        ]  # fmt: skip
        for n in range(steps):
            step = rng.choices([a for a, _ in actions], [w for _, w in actions])[0]
            label = f"seed {seed}, step {n}, {step.__name__}"
            step(rng)
            self.check(label)
            if n % 10 == 9:
                self.check_counts(label)
        self.check_counts(f"seed {seed}, end")
        print(f"\nmessaging walk seed {seed}: {steps} steps, {Conversation.objects.count()} conversations, "
              f"{Message.objects.count()} messages, {dict(sorted(self.seen.items()))}, refusals {dict(sorted(self.refusals.items()))}")  # fmt: skip
        # the walk must really have gone through what it is meant to exercise
        for name in ("start", "start_order", "start_custom", "send", "send_refused", "replay", "conflict_refused", "acknowledge",
                     "close", "reopen", "account", "restriction", "order", "fulfil", "convert", "mark_all"):  # fmt: skip
            self.assertGreater(self.seen[name], 0, (seed, name, self.seen))


def _seeded(seed, steps):
    return lambda self: self.walk(seed, steps)


if os.environ.get("MESSAGING_WALK"):
    _seed, _, _steps = os.environ["MESSAGING_WALK"].partition(":")
    SEEDS, STEPS = (int(_seed),), int(_steps or STEPS)
for _seed in SEEDS:
    setattr(RandomWalkTests, f"test_seed_{_seed}", _seeded(_seed, STEPS))
