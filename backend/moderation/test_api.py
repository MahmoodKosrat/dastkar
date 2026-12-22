"""The report and moderation endpoints over HTTP: who may call what, the exact contracts, idempotent retries, malformed
input, privacy of My reports, the Super Admin's queue and review moderation, and the author's view of a reported or
hidden review."""

import json
from unittest import mock

from dastkar.throttling import prune
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase
from rest_framework.throttling import ScopedRateThrottle

from accounts.test_rbac import account
from accounts.tokens import AccessToken
from artisans import products as product_services
from artisans.models import BusinessProfile
from messaging.helpers import key
from reviews.models import Review
from reviews.views import MESSAGES

from .helpers import Moderated
from .models import DAILY_LIMIT, Report

REPORTS, MINE, ADMIN = "/api/reports/", "/api/reports/mine/", "/api/admin/"
MINE_KEYS = {"ref", "target", "label", "reason", "created_at", "status", "can_withdraw"}


class Api(Moderated, APITestCase):
    def setUp(self):
        prune(everything=True)
        self.world()

    def auth(self, user):
        return {"HTTP_AUTHORIZATION": f"Bearer {AccessToken.for_user(user)}"} if user else {}

    def call(self, method, url, user=None, data=None, **extra):
        return getattr(self.client, method)(url, data, format="json", **self.auth(user), **extra)

    def raw(self, method, url, user, body, **extra):
        return getattr(self.client, method)(url, data=body, content_type="application/json", **self.auth(user), **extra)

    def post_report(self, user=None, kind="product", target=None, reason=None, details="", key_=None, **extra):
        reason = reason or {"product": "inappropriate", "shop": "inappropriate", "review": "abusive"}[kind]
        return self.call("post", REPORTS, user or self.me, self.body(kind, target, reason, details), HTTP_IDEMPOTENCY_KEY=key_ or key(), **extra)

    def code(self, response, status):
        self.assertEqual(response.status_code, status, response.content)
        return response.json()["error"]["code"]


