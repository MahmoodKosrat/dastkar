"""My Orders: the Customer's list, detail, timeline and what may still be done."""

from django.db import connection
from django.test.utils import CaptureQueriesContext

from accounts.test_rbac import account
from artisans.test_products import PRODUCTS

from . import test_checkout as tc  # module imports, so their tests are not collected again
from . import test_payments as tp
from .models import OrderEvent


class HistoryTests(tp.Case):
    def listing(self, query="", user=None):
        return self.call("get", tc.ORDERS + query, user or self.me)

    def another(self, key, method="cod"):
        self.add(self.pid, 1)
        return self.order(method, key=key)

    def ids(self, query=""):
        r = self.listing(query)
        self.assertEqual(r.status_code, 200, r.content)
        return [o["id"] for o in r.json()["results"]]

    def test_only_the_owner_sees_an_order(self):
        pk = self.order()
        other = account("customer")
        self.assertEqual(self.listing(user=other).json()["count"], 0)
        for r in (self.get(pk, user=other), self.pay(pk, user=other), self.cancel(pk, user=other)):
            self.assertEqual(r.status_code, 404, r.content)
        for who, code in [(None, 401), (self.boss, 403)]:
            self.assertEqual(self.call("get", tc.ORDERS, who).status_code, code)
        body = self.listing().content.decode()
        for secret in (self.me.email, self.artisan.email, "Ring twice", "idempotency", "fingerprint", "stock_state", "actor"):
            self.assertNotIn(secret, body)

    def test_newest_first_filtered_and_paged(self):
        first = self.order("cod")
        second = self.another("key-0000000000000002")
        third = self.another("key-0000000000000003")
        self.cancel(second)
        self.assertEqual(self.ids(), [third, second, first])
        self.assertEqual(self.ids("?state=active"), [third, first])
        self.assertEqual(self.ids("?state=past"), [second])
        page = self.listing("?page_size=2").json()
        self.assertEqual((page["count"], len(page["results"]), page["next"] is not None), (3, 2, True))
        self.assertEqual(self.ids("?page_size=2&page=2"), [first])
        self.assertCode(self.listing("?state=everything"), "invalid", "state")

    def test_later_edits_do_not_change_the_history(self):
        self.order("cod")
        before = self.listing().json()["results"][0]
        self.call("patch", f"{PRODUCTS}{self.pid}/", self.artisan, {"price_iqd": 99000, "title": "Renamed"})
        self.shop(delivery_fee_iqd=9999, pickup_instructions="Elsewhere")
        after = self.listing().json()["results"][0]
        for field in ("items", "shop", "subtotal_iqd", "delivery_fee_iqd", "total_iqd"):
            self.assertEqual(after[field], before[field], field)

    def test_timeline_and_eligibility_follow_the_payment(self):
        pk = self.order()
        body = self.get(pk).json()
        self.assertEqual((body["can_pay"], body["can_cancel"]), (True, True))
        self.assertTrue(self.pay(pk, "decline").json()["can_pay"])  # may be retried
        body = self.pay(pk).json()
        self.assertEqual((body["can_pay"], body["can_cancel"]), (False, True))
        body = self.cancel(pk).json()
        self.assertEqual((body["can_pay"], body["can_cancel"], body["payment_status"]), (False, False, "refunded"))
        self.assertEqual(
            [(e["status"], e["payment_status"], e["reason"], e["by"]) for e in self.get(pk).json()["timeline"]],
            [
                ("pending", "unpaid", "", "customer"),
                ("pending", "failed", "payment_declined", "customer"),
                ("pending", "paid", "payment_succeeded", "customer"),
                ("cancelled", "refunded", "customer", "customer"),
            ],
        )
        cash = self.another("key-0000000000000002")
        self.assertFalse(self.get(cash).json()["can_pay"])

    def test_cancelling_twice_releases_once(self):
        keep = self.order("cod")
        pk = self.another("key-0000000000000002")
        self.assertEqual(self.reserved(), 3)
        for _ in range(2):
            self.assertEqual(self.cancel(pk).status_code, 200)
        self.assertEqual((self.reserved(), self.ids("?state=active")), (2, [keep]))
        self.assertEqual(OrderEvent.objects.filter(order=pk, to_status="cancelled").count(), 1)
        tp.assert_stock_matches_orders(self)

    def test_listing_expires_overdue_orders_first(self):
        pk = self.order()
        self.pay(pk)
        with tp.later(pk, hours=25):
            self.assertEqual(self.ids("?state=active"), [])
            row = self.listing("?state=past").json()["results"][0]
        self.assertEqual(
            (row["status"], row["payment_status"], row["cancel_reason"], row["expires_at"], row["can_pay"], row["can_cancel"]),
            ("cancelled", "refunded", "confirmation_expired", None, False, False),
        )
        self.assertEqual((row["timeline"][-1]["by"], self.reserved()), ("system", 0))

    def test_lookup_never_offers_payment_for_an_overdue_order(self):
        pk = self.order()
        with tp.later(pk, minutes=31):
            body = self.keyed("get", tp.LOOKUP).json()
        self.assertEqual((body["status"], body["can_pay"]), ("cancelled", False))

    def test_pickup_details_appear_only_once_confirmed(self):
        pk = self.order("cod")
        self.assertIsNone(self.get(pk).json()["pickup"])
        self.assertEqual(self.call("post", f"/api/artisans/orders/{pk}/confirm/", self.artisan).status_code, 200)
        body = self.get(pk).json()
        self.assertEqual(body["pickup"]["instructions"], "Ring twice")
        self.assertEqual((body["can_cancel"], body["expires_at"]), (False, None))

    def test_the_list_does_not_query_per_order(self):
        self.assertEqual(self.call("patch", f"{PRODUCTS}{self.pid}/", self.artisan, {"stock_quantity": 20, "expected_stock_quantity": 5}).status_code, 200)
        self.order("cod")
        self.pay(self.another("key-0000000000000002", "simulated"))  # a paid one reads its events
        self.cancel(self.another("key-0000000000000003"))

        def queries():
            with CaptureQueriesContext(connection) as seen:
                self.assertEqual(self.listing().status_code, 200)
            return len(seen)

        three = queries()
        for n in range(4, 7):
            self.another(f"key-000000000000000{n}")
        self.assertEqual(queries(), three)
