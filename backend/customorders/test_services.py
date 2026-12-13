"""The state machine: transitions, permissions, limits, deadlines."""

from datetime import date, timedelta
from unittest import mock

from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from accounts.models import User
from accounts.test_rbac import account
from artisans import services as artisan_services
from artisans.models import BusinessProfile
from catalog.models import Subcategory

from . import services
from .models import MAX_UNIT_PRICE_IQD, CustomEvent, CustomRequest, Quote
from .tests import QUOTE, CustomCase


class HappyPathTests(CustomCase):
    def test_request_quote_decline_requote_and_every_event(self):
        request = self.mkdraft(budget_iqd=90000, instructions="Gift wrap", preferred_date=(timezone.localdate() + timedelta(days=30)).isoformat())
        self.assertEqual((request.status, request.submitted_at, request.number), ("draft", None, f"CR-{request.pk:06d}"))
        self.assertFalse(CustomEvent.objects.exists())  # a draft has no history
        request = services.submit(self.me, request.pk)
        self.assertEqual((request.status, request.expires_at - request.submitted_at), ("submitted", timedelta(days=14)))
        first = services.offer_quote(self.artisan, request.pk, QUOTE, 0)
        self.assertEqual((first.revision, first.quantity, first.total_iqd, first.status), (1, 2, 50000, "offered"))
        self.assertAlmostEqual((first.valid_until - first.created_at).total_seconds(), 3 * 86400, delta=5)  # the default
        self.assertEqual(self.fresh(request).status, "quoted")
        services.decline_quote(self.me, request.pk, first.pk, "too dear")
        self.assertEqual((self.fresh(request).status, self.fresh(first).status), ("submitted", "declined"))
        second = services.offer_quote(self.artisan, request.pk, {**QUOTE, "unit_price_iqd": 20000, "valid_days": 14}, 1)
        third = services.offer_quote(self.artisan, request.pk, {**QUOTE, "unit_price_iqd": 18000}, 2)
        self.assertEqual((self.fresh(second).status, third.revision, self.fresh(request).status), ("superseded", 3, "quoted"))
        services.withdraw_quote(self.artisan, request.pk, third.pk)
        self.assertEqual((self.fresh(request).status, self.fresh(third).status), ("submitted", "withdrawn"))
        pairs = [(e.subject, e.from_status, e.to_status, e.actor_id) for e in CustomEvent.objects.filter(request=request)]
        self.assertEqual(pairs[0], ("request", "draft", "submitted", self.me.pk))
        self.assertIn(("quote", "offered", "superseded", self.artisan.pk), pairs)
        self.assertIn(("quote", "offered", "declined", self.me.pk), pairs)
        self.assertEqual(len(pairs), 11)

    def test_every_terminal_request_closes_its_quotation(self):
        for end in ("withdrawn", "declined"):
            request, quote = self.mkquoted(buyer := account("customer"))
            if end == "withdrawn":
                services.withdraw(buyer, request.pk)
            else:
                services.decline_request(self.artisan, request.pk, "I cannot make this")
            self.assertEqual((self.fresh(request).status, self.fresh(quote).status), (end, "withdrawn"))
            self.assertEqual(self.fresh(request).decline_reason, "I cannot make this" if end == "declined" else "")
        self.assertFalse(Quote.objects.filter(status="offered").exists())

    def test_repeating_a_step_changes_nothing(self):
        request, quote = self.mkquoted()
        before = CustomEvent.objects.count()
        self.assertEqual(services.submit(self.me, request.pk).status, "quoted")
        services.decline_quote(self.me, request.pk, quote.pk)
        services.decline_quote(self.me, request.pk, quote.pk)
        self.assertEqual(CustomEvent.objects.count(), before + 2)  # the decline and the state change, once
        services.withdraw(self.me, request.pk)
        services.withdraw(self.me, request.pk)
        self.assertEqual(CustomEvent.objects.count(), before + 3)
        again, other = self.mkquoted(account("customer"))
        services.withdraw_quote(self.artisan, again.pk, other.pk)
        services.withdraw_quote(self.artisan, again.pk, other.pk)
        services.decline_request(self.artisan, again.pk, "no")
        services.decline_request(self.artisan, again.pk, "no")
        self.assertEqual(self.fresh(again).status, "declined")
        self.assertEqual(CustomEvent.objects.filter(request=again, to_status="declined", subject="request").count(), 1)

    def test_the_largest_agreement_is_stored_whole(self):
        request = self.mksubmitted(quantity=50)
        quote = services.offer_quote(self.artisan, request.pk, {**QUOTE, "unit_price_iqd": MAX_UNIT_PRICE_IQD}, 0)
        self.assertEqual(self.fresh(quote).total_iqd, 5_000_000_000)


