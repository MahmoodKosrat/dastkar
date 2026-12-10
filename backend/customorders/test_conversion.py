"""Stage 9.5: a quotation accepted becomes an order (cash starts confirmed, simulated confirms when paid),
then lives the life of any order, without stock."""

from datetime import timedelta
from unittest import mock

from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts import services as accounts
from accounts.models import AuditLog
from accounts.test_rbac import account
from artisans import services as artisan_services
from artisans.models import BusinessProfile, Notification, Product
from artisans.tests import picture, upload
from orders import checkout
from orders.models import Cart, CartItem, Order, OrderEvent, OrderItem
from orders.test_checkout import KEY, ORDERS, SHOP, reviewed
from orders.tests import ADDR, ADDRESS, ITEMS

from . import images, services
from .models import CustomEvent, CustomRequest, Quote
from .tests import QUOTE, CustomCase, immediate

REQUESTS = "/api/custom/requests/"


class ConversionCase(CustomCase):
    def setUp(self):
        super().setUp()
        r = self.call("patch", "/api/artisans/shop/", self.artisan, SHOP)  # delivery 2500, pickup
        self.assertEqual(r.status_code, 200, r.content)
        self.address = self.call("post", ADDR, self.me, ADDRESS).json()["id"]
        self.request, self.quote = self.mkquoted()  # 2 x 25000

    def url(self, end="", request=None, quote=None):
        return f"{REQUESTS}{(request or self.request).pk}/quotes/{(quote or self.quote).pk}/accept/{end}"

    def choice(self, fulfillment="delivery", method="cod", **fields):
        return {"fulfillment": fulfillment, "address": self.address if fulfillment == "delivery" else None, "payment_method": method,
                **fields}  # fmt: skip

    def preview(self, user=None, request=None, quote=None, **choice):
        return self.call("post", self.url("preview/", request, quote), user or self.me, self.choice(**choice))

    def body(self, request=None, quote=None, **choice):
        r = self.preview(request=request, quote=quote, **choice)
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        line = d["items"][0]
        return {**self.choice(**choice), "unit_price_iqd": line["unit_price_iqd"], "quantity": line["quantity"],
                "delivery_fee_iqd": d["delivery_fee_iqd"], "total_iqd": d["total_iqd"]}  # fmt: skip

    def accept(self, body=None, user=None, request=None, quote=None, **choice):
        body = body if body is not None else self.body(request, quote, **choice)
        return self.call("post", self.url("", request, quote), user or self.me, body)

    def accepted(self, **choice):
        r = self.accept(**choice)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def assertError(self, r, status, code):
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (status, code), r.content)

    def assertUnchanged(self):
        self.assertFalse(Order.objects.exists())
        self.assertEqual((self.fresh(self.request).status, self.fresh(self.quote).status), ("quoted", "offered"))

    def pay(self, pk, outcome="success", user=None):
        return self.call("post", f"{ORDERS}{pk}/pay/", user or self.me, {"outcome": outcome})


