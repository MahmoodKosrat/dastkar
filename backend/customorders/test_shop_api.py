"""The shop's custom-request API and the Customer's quotation decline (Stage 9.4)."""

from datetime import timedelta
from unittest import mock

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from accounts.models import User
from accounts.test_rbac import account
from artisans import services as artisan_services
from artisans.models import BusinessProfile, Notification

from . import services
from .models import CustomRequest, Quote
from .test_api import API, ApiCase
from .tests import QUOTE

SHOP = "/api/custom/shop/requests/"


class ShopCase(ApiCase):
    def quote(self, rid, seen=0, user=None, **fields):
        return self.call("post", f"{SHOP}{rid}/quote/", user or self.artisan, {**QUOTE, **fields, "expected_revision": seen})

    def submitted_id(self, **fields):
        made = self.create(**fields)
        self.assertEqual(self.act(made["id"], "submit").status_code, 200)
        return made["id"]


class ShopListTests(ShopCase):
    def test_tabs_details_and_no_query_per_row(self):
        new = self.submitted_id(budget_iqd=40000, preferred_date=(timezone.localdate() + timedelta(days=20)).isoformat())
        self.create()  # a draft: never the shop's business
        quoted = self.submitted_id()
        self.assertEqual(self.quote(quoted).status_code, 200)
        tab = lambda state: [r["id"] for r in self.call("get", f"{SHOP}?state={state}", self.artisan).json()["results"]]  # noqa: E731
        self.assertEqual((tab("new"), tab("quoted"), tab("closed")), ([new], [quoted], []))
        self.assertEqual(self.call("get", f"{SHOP}?state=draft", self.artisan).status_code, 400)
        r = self.call("get", f"{SHOP}{new}/", self.artisan).json()
        self.assertEqual((r["budget_iqd"], r["quantity"], r["actions"], r["expected_revision"], r["versions_left"]), (40000, 2, ["quote", "decline"], 0, 5))
        self.assertEqual(r["rules"], {"max_versions": 5, "max_completion_days": 180, "default_valid_days": 3, "max_valid_days": 14})
        body = str(r)
        for private in (self.me.email, self.me.phone_number, self.me.full_name, "customorders/requests"):
            self.assertNotIn(private, body)  # nothing names or reaches the Customer
        with CaptureQueriesContext(connection) as few:
            self.call("get", f"{SHOP}?state=new", self.artisan)
        for _ in range(2):  # two more Customers (each may keep 2 open requests with a shop)
            other = account("customer")
            self.assertEqual(self.act(self.create(other)["id"], "submit", other).status_code, 200)
        with CaptureQueriesContext(connection) as more:
            self.assertEqual(len(self.call("get", f"{SHOP}?state=new", self.artisan).json()["results"]), 3)
        self.assertEqual(len(few), len(more))


class ShopAccessTests(ShopCase):
    def test_another_shop_or_role_gets_nothing(self):
        rid = self.submitted_id()
        image = self.call("get", f"{API}{rid}/", self.me).json()["images"]
        rival = self.approved_artisan()
        for who, code in ((rival, 404), (self.me, 403), (account("customer"), 403), (self.boss, 403), (None, 401)):
            for method, url, body in (
                ("get", f"{SHOP}{rid}/", None), ("post", f"{SHOP}{rid}/quote/", {**QUOTE, "expected_revision": 0}),
                ("post", f"{SHOP}{rid}/decline/", {"reason": "no"}),
            ):  # fmt: skip
                self.assertEqual(self.call(method, url, who, body).status_code, code, (who, url))
        self.assertEqual(self.call("get", SHOP, rival).json()["results"], [])
        self.assertEqual(image, [])
        draft = self.create()
        self.assertEqual(self.call("get", f"{SHOP}{draft['id']}/", self.artisan).status_code, 404)  # a draft is the Customer's
        self.assertEqual(CustomRequest.objects.get(pk=rid).status, "submitted")

    def test_pictures_are_reached_only_once_submitted_and_only_by_this_shop(self):
        made = self.create()
        url = self.picture(made["id"]).json()["images"][0]["url"]
        self.assertEqual(self.call("get", url, self.artisan).status_code, 404)
        self.act(made["id"], "submit")
        shown = self.call("get", f"{SHOP}{made['id']}/", self.artisan).json()["images"][0]["url"]
        self.assertEqual(shown, url)
        got = self.call("get", url, self.artisan)
        self.assertEqual((got.status_code, got["Cache-Control"]), (200, "private, no-store"))
        self.assertEqual(self.call("get", url, self.approved_artisan()).status_code, 404)


