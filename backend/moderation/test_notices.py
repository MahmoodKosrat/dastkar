"""The three Customer-audience notices of Stage 12.4 (`review_hidden`, `review_restored`, `report_closed`): which audience
and legacy scope they belong to, what the notification centre shows of them (a kind, a time, and an opaque reference
the reader owns; never a text, an id, a reporter or a note), the unread counters, read acknowledgement, and the cases
that must write none."""

import json

from dastkar.throttling import prune
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from accounts.test_rbac import account
from accounts.tokens import AccessToken
from artisans.models import Notification
from artisans.views import _unread as unread
from artisans.notices import MODERATION_KINDS
from reviews import services as review_services

from . import reports, reviewmod
from .helpers import Moderated

CENTRE, LEGACY = "/api/notifications/", "/api/artisans/notifications/"


class Notices(Moderated, APITestCase):
    def setUp(self):
        prune(everything=True)
        self.world()

    def api(self, method, url, user, data=None):
        token = {"HTTP_AUTHORIZATION": f"Bearer {AccessToken.for_user(user)}"}
        return getattr(self.client, method)(url, data, format="json", **token)

    def kinds(self, user, side="customer"):
        response = self.api("get", f"{CENTRE}?audience={side}&limit=50", user)
        self.assertEqual(response.status_code, 200, response.content)
        return [(r["kind"], r["target"]) for r in response.json()["results"] if r["kind"] in MODERATION_KINDS]

    def summary(self, user):
        return self.api("get", CENTRE + "summary/", user).json()

    def legacy(self, user, scope=""):
        return self.api("get", f"{LEGACY}?scope={scope}", user).json()

    def item(self, user, kind, target):
        """Everything the centre may show of the reader's one notice of `kind`: another key or another value fails."""
        notice = Notification.objects.get(user=user, kind=kind)
        moment = notice.created_at.isoformat().replace("+00:00", "Z")
        return {
            "id": notice.pk, "kind": kind, "audience": "customer", "created_at": moment, "activity_at": moment,
            "read": False, "can_mark_read": True, "target": target, "number": None,
        }  # fmt: skip

    def test_the_author_is_told_of_a_hide_and_a_restoration_with_a_reference_to_their_own_review(self):
        reviewmod.hide(self.boss_user, self.review.pk, 1, "Abusive language")
        self.assertEqual(self.kinds(self.author), [("review_hidden", {"type": "review", "ref": self.review.ref})])
        reviewmod.restore(self.boss_user, self.review.pk, 2)
        found = self.kinds(self.author)
        self.assertEqual([k for k, _ in found], ["review_restored", "review_hidden"])
        page = self.api("get", f"{CENTRE}?audience=customer", self.author).json()
        self.assertEqual(set(page), {"results", "next"})
        target = {"type": "review", "ref": self.review.ref}
        # Exact items: no id of the review, the moderator or a reporter can be in them under any name.
        self.assertEqual(
            page["results"][:2], [self.item(self.author, kind, target) for kind in ("review_restored", "review_hidden")]
        )
        text = json.dumps(page)
        for private in ("Abusive", self.me.full_name):
            self.assertNotIn(private, text)

    def test_the_reporter_is_told_a_report_closed_without_the_outcome_or_the_note(self):
        report = self.filed(self.me, "product")
        before = self.api("get", f"{CENTRE}?audience=customer", self.me).json()["results"]
        self.dismiss(report, note="Private reasoning that must stay private")
        self.assertEqual(self.kinds(self.me), [("report_closed", {"type": "report", "ref": report.ref})])
        response = self.api("get", f"{CENTRE}?audience=customer", self.me)
        # The whole page: closing adds exactly this item and changes nothing else.
        closed = self.item(self.me, "report_closed", {"type": "report", "ref": report.ref})
        self.assertEqual(response.json(), {"results": [closed, *before], "next": None})
        text = response.content.decode()
        for private in ("Private reasoning", "dismissed", "action_taken", "evidence"):
            self.assertNotIn(private, text)

    def test_a_withdrawal_by_the_reporter_sends_no_closure_notice(self):
        report = self.filed(self.me, "product")
        reports.withdraw(self.me, report.ref)
        self.assertEqual(self.kinds(self.me), [])
        self.assertEqual(Notification.objects.filter(kind="report_closed").count(), 0)

    def test_the_notices_are_customer_audience_only_for_an_artisan_who_is_also_a_customer(self):
        artisan = account("artisan_driver")
        review = self.reviewed(artisan, product=self.titled("Cup"))
        reviewmod.hide(self.boss_user, review.pk, 1, "Abusive language")
        self.assertEqual([k for k, _ in self.kinds(artisan, "customer")], ["review_hidden"])
        self.assertEqual(self.kinds(artisan, "shop"), [])
        self.assertEqual(self.kinds(artisan, "driver"), [])
        self.assertEqual(self.summary(artisan)["customer"]["unread"], 1 + self.base_orders(artisan))
        self.assertEqual(self.summary(artisan)["shop"]["unread"], 0)

    def base_orders(self, user):
        """Delivering the purchase also wrote the order notices of the Customer: they are in the same audience."""
        return Notification.objects.filter(user=user, read_at=None).exclude(kind__in=MODERATION_KINDS).count()

    def test_the_legacy_scopes_and_counters_do_not_see_the_new_kinds(self):
        artisan = account("artisan")
        review = self.reviewed(artisan, product=self.titled("Cup"))
        before, counters = self.legacy(artisan), unread(artisan)
        reviewmod.hide(self.boss_user, review.pk, 1, "Abusive language")
        reviewmod.restore(self.boss_user, review.pk, 2)
        self.assertEqual(self.legacy(artisan), before)  # the default scope (the Artisan's decisions) is unchanged
        for scope in ("orders", "shop_orders", "custom", "shop_custom"):
            self.assertNotIn("review_hidden", json.dumps(self.legacy(artisan, scope)))
        self.assertEqual(unread(artisan), counters)  # the five legacy unread counters are untouched by the new kinds

    def test_unread_counts_and_acknowledgements(self):
        reviewmod.hide(self.boss_user, self.review.pk, 1, "Abusive language")
        reviewmod.restore(self.boss_user, self.review.pk, 2)
        before = self.summary(self.author)["customer"]["unread"]
        rows = self.api("get", f"{CENTRE}?audience=customer&limit=50", self.author).json()["results"]
        hidden = next(r for r in rows if r["kind"] == "review_hidden")
        one = self.api("post", f"{CENTRE}{hidden['id']}/read/", self.author)
        self.assertEqual((one.status_code, one.json()["read"]), (200, True))
        self.assertEqual(self.summary(self.author)["customer"]["unread"], before - 1)
        self.assertEqual(self.api("post", f"{CENTRE}{hidden['id']}/read/", self.me).status_code, 404)  # another account's notice
        self.api("post", CENTRE + "read/", self.author, {"audience": "customer"})
        self.assertEqual(self.summary(self.author)["customer"]["unread"], 0)
        self.assertEqual(Notification.objects.filter(user=self.author, kind__in=MODERATION_KINDS, read_at=None).count(), 0)

    def test_a_forged_target_reaches_nothing_that_is_not_the_readers_own(self):
        other = self.customer()
        theirs = self.reviewed(other, product=self.titled("Cup"))
        Notification.objects.create(user=self.me, kind="review_hidden", target_type="review", target_id=theirs.pk)
        Notification.objects.create(user=self.me, kind="report_closed", target_type="report", target_id=10**9)
        for _, target in self.kinds(self.me):
            self.assertIsNone(target)  # a review and a report that are not mine

    def test_a_refused_or_repeated_action_writes_no_second_notice(self):
        report = self.filed(self.me, "review")
        data = {"expected_version": 1, "hide_reason": "Abusive", "action": "hide_review", "outcome": "action_taken", "note": "Hidden"}
        from . import inputs, resolution

        resolution.resolve(self.boss_user, report.pk, inputs.resolution(data))
        count = Notification.objects.filter(kind__in=MODERATION_KINDS).count()
        resolution.resolve(self.boss_user, report.pk, inputs.resolution(data))  # replay
        with self.assertRaises(reviewmod.ReviewConflict):
            reviewmod.hide(self.boss_user, self.review.pk, 1, "Abusive")  # stale
        with self.assertRaises(review_services.ReviewConflict):
            review_services.withdraw(self.author, self.review.ref, 1)  # the author cannot act on a hidden review
        self.assertEqual(Notification.objects.filter(kind__in=MODERATION_KINDS).count(), count)

    def test_the_centre_adds_at_most_two_queries_for_any_number_of_moderation_notices(self):
        def listing():
            with CaptureQueriesContext(connection) as queries:
                self.api("get", f"{CENTRE}?audience=customer&limit=50", self.author)
            return len(queries)

        reviewmod.hide(self.boss_user, self.review.pk, 1, "Abusive language")
        few = listing()
        for _ in range(5):
            Notification.objects.create(user=self.author, kind="review_hidden", target_type="review", target_id=self.review.pk)
        self.assertEqual(listing(), few)
