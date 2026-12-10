"""Stage 9.6: the Super Admin's read-only custom requests, their statistics, and the notices of the whole
custom-order lifecycle."""

import json
from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext

from accounts.test_rbac import account
from artisans.models import Notification
from artisans.tests import picture, upload
from artisans.shop import BAGHDAD
from orders.models import Order
from orders.test_checkout import ORDERS

from . import images, services
from .admin_views import statistics
from .models import Quote
from .test_conversion import ConversionCase
from .tests import QUOTE

ADMIN = "/api/admin/custom/"


class AdminCase(ConversionCase):
    def get(self, url, user=None):
        return self.call("get", url, user or self.boss)

    def rows(self, query=""):
        r = self.get(f"{ADMIN}requests/{query}")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def each_state(self):
        """One request in every state, each from its own Customer (the per-shop limit is 2 open)."""
        made = {"quoted": self.request}
        self.mkdraft(account("customer"))  # private: never listed or counted
        made["submitted"] = self.mksubmitted(account("customer"))
        made["declined"] = services.decline_request(self.artisan, self.mksubmitted(account("customer")).pk, "No")
        who = account("customer")
        made["withdrawn"] = services.withdraw(who, self.mksubmitted(who).pk)
        late = self.mksubmitted(account("customer"))
        services.lapse(late.pk, now=late.expires_at)
        made["expired"] = late
        buyer = account("customer")
        request, quote = self.mkquoted(buyer)
        body = {"fulfillment": "pickup", "address": None, "payment_method": "cod", "unit_price_iqd": 25000, "quantity": 2,
                "delivery_fee_iqd": 0, "total_iqd": 50000}  # fmt: skip
        services.accept_quote(buyer, request.pk, quote.pk, body)
        made["ordered"] = request
        return made


class AccessAndPrivacyTests(AdminCase):
    def test_only_the_super_admin_reads_them(self):
        urls = [f"{ADMIN}requests/", f"{ADMIN}requests/{self.request.pk}/", f"{ADMIN}statistics/"]
        for who, status in ((self.boss, 200), (account("admin"), 403), (self.me, 403), (self.artisan, 403)):
            self.assertEqual([self.get(u, who).status_code for u in urls], [status] * 3, who)
        self.assertEqual([self.client.get(u).status_code for u in urls], [401] * 3)

    def test_nothing_private_is_answered_and_nothing_can_be_changed(self):
        images.add_image(self.me, (draft := self.mkdraft(title="With picture")).pk, upload(picture()))
        self.assertEqual(self.get(f"{ADMIN}requests/{draft.pk}/").status_code, 404)  # a draft is private
        services.submit(self.me, draft.pk)
        d = self.get(f"{ADMIN}requests/{draft.pk}/").json()
        text = json.dumps(d)
        self.assertEqual((d["images"], d["can_edit"], d["can_withdraw"], d["actions"]), ([], False, False, []))
        for secret in ("customorders/requests", "/images/", self.me.email, self.me.phone_number, "custom:", "fingerprint"):
            self.assertNotIn(secret, text)
        self.assertEqual((d["customer_name"], d["shop"]["id"], d["description"]), (self.me.full_name, self.shop.pk, "Blue, with my name."))
        picture_url = f"/api/custom/requests/{draft.pk}/images/{draft.images.get().pk}/"
        self.assertEqual(self.get(picture_url).status_code, 403)  # the Customer API is closed to staff
        for method in ("post", "patch", "put", "delete"):
            self.assertEqual(self.call(method, f"{ADMIN}requests/{draft.pk}/", self.boss, {}).status_code, 405, method)


class ListTests(AdminCase):
    def test_search_filters_and_pages(self):
        made = self.each_state()
        listed = self.rows()
        self.assertEqual(listed["count"], 6)  # the draft is not listed
        self.assertEqual({r["status"] for r in listed["results"]}, set(made))
        target = made["declined"]
        for search in (target.number, target.number.lower(), str(target.pk), f"cr-{target.pk}"):
            self.assertEqual([r["id"] for r in self.rows(f"?search={search}")["results"]], [target.pk], search)
        self.assertEqual(self.rows("?search=hello")["count"], 0)
        for status, request in made.items():
            self.assertEqual([r["id"] for r in self.rows(f"?status={status}")["results"]], [request.pk], status)
        self.assertEqual(self.rows(f"?shop={self.shop.pk}")["count"], 6)
        self.assertEqual(self.rows(f"?shop={self.shop.pk + 1000}")["count"], 0)
        today = self.fresh(made["submitted"]).submitted_at.astimezone(BAGHDAD).date()  # the filter counts Baghdad business days
        self.assertEqual(self.rows(f"?from={today}&to={today}")["count"], 6)
        self.assertEqual(self.rows(f"?from={today + timedelta(days=1)}")["count"], 0)
        page = self.rows("?page_size=2&page=2")
        self.assertEqual((page["count"], len(page["results"])), (6, 2))
        for bad in ("?status=draft", "?status=x", "?shop=abc", "?from=2026-13-01"):
            self.assertEqual(self.get(f"{ADMIN}requests/{bad}").status_code, 400, bad)

    def test_the_list_costs_the_same_for_one_or_many_requests(self):
        def cost():
            with CaptureQueriesContext(connection) as queries:
                self.rows()
            return len(queries)

        one = cost()
        for _ in range(3):
            self.mksubmitted(account("customer"))
        self.assertEqual(cost(), one)

    def test_details_show_the_versions_the_timeline_and_the_linked_order(self):
        made = self.each_state()
        ordered = made["ordered"]
        d = self.get(f"{ADMIN}requests/{ordered.pk}/").json()
        quote = Quote.objects.get(request=ordered, status="accepted")
        order = Order.objects.get(pk=quote.order_id)
        self.assertEqual(d["order"], {"id": order.pk, "number": order.number})
        self.assertEqual([(q["revision"], q["status"]) for q in d["quotes"]], [(1, "accepted")])
        self.assertEqual([(e["subject"], e["status"], e["by"]) for e in d["timeline"]][-2:],
                         [("quote", "accepted", "customer"), ("request", "ordered", "customer")])  # fmt: skip
        linked = self.get(f"/api/admin/orders/{order.pk}/").json()
        self.assertEqual((linked["custom"], linked["items"][0]["custom"]["request"]), (True, ordered.pk))
        self.assertNotIn("images", linked["items"][0]["custom"])
        self.assertIsNone(self.get(f"{ADMIN}requests/{made['declined'].pk}/").json()["order"])
        self.assertEqual(self.get(f"{ADMIN}requests/{made['declined'].pk}/").json()["decline_reason"], "No")


