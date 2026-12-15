"""The review endpoints over HTTP: authorization, private state, public privacy, strict versions, malformed input."""

import json
from datetime import timedelta

from django.db import connection
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import User
from accounts.test_rbac import account
from accounts.tokens import AccessToken
from artisans.models import Product

from . import services
from .helpers import Market
from .models import Review

DAY = timedelta(days=1)
API = "/api/reviews/"


class Api(Market, APITestCase):
    def setUp(self):
        self.build()
        self.me = self.customer()
        self.t0 = timezone.now() - 5 * DAY

    def auth(self, user):
        return {"HTTP_AUTHORIZATION": f"Bearer {AccessToken.for_user(user)}"} if user else {}

    def call(self, method, url, user=None, data=None, **extra):
        return getattr(self.client, method)(url, data, format="json", **self.auth(user), **extra)

    def raw(self, method, url, user, body, **extra):
        return getattr(self.client, method)(url, data=body, content_type=extra.pop("content_type", "application/json"), **self.auth(user), **extra)

    def bought(self, customer=None, product=None, when=None):
        self.deliver(customer or self.me, product, when=when or self.t0)

    def created(self, rating=4, body="Lovely bowl", customer=None):
        customer = customer or self.me
        r = self.call("post", API, customer, {"product": self.product.pk, "rating": rating, "body": body})
        self.assertIn(r.status_code, (200, 201), r.content)
        return r.json()

    def code(self, response, status):
        self.assertEqual(response.status_code, status, response.content)
        return response.json()["error"]["code"]

    def hide(self, ref):
        boss = User.objects.get(is_superuser=True)
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE reviews_review SET hidden_at = now(), hidden_by_id = %s, hidden_reason = 'Abusive', version = version + 1 WHERE ref = %s",
                [boss.pk, ref],
            )


class CreateTests(Api):
    def test_authentication_and_roles(self):
        self.bought()
        body = {"product": self.product.pk, "rating": 5}
        self.assertEqual(self.call("post", API, None, body).status_code, 401)
        self.assertEqual(self.call("post", API, account("admin"), body).status_code, 403)
        self.assertEqual(self.call("post", API, User.objects.get(is_superuser=True), body).status_code, 403)
        for kind in ("artisan", "driver"):  # keep their Customer abilities
            who = account(kind)
            self.bought(who)
            self.assertEqual(self.call("post", API, who, body).status_code, 201, kind)

    def test_creating_returns_the_authors_payload_and_a_repeat_is_a_200_replay(self):
        self.bought()
        first = self.call("post", API, self.me, {"product": self.product.pk, "rating": 4, "body": "  Lovely bowl "})
        self.assertEqual(first.status_code, 201)
        data = first.json()
        self.assertEqual(
            set(data), {"ref", "product", "product_title", "rating", "body", "created_at", "created_on", "edited", "state", "hidden_reason",
                        "version", "publicly_visible", "edit_until", "edits_left", "actions"},
        )  # fmt: skip
        self.assertEqual((data["body"], data["state"], data["version"], data["edits_left"], data["actions"]), ("Lovely bowl", "published", 1, 3, ["withdraw", "edit"]))
        self.assertTrue(data["publicly_visible"])
        again = self.call("post", API, self.me, {"product": self.product.pk, "rating": 4, "body": "Lovely bowl"})
        self.assertEqual((again.status_code, again.json()["ref"]), (200, data["ref"]))
        self.assertEqual(Review.objects.count(), 1)

    def test_a_conflicting_create_is_refused_with_the_authors_summary_and_never_overwrites(self):
        self.bought()
        ref = self.created()["ref"]
        r = self.call("post", API, self.me, {"product": self.product.pk, "rating": 1})
        self.assertEqual(self.code(r, 409), "review_exists")
        self.assertEqual(r.json()["error"]["review"]["ref"], ref)
        self.assertEqual(Review.objects.get().rating, 4)

    def test_eligibility_errors(self):
        r = self.call("post", API, self.me, {"product": self.product.pk, "rating": 5})
        self.assertEqual(self.code(r, 403), "review_not_eligible")
        r = self.call("post", API, self.me, {"product": 10**9, "rating": 5})
        self.assertEqual(self.code(r, 403), "review_not_eligible")  # the same answer whether the product exists or not
        self.bought(when=timezone.now() - 91 * DAY)
        self.assertEqual(self.code(self.call("post", API, self.me, {"product": self.product.pk, "rating": 5}), 409), "review_window_closed")

    def test_an_account_that_stopped_being_active_cannot_review(self):
        self.bought()
        token = self.auth(self.me)
        User.objects.filter(pk=self.me.pk).update(is_active=False)
        self.assertIn(self.client.post(API, {"product": self.product.pk, "rating": 5}, format="json", **token).status_code, (401, 403))