class AcceptTests(ConversionCase):
    def test_the_preview_shows_the_agreed_price_and_the_current_fee(self):
        d = self.preview().json()
        self.assertEqual((d["subtotal_iqd"], d["delivery_fee_iqd"], d["total_iqd"], d["starts_as"]), (50000, 2500, 52500, "confirmed"))
        self.assertEqual(d["items"][0] | {"title": None}, {"product": None, "title": None, "quantity": 2, "unit_price_iqd": 25000,
                                                           "line_total_iqd": 50000, "custom": None})  # fmt: skip
        self.assertEqual(d["address"]["city"], "Erbil")
        d = self.preview(fulfillment="pickup", method="simulated").json()
        self.assertEqual((d["total_iqd"], d["delivery_fee_iqd"], d["starts_as"], d["address"]), (50000, 0, "pending", None))
        self.assertUnchanged()

    def test_cash_starts_confirmed_and_copies_what_was_agreed(self):
        CartItem.objects.create(cart=Cart.objects.get(user=self.me), product_id=self.live(), quantity=1)  # untouched
        stock = list(Product.objects.values_list("pk", "stock_quantity", "reserved_quantity"))
        o = self.accepted()
        self.assertEqual((o["status"], o["payment_status"], o["payment_method"], o["custom"]), ("confirmed", "unpaid", "cod", True))
        self.assertEqual((o["total_iqd"], o["can_cancel"], o["can_pay"], o["expires_at"]), (52500, False, False, None))
        self.assertEqual([e["status"] for e in o["timeline"]], ["confirmed"])
        line = o["items"][0]
        self.assertIsNone(line["product"])
        self.assertEqual(line["custom"]["terms"], QUOTE["terms"])
        item = OrderItem.objects.get()
        self.assertEqual((item.production_mode, item.product_id, item.prep_time_value, item.prep_time_unit), ("custom", None, 10, "days"))
        self.assertEqual(
            {k: item.custom[k] for k in ("request", "quote", "revision", "description", "completion_days", "subcategory", "images")},
            {"request": self.request.pk, "quote": self.quote.pk, "revision": 1, "description": "Blue, with my name.",
             "completion_days": 10, "subcategory": self.pottery.pk, "images": []},
        )  # fmt: skip
        quote, request = self.fresh(self.quote), self.fresh(self.request)
        self.assertEqual((quote.status, quote.order_id, request.status), ("accepted", o["id"], "ordered"))
        self.assertEqual(Order.objects.get().idempotency_key, services.conversion_key(self.quote.pk))
        self.assertEqual(CartItem.objects.filter(cart__user=self.me).count(), 1)  # the cart is the Customer's own business
        self.assertEqual(list(Product.objects.values_list("pk", "stock_quantity", "reserved_quantity")), stock)
        self.assertEqual(list(CustomEvent.objects.filter(request=request).values_list("subject", "to_status"))[-2:],
                         [("quote", "accepted"), ("request", "ordered")])  # fmt: skip
        # one notice, to the shop, for the new order; nobody hears about their own step
        self.assertEqual(list(Notification.objects.filter(message=f"DK-{o['id']:06d}").values_list("user", "kind")),
                         [(self.artisan.pk, "shop_order_placed")])  # fmt: skip
        self.assertFalse(Notification.objects.filter(kind__startswith="shop_custom_", user=self.artisan).exclude(kind="shop_custom_new").exists())
        mine = self.call("get", f"{REQUESTS}{request.pk}/", self.me).json()
        self.assertEqual((mine["order"], mine["actions"]), ({"id": o["id"], "number": o["number"]}, []))

    def test_the_pictures_are_named_in_the_copy(self):
        draft = self.mkdraft(title="Second")
        images.add_image(self.me, draft.pk, upload(picture()))
        services.submit(self.me, draft.pk)
        quote = services.offer_quote(self.artisan, draft.pk, QUOTE, 0)
        o = self.accepted(request=draft, quote=quote)
        self.assertEqual(o["items"][0]["custom"]["images"], list(draft.images.values_list("pk", flat=True)))

    def test_simulated_waits_for_the_payment_then_confirms_itself(self):
        o = self.accepted(method="simulated")
        self.assertEqual((o["status"], o["payment_status"], o["can_pay"], o["can_cancel"]), ("pending", "unpaid", True, True))
        order = Order.objects.get()
        self.assertEqual(checkout.deadline(order), order.created_at + checkout.PAY_WITHIN)
        r = self.pay(o["id"], "decline")
        self.assertEqual((r.json()["status"], r.json()["payment_status"]), ("pending", "failed"))
        r = self.pay(o["id"])  # a retry
        self.assertEqual((r.json()["status"], r.json()["payment_status"], r.json()["expires_at"]), ("confirmed", "paid", None))
        self.assertEqual([(e["status"], e["by"]) for e in r.json()["timeline"]][-2:], [("pending", "customer"), ("confirmed", "system")])
        kinds = list(Notification.objects.filter(message=o["number"]).values_list("kind", flat=True))
        self.assertEqual(sorted(kinds), ["order_confirmed", "shop_order_paid", "shop_order_placed"])
        again = self.pay(o["id"])  # repeating it changes nothing
        self.assertEqual((again.status_code, again.json()["status"]), (200, "confirmed"))
        self.assertEqual(OrderEvent.objects.filter(order=o["id"]).count(), 4)
        self.assertError(self.pay(o["id"], "decline"), 409, "invalid_transition")

    def test_a_payment_to_an_ineligible_shop_is_refused_and_nothing_is_paid(self):
        o = self.accepted(method="simulated")
        events = OrderEvent.objects.count()
        artisan_services.set_restriction(self.boss, self.shop.pk, "Checks")
        self.assertError(self.pay(o["id"]), 409, "selling_restricted")
        order = Order.objects.get()
        self.assertEqual((order.status, order.payment_status, OrderEvent.objects.count()), ("pending", "unpaid", events))
        self.assertEqual(checkout.deadline(order), order.created_at + checkout.PAY_WITHIN)  # the unpaid deadline stands
        self.assertFalse(Notification.objects.filter(kind="shop_order_paid").exists())
        for reason, change in (("not_artisan", {"is_artisan": False}), ("inactive_account", {"is_active": False})):
            BusinessProfile.objects.filter(pk=self.shop.pk).update(restricted_at=None, restriction_reason="")
            type(self.artisan).objects.filter(pk=self.artisan.pk).update(**change)
            self.assertError(self.pay(o["id"]), 409, reason)
            type(self.artisan).objects.filter(pk=self.artisan.pk).update(is_artisan=True, is_active=True)
        mine = self.call("get", f"{ORDERS}{o['id']}/", self.me).json()
        self.assertEqual((mine["can_pay"], mine["can_cancel"], mine["payment_status"]), (True, True, "unpaid"))
        r = self.pay(o["id"])  # eligible again: the retry pays and confirms
        self.assertEqual((r.json()["status"], r.json()["payment_status"]), ("confirmed", "paid"))

    def test_a_refused_payment_then_the_deadline_cancels_without_a_refund(self):
        o = self.accepted(method="simulated")
        artisan_services.set_restriction(self.boss, self.shop.pk, "Checks")
        self.pay(o["id"])
        order = Order.objects.get()
        with mock.patch("django.utils.timezone.now", return_value=checkout.deadline(order)):
            checkout.expire_overdue()
        order.refresh_from_db()
        self.assertEqual((order.status, order.payment_status), ("cancelled", "voided"))
        self.assertEqual(self.fresh(self.request).status, "ordered")  # a cancelled order never reopens the request

    def test_the_shop_rejects_an_unpaid_custom_order_with_a_reason(self):
        o = self.accepted(method="simulated")
        url = f"/api/artisans/orders/{o['id']}/reject/"
        self.assertEqual(self.call("get", f"/api/artisans/orders/{o['id']}/", self.artisan).json()["actions"], ["reject"])
        r = self.call("post", url, self.artisan, {})
        self.assertEqual((r.status_code, r.json()["error"]["codes"]), (400, {"reason": ["required"]}))
        r = self.call("post", url, self.artisan, {"reason": "Clay ran out"})
        self.assertEqual((r.json()["status"], r.json()["payment_status"]), ("rejected", "voided"))
        self.assertError(self.pay(o["id"]), 409, "invalid_transition")
        self.assertEqual(self.fresh(self.request).status, "ordered")

    def test_a_repeat_returns_the_first_order_and_other_choices_conflict(self):
        body = self.body()
        first = self.accept(body)
        again = self.accept(body)
        self.assertEqual((first.status_code, again.status_code, again.json()["id"]), (201, 200, first.json()["id"]))
        self.assertError(self.accept({**body, "payment_method": "simulated"}), 409, "idempotency_conflict")
        artisan_services.set_restriction(self.boss, self.shop.pk, "Later")
        self.assertEqual(self.accept(body).status_code, 200)  # still the first order: the repeat changes nothing
        self.assertEqual(Order.objects.count(), 1)

    def test_prices_quantities_and_fees_are_the_servers(self):
        body = self.body()
        for change, code in (
            ({"unit_price_iqd": 1}, "quote_changed"), ({"quantity": 1}, "quote_changed"),
            ({"delivery_fee_iqd": 0}, "price_changed"), ({"total_iqd": 1}, "price_changed"),
        ):  # fmt: skip
            self.assertError(self.accept({**body, **change}), 409, code)
        for field in ("status", "subtotal_iqd", "order", "product"):
            r = self.accept({**body, field: 1})
            self.assertEqual((r.status_code, r.json()["error"]["codes"]), (400, {field: ["unknown_field"]}))
        for change in ({"fulfillment": "air"}, {"payment_method": "card"}, {"total_iqd": "52500"}, {"address": None}):
            self.assertEqual(self.accept({**body, **change}).status_code, 400, change)
        self.call("patch", "/api/artisans/shop/", self.artisan, {"delivery_fee_iqd": 3000})  # after the review
        self.assertError(self.accept(body), 409, "price_changed")
        self.assertUnchanged()

    def test_only_the_quotation_on_offer_can_be_accepted(self):
        body = self.body()
        newer = services.offer_quote(self.artisan, self.request.pk, {**QUOTE, "unit_price_iqd": 24000}, 1)
        self.assertError(self.accept(body), 409, "quote_changed")  # superseded
        services.withdraw_quote(self.artisan, self.request.pk, newer.pk)
        self.assertError(self.accept(body, quote=newer), 409, "quote_withdrawn")
        third = services.offer_quote(self.artisan, self.request.pk, QUOTE, 2)
        services.decline_quote(self.me, self.request.pk, third.pk)
        self.assertError(self.accept(body, quote=third), 409, "invalid_transition")
        fourth = services.offer_quote(self.artisan, self.request.pk, QUOTE, 3)
        body = self.body(quote=fourth)
        with mock.patch("django.utils.timezone.now", return_value=fourth.valid_until):
            self.assertError(self.accept(body, quote=fourth), 409, "quote_expired")
        self.assertEqual(self.fresh(fourth).status, "expired")
        services.withdraw(self.me, self.request.pk)
        self.assertError(self.accept(body, quote=fourth), 409, "request_withdrawn")
        self.assertFalse(Order.objects.exists())

    def test_a_request_past_its_life_cannot_be_ordered(self):
        body = self.body()
        with mock.patch("django.utils.timezone.now", return_value=self.fresh(self.request).expires_at):
            self.assertError(self.accept(body), 409, "request_expired")
        self.assertEqual(self.fresh(self.request).status, "expired")

    def test_only_the_owner_accepts(self):
        body = self.body()
        for who, status in ((account("customer"), 404), (self.artisan, 404), (self.boss, 403), (None, 401)):
            self.assertEqual(self.accept(body, user=who).status_code if who else
                             self.client.post(self.url(), body, format="json").status_code, status, who)  # fmt: skip
            self.assertEqual(self.preview(user=who).status_code if who else 401, status)
        self.assertError(self.accept(body, quote=Quote(pk=self.quote.pk + 99)), 404, "not_found")
        self.assertUnchanged()

    def test_a_closed_or_away_shop_converts_a_restricted_one_does_not(self):
        body = self.body()
        BusinessProfile.objects.filter(pk=self.shop.pk).update(availability="closed")
        self.assertEqual(self.accept(body).status_code, 201)  # approved: an existing quotation may still become an order

    def test_a_restricted_or_suspended_seller_cannot_take_the_order(self):
        body = self.body()
        artisan_services.set_restriction(self.boss, self.shop.pk, "Checks")
        self.assertError(self.accept(body), 409, "selling_restricted")
        self.assertError(self.preview(), 409, "selling_restricted")
        BusinessProfile.objects.filter(pk=self.shop.pk).update(restricted_at=None, restriction_reason="")
        accounts.change_account(self.boss, self.artisan.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "suspended"})
        self.assertError(self.accept(body), 409, "inactive_account")
        self.assertUnchanged()

    def test_delivery_and_pickup_rules_are_checkouts(self):
        other = account("customer")
        other_address = self.call("post", ADDR, other, ADDRESS).json()["id"]
        body = self.body()
        r = self.accept({**body, "address": other_address})
        self.assertEqual(r.json()["error"]["codes"], {"address": ["unknown_address"]})
        self.call("patch", "/api/artisans/shop/", self.artisan, {"offers_pickup": False})
        r = self.preview(fulfillment="pickup")
        self.assertEqual(r.json()["error"]["codes"], {"fulfillment": ["pickup_unavailable"]})
        self.call("patch", "/api/artisans/shop/", self.artisan, {"offers_pickup": True, "offers_delivery": False})
        self.assertEqual(self.accept(body).json()["error"]["codes"], {"fulfillment": ["delivery_unavailable"]})
        self.assertUnchanged()

    def test_ordinary_and_custom_orders_share_the_caps(self):
        with mock.patch.object(checkout, "MAX_ACTIVE", 0):
            self.assertError(self.accept(), 409, "order_limit")
        with mock.patch.object(checkout, "MAX_UNPAID_SIMULATED", 1):
            self.accepted(method="simulated")  # one unpaid simulated custom order
            pid = self.live(price_iqd=10000, stock_quantity=5)
            self.call("post", ITEMS, self.me, {"product": pid})
            preview = self.call("post", "/api/orders/preview/", self.me, self.choice(method="simulated")).json()
            r = self.call("post", ORDERS, self.me, {**self.choice(method="simulated"), **reviewed(preview)}, HTTP_IDEMPOTENCY_KEY=KEY)
            self.assertError(r, 409, "unpaid_limit")  # an ordinary checkout counts the custom order

    def test_the_shop_cannot_revise_an_ordered_request(self):
        self.accepted()
        self.expect("request_ordered", services.offer_quote, self.artisan, self.request.pk, QUOTE, 1)
        self.expect("request_ordered", services.decline_request, self.artisan, self.request.pk, "No")
        self.expect("request_ordered", services.withdraw, self.me, self.request.pk)
        detail = self.call("get", f"/api/custom/shop/requests/{self.request.pk}/", self.artisan).json()
        self.assertEqual((detail["status"], detail["actions"], detail["order"]["id"]), ("ordered", [], Order.objects.get().pk))