class ReporterApi(Api):
    def test_who_may_call(self):
        for method, url in (("post", REPORTS), ("get", MINE), ("post", f"{REPORTS}{'a' * 24}/withdraw/")):
            self.assertEqual(self.call(method, url, None, {}).status_code, 401, url)
            for who in (account("admin"), self.boss_user):
                self.assertEqual(self.call(method, url, who, {}, HTTP_IDEMPOTENCY_KEY=key()).status_code, 403, url)

    def test_filing_returns_the_reporters_summary_and_nothing_else(self):
        for kind, shape in (("product", {"type": "product", "id": self.product.pk}), ("shop", {"type": "shop", "slug": self.shop.slug}), ("review", {"type": "review", "ref": self.review.ref})):
            who = self.customer()
            response = self.post_report(who, kind)
            self.assertEqual(response.status_code, 201, response.content)
            body = response.json()
            self.assertEqual(set(body), MINE_KEYS)
            self.assertEqual((body["target"], body["status"], body["can_withdraw"]), (shape, "open", True))
            self.assertEqual(len(body["ref"]), 24)
        # a review's label names the product only: no text, rating or reviewer
        self.assertEqual(body["label"], self.product.title)
        self.assertNotIn(self.review.body, json.dumps(body))
        self.assertNotIn(self.author.full_name, json.dumps(body))

    def test_the_idempotency_key_is_required_and_checked(self):
        for header in ({}, {"HTTP_IDEMPOTENCY_KEY": ""}, {"HTTP_IDEMPOTENCY_KEY": "short"}, {"HTTP_IDEMPOTENCY_KEY": "x" * 65}, {"HTTP_IDEMPOTENCY_KEY": "has spaces in it!!"}):
            response = self.call("post", REPORTS, self.me, self.body("product"), **header)
            self.assertEqual(response.status_code, 400, header)
            self.assertIn("idempotency_key", response.json()["error"]["fields"])
        self.assertEqual(Report.objects.count(), 0)

    def test_retries_replay_conflicts_and_duplicates(self):
        k = key()
        first = self.post_report(key_=k)
        again = self.post_report(key_=k)
        self.assertEqual((first.status_code, again.status_code, again.json()["ref"]), (201, 200, first.json()["ref"]))
        self.assertEqual(self.code(self.post_report(key_=k, reason="unsafe"), 409), "idempotency_conflict")
        duplicate = self.post_report(key_=key())
        self.assertEqual(self.code(duplicate, 409), "already_reported")
        self.assertEqual(duplicate.json()["error"]["report"]["ref"], first.json()["ref"])  # the reporter's own report, nothing more
        self.assertEqual(Report.objects.count(), 1)

    def test_your_own_content_and_every_unavailable_target_answer_as_documented(self):
        self.assertEqual(self.code(self.post_report(self.owner, "product"), 403), "own_content")
        self.assertEqual(self.code(self.post_report(self.owner, "shop"), 403), "own_content")
        self.assertEqual(self.code(self.post_report(self.author, "review"), 403), "own_content")
        missing = self.post_report(self.me, "product", self.product.pk + 999)
        product_services.remove_product(self.boss_user, self.product.pk, "Not allowed")
        removed = self.post_report(self.me, "product")
        self.assertEqual((missing.status_code, removed.status_code), (404, 404))
        self.assertEqual(missing.json(), removed.json())  # a missing and a removed product are the same answer
        self.assertEqual(self.code(self.post_report(self.owner, "product"), 404), "not_found")  # own but not public: no own_content
        BusinessProfile.objects.filter(pk=self.shop.pk).update(restricted_at=self.base)
        self.assertEqual(self.post_report(self.me, "shop").status_code, 404)
        self.assertEqual(Report.objects.count(), 0)

    def test_malformed_input_is_a_400_and_never_echoed(self):
        k = {"HTTP_IDEMPOTENCY_KEY": key()}
        for body in ("not json", "[]", "7", '{"target_type": "product", "target": 1, "reason": "SECRETREASON"}', '{"target_type": "SECRETTYPE", "target": 1, "reason": "x"}'):
            response = self.raw("post", REPORTS, self.me, body, **k)
            self.assertEqual(response.status_code, 400, body)
            self.assertNotIn("SECRET", response.content.decode())
        response = self.raw("post", REPORTS, self.me, json.dumps({**self.body("product"), "SECRETFIELD!": 1}), **k)
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("SECRETFIELD", response.content.decode())
        big = json.dumps({**self.body("product"), "details": "x" * 40000})
        self.assertEqual(self.raw("post", REPORTS, self.me, big, **k).status_code, 413)
        bad = json.dumps({**self.body("product", reason="other"), "details": "bad\u0000text"})
        self.assertEqual(self.raw("post", REPORTS, self.me, bad, **k).status_code, 400)
        self.assertEqual(Report.objects.count(), 0)

    def test_the_daily_limit_and_the_cooldown_over_http(self):
        products = [self.titled(f"P{n}") for n in range(DAILY_LIMIT + 1)]
        for p in products[:DAILY_LIMIT]:
            self.assertEqual(self.post_report(self.me, "product", p.pk).status_code, 201)
        self.assertEqual(self.code(self.post_report(self.me, "product", products[-1].pk), 409), "report_limit")
        who = self.customer()
        first = self.post_report(who).json()
        self.assertEqual(self.call("post", f"{REPORTS}{first['ref']}/withdraw/", who, {}).status_code, 200)
        self.assertEqual(self.code(self.post_report(who), 409), "report_cooldown")

    def test_the_throttle_counts_every_post_refused_ones_included(self):
        rates = {**ScopedRateThrottle.THROTTLE_RATES, "reports_write": "3/hour"}
        with mock.patch.object(ScopedRateThrottle, "THROTTLE_RATES", rates):
            statuses = [self.post_report(self.me, "product", self.product.pk + 999).status_code for _ in range(4)]
        self.assertEqual(statuses, [404, 404, 404, 429])

    def test_my_reports_lists_only_my_own_in_the_agreed_shape_and_filters_by_coarse_status(self):
        others = self.post_report(self.customer())
        mine = [self.post_report(self.me, kind).json() for kind in ("product", "shop", "review")]
        self.call("post", f"{REPORTS}{mine[0]['ref']}/withdraw/", self.me, {})
        self.dismiss(Report.objects.get(ref=mine[1]["ref"]))
        everything = self.call("get", MINE, self.me).json()
        self.assertEqual(everything["count"], 3)
        self.assertEqual([r["ref"] for r in everything["results"]], [m["ref"] for m in reversed(mine)])  # newest first
        self.assertTrue(all(set(r) == MINE_KEYS for r in everything["results"]))
        self.assertNotIn(others.json()["ref"], json.dumps(everything))
        status = {r["ref"]: r["status"] for r in everything["results"]}
        self.assertEqual(status, {mine[0]["ref"]: "withdrawn", mine[1]["ref"]: "closed", mine[2]["ref"]: "open"})
        self.assertEqual({r["ref"] for r in self.call("get", f"{MINE}?status=closed", self.me).json()["results"]}, {mine[1]["ref"]})
        self.assertEqual(self.call("get", f"{MINE}?status=open", self.me).json()["count"], 1)
        text = json.dumps(everything)
        for private in ("dismissed", "action_taken", "resolution", "resolver", "evidence", "Nothing wrong", "snapshot", str(self.boss_user.full_name)):
            self.assertNotIn(private, text)

    def test_my_reports_validates_its_filters_and_pages(self):
        for query in ("?status=dismissed", "?status=SECRET", "?page=0", "?page=x", "?page_size=0", "?page_size=abc", "?page=1&page_size=-1"):
            response = self.call("get", MINE + query, self.me)
            self.assertEqual(response.status_code, 400, query)
            self.assertNotIn("SECRET", response.content.decode())
        for n in range(3):
            self.post_report(self.me, "product", self.titled(f"P{n}").pk)
        page = self.call("get", MINE + "?page_size=2", self.me).json()
        self.assertEqual((page["count"], len(page["results"]), page["next"] is not None), (3, 2, True))

    def test_withdrawing_over_http(self):
        ref = self.post_report().json()["ref"]
        url = f"{REPORTS}{ref}/withdraw/"
        first = self.call("post", url, self.me, {})
        self.assertEqual((first.status_code, first.json()["status"], first.json()["can_withdraw"]), (200, "withdrawn", False))
        self.assertEqual(self.call("post", url, self.me, {}).status_code, 200)  # a replay
        self.assertEqual(self.call("post", url, self.customer(), {}).status_code, 404)  # another account's
        self.assertEqual(self.call("post", f"{REPORTS}{'f' * 24}/withdraw/", self.me, {}).status_code, 404)
        self.assertEqual(self.call("post", f"{REPORTS}not-a-ref/withdraw/", self.me, {}).status_code, 404)
        self.assertEqual(self.call("post", url, self.me, {"x": 1}).status_code, 400)

    def test_a_closed_report_cannot_be_withdrawn_and_the_answer_hides_the_outcome(self):
        ref = self.post_report(self.me, "product").json()["ref"]
        self.dismiss(Report.objects.get(ref=ref))
        response = self.call("post", f"{REPORTS}{ref}/withdraw/", self.me, {})
        self.assertEqual(self.code(response, 409), "report_closed")
        self.assertEqual(set(response.json()["error"]), {"code", "message"})

    def test_a_replay_after_the_target_is_gone_returns_the_stored_report_and_no_current_data(self):
        k = key()
        first = self.post_report(key_=k).json()
        product_services.remove_product(self.boss_user, self.product.pk, "Not allowed")
        again = self.post_report(key_=k)
        self.assertEqual((again.status_code, again.json()), (200, first))