class StatisticsTests(AdminCase):
    def test_counts_and_the_conversion_rate(self):
        self.each_state()
        expected = {
            "submitted": 6, "awaiting_quotation": 1, "quoted": 1, "ordered": 1, "declined": 1, "withdrawn": 1, "expired": 1,
            "decided": 4, "conversion_rate": 25.0,
        }  # fmt: skip
        self.assertEqual(self.get(f"{ADMIN}statistics/").json(), expected)
        overview = self.get("/api/admin/overview/").json()
        self.assertEqual(overview["custom_requests"], expected)
        self.assertEqual(overview["orders"]["total"], 1)  # the custom order is counted once, as an order

    def test_one_query_and_no_rate_before_anything_is_decided(self):
        with CaptureQueriesContext(connection) as queries:
            c = statistics()
        self.assertEqual((len(queries), c["decided"], c["conversion_rate"], c["quoted"]), (1, 0, None, 1))


class NoticeTests(AdminCase):
    """Every step of a request's life tells the other side once, in its own audience, with the number only."""

    def notices(self):
        return list(Notification.objects.order_by("id").values_list("user_id", "kind", "message"))

    def test_the_whole_life_of_a_request_and_its_order(self):
        Notification.objects.all().delete()
        me, shop, rn = self.me, self.artisan.pk, self.request.number
        services.decline_quote(me, self.request.pk, self.quote.pk, "Lower?")
        services.decline_quote(me, self.request.pk, self.quote.pk, "Lower?")  # a repeat tells nobody
        second = services.offer_quote(self.artisan, self.request.pk, QUOTE, 1)
        services.withdraw_quote(self.artisan, self.request.pk, second.pk)
        third = services.offer_quote(self.artisan, self.request.pk, QUOTE, 2)
        body = {"fulfillment": "pickup", "address": None, "payment_method": "simulated", "unit_price_iqd": 25000, "quantity": 2,
                "delivery_fee_iqd": 0, "total_iqd": 50000}  # fmt: skip
        order, _ = services.accept_quote(me, self.request.pk, third.pk, body)
        services.accept_quote(me, self.request.pk, third.pk, body)  # a repeat tells nobody
        self.pay(order.pk, "decline")
        self.pay(order.pk)
        self.pay(order.pk)
        on = order.number
        self.assertEqual(self.notices(), [
            (shop, "shop_custom_quote_declined", rn),
            (me.pk, "custom_quote_revised", rn),
            (me.pk, "custom_quote_withdrawn", rn),
            (me.pk, "custom_quote_revised", rn),
            (shop, "shop_order_placed", on),  # the acceptance: one notice, the new order, to the shop
            (shop, "shop_order_paid", on),
            (me.pk, "order_confirmed", on),  # confirmed by the payment, so the Customer hears it
        ])  # fmt: skip
        self.assertEqual(self.call("post", f"{ORDERS}{order.pk}/cancel/", me).status_code, 409)  # confirmed: no notice either
        counters = self.call("get", "/api/artisans/me/", me).json()
        self.assertEqual((counters["unread_custom_notices"], counters["unread_order_notices"], counters["unread_notifications"]), (3, 1, 0))
        counters = self.call("get", "/api/artisans/me/", self.artisan).json()
        self.assertEqual((counters["unread_shop_custom_notices"], counters["unread_shop_order_notices"]), (1, 2))
        self.assertEqual(self.call("post", "/api/artisans/notifications/?scope=shop_custom", self.artisan).status_code, 204)
        counters = self.call("get", "/api/artisans/me/", self.artisan).json()
        self.assertEqual((counters["unread_shop_custom_notices"], counters["unread_shop_order_notices"]), (0, 2))  # one audience only

    def test_submission_expiry_and_the_shops_decline(self):
        Notification.objects.all().delete()
        buyer = account("customer")
        request = self.mksubmitted(buyer)
        quoted, quote = self.mkquoted(account("customer"))
        services.lapse(quoted.pk, now=quote.valid_until)  # the quotation runs out
        services.lapse(quoted.pk, now=quoted.expires_at)  # then the request
        services.lapse(quoted.pk, now=quoted.expires_at)  # a repeat tells nobody
        services.decline_request(self.artisan, request.pk, "Not this month")
        kinds = [(u, k) for u, k, _ in self.notices()]
        shop = self.artisan.pk
        self.assertEqual(kinds, [
            (shop, "shop_custom_new"), (shop, "shop_custom_new"), (quoted.customer_id, "custom_quoted"),
            (quoted.customer_id, "custom_quote_expired"), (shop, "shop_custom_quote_expired"),
            (quoted.customer_id, "custom_expired"), (shop, "shop_custom_expired"),
            (buyer.pk, "custom_declined"),
        ])  # fmt: skip
        self.assertTrue(all(m in (request.number, quoted.number) for _, _, m in self.notices()))  # the number only