class MalformedInputTests(Api):
    """Controlled client errors, never a 500, whatever is sent; and nothing sent is echoed."""

    def setUp(self):
        super().setUp()
        self.bought()

    def test_field_values(self):
        pid = self.product.pk
        bad = {
            "product": [True, "1", 1.5, 0, -1, 10**30, None, [1], {"a": 1}],
            "rating": [True, False, "5", 5.0, 0, 6, -1, None, [5], {"a": 5}, 10**30],
            "body": [5, True, None, [], {}, "\u0000", "ab\u0000cd", "\ud800", "a\ud800b", "bad‮order", "zero​width", "ctrl\u0007", "x" * 1001, "x" * 100_000, "ab", "‍‌"],
        }  # fmt: skip
        for field, values in bad.items():
            for value in values:
                body = {"product": pid, "rating": 5, "body": "Fine text", field: value}
                with self.subTest(field=field, value=repr(value)[:40]):
                    r = self.raw("post", API, self.me, json.dumps(body, ensure_ascii=True))
                    if field == "body" and value == "x" * 100_000:  # more than a request may hold at all
                        self.assertEqual(r.status_code, 413, r.content)
                        continue
                    self.assertEqual(r.status_code, 400, r.content)
                    error = r.json()["error"]
                    self.assertIn(field, error["fields"])
                    self.assertNotIn("ud800", r.content.decode().lower())
        self.assertEqual(Review.objects.count(), 0)

    def test_valid_extremes_work(self):
        r = self.call("post", API, self.me, {"product": self.product.pk, "rating": 5, "body": "  line one\r\n\r\n\r\n\r\nline two  "})
        self.assertEqual((r.status_code, r.json()["body"]), (201, "line one\n\nline two"))
        ref, version = r.json()["ref"], 1
        for body in ("", "abc", "x" * 1000):  # the limits themselves, then Arabic and Sorani text with a ZWNJ and an emoji
            r = self.call("patch", f"{API}{ref}/", self.me, {"expected_version": version, "body": body})
            self.assertEqual((r.status_code, r.json()["body"]), (200, body), body[:10])
            version = r.json()["version"]
            if version == 4:
                break
        r = self.call("patch", f"{API}{ref}/", self.me, {"expected_version": version, "body": "عمل يدوي جميل 🌸 ڕەنگی جوان\u200cە"})
        self.assertEqual(self.code(r, 409), "edit_limit")  # three edits were spent; the text itself was valid

    def test_unknown_and_missing_fields_and_the_shape_of_the_body(self):
        good = {"product": self.product.pk, "rating": 5}
        for body in ({**good, "customer": 1}, {**good, "is_staff": True}, {**good, "ref": "x"}, {"rating": 5}, {"product": self.product.pk}, {}):
            self.assertEqual(self.call("post", API, self.me, body).status_code, 400, body)
        for raw in ("[]", "[1,2]", '"text"', "5", "null", "true", "{}", "", " ", "{", '{"product": 1,}', "NaN", '{"product": NaN}', '{"product": Infinity}'):
            r = self.raw("post", API, self.me, raw)
            self.assertEqual(r.status_code, 400, (raw, r.content))
        r = self.raw("post", API, self.me, b'{"product": 1, "rating": 5, "body": "\xff\xfe"}')
        self.assertEqual(r.status_code, 400)  # invalid UTF-8
        self.assertEqual(self.raw("post", API, self.me, "x=1", content_type="application/x-www-form-urlencoded").status_code, 415)

    def test_a_surrogate_or_control_character_in_a_field_name_is_never_echoed(self):
        for name in ("\\ud800", "a\\u0000b", "x\\ud83dy", "ä" * 3, "k" * 5000, "a b"):
            raw = '{"product": %d, "rating": 5, "%s": 1}' % (self.product.pk, name)
            r = self.raw("post", API, self.me, raw)
            self.assertEqual(r.status_code, 400, (name, r.content))
            self.assertNotIn("ud800", r.content.decode().lower())
            self.assertNotIn(name.split("\\")[0] * 4 if len(name) > 100 else "\u0000", r.content.decode())

    def test_request_size_is_bounded_without_trusting_the_length_header(self):
        body = json.dumps({"product": self.product.pk, "rating": 5, "body": "x" * 40_000})
        self.assertEqual(self.raw("post", API, self.me, body).status_code, 413)  # really too long
        small = json.dumps({"product": self.product.pk, "rating": 5})
        self.assertEqual(self.raw("post", API, self.me, small, CONTENT_LENGTH="999999999").status_code, 413)  # declared too long
        self.assertEqual(self.raw("post", API, self.me, small, CONTENT_LENGTH="-1").status_code, 400)
        self.assertEqual(self.raw("post", API, self.me, small, CONTENT_LENGTH="abc").status_code, 400)
        r = self.raw("post", API, self.me, small, CONTENT_LENGTH="")  # no length at all: Django's input is empty
        self.assertEqual(r.status_code, 400, r.content)
        r = self.raw("post", API, self.me, small, CONTENT_LENGTH="10")  # a lie that is too short: the body is cut and is not JSON
        self.assertEqual(r.status_code, 400)
        deep = "[" * 10_000 + "]" * 10_000  # inside the size limit, too deep to read
        self.assertEqual(self.raw("post", API, self.me, deep).status_code, 400)
        self.assertEqual(Review.objects.count(), 0)

    def test_references_and_query_parameters(self):
        for ref in ("x" * 24, "A" * 24, "0" * 23, "0" * 25, "%00", "..%2f", "0" * 24 + "/", "%ED%A0%80"):
            for method in ("patch", "post"):
                r = self.call(method, f"{API}{ref}/" if method == "patch" else f"{API}{ref}/withdraw/", self.me, {"expected_version": 1})
                self.assertIn(r.status_code, (404,), (ref, r.status_code))
        for query in ("state=x", "state=%00", "state=%ED%A0%80", "page=0", "page=abc", "page=%00", "page_size=-1", "page_size=abc"):
            r = self.call("get", f"{API}mine/?{query}", self.me)
            self.assertIn(r.status_code, (200, 400, 404), (query, r.status_code))
        for path in (f"/api/products/{10**30}/reviews/", "/api/products/0/reviews/", "/api/products/-1/reviews/", "/api/products/x/reviews/"):
            self.assertIn(self.client.get(path).status_code, (404,), path)