class QuoteRuleTests(CustomCase):
    def test_versions_validity_and_the_revision_guard(self):
        request = self.mksubmitted()
        for bad in ({"unit_price_iqd": 0}, {"unit_price_iqd": MAX_UNIT_PRICE_IQD + 1}, {"completion_days": 181}, {"valid_days": 15}, {"valid_days": 0}, {"unit_price_iqd": True}, {"terms": "x" * 1001}):
            with self.assertRaises(Exception) as caught:
                services.offer_quote(self.artisan, request.pk, {**QUOTE, **bad}, 0)
            self.assertEqual(caught.exception.status_code, 400, bad)
        with self.assertRaises(Exception) as caught:
            services.offer_quote(self.artisan, request.pk, {**QUOTE, "colour": "red"}, 0)
        self.assertIn("unknown_field", str(caught.exception.get_codes()))
        self.expect("quote_changed", services.offer_quote, self.artisan, request.pk, QUOTE, 1)  # saw a version that is not there
        for n in range(5):
            services.offer_quote(self.artisan, request.pk, QUOTE, n)
        self.expect("quote_changed", services.offer_quote, self.artisan, request.pk, QUOTE, 4)  # a double tap
        self.expect("quote_limit", services.offer_quote, self.artisan, request.pk, QUOTE, 5)
        self.assertEqual(Quote.objects.filter(request=request).count(), 5)
        self.assertEqual(Quote.objects.filter(request=request, status="offered").count(), 1)

    def test_a_quotation_never_outlives_its_request(self):
        request = self.mksubmitted()
        near = request.expires_at - timedelta(hours=2)
        with mock.patch("customorders.services.timezone.now", return_value=near):
            quote = services.offer_quote(self.artisan, request.pk, {**QUOTE, "valid_days": 14}, 0)
        self.assertEqual(quote.valid_until, request.expires_at)
        self.assertLess(quote.valid_until - near, timedelta(days=3))
        last = request.expires_at - timedelta(seconds=30)
        with mock.patch("customorders.services.timezone.now", return_value=last):
            self.expect("request_expiring", services.offer_quote, self.artisan, request.pk, QUOTE, 1)

    def test_a_closed_or_away_shop_may_quote_but_not_a_restricted_one(self):
        request = self.mksubmitted()
        self.assertEqual(self.call("patch", "/api/artisans/shop/", self.artisan, {"availability": "closed"}).status_code, 200)
        quote = services.offer_quote(self.artisan, request.pk, QUOTE, 0)  # allowed
        self.assertEqual(quote.status, "offered")
        self.expect("shop_closed", services.create_draft, self.me, self.data())  # but takes no new request
        boss = User.objects.get(pk=self.boss.pk)
        artisan_services.set_restriction(boss, self.shop.pk, "x")
        self.expect("selling_restricted", services.offer_quote, self.artisan, request.pk, QUOTE, 1)
        self.assertEqual(services.decline_request(self.artisan, request.pk, "no").status, "declined")  # may still decline

    def test_the_artisan_cannot_change_what_was_asked(self):
        request = self.mksubmitted(quantity=7)
        with self.assertRaises(Exception) as caught:
            services.offer_quote(self.artisan, request.pk, {**QUOTE, "quantity": 1}, 0)
        self.assertIn("unknown_field", str(caught.exception.get_codes()))
        self.assertEqual(services.offer_quote(self.artisan, request.pk, QUOTE, 0).quantity, 7)


