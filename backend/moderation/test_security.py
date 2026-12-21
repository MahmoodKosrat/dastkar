"""Security and privacy of reports and moderation: foreign references, role and account-status changes, what the audit
API and every non-administrative response leave out, hostile filter values, and that no new delegated permission
exists."""

from dastkar.throttling import prune
from rest_framework.test import APITestCase

from accounts import services as accounts
from accounts.models import ADMIN_PERMISSIONS, AuditLog, User
from accounts.test_rbac import account
from accounts.tokens import AccessToken

from . import reviewmod
from .helpers import Moderated

A = AuditLog.Action
REPORTS, ADMIN = "/api/reports/", "/api/admin/"


class Security(Moderated, APITestCase):
    def setUp(self):
        prune(everything=True)
        self.world()

    def call(self, method, url, user=None, data=None, **extra):
        auth = {"HTTP_AUTHORIZATION": f"Bearer {AccessToken.for_user(user)}"} if user else {}
        return getattr(self.client, method)(url, data, format="json", **auth, **extra)

    def test_no_delegated_permission_exists_and_an_admin_with_every_grant_is_refused(self):
        self.assertFalse([p for p in ADMIN_PERMISSIONS if "report" in p or "review" in p or "moderat" in p])
        admin = account("admin")  # every existing manage_* permission
        for method, path in (("get", "reports/"), ("get", "reviews/"), ("post", "reviews/1/hide/"), ("post", "reports/1/resolve/")):
            self.assertEqual(self.call(method, ADMIN + path, admin, {}).status_code, 403, path)

    def test_a_report_is_not_reachable_through_another_accounts_reference_or_filter(self):
        report = self.filed(self.me, "product")
        stranger = self.customer()
        self.assertEqual(self.call("post", f"{REPORTS}{report.ref}/withdraw/", stranger, {}).status_code, 404)
        listed = self.call("get", f"{REPORTS}mine/?reporter={self.me.pk}&user={self.me.pk}&ref={report.ref}", stranger).json()
        self.assertEqual(listed["count"], 0)  # unknown parameters change nothing
        self.assertEqual(self.call("get", f"{ADMIN}reports/{report.pk}/", stranger).status_code, 403)
        self.assertEqual(self.reload(report).status, "open")

    def test_a_reporter_who_is_suspended_promoted_or_loses_the_account_cannot_use_a_valid_token(self):
        for change, allowed in (({"status": "suspended"}, False), ({"is_staff": True}, False)):
            who = self.customer()
            token = {"HTTP_AUTHORIZATION": f"Bearer {AccessToken.for_user(who)}"}
            body = self.body("product")
            before = self.client.post(REPORTS, body, format="json", HTTP_IDEMPOTENCY_KEY="a" * 20, **token)
            self.assertEqual(before.status_code, 201)
            accounts.change_account(self.boss_user, who.pk, A.ACCOUNT_UPDATED, change)
            after = self.client.get(REPORTS + "mine/", **token)
            self.assertIn(after.status_code, (401, 403), change)

    def test_an_artisan_who_is_also_a_driver_reports_as_a_customer_and_a_demoted_artisan_still_does(self):
        both = account("artisan_driver")
        self.assertEqual(self.call("post", REPORTS, both, self.body("product"), HTTP_IDEMPOTENCY_KEY="b" * 20).status_code, 201)
        accounts.change_account(self.boss_user, both.pk, A.ACCOUNT_UPDATED, {"is_artisan": False, "is_driver": False})
        self.assertEqual(self.call("get", REPORTS + "mine/", both).status_code, 200)

    def test_the_audit_api_shows_the_resolution_without_the_private_note_or_the_snapshot(self):
        report = self.filed(self.me, "review", reason="other", details="Details only the resolver may read")
        self.hide_now(report, reason="Abusive language")
        self.dismiss(self.filed(self.customer(), "product"), note="Private reasoning of the resolver")
        body = self.call("get", ADMIN + "audit-logs/", self.boss_user).content.decode()
        for private in ("Private reasoning", "Details only the resolver", "Lovely bowl", self.me.full_name + " reported"):
            self.assertNotIn(private, body)
        self.assertIn("report_resolved", body)
        self.assertIn("Abusive language", body)  # a moderation reason is kept as written, as for products

    def test_nothing_a_reporter_or_an_author_can_read_carries_the_snapshot_the_note_the_resolver_or_another_reporter(self):
        report = self.filed(self.me, "review", reason="other", details="Insults the seller")
        other = self.filed(self.customer(), "review")
        self.dismiss(other, note="Private reasoning of the resolver")
        self.hide_now(report, reason="Abusive language")
        reads = (
            self.call("get", REPORTS + "mine/", self.me), self.call("get", "/api/reviews/mine/", self.author),
            self.call("get", "/api/notifications/?audience=customer", self.me), self.call("get", "/api/notifications/?audience=customer", self.author),
            self.call("get", f"/api/products/{self.product.pk}/reviews/"), self.call("get", f"/api/products/{self.product.pk}/"),
        )
        for response in reads:
            text = response.content.decode()
            for private in ("Private reasoning", "Insults the seller", str(self.boss_user.full_name), other.ref, "resolution", "evidence"):
                self.assertNotIn(private, text, response.request["PATH_INFO"])
        self.assertNotIn(self.me.full_name, self.call("get", "/api/reviews/mine/", self.author).content.decode())

    def test_hostile_filter_values_are_harmless(self):
        for q in ("'; DROP TABLE reviews_review; --", "%", "\\", "a" * 100):
            self.assertEqual(self.call("get", ADMIN + "reviews/", self.boss_user, {"q": q}).status_code, 200, q)
        self.assertEqual(self.call("get", ADMIN + "reviews/", self.boss_user, {"q": "a" * 101}).status_code, 400)
        self.assertEqual(self.call("get", ADMIN + "reviews/", self.boss_user, {"q": "bad\u0000text"}).status_code, 400)
        self.assertEqual(self.call("get", ADMIN + "reviews/?product=99999999999999999999999", self.boss_user).status_code, 400)
        self.assertEqual(self.call("get", ADMIN + "reviews/?product=-1", self.boss_user).status_code, 400)
        self.assertEqual(self.call("get", ADMIN + "reports/?status=open&status=x", self.boss_user).status_code, 400)  # the last value is the one judged

    def test_the_exactly_one_super_admin_rule_is_untouched(self):
        self.assertEqual(User.objects.filter(is_superuser=True).count(), 1)
        reviewmod.hide(self.boss_user, self.review.pk, 1, "Abusive")
        self.assertEqual(User.objects.filter(is_superuser=True).count(), 1)