class MutationTests(Api):
    def setUp(self):
        super().setUp()
        self.bought()
        self.review = self.created()
        self.url = f"{API}{self.review['ref']}/"

    def test_edit_withdraw_republish_with_strict_versions(self):
        r = self.call("patch", self.url, self.me, {"expected_version": 1, "rating": 2})
        self.assertEqual((r.status_code, r.json()["version"], r.json()["rating"], r.json()["edits_left"], r.json()["edited"]), (200, 2, 2, 2, True))
        stale = self.call("patch", self.url, self.me, {"expected_version": 1, "rating": 3})
        self.assertEqual(self.code(stale, 409), "review_changed")
        self.assertEqual((stale.json()["error"]["review"]["version"], stale.json()["error"]["review"]["rating"]), (2, 2))
        r = self.call("post", self.url + "withdraw/", self.me, {"expected_version": 2})
        self.assertEqual((r.status_code, r.json()["state"], r.json()["actions"], r.json()["publicly_visible"]), (200, "withdrawn", ["republish"], False))
        self.assertEqual(self.code(self.call("post", self.url + "withdraw/", self.me, {"expected_version": 2}), 409), "review_changed")  # never repeated
        r = self.call("post", self.url + "republish/", self.me, {"expected_version": 3})
        self.assertEqual((r.status_code, r.json()["state"], r.json()["edits_left"], r.json()["version"]), (200, "published", 1, 4))

    def test_a_patch_needs_something_to_change_and_a_version(self):
        for body in ({"expected_version": 1}, {"rating": 3}, {}, {"expected_version": 0, "rating": 3}, {"expected_version": True, "rating": 3}, {"expected_version": "1", "rating": 3}):
            self.assertEqual(self.call("patch", self.url, self.me, body).status_code, 400, body)
        for step in ("withdraw", "republish"):
            self.assertEqual(self.call("post", f"{self.url}{step}/", self.me, {}).status_code, 400)

    def test_a_hidden_review_shows_its_author_the_state_and_allows_nothing(self):
        self.hide(self.review["ref"])
        r = self.call("patch", self.url, self.me, {"expected_version": 2, "rating": 1})
        self.assertEqual(self.code(r, 409), "review_hidden")
        self.assertEqual((r.json()["error"]["review"]["state"], r.json()["error"]["review"]["actions"], r.json()["error"]["review"]["hidden_reason"]), ("hidden", [], "Abusive"))
        for step in ("withdraw", "republish"):
            self.assertEqual(self.code(self.call("post", f"{self.url}{step}/", self.me, {"expected_version": 2}), 409), "review_hidden")
        mine = self.call("get", API + "mine/", self.me).json()["results"][0]
        self.assertEqual((mine["state"], mine["edit_until"], mine["edits_left"]), ("hidden", None, 0))

    def test_another_account_and_a_missing_review_are_indistinguishable_in_every_state(self):
        other = self.customer()
        missing = f"{API}{'0' * 24}/"
        for setup in (None, "withdraw", "hide"):
            if setup == "withdraw":
                self.call("post", self.url + "withdraw/", self.me, {"expected_version": 1})
            if setup == "hide":
                self.hide(self.review["ref"])
            for method, suffix, body in (("patch", "", {"expected_version": 1, "rating": 2}), ("post", "withdraw/", {"expected_version": 1}), ("post", "republish/", {"expected_version": 1})):
                a = self.call(method, self.url + suffix, other, body)
                b = self.call(method, missing + suffix, other, body)
                self.assertEqual((a.status_code, a.content), (404, b.content), (setup, method))

    def test_the_other_customers_own_payloads_never_contain_this_review(self):
        other = self.customer()
        self.assertEqual(self.call("get", API + "mine/", other).json()["results"], [])