class CustomOrderLifeTests(ConversionCase):
    def stock(self):
        return list(Product.objects.order_by("pk").values_list("stock_quantity", "reserved_quantity"))

    def shop_act(self, pk, action, **body):
        r = self.call("post", f"/api/artisans/orders/{pk}/{action}/", self.artisan, body)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_fulfilment_completes_without_stock(self):
        self.live(price_iqd=10000, stock_quantity=5)
        before = self.stock()
        o = self.accepted()
        self.assertEqual(self.call("get", f"/api/artisans/orders/{o['id']}/", self.artisan).json()["actions"], ["prepare", "cancel"])
        for action in ("prepare", "dispatch", "complete"):
            d = self.shop_act(o["id"], action)
        self.assertEqual((d["status"], d["payment_status"]), ("delivered", "paid"))
        self.assertEqual(Order.objects.get().stock_state, "consumed")
        self.assertEqual(self.stock(), before)
        self.assertEqual(self.fresh(self.request).status, "ordered")

    def test_cancelling_refunds_and_never_reopens_the_request(self):
        self.live(price_iqd=10000, stock_quantity=5)
        before = self.stock()
        o = self.accepted(method="simulated")
        self.pay(o["id"])
        d = self.shop_act(o["id"], "cancel", reason="Kiln broke")
        self.assertEqual((d["status"], d["payment_status"]), ("cancelled", "refunded"))
        self.assertEqual(self.stock(), before)
        self.assertEqual((self.fresh(self.request).status, self.fresh(self.quote).status), ("ordered", "accepted"))
        self.assertIn("order_refunded", Notification.objects.filter(user=self.me).values_list("kind", flat=True))

    def test_the_customer_cannot_cancel_a_confirmed_cash_order_but_can_a_pending_one(self):
        o = self.accepted()
        self.assertError(self.call("post", f"{ORDERS}{o['id']}/cancel/", self.me), 409, "invalid_transition")
        other, quote = self.mkquoted(title="Another")
        p = self.accepted(request=other, quote=quote, method="simulated")
        r = self.call("post", f"{ORDERS}{p['id']}/cancel/", self.me)
        self.assertEqual((r.json()["status"], r.json()["payment_status"]), ("cancelled", "voided"))
        self.assertEqual(self.fresh(other).status, "ordered")

    def test_the_super_admin_cancels_like_any_order(self):
        o = self.accepted()
        r = self.call("post", f"/api/admin/orders/{o['id']}/cancel/", self.boss, {"reason": "Fraud"})
        self.assertEqual((r.json()["status"], r.json()["payment_status"], r.json()["custom"]), ("cancelled", "voided", True))

    def test_every_view_handles_a_line_without_a_product(self):
        draft = self.mkdraft(title="With picture")
        images.add_image(self.me, draft.pk, upload(picture()))
        services.submit(self.me, draft.pk)
        o = self.accepted(request=draft, quote=services.offer_quote(self.artisan, draft.pk, QUOTE, 0))
        mine = self.call("get", f"{ORDERS}{o['id']}/", self.me).json()
        shop = self.call("get", f"/api/artisans/orders/{o['id']}/", self.artisan).json()
        admin = self.call("get", f"/api/admin/orders/{o['id']}/", self.boss).json()
        listed = [self.call("get", u, who).json()["results"][0] for u, who in
                  ((ORDERS, self.me), ("/api/artisans/orders/", self.artisan), ("/api/admin/orders/", self.boss))]  # fmt: skip
        for view in (mine, shop, admin, *listed):
            self.assertEqual((view["custom"], view["items"][0]["product"], view["items"][0]["title"]), (True, None, "With picture"))
        self.assertEqual(len(mine["items"][0]["custom"]["images"]), 1)
        self.assertEqual(len(shop["items"][0]["custom"]["images"]), 1)
        self.assertNotIn("images", admin["items"][0]["custom"])  # the Super Admin opens no reference picture
        picture_url = f"{REQUESTS}{draft.pk}/images/{mine['items'][0]['custom']['images'][0]}/"
        self.assertEqual([self.call("get", picture_url, who).status_code for who in (self.me, self.artisan, self.boss)], [200, 200, 403])