class QuoteTests(ShopCase):
    def test_versions_rules_and_the_expected_revision(self):
        rid = self.submitted_id()
        for bad, field in (({"unit_price_iqd": 0}, "unit_price_iqd"), ({"unit_price_iqd": 1.5}, "unit_price_iqd"),
                           ({"completion_days": 181}, "completion_days"), ({"terms": "x" * 1001}, "terms"),
                           ({"valid_days": 15}, "valid_days"), ({"quantity": 9}, "quantity")):  # fmt: skip
            r = self.quote(rid, **bad)
            self.assertEqual((r.status_code, field in r.json()["error"]["codes"]), (400, True), bad)
        self.assertEqual(self.codes(self.call("post", f"{SHOP}{rid}/quote/", self.artisan, QUOTE)).get("expected_revision"), ["invalid"])
        first = self.quote(rid).json()
        self.assertEqual((first["status"], first["quotes"][0]["quantity"], first["expected_revision"], first["actions"]),
                         ("quoted", 2, 1, ["quote", "withdraw_quote", "decline"]))  # fmt: skip
        self.assertEqual(self.codes(self.quote(rid, 0))["_"], "quote_changed")  # a repeated tap makes no second version
        for seen in range(1, 5):
            self.assertEqual(self.quote(rid, seen, unit_price_iqd=20000 + seen).status_code, 200)
        last = self.call("get", f"{SHOP}{rid}/", self.artisan).json()
        self.assertEqual(([q["status"] for q in last["quotes"]], last["actions"]), (["offered"] + ["superseded"] * 4, ["withdraw_quote", "decline"]))
        self.assertEqual(self.codes(self.quote(rid, 5))["_"], "quote_limit")
        self.assertEqual([q.unit_price_iqd for q in Quote.objects.filter(request_id=rid).order_by("revision")], [25000, 20001, 20002, 20003, 20004])

    def test_validity_never_outlives_the_request(self):
        rid = self.submitted_id()
        r = self.quote(rid, valid_days=14).json()
        self.assertEqual(r["quotes"][0]["valid_until"], r["expires_at"])

    def test_withdraw_and_decline(self):
        rid = self.submitted_id()
        quote = self.quote(rid).json()["quotes"][0]["id"]
        r = self.call("post", f"{SHOP}{rid}/quotes/{quote}/withdraw/", self.artisan, {})
        self.assertEqual((r.status_code, r.json()["status"], r.json()["actions"]), (200, "submitted", ["quote", "decline"]))
        self.assertEqual(self.call("post", f"{SHOP}{rid}/quotes/{quote}/withdraw/", self.artisan, {}).status_code, 200)  # repeat
        self.assertEqual(self.codes(self.call("post", f"{SHOP}{rid}/decline/", self.artisan, {}))["reason"], ["required"])
        r = self.call("post", f"{SHOP}{rid}/decline/", self.artisan, {"reason": "Not this month"})
        self.assertEqual((r.json()["status"], r.json()["decline_reason"], r.json()["actions"]), ("declined", "Not this month", []))
        self.assertEqual(self.codes(self.quote(rid, 1))["_"], "request_declined")  # never revived
        self.assertEqual(self.codes(self.call("post", f"{SHOP}{rid}/decline/", self.artisan, {"reason": "x", "extra": 1})).get("extra"), ["unknown_field"])

    def test_an_expired_request_cannot_be_revived(self):
        rid = self.submitted_id()
        row = CustomRequest.objects.get(pk=rid)
        services.lapse(rid, now=row.expires_at + timedelta(seconds=1))
        r = self.call("get", f"{SHOP}{rid}/", self.artisan).json()
        self.assertEqual((r["status"], r["actions"]), ("expired", []))
        self.assertEqual(self.codes(self.quote(rid))["_"], "request_expired")
        self.assertEqual(self.codes(self.call("post", f"{SHOP}{rid}/decline/", self.artisan, {"reason": "x"}))["_"], "request_expired")