class AdminApi(Api):
    URLS = (
        ("get", "reports/"), ("get", "reports/1/"), ("get", "reports/1/evidence/"), ("post", "reports/1/resolve/"),
        ("get", "reviews/"), ("get", "reviews/1/"), ("post", "reviews/1/hide/"), ("post", "reviews/1/restore/"),
    )  # fmt: skip

    def test_only_the_super_admin_reaches_any_of_it(self):
        regular = account("admin")  # every delegated permission, and still not enough
        artisan = account("artisan")
        for method, path in self.URLS:
            self.assertEqual(self.call(method, ADMIN + path, None, {}).status_code, 401, path)
            for who in (self.me, artisan, regular):
                self.assertEqual(self.call(method, ADMIN + path, who, {}).status_code, 403, path)
        self.assertEqual(self.call("get", ADMIN + "reports/", self.boss_user).status_code, 200)
        self.assertEqual(self.call("get", ADMIN + "reviews/", self.boss_user).status_code, 200)

    def test_the_queue_is_oldest_open_first_then_the_latest_closure_and_filters_and_pages_are_checked(self):
        a, b, c = (self.filed(self.customer(), "product") for _ in range(3))
        self.dismiss(b)
        self.dismiss(c)
        ids = [r["id"] for r in self.call("get", ADMIN + "reports/", self.boss_user).json()["results"]]
        self.assertEqual(ids, [a.pk, c.pk, b.pk])  # open first; then the closure that happened last
        only = self.call("get", ADMIN + "reports/?status=open", self.boss_user).json()
        self.assertEqual([r["id"] for r in only["results"]], [a.pk])
        shops = self.call("get", ADMIN + "reports/?target_type=shop", self.boss_user).json()
        self.assertEqual(shops["count"], 0)
        for query in ("?status=nope", "?target_type=nope", "?page=0", "?page_size=x"):
            self.assertEqual(self.call("get", ADMIN + "reports/" + query, self.boss_user).status_code, 400, query)

    def test_the_queue_does_not_query_per_row(self):
        def count(n):
            with CaptureQueriesContext(connection) as queries:
                self.call("get", ADMIN + "reports/", self.boss_user)
            return len(queries)

        for n in range(2):
            self.filed(self.customer(), "product", self.titled(f"A{n}").pk)
        few = count(2)
        for n in range(8):
            self.filed(self.customer(), "product", self.titled(f"B{n}").pk)
        self.assertEqual(count(10), few)

    def test_a_report_in_detail_carries_what_the_resolver_needs(self):
        report = self.filed(self.me, "review", reason="other", details="Insults the seller")
        self.filed(self.customer(), "review")  # another open report on the same review
        body = self.call("get", f"{ADMIN}reports/{report.pk}/", self.boss_user).json()
        self.assertEqual((body["status"], body["reason"], body["details"], body["other_open_reports"]), ("open", "other", "Insults the seller", 1))
        self.assertEqual(body["reporter"], {"id": self.me.pk, "full_name": self.me.full_name})
        self.assertEqual(body["snapshot"], {"rating": 4, "body": "Lovely bowl", "review_version": 1})
        self.assertEqual((body["target_now"]["state"], body["target_now"]["reviewer"]["id"]), ("published", self.author.pk))
        self.assertEqual(self.call("get", f"{ADMIN}reports/{report.pk + 999}/", self.boss_user).status_code, 404)

    def test_the_evidence_endpoint_lists_candidates_and_resolve_checks_again(self):
        report = self.filed(self.me, "product")
        self.assertEqual(self.call("get", f"{ADMIN}reports/{report.pk}/evidence/", self.boss_user).json(), {"results": []})
        product_services.remove_product(self.boss_user, self.product.pk, "Not handmade")
        found = self.call("get", f"{ADMIN}reports/{report.pk}/evidence/", self.boss_user).json()["results"]
        self.assertEqual([(e["action"], e["audit_action"]) for e in found], [("remove_product", "product_removed")])
        body = {"outcome": "action_taken", "action": "remove_product", "note": "Removed it", "evidence": found[0]["id"]}
        ok = self.call("post", f"{ADMIN}reports/{report.pk}/resolve/", self.boss_user, body)
        self.assertEqual((ok.status_code, ok.json()["status"], ok.json()["evidence"]["id"]), (200, "action_taken", found[0]["id"]))
        self.assertEqual(self.call("post", f"{ADMIN}reports/{report.pk}/resolve/", self.boss_user, body).status_code, 200)  # replay
        different = self.call("post", f"{ADMIN}reports/{report.pk}/resolve/", self.boss_user, {**body, "note": "Changed note"})
        self.assertEqual(self.code(different, 409), "report_closed")
        self.assertEqual(different.json()["error"]["report"]["status"], "action_taken")

    def test_resolving_over_http_dismiss_inline_hide_and_the_refusals(self):
        r1, r2 = self.filed(self.me, "review"), self.filed(self.customer(), "product")
        url = lambda r: f"{ADMIN}reports/{r.pk}/resolve/"  # noqa: E731
        self.assertEqual(self.call("post", url(r2), self.boss_user, {"outcome": "dismissed", "note": "No problem here"}).json()["status"], "dismissed")
        stale = self.call("post", url(r1), self.boss_user, {"outcome": "action_taken", "action": "hide_review", "note": "Hidden", "expected_version": 9, "hide_reason": "Abusive"})
        self.assertEqual(self.code(stale, 409), "review_changed")
        self.assertEqual(stale.json()["error"]["review"]["version"], 1)
        self.assertEqual(self.call("post", url(r1), self.boss_user, {"outcome": "dismissed"}).status_code, 400)  # the note is required
        self.assertEqual(self.call("post", url(r1), self.boss_user, {"outcome": "action_taken", "note": "Done now", "action": "hide_review", "evidence": 10**9}).status_code, 409)
        hide = {"outcome": "action_taken", "action": "hide_review", "note": "Hidden", "expected_version": 1, "hide_reason": "Abusive language"}
        done = self.call("post", url(r1), self.boss_user, hide)
        self.assertEqual((done.status_code, done.json()["status"], done.json()["resolution_note"]), (200, "action_taken", "Hidden"))
        self.assertEqual(Review.objects.get(pk=self.review.pk).hidden_reason, "Abusive language")
        self.assertEqual(self.call("post", url(r1), self.boss_user, hide).status_code, 200)  # the exact retry
        self.assertEqual(self.call("post", f"{ADMIN}reports/{r1.pk + 999}/resolve/", self.boss_user, hide).status_code, 404)

    def test_review_moderation_lists_details_hides_and_restores(self):
        other = self.reviewed(self.customer(), product=self.titled("Cup"), body="A fine cup")
        self.filed(self.me, "review")
        listed = self.call("get", ADMIN + "reviews/", self.boss_user).json()
        self.assertEqual(listed["count"], 2)
        mine = next(r for r in listed["results"] if r["id"] == self.review.pk)
        self.assertEqual((mine["open_reports"], mine["state"], mine["reviewer"]["id"], mine["body"]), (1, "published", self.author.pk, "Lovely bowl"))
        self.assertEqual(self.call("get", f"{ADMIN}reviews/?product={other.product_id}", self.boss_user).json()["count"], 1)
        self.assertEqual(self.call("get", f"{ADMIN}reviews/?q=fine+cup", self.boss_user).json()["count"], 1)
        hide = self.call("post", f"{ADMIN}reviews/{self.review.pk}/hide/", self.boss_user, {"expected_version": 1, "reason": "Abusive language"})
        self.assertEqual((hide.status_code, hide.json()["state"], hide.json()["version"]), (200, "hidden", 2))
        self.assertEqual(self.call("get", f"{ADMIN}reviews/?state=hidden", self.boss_user).json()["count"], 1)
        again = self.call("post", f"{ADMIN}reviews/{self.review.pk}/hide/", self.boss_user, {"expected_version": 1, "reason": "Abusive language"})
        self.assertEqual(self.code(again, 409), "review_changed")
        self.assertEqual(again.json()["error"]["review"]["version"], 2)
        restored = self.call("post", f"{ADMIN}reviews/{self.review.pk}/restore/", self.boss_user, {"expected_version": 2})
        self.assertEqual((restored.status_code, restored.json()["state"], restored.json()["version"]), (200, "published", 3))
        self.assertEqual(self.code(self.call("post", f"{ADMIN}reviews/{self.review.pk}/restore/", self.boss_user, {"expected_version": 3}), 409), "invalid_transition")

    def test_moderation_input_is_validated(self):
        url = f"{ADMIN}reviews/{self.review.pk}/hide/"
        for body in ({}, {"expected_version": 1}, {"reason": "Abusive"}, {"expected_version": "1", "reason": "Abusive"}, {"expected_version": 1, "reason": "ab"},
                     {"expected_version": 1, "reason": "Abusive", "x": 1}, {"expected_version": True, "reason": "Abusive"}):
            self.assertEqual(self.call("post", url, self.boss_user, body).status_code, 400, body)
        self.assertEqual(self.call("get", f"{ADMIN}reviews/?state=SECRET", self.boss_user).status_code, 400)
        self.assertEqual(self.call("get", f"{ADMIN}reviews/{self.review.pk + 999}/", self.boss_user).status_code, 404)
        self.assertEqual(Review.objects.get(pk=self.review.pk).version, 1)

    def test_the_overview_gains_the_report_counts_and_leaves_attention_alone(self):
        a, b = self.filed(self.me, "product"), self.filed(self.customer(), "product")
        self.dismiss(b)
        self.hide_now(self.filed(self.me, "review"))
        data = self.call("get", ADMIN + "overview/", self.boss_user).json()
        self.assertEqual((data["reports"]["open"], data["reports"]["closed"], data["reports"]["withdrawn"]), (1, 2, 0))
        self.assertIsNotNone(data["reports"]["oldest_open_at"])
        self.assertEqual((data["reviews"]["total"], data["reviews"]["hidden"]), (1, 1))
        self.assertNotIn("open_reports", [x["key"] for x in data["attention"]])  # the shipping app would mislabel an unknown key
        self.assertIsNotNone(a.pk)