class PermissionTests(CustomCase):
    def test_nobody_else_touches_a_request(self):
        request, quote = self.mkquoted()
        stranger = account("customer")
        rival = account("artisan")
        for who in (stranger, rival, self.boss, self.reviewer):
            for call in (
                lambda w: services.withdraw(w, request.pk),
                lambda w: services.submit(w, request.pk),
                lambda w: services.decline_quote(w, request.pk, quote.pk),
                lambda w: services.delete_draft(w, request.pk),
            ):
                with self.assertRaises((Http404, PermissionDenied)):
                    call(who)
        for who in (stranger, self.me, self.boss):  # a Customer is not the shop; a Super Admin only reads (later)
            for call in (
                lambda w: services.offer_quote(w, request.pk, QUOTE, 1),
                lambda w: services.withdraw_quote(w, request.pk, quote.pk),
                lambda w: services.decline_request(w, request.pk, "no"),
            ):
                with self.assertRaises((Http404, PermissionDenied)):
                    call(who)
        self.assertEqual(self.fresh(request).status, "quoted")

    def test_a_draft_is_invisible_to_the_shop(self):
        draft = self.mkdraft()
        for call in (lambda: services.offer_quote(self.artisan, draft.pk, QUOTE, 0), lambda: services.decline_request(self.artisan, draft.pk, "no")):
            with self.assertRaises(Http404):
                call()

    def test_only_a_customer_who_is_not_the_shop_may_ask(self):
        self.expect("own_shop", services.create_draft, self.artisan, self.data())
        for who in (self.boss, self.reviewer):
            with self.assertRaises(PermissionDenied):
                services.create_draft(who, self.data())
        User.objects.filter(pk=self.me.pk).update(is_active=False)
        with self.assertRaises(PermissionDenied):
            services.create_draft(self.me, self.data())

    def test_suspension_and_lost_role_stop_the_artisan(self):
        request = self.mksubmitted()
        boss = User.objects.get(pk=self.boss.pk)
        User.objects.filter(pk=self.artisan.pk).update(is_artisan=False)
        self.artisan.refresh_from_db()
        self.expect("not_artisan", services.offer_quote, self.artisan, request.pk, QUOTE, 0)
        User.objects.filter(pk=self.artisan.pk).update(is_artisan=True, is_active=False)
        self.artisan.refresh_from_db()
        with self.assertRaises(PermissionDenied):
            services.offer_quote(self.artisan, request.pk, QUOTE, 0)
        self.assertEqual(Quote.objects.count(), 0)

    def test_a_revoked_specialty_stops_a_quotation(self):
        request = self.mksubmitted()
        Subcategory.objects.filter(pk=self.pottery.pk).update(is_active=False)
        self.expect("specialty_unavailable", services.offer_quote, self.artisan, request.pk, QUOTE, 0)