class ShopStateTests(ShopCase):
    def test_closed_and_away_shops_quote_restricted_ones_only_close(self):
        rid = self.submitted_id()
        for state in ("closed", "vacation"):
            BusinessProfile.objects.filter(pk=self.shop.pk).update(availability=state)
            self.assertIn("quote", self.call("get", f"{SHOP}{rid}/", self.artisan).json()["actions"])
        BusinessProfile.objects.filter(pk=self.shop.pk).update(availability="closed")
        quote = self.quote(rid).json()["quotes"][0]["id"]
        artisan_services.set_restriction(User.objects.get(pk=self.boss.pk), self.shop.pk, "x")
        r = self.call("get", f"{SHOP}{rid}/", self.artisan).json()
        self.assertEqual(r["actions"], ["withdraw_quote", "decline"])  # no new quotation
        self.assertEqual(self.codes(self.quote(rid, 1))["_"], "selling_restricted")
        self.assertEqual(self.call("post", f"{SHOP}{rid}/quotes/{quote}/withdraw/", self.artisan, {}).status_code, 200)
        self.assertEqual(self.call("post", f"{SHOP}{rid}/decline/", self.artisan, {"reason": "Closing"}).json()["status"], "declined")

    def test_a_lost_role_ends_access(self):
        rid = self.submitted_id()
        User.objects.filter(pk=self.artisan.pk).update(is_artisan=False)
        self.assertEqual(self.call("get", f"{SHOP}{rid}/", self.artisan).status_code, 403)


class CustomerDeclineTests(ShopCase):
    def test_the_customer_declines_the_offer_with_a_note(self):
        rid = self.submitted_id()
        r = self.quote(rid).json()
        quote = r["quotes"][0]["id"]
        mine = self.call("get", f"{API}{rid}/", self.me).json()
        self.assertEqual(mine["actions"], ["accept_quote", "decline_quote"])
        r = self.call("post", f"{API}{rid}/quotes/{quote}/decline/", self.me, {"note": "A little lower, please"})
        self.assertEqual((r.status_code, r.json()["status"], r.json()["quotes"][0]["status"], r.json()["actions"]), (200, "submitted", "declined", []))
        self.assertEqual(r.json()["timeline"][-2]["note"], "A little lower, please")
        self.assertEqual(self.call("post", f"{API}{rid}/quotes/{quote}/decline/", self.me, {}).status_code, 200)  # a repeat
        shop = self.call("get", f"{SHOP}{rid}/", self.artisan).json()
        self.assertEqual([e["note"] for e in shop["timeline"] if e["status"] == "declined"], ["A little lower, please"])
        self.assertEqual(self.codes(self.call("post", f"{API}{rid}/quotes/{quote}/decline/", self.me, {"note": "x" * 501}))["note"], ["too_long"])
        self.assertEqual(self.codes(self.call("post", f"{API}{rid}/quotes/{quote}/decline/", self.me, {"price": 1}))["price"], ["unknown_field"])
        self.assertEqual(self.call("post", f"{API}{rid}/quotes/{quote}/decline/", account("customer"), {}).status_code, 404)
        self.assertEqual(self.call("post", f"{API}{rid}/quotes/{quote}/decline/", self.artisan, {}).status_code, 404)

    def test_an_expired_quotation_cannot_be_declined(self):
        rid = self.submitted_id()
        quote = self.quote(rid).json()["quotes"][0]
        with mock.patch("customorders.services.timezone.now", return_value=timezone.now() + timedelta(days=4)):
            r = self.call("post", f"{API}{rid}/quotes/{quote['id']}/decline/", self.me, {})
        self.assertEqual(self.codes(r)["_"], "quote_expired")


class ShopNoticeTests(ShopCase):
    def test_the_shop_counter_and_scope_are_separate(self):
        rid = self.submitted_id()
        me = self.call("get", "/api/artisans/me/", self.artisan).json()
        self.assertEqual((me["unread_shop_custom_notices"], me["unread_custom_notices"], me["unread_shop_order_notices"]), (1, 0, 0))
        notes = self.call("get", "/api/artisans/notifications/?scope=shop_custom", self.artisan).json()
        self.assertEqual([(n["kind"], n["message"]) for n in notes], [("shop_custom_new", f"CR-{rid:06d}")])
        self.assertNotIn("shop_custom_new", [n["kind"] for n in self.call("get", "/api/artisans/notifications/", self.artisan).json()])
        self.assertEqual([n["kind"] for n in self.call("get", "/api/artisans/notifications/?scope=custom", self.artisan).json()], [])
        self.call("post", "/api/artisans/notifications/?scope=shop_custom", self.artisan)
        self.assertEqual(Notification.objects.filter(user=self.artisan, kind__startswith="shop_custom_", read_at=None).count(), 0)