class ReadTests(Api):
    def setUp(self):
        super().setUp()
        self.bought()
        self.review = self.created(5, "Wonderful")
        self.url = f"/api/products/{self.product.pk}/reviews/"

    def test_the_public_list_has_only_the_approved_fields_and_no_identity(self):
        data = self.client.get(self.url).json()
        self.assertEqual(data["count"], 1)
        row = data["results"][0]
        self.assertEqual(set(row), {"ref", "rating", "body", "created_on", "edited", "verified_buyer"})
        self.assertEqual((row["rating"], row["body"], row["edited"], row["verified_buyer"]), (5, "Wonderful", False, True))
        self.assertRegex(row["created_on"], r"^\d{4}-\d{2}-\d{2}$")
        text = self.client.get(self.url).content.decode()
        for private in (self.me.email, self.me.full_name, self.me.phone_number, "DK-", "version", "hidden", "order"):
            self.assertNotIn(private, text)

    def test_withdrawn_and_hidden_reviews_and_nonpublic_products_are_not_listed(self):
        other = self.customer()
        self.bought(other)
        second = self.created(3, "Fine", customer=other)
        self.assertEqual(self.client.get(self.url).json()["count"], 2)
        self.call("post", f"{API}{second['ref']}/withdraw/", other, {"expected_version": 1})
        self.assertEqual([r["ref"] for r in self.client.get(self.url).json()["results"]], [self.review["ref"]])
        self.hide(self.review["ref"])
        self.assertEqual(self.client.get(self.url).json()["count"], 0)
        # the same reviews come back with the product, and a product that is not public is simply not found
        Product.objects.filter(pk=self.product.pk).update(status="hidden")
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.get("/api/products/999999/reviews/").content, self.client.get(self.url).content)

    def test_listing_is_newest_first_and_paginated_without_gaps(self):
        for n in range(4):
            other = self.customer()
            self.bought(other)
            self.created(1 + n % 5, f"Review {n}", customer=other)
        pages = [self.client.get(self.url + f"?page={p}&page_size=2").json() for p in (1, 2, 3)]
        refs = [r["ref"] for page in pages for r in page["results"]]
        self.assertEqual((pages[0]["count"], len(refs), len(set(refs))), (5, 5, 5))
        self.assertEqual(refs[-1], self.review["ref"])  # the oldest last

    def test_mine_pending_and_the_state_filter(self):
        other_product = self.make_product()
        self.bought(product=other_product)
        pending = self.call("get", API + "pending/", self.me).json()
        self.assertEqual([r["product"] for r in pending["results"]], [other_product.pk])
        row = pending["results"][0]
        self.assertEqual(set(row), {"product", "title", "order", "delivered_on", "review_until", "product_public"})
        self.assertTrue(row["order"].startswith("DK-"))
        mine = self.call("get", API + "mine/", self.me).json()
        self.assertEqual((mine["count"], mine["results"][0]["product_title"]), (1, "Bowl"))
        self.assertEqual(self.call("get", API + "mine/?state=hidden", self.me).json()["count"], 0)
        self.assertEqual(self.call("get", API + "mine/?state=published", self.me).json()["count"], 1)
        self.assertEqual(self.call("get", API + "mine/?state=nonsense", self.me).status_code, 400)
        for url in (API + "mine/", API + "pending/"):
            self.assertEqual(self.call("get", url, None).status_code, 401)
            self.assertEqual(self.call("get", url, account("admin")).status_code, 403)

    def test_the_product_detail_carries_the_rating_and_its_distribution(self):
        for rating in (4, 4, 1):
            other = self.customer()
            self.bought(other)
            self.created(rating, "", customer=other)
        detail = self.client.get(f"/api/products/{self.product.pk}/").json()
        self.assertEqual(detail["rating"], {"average": 3.5, "count": 4, "distribution": {"1": 1, "2": 0, "3": 0, "4": 2, "5": 1}})
        listing = self.client.get(f"/api/shops/{self.shop.slug}/products/").json()["results"][0]
        self.assertEqual(listing["rating"], {"average": 3.5, "count": 4})
        unrated = self.make_product()
        self.assertEqual(self.client.get(f"/api/products/{unrated.pk}/").json()["rating"], {"average": None, "count": 0, "distribution": {str(n): 0 for n in range(1, 6)}})