class RequestRuleTests(CustomCase):
    def test_what_the_form_accepts(self):
        today = timezone.localdate()
        bad = [
            {"title": ""}, {"title": "x" * 121}, {"description": " "}, {"quantity": 0}, {"quantity": 51}, {"quantity": "2"}, {"quantity": True},
            {"budget_iqd": 0}, {"budget_iqd": 5_000_000_001}, {"preferred_date": (today - timedelta(days=1)).isoformat()},
            {"preferred_date": (today + timedelta(days=366)).isoformat()}, {"preferred_date": "soon"}, {"instructions": "x" * 1001},
            {"colour": "red"}, {"shop": 10**9}, {"subcategory": 10**9},
        ]
        for fields in bad:
            with self.assertRaises(Exception) as caught:
                services.create_draft(self.me, self.data(**fields))
            self.assertEqual(caught.exception.status_code, 400, fields)
        for missing in ("title", "description", "quantity", "shop", "subcategory"):
            body = self.data()
            del body[missing]
            with self.assertRaises(Exception):
                services.create_draft(self.me, body)
        ok = self.mkdraft(budget_iqd=5_000_000_000, preferred_date=today.isoformat(), quantity=50, title=" padded ")
        self.assertEqual((ok.title, ok.budget_iqd, ok.preferred_date, ok.quantity), ("padded", 5_000_000_000, today, 50))
        self.assertEqual(CustomRequest.objects.count(), 1)

    def test_the_shop_and_the_inspiration_product_are_checked(self):
        self.expect("not_customizable", services.create_draft, self.me, self.data(product=self.live(is_customizable=False)))
        self.expect("not_customizable", services.create_draft, self.me, self.data(product=10**8))
        ok = self.live(is_customizable=True)
        self.assertEqual(self.mkdraft(product=ok).product_id, ok)
        BusinessProfile.objects.filter(pk=self.shop.pk).update(accepts_custom_orders=False)
        self.expect("custom_orders_off", services.create_draft, self.me, self.data())
        BusinessProfile.objects.filter(pk=self.shop.pk).update(accepts_custom_orders=True)
        self.expect("specialty_not_approved", services.create_draft, self.me, self.data(subcategory=self.cakes.pk))

    def test_a_draft_is_edited_and_deleted_only_by_its_owner(self):
        draft = self.mkdraft()
        edited = services.update_draft(self.me, draft.pk, {"title": "New", "quantity": 3})
        self.assertEqual((edited.title, edited.quantity, edited.description), ("New", 3, draft.description))
        self.expect("unchangeable", services.update_draft, self.me, draft.pk, {"shop": self.shop.pk})
        self.expect("not_a_draft", services.update_draft, self.me, services.submit(self.me, self.mkdraft().pk).pk, {"title": "x"})
        with self.assertRaises(Http404):
            services.update_draft(account("customer"), draft.pk, {"title": "x"})
        services.delete_draft(self.me, draft.pk)
        self.assertFalse(CustomRequest.objects.filter(pk=draft.pk).exists())
        with self.assertRaises(Http404):
            services.delete_draft(self.me, draft.pk)
        submitted = self.mksubmitted()
        self.expect("not_a_draft", services.delete_draft, self.me, submitted.pk)

    def test_submission_rechecks_the_shop(self):
        draft = self.mkdraft()
        BusinessProfile.objects.filter(pk=self.shop.pk).update(availability="closed")
        self.expect("shop_closed", services.submit, self.me, draft.pk)
        BusinessProfile.objects.filter(pk=self.shop.pk).update(availability="open")
        self.assertEqual(services.submit(self.me, draft.pk).status, "submitted")

    def test_a_passed_preferred_date_blocks_submission(self):
        draft = self.mkdraft(preferred_date=timezone.localdate().isoformat())
        with mock.patch("customorders.services.timezone.localdate", return_value=timezone.localdate() + timedelta(days=2)):
            self.expect("in_the_past", services.submit, self.me, draft.pk)

    def test_limits_of_drafts_open_requests_and_one_shop(self):
        for _ in range(3):
            self.mkdraft()
        self.expect("draft_limit", services.create_draft, self.me, self.data())
        rows = list(CustomRequest.objects.filter(customer=self.me).order_by("pk"))
        services.submit(self.me, rows[0].pk)
        services.submit(self.me, rows[1].pk)
        self.expect("shop_request_limit", services.submit, self.me, rows[2].pk)
        services.withdraw(self.me, rows[0].pk)  # a closed request is no longer counted
        self.assertEqual(services.submit(self.me, rows[2].pk).status, "submitted")
        self.assertEqual(self.mkdraft().status, "draft")  # a slot of the draft limit was freed
        with mock.patch.object(services, "MAX_OPEN", 2):
            self.expect("request_limit", services.submit, self.me, self.mkdraft().pk)
        another = self.mkdraft(account("customer"))  # limits are per Customer
        self.assertEqual(services.submit(another.customer, another.pk).status, "submitted")


