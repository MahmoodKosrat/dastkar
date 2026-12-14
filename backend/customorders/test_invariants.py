"""A seeded random walk through the whole custom-order lifecycle, ordinary orders alongside: requests,
quotations, revisions, declines, withdrawals, acceptance (cash and simulated, delivery and pickup),
payment, the shop's steps, cancellations, administration, restrictions and the clock. After every step
it checks what must always hold."""

import random
from datetime import datetime, timedelta, timezone as tz
from unittest import mock

from django.db.models import Sum
from rest_framework.exceptions import APIException

from accounts.test_rbac import account
from artisans import services as artisan_services
from artisans.models import BusinessProfile, Notification, Product
from orders.models import CartItem, Order, OrderEvent, OrderItem
from orders.test_checkout import ORDERS, reviewed
from orders.tests import ADDR, ADDRESS, ITEMS

from . import services
from .models import CustomRequest, Quote
from .test_conversion import ConversionCase
from .tests import QUOTE

STEPS = 600
SHOP_ORDERS, ADMIN_ORDERS = "/api/artisans/orders/", "/api/admin/orders/"


class RandomWalkTests(ConversionCase):
    def setUp(self):
        super().setUp()
        self.pid = self.live(price_iqd=10000, stock_quantity=60)
        self.start = Product.objects.get(pk=self.pid).stock_quantity
        self.people = [self.me, *[account("customer") for _ in range(5)]]
        self.addresses = {self.me.pk: self.address}
        for who in self.people[1:]:
            self.addresses[who.pk] = self.call("post", ADDR, who, ADDRESS).json()["id"]
        self.ended = {}  # request id -> terminal status: it must never change
        self.seen = {"refused_payment": 0, "ordinary": 0}
        self.n = 0

    # --- steps ---------------------------------------------------------------------------------

    def attempt(self, call, *args):
        try:
            return call(*args)
        except APIException:
            return None  # a refusal with a code is a legitimate outcome; the invariants decide

    def new_request(self, rng):
        who = rng.choice(self.people)
        draft = self.attempt(services.create_draft, who, self.data(quantity=rng.randint(1, 4)))
        if draft and rng.random() < 0.85:
            self.attempt(services.submit, who, draft.pk)

    def shop_step(self, rng):
        open_ = list(CustomRequest.objects.filter(status__in=CustomRequest.OPEN).values_list("pk", flat=True))
        if not open_:
            return
        pk = rng.choice(open_)
        roll, versions = rng.random(), Quote.objects.filter(request_id=pk).count()
        live = Quote.objects.filter(request_id=pk, status="offered").first()
        if roll < 0.7:
            price = rng.choice([5000, 12000, 25000])
            self.attempt(services.offer_quote, self.artisan, pk, {**QUOTE, "unit_price_iqd": price, "valid_days": rng.choice([1, 3, 14])}, versions)
        elif roll < 0.85 and live:
            self.attempt(services.withdraw_quote, self.artisan, pk, live.pk)
        else:
            self.attempt(services.decline_request, self.artisan, pk, "walk")

    def customer_step(self, rng):
        quoted = list(CustomRequest.objects.filter(status="quoted").select_related("customer"))
        if not quoted:
            return
        request = rng.choice(quoted)
        quote = Quote.objects.filter(request=request, status="offered").first()
        if quote is None:
            return
        roll = rng.random()
        if roll < 0.15:
            self.attempt(services.decline_quote, request.customer, request.pk, quote.pk, "walk")
        elif roll < 0.25:
            self.attempt(services.withdraw, request.customer, request.pk)
        else:
            self.accept(rng, request, quote)

    def accept(self, rng, request, quote):
        who = request.customer
        how, method = rng.choice(["delivery", "pickup"]), rng.choice(["cod", "simulated"])
        choice = {"fulfillment": how, "address": self.addresses[who.pk] if how == "delivery" else None, "payment_method": method}
        cart = list(CartItem.objects.filter(cart__user=who).values_list("product_id", "quantity"))
        r = self.call("post", self.url("preview/", request, quote), who, choice)
        if r.status_code != 200:
            return
        d = r.json()
        body = {**choice, "unit_price_iqd": d["items"][0]["unit_price_iqd"], "quantity": d["items"][0]["quantity"],
                "delivery_fee_iqd": d["delivery_fee_iqd"], "total_iqd": d["total_iqd"]}  # fmt: skip
        r = self.call("post", self.url("", request, quote), who, body)
        self.assertIn(r.status_code, (201, 409), r.content)
        again = self.call("post", self.url("", request, quote), who, body)  # a lost answer, sent again
        self.assertIn(again.status_code, (200, 409), again.content)
        if r.status_code == 201:
            self.assertEqual((again.status_code, again.json()["id"]), (200, r.json()["id"]))
        self.assertEqual(list(CartItem.objects.filter(cart__user=who).values_list("product_id", "quantity")), cart, "the cart is untouched")

    def ordinary(self, rng):
        who = rng.choice(self.people)
        self.call("post", ITEMS, who, {"product": self.pid, "quantity": rng.randint(1, 3)})
        how, method = rng.choice(["delivery", "pickup"]), rng.choice(["cod", "simulated"])
        choice = {"fulfillment": how, "address": self.addresses[who.pk] if how == "delivery" else None, "payment_method": method}
        preview = self.call("post", "/api/orders/preview/", who, choice)
        if preview.status_code != 200:
            return
        self.n += 1
        r = self.call("post", ORDERS, who, {**choice, **reviewed(preview.json())}, HTTP_IDEMPOTENCY_KEY=f"key-walk9-{self.n:011d}")
        self.assertIn(r.status_code, (201, 409), r.content)
        if r.status_code == 201:
            self.seen["ordinary"] += 1
        else:
            self.call("delete", "/api/cart/", who)

    def order_step(self, rng):
        orders = list(Order.objects.values_list("pk", "status", "customer_id", "idempotency_key"))
        custom = [o for o in orders if o[3].startswith("custom:")]
        orders = custom if custom and rng.random() < 0.75 else orders  # mostly the custom orders
        if not orders:
            return
        roll = rng.random()
        if roll < 0.4:  # payments go to pending orders, where they mean something
            orders = [o for o in orders if o[1] == "pending"] or orders
        pk, status, customer, _ = rng.choice(orders)
        who = next(p for p in self.people if p.pk == customer)
        if roll < 0.4:
            r = self.call("post", f"{ORDERS}{pk}/pay/", who, {"outcome": rng.choice(["success", "success", "decline"])})
            self.assertIn(r.status_code, (200, 409), r.content)
            if r.status_code == 409 and r.json()["error"]["code"] == "selling_restricted":
                self.seen["refused_payment"] += 1
                self.assertNotEqual(Order.objects.get(pk=pk).payment_status, "paid", "a refused payment pays nothing")
        elif roll < 0.45:
            self.assertIn(self.call("post", f"{ORDERS}{pk}/cancel/", who).status_code, (200, 409))
        elif roll < 0.95:
            actions = self.call("get", f"{SHOP_ORDERS}{pk}/", self.artisan).json().get("actions", [])
            actions = [a for a in actions if a not in ("cancel", "reject") or rng.random() < 0.1]
            if actions:
                action = rng.choice(actions)
                body = {"reason": "walk"} if action in ("reject", "cancel") else {}
                self.assertIn(self.call("post", f"{SHOP_ORDERS}{pk}/{action}/", self.artisan, body).status_code, (200, 409))
        else:
            self.assertIn(self.call("post", f"{ADMIN_ORDERS}{pk}/cancel/", self.boss, {"reason": "admin: walk"}).status_code, (200, 409))

    def restriction(self, rng):
        restricted = BusinessProfile.objects.get(pk=self.shop.pk).restricted_at is not None
        if restricted or rng.random() < 0.5:  # a restriction is lifted soon, so the walk keeps selling
            artisan_services.set_restriction(self.boss, self.shop.pk, "" if restricted else "walk")

    # --- invariants ------------------------------------------------------------------------------

    def check(self, label):
        for r in CustomRequest.objects.prefetch_related("quotes"):
            quotes = list(r.quotes.all())
            offered = [q for q in quotes if q.status == "offered"]
            accepted = [q for q in quotes if q.status == "accepted"]
            self.assertEqual(len(offered), 1 if r.status == "quoted" else 0, f"{r.number} offered, {label}")
            self.assertEqual(len(accepted), 1 if r.status == "ordered" else 0, f"{r.number} accepted, {label}")
            self.assertEqual([q.revision for q in quotes], list(range(1, len(quotes) + 1)), label)
            if r.pk in self.ended:
                self.assertEqual(r.status, self.ended[r.pk], f"{r.number} changed after it ended, {label}")
            elif r.status in CustomRequest.TERMINAL:
                self.ended[r.pk] = r.status
            for q in quotes:
                self.assertEqual(q.order_id is not None, q.status == "accepted", label)
                if q.order_id:
                    order = Order.objects.get(pk=q.order_id)
                    line = order.items.get()
                    self.assertEqual((order.customer_id, order.shop_id, order.idempotency_key), (r.customer_id, r.shop_id, f"custom:{q.pk}"))
                    self.assertEqual((line.product_id, line.production_mode, line.unit_price_iqd, line.quantity),
                                     (None, "custom", q.unit_price_iqd, q.quantity), label)  # fmt: skip
                    self.assertEqual(order.subtotal_iqd, q.unit_price_iqd * q.quantity, label)
        custom = Order.objects.filter(idempotency_key__startswith="custom:")
        self.assertEqual(custom.count(), Quote.objects.filter(status="accepted").count(), f"one order per accepted quotation, {label}")
        self.assertFalse(custom.filter(status="pending", payment_status="paid").exists(), f"a paid custom order is confirmed, {label}")
        self.assertFalse(OrderItem.objects.filter(product__isnull=True).exclude(production_mode="custom").exists(), label)
        # stock moves only for ordinary ready-made lines
        p = Product.objects.get(pk=self.pid)
        held = OrderItem.objects.filter(product_id=self.pid, order__stock_state="held").aggregate(n=Sum("quantity"))["n"] or 0
        delivered = OrderItem.objects.filter(product_id=self.pid, order__status="delivered").aggregate(n=Sum("quantity"))["n"] or 0
        lost = OrderItem.objects.filter(product_id=self.pid, order__stock_state="lost").aggregate(n=Sum("quantity"))["n"] or 0
        self.assertEqual((p.reserved_quantity, p.stock_quantity + delivered + lost), (held, self.start), f"stock after {label}")
        for order in Order.objects.prefetch_related("events"):
            events = list(order.events.all())
            self.assertEqual(events[0].from_status, "", label)
            for before, after in zip(events, events[1:]):
                if after.to_status != after.from_status:
                    self.assertEqual(after.from_status, before.to_status, f"{order.number} chain, {label}")
                self.assertNotIn(before.to_status, Order.TERMINAL, f"{order.number} moved after ending, {label}")
            self.assertEqual(events[-1].to_status, order.status, label)
            if order.status == "delivered":
                self.assertEqual(order.payment_status, "paid", label)
        self.assertEqual(Notification.objects.filter(kind="shop_order_placed").count(), Order.objects.count(), label)
        submitted = CustomRequest.objects.exclude(status="draft").count()
        self.assertEqual(Notification.objects.filter(kind="shop_custom_new").count(), submitted, f"one notice per submission, {label}")

    def test_random_walk(self):
        rng = random.Random(9_7)
        real_now = datetime.now(tz.utc)
        clock = {"offset": timedelta()}
        with mock.patch("django.utils.timezone.now", side_effect=lambda: real_now + clock["offset"]):
            for step in range(STEPS):
                roll = rng.random()
                if roll < 0.14:
                    self.new_request(rng)
                elif roll < 0.34:
                    self.shop_step(rng)
                elif roll < 0.52:
                    self.customer_step(rng)
                elif roll < 0.58:
                    self.ordinary(rng)
                elif roll < 0.88:
                    self.order_step(rng)
                elif roll < 0.94:
                    self.restriction(rng)
                else:
                    clock["offset"] += timedelta(minutes=rng.choice([20, 45, 600, 1440, 2 * 1440, 15 * 1440]))
                    self.call("get", "/api/admin/custom/requests/", self.boss)  # deadlines apply when somebody looks
                    self.call("get", ADMIN_ORDERS, self.boss)
                self.check(f"step {step}")
        requests = set(CustomRequest.objects.values_list("status", flat=True))
        custom = set(Order.objects.filter(idempotency_key__startswith="custom:").values_list("status", flat=True))
        print(f"\nrequests {sorted(requests)}; custom orders {sorted(custom)}; {self.seen}; "
              f"{CustomRequest.objects.count()} requests, {Order.objects.count()} orders, {Quote.objects.count()} quotations")
        self.assertTrue({"ordered", "declined", "withdrawn", "expired"} <= requests, requests)
        self.assertTrue({"delivered", "cancelled"} <= custom, custom)
        self.assertGreater(self.seen["refused_payment"], 0)