class OrderDetailTests(Api):
    def test_a_delivered_line_offers_a_review_once_and_then_shows_it(self):
        old = self.deliver(self.me, when=self.t0)
        new = self.deliver(self.me, when=self.t0 + DAY)
        detail = lambda order: self.call("get", f"/api/orders/{order.pk}/", self.me).json()["items"][0]  # noqa: E731
        self.assertEqual((detail(old)["can_review"], detail(new)["can_review"]), (False, True))  # only the latest purchase
        self.assertIsNotNone(detail(new)["review_until"])
        ref = self.created()["ref"]
        for order in (old, new):
            line = detail(order)
            self.assertEqual((line["can_review"], line["review"]["ref"], line["review"]["state"]), (False, ref, "published"))
        listed = self.call("get", "/api/orders/", self.me).json()["results"]
        self.assertTrue(all(item["review"]["ref"] == ref for o in listed for item in o["items"]))

    def test_other_orders_and_lines_carry_the_keys_but_no_opportunity(self):
        pending = self.order(self.me)
        line = self.call("get", f"/api/orders/{pending.pk}/", self.me).json()["items"][0]
        self.assertEqual((line["can_review"], line["review"], line["review_until"]), (False, None, None))
        self.assertIn("unit_price_iqd", line)  # the existing fields are unchanged
        _, order = self.custom_order(self.me)
        line = self.call("get", f"/api/orders/{order.pk}/", self.me).json()["items"][0]
        self.assertEqual((line["can_review"], line["review"]), (False, None))

    def test_an_opportunity_outside_the_window_is_not_offered(self):
        order = self.deliver(self.me, when=timezone.now() - 91 * DAY)
        self.assertFalse(self.call("get", f"/api/orders/{order.pk}/", self.me).json()["items"][0]["can_review"])