class DeadlineTests(CustomCase):
    def test_a_quotation_runs_out_and_the_request_waits_for_another(self):
        request, quote = self.mkquoted()
        later = quote.valid_until + timedelta(seconds=1)
        self.assertFalse(services.lapse(request.pk, now=quote.valid_until - timedelta(seconds=1)))
        self.assertEqual(services.expire_overdue(now=later), 1)
        self.assertEqual((self.fresh(request).status, self.fresh(quote).status), ("submitted", "expired"))
        self.assertEqual(services.expire_overdue(now=later), 0)  # once
        events = CustomEvent.objects.filter(request=request, actor=None).values_list("subject", "to_status")
        self.assertCountEqual(events, [("quote", "expired"), ("request", "submitted")])
        self.assertEqual(services.offer_quote(self.artisan, request.pk, QUOTE, 1).revision, 2)  # a new version follows

    def test_a_request_expires_with_its_quotation(self):
        request, quote = self.mkquoted()
        late = request.expires_at + timedelta(seconds=1)
        self.assertEqual(services.expire_overdue(now=late), 1)
        self.assertEqual((self.fresh(request).status, self.fresh(quote).status), ("expired", "expired"))
        self.assertFalse(Quote.objects.filter(status="offered").exists())
        plain = self.mksubmitted(account("customer"))
        # its own deadline: the first one's covers it only when both were submitted within a second
        self.assertEqual(services.expire_overdue(now=plain.expires_at + timedelta(seconds=1)), 1)
        self.assertEqual(self.fresh(plain).status, "expired")
        self.assertIsNotNone(self.fresh(plain).decided_at)

    def test_later_actions_get_the_right_refusal(self):
        request, quote = self.mkquoted()
        services.lapse(request.pk, now=quote.valid_until + timedelta(seconds=1))
        self.expect("quote_expired", services.decline_quote, self.me, request.pk, quote.pk)
        self.expect("quote_expired", services.withdraw_quote, self.artisan, request.pk, quote.pk)
        services.lapse(request.pk, now=request.expires_at + timedelta(seconds=1))
        self.expect("request_expired", services.offer_quote, self.artisan, request.pk, QUOTE, 1)
        self.expect("request_expired", services.withdraw, self.me, request.pk)
        self.expect("request_expired", services.decline_request, self.artisan, request.pk, "no")
        withdrawn = self.mksubmitted(account("customer"))
        services.withdraw(withdrawn.customer, withdrawn.pk)
        self.expect("request_withdrawn", services.offer_quote, self.artisan, withdrawn.pk, QUOTE, 0)

    def test_scoped_and_limited_expiry(self):
        mine = [self.mksubmitted() for _ in range(2)]
        theirs = self.mksubmitted(account("customer"))
        late = mine[0].expires_at + timedelta(days=1)
        self.assertEqual(services.expire_overdue(customer=self.me, limit=1, now=late), 1)
        self.assertEqual(services.expire_overdue(shop=self.shop, now=late), 2)
        self.assertEqual(CustomRequest.objects.filter(status="expired").count(), 3)

    def test_stale_drafts_go_and_submitted_requests_stay(self):
        old, fresh_draft, kept = self.mkdraft(), self.mkdraft(), self.mksubmitted()
        now = timezone.now()
        CustomRequest.objects.filter(pk__in=[old.pk, kept.pk]).update(updated_at=now - timedelta(days=31))
        # `update` skips the frozen-column trigger only because it touches updated_at alone
        self.assertEqual(services.purge_stale_drafts(now=now), 1)
        self.assertEqual(set(CustomRequest.objects.values_list("pk", flat=True)), {fresh_draft.pk, kept.pk})
        self.assertEqual(services.purge_stale_drafts(now=now + timedelta(days=40)), 1)  # the other draft; never the submitted one
        self.assertEqual(set(CustomRequest.objects.values_list("pk", flat=True)), {kept.pk})
