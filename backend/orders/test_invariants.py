"""A seeded random walk through the whole order lifecycle, checking after every step what must
always hold: stock, payments, timelines and notices agree with the orders."""

import random
from datetime import datetime, timedelta, timezone as tz
from unittest import mock

from django.db.models import Sum

from accounts.models import AuditLog
from artisans.models import Notification, Product

from . import test_administration as ta
from . import test_checkout as tc
from . import test_fulfillment as ft
from . import test_payments as tp
from .models import Order, OrderEvent, OrderItem

SHOP = ft.SHOP_ORDERS
STEPS = 320


class RandomWalkTests(tp.Case):
    order_for, act, to, stock = ft.FulfillmentTests.order_for, ft.FulfillmentTests.act, ft.FulfillmentTests.to, ft.FulfillmentTests.stock

    def setUp(self):
        super().setUp()
        self.assertEqual(self.call("patch", f"/api/artisans/products/{self.pid}/", self.artisan, {"stock_quantity": 40, "expected_stock_quantity": 5}).status_code, 200)
        self.made = self.live(title="Made", price_iqd=4000, stock_quantity=None, production_mode="made_to_order", prep_time_value=1, prep_time_unit="days")
        self.start = Product.objects.get(pk=self.pid).stock_quantity
        self.n = 0

    def place(self, rng):
        self.n += 1
        how, method = rng.choice(["delivery", "pickup"]), rng.choice(["cod", "simulated"])
        self.add(self.pid, rng.randint(1, 3))
        if rng.random() < 0.3:
            self.add(self.made, 1)
        quote = self.preview(how, payment_method=method)
        if quote.status_code != 200:
            return
        self.place_body = {**self.choice(how, payment_method=method), **tc.reviewed(quote.json())}
        r = super().place(self.place_body, key=f"key-walk-{self.n:012d}")
        self.assertIn(r.status_code, (201, 409), r.content)
        if r.status_code == 409:  # the cart stays: a later step empties it by ordering or it is cleared
            self.call("delete", "/api/cart/", self.me)

    def check_invariants(self, label):
        tp.assert_stock_matches_orders(self)
        p = Product.objects.get(pk=self.pid)
        delivered = OrderItem.objects.filter(product_id=self.pid, order__status="delivered").aggregate(n=Sum("quantity"))["n"] or 0
        lost = OrderItem.objects.filter(product_id=self.pid, order__stock_state="lost").aggregate(n=Sum("quantity"))["n"] or 0
        self.assertEqual(p.stock_quantity + delivered + lost, self.start, f"stock conserved after {label}")
        self.assertEqual(Product.objects.get(pk=self.made).reserved_quantity, 0, label)
        for order in Order.objects.prefetch_related("events"):
            events = list(order.events.all())
            self.assertEqual(events[0].from_status, "", label)
            for before, after in zip(events, events[1:]):
                if after.to_status != after.from_status:
                    self.assertEqual(after.from_status, before.to_status, f"{order.number} chain after {label}")
                self.assertNotIn(before.to_status, Order.TERMINAL, f"{order.number} moved after ending ({label})")
            self.assertEqual(events[-1].to_status, order.status, label)
            if order.status == "delivered":
                self.assertEqual(order.payment_status, "paid", label)
            if order.status in ("cancelled", "rejected"):
                self.assertEqual(order.payment_status, "refunded" if order.payment_method == "simulated" and any(e.to_payment == "paid" for e in events) else "voided", label)
            self.assertEqual(sum(e.to_status == order.status for e in events if e.to_status != e.from_status) >= 1 or order.status == "pending", True)
        self.assertEqual(OrderEvent.objects.filter(to_status="cancelled").count(), Order.objects.filter(status="cancelled").count())
        self.assertEqual(Notification.objects.filter(kind="shop_order_placed").count(), Order.objects.count(), label)
        audits = AuditLog.objects.filter(action="order_cancelled").count()
        by_admin = sum(1 for e in OrderEvent.objects.filter(to_status="cancelled") if e.reason.startswith("admin:"))
        self.assertEqual(audits, by_admin, label)

    def test_random_walk(self):
        rng = random.Random(8_8)
        real_now = datetime.now(tz.utc)
        clock = {"offset": timedelta()}
        with mock.patch("django.utils.timezone.now", side_effect=lambda: real_now + clock["offset"]):
            for step in range(STEPS):
                roll = rng.random()
                orders = list(Order.objects.values_list("pk", "status"))
                label = f"step {step}"
                if roll < 0.25 or not orders:
                    self.place(rng)
                elif roll < 0.45:
                    pk, _ = rng.choice(orders)
                    self.pay(pk, rng.choice(["success", "decline"]))
                elif roll < 0.55:
                    self.cancel(rng.choice(orders)[0])
                elif roll < 0.85:
                    open_ = [o for o in orders if o[1] not in Order.TERMINAL] or orders
                    pk, _ = rng.choice(open_)
                    actions = [a for a in self.see_shop(pk) if a != "cancel" or rng.random() < 0.15]
                    if actions:
                        action = rng.choice(actions)
                        extra = {"reason": "walk"} if action in ("reject", "cancel") else {}
                        r = self.act(pk, action, **extra)
                        self.assertIn(r.status_code, (200, 409), r.content)
                elif roll < 0.92:
                    pk, _ = rng.choice(orders)
                    r = self.call("post", f"{ta.ADMIN_ORDERS}{pk}/cancel/", self.boss, {"reason": "admin: walk"})
                    self.assertIn(r.status_code, (200, 409), r.content)
                else:
                    clock["offset"] += timedelta(minutes=rng.choice([10, 40, 300, 1500]))
                    self.call("get", ta.ADMIN_ORDERS, self.boss)  # expiry runs when somebody looks
                self.check_invariants(label)
        seen = set(Order.objects.values_list("status", flat=True))
        self.assertTrue({"delivered", "cancelled", "rejected"} <= seen, seen)  # the walk reached every ending

    def see_shop(self, pk):
        r = self.call("get", f"{SHOP}{pk}/", self.artisan)
        return r.json()["actions"] if r.status_code == 200 else []