class AuthorsView(Api):
    def mine(self, user=None):
        return self.call("get", "/api/reviews/mine/", user or self.author).json()["results"][0]

    def test_a_reported_withdrawn_review_cannot_be_published_again_until_the_report_closes(self):
        report = self.filed(self.me, "review")
        self.call("post", f"/api/reviews/{self.review.ref}/withdraw/", self.author, {"expected_version": 1})
        shown = self.mine()
        self.assertEqual((shown["state"], shown["actions"]), ("withdrawn", []))  # no "republish" offered
        refused = self.call("post", f"/api/reviews/{self.review.ref}/republish/", self.author, {"expected_version": 2})
        self.assertEqual(self.code(refused, 409), "review_under_report")
        # Exactly the author's own view of their review: nothing about who reported.
        self.assertEqual(refused.json(), {"error": {
            "code": "review_under_report", "message": MESSAGES["review_under_report"], "review": shown,
        }})  # fmt: skip
        self.dismiss(report)
        self.assertEqual(self.mine()["actions"], ["republish"])
        self.assertEqual(self.call("post", f"/api/reviews/{self.review.ref}/republish/", self.author, {"expected_version": 2}).status_code, 200)

    def test_a_withdrawal_after_a_report_leaves_the_report_open(self):
        report = self.filed(self.me, "review")
        self.call("post", f"/api/reviews/{self.review.ref}/withdraw/", self.author, {"expected_version": 1})
        self.assertEqual(self.reload(report).status, "open")

    def test_a_hidden_review_shows_its_reason_to_its_author_and_offers_nothing(self):
        self.hide_now(self.filed(self.me, "review"), reason="Abusive language")
        shown = self.mine()
        self.assertEqual((shown["state"], shown["hidden_reason"], shown["actions"], shown["edits_left"]), ("hidden", "Abusive language", [], 0))
        public = self.call("get", f"/api/products/{self.product.pk}/reviews/").json()
        self.assertEqual(public["count"], 0)
        self.assertEqual(self.call("get", f"/api/products/{self.product.pk}/").json()["rating"]["count"], 0)

    def test_the_public_review_payload_is_unchanged_and_has_no_moderation_or_report_information(self):
        self.filed(self.me, "review")
        public = self.call("get", f"/api/products/{self.product.pk}/reviews/").json()["results"][0]
        self.assertEqual(set(public), {"ref", "rating", "body", "created_on", "edited", "verified_buyer"})