class AgreedTermsAreFrozenTests(ConversionCase):
    def raw(self, why, call):
        with self.assertRaisesRegex(IntegrityError, why), transaction.atomic():
            call()
            immediate()

    def test_the_copy_the_link_and_the_shape_cannot_be_rewritten(self):
        o = self.accepted()
        item = OrderItem.objects.get()
        self.raw("immutable", lambda: OrderItem.objects.filter(pk=item.pk).update(custom={"terms": "free"}))
        self.raw("immutable", lambda: OrderItem.objects.filter(pk=item.pk).update(unit_price_iqd=1, line_total_iqd=2))
        self.raw("closed quotation", lambda: Quote.objects.filter(pk=self.quote.pk).update(order=None))
        self.raw("closed custom request", lambda: CustomRequest.objects.filter(pk=self.request.pk).update(status="quoted"))
        # a line without a product is only a custom line, with its copy; an ordinary line keeps its product
        base = dict(order_id=o["id"], title="x", subcategory_names={}, list_price_iqd=1, unit_price_iqd=1, quantity=1, line_total_iqd=1)
        self.raw("order_item_custom_shape", lambda: OrderItem.objects.create(production_mode="ready_made", **base))
        self.raw("order_item_custom_shape", lambda: OrderItem.objects.create(production_mode="custom", **base))
        self.raw("order_item_custom_shape", lambda: OrderItem.objects.create(production_mode="custom", product_id=self.live(), custom={}, **base))
        self.raw("exactly its one agreed line", lambda: OrderItem.objects.create(production_mode="custom", custom={}, **base))
        self.raw("exactly its one agreed line", lambda: OrderItem.objects.create(production_mode="made_to_order", product_id=self.live(), **base))
        ordinary = Order.objects.create(**{f.name: getattr(Order.objects.get(), f.name) for f in Order._meta.concrete_fields
                                           if f.name not in ("id", "idempotency_key")}, idempotency_key="other")  # fmt: skip
        self.raw("only from an accepted", lambda: OrderItem.objects.create(production_mode="custom", custom={}, **{**base, "order_id": ordinary.pk}))

    def test_an_accepted_quotation_needs_its_own_order(self):
        other_customer = account("customer")
        foreign = Order.objects.create(
            customer=other_customer, shop=self.shop, shop_name="S", shop_phone="", status="pending", payment_method="cod",
            fulfillment="pickup", pickup_instructions="x", subtotal_iqd=50000, delivery_fee_iqd=0, total_iqd=50000,
            idempotency_key="k", fingerprint="f",
        )  # fmt: skip
        now = timezone.now()
        self.raw("custom_quote_accepted_has_order", lambda: Quote.objects.filter(pk=self.quote.pk).update(status="accepted", decided_at=now))
        self.raw("custom_quote_accepted_has_order", lambda: Quote.objects.filter(pk=self.quote.pk).update(order=foreign))

        def steal():
            Quote.objects.filter(pk=self.quote.pk).update(status="accepted", decided_at=now, order=foreign)
            CustomRequest.objects.filter(pk=self.request.pk).update(status="ordered", decided_at=now)

        self.raw("an order of its own request", steal)
        self.raw("exactly while", lambda: CustomRequest.objects.filter(pk=self.request.pk).update(status="ordered", decided_at=now))
