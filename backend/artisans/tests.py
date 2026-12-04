import io
import shutil
import tempfile
import threading
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection, transaction
from django.test import TransactionTestCase, override_settings
from PIL import Image
from rest_framework_simplejwt.tokens import AccessToken

from accounts.models import AuditLog, User
from accounts.test_api import ApiTestCase
from accounts.test_rbac import account
from catalog.models import Category, Subcategory

from . import services
from .eligibility import publishing_eligibility
from .models import Application, ApprovedSpecialty, BusinessProfile, Notification, SpecialtyRequest

API = "/api/artisans/"
ADMIN = "/api/admin/artisans/"
FULL = {
    "business_name": "Sara's Clay",
    "description": "Hand-built pottery from my home studio.",
    "operates_from": "home",
    "city": "Erbil",
    "district": "Ankawa",
    "address_detail": "House 12, street 3 (private)",
    "public_phone": "07501234567",
    "offers_delivery": True,
    "accept_terms": True,
    "accept_public_phone": True,
}
LATER = "2026-01-01T00:00:00Z"


def picture(kind="JPEG", size=(100, 80), exif=False):
    out = io.BytesIO()
    image = Image.new("RGB", size, "teal")
    if exif:
        data = Image.Exif()
        data[0x010F] = "SecretPhone"
        image.save(out, kind, exif=data)
    else:
        image.save(out, kind)
    return out.getvalue()


def upload(data, name="p.jpg"):
    return SimpleUploadedFile(name, data, "image/jpeg")


class ArtisanTestCase(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.dirs = [tempfile.mkdtemp(), tempfile.mkdtemp()]
        self.addCleanup(lambda: [shutil.rmtree(d, True) for d in self.dirs])
        ctx = override_settings(MEDIA_ROOT=self.dirs[0], PRIVATE_MEDIA_ROOT=self.dirs[1])
        ctx.enable()
        self.addCleanup(ctx.disable)
        self.food = Category.objects.create(slug="food", name_en="Food", name_ckb="خ", name_ar="ط", is_active=True)
        self.craft = Category.objects.create(slug="craft", name_en="Craft", name_ckb="پ", name_ar="ح", is_active=True)
        self.cakes = self.sub(self.food, "cakes", "Cakes")
        self.bread = self.sub(self.food, "bread", "Bread")
        self.pottery = self.sub(self.craft, "pottery", "Pottery")
        self.candles = self.sub(self.craft, "candles", "Candles")
        self.boss = account("super_admin")
        self.reviewer = account("admin", grants=["manage_artisans"])

    def sub(self, category, slug, name):
        return Subcategory.objects.create(
            category=category, slug=slug, name_en=name, name_ckb=name + "k", name_ar=name + "a", is_active=True
        )

    def call(self, method, url, user=None, data=None, **kw):
        extra = self.bearer(AccessToken.for_user(user)) if user else {}
        kw.setdefault("format", "json")
        with self.captureOnCommitCallbacks(execute=True):
            return getattr(self.client, method)(url, data, **kw, **extra)

    def draft(self, user, **fields):
        r = self.call("post", API + "application/", user)
        self.assertIn(r.status_code, (200, 201), r.content)
        r = self.call("patch", API + "application/", user, {**FULL, **fields})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def submitted(self, user=None, specialties=None, **fields):
        user = user or account("customer")
        specialties = specialties or [self.pottery.pk, self.candles.pk]
        data = self.draft(user, specialties=specialties, **fields)
        r = self.call("post", API + "application/submit/", user)
        self.assertEqual(r.status_code, 200, r.content)
        return user, data["id"]

    def decisions(self, *ids, rejected=()):
        return {
            "specialties": [
                {"subcategory": i, "approved": i not in rejected, "reason": "no" if i in rejected else ""}
                for i in ids
            ]
        }

    def approve(self, app_id, ids=None, actor=None, rejected=()):
        ids = ids or [self.pottery.pk, self.candles.pk]
        url = f"{ADMIN}applications/{app_id}/approve/"
        return self.call("post", url, actor or self.reviewer, self.decisions(*ids, rejected=rejected))

    def approved_artisan(self, **kw):
        user, app_id = self.submitted(**kw)
        self.assertEqual(self.approve(app_id).status_code, 200)
        user.refresh_from_db()
        return user

    def assertCode(self, r, code, field="non_field_errors", status=400):
        self.assertEqual(r.status_code, status, r.content)
        self.assertEqual(r.json()["error"]["codes"][field], [code], r.content)


class StartAndDraftTests(ArtisanTestCase):
    def test_who_may_apply(self):
        self.assertEqual(self.call("post", API + "application/").status_code, 401)
        for staff in (self.reviewer, self.boss):
            self.assertEqual(self.call("post", API + "application/", staff).status_code, 403)
        for kind in ("customer", "driver", "artisan"):  # an old Artisan can onboard too
            self.assertEqual(self.call("post", API + "application/", account(kind)).status_code, 201, kind)
        inactive = account("customer", is_active=False)
        self.assertEqual(self.call("post", API + "application/", inactive).status_code, 401)

    def test_start_returns_the_same_draft_and_registration_grants_nothing(self):
        user = account("customer")
        first = self.call("post", API + "application/", user)
        second = self.call("post", API + "application/", user)
        self.assertEqual((first.status_code, second.status_code), (201, 200))
        self.assertEqual(first.json()["id"], second.json()["id"])
        body = {"email": "n@example.com", "full_name": "N", "phone_number": "+9647501112222", "password": "Str0ng-pass-9"}
        self.assertEqual(self.client.post("/api/auth/register/", {**body, "is_artisan": True}, format="json").status_code, 400)
        made = self.client.post("/api/auth/register/", body, format="json").json()
        self.assertEqual(made["user"]["roles"], ["customer"])  # direct Artisan sign-up starts as a Customer

    def test_one_open_application_is_enforced_by_the_database(self):
        user = account("customer")
        Application.objects.create(user=user)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Application.objects.create(user=user, status="pending")
        Application.objects.filter(user=user).update(status="withdrawn")
        Application.objects.create(user=user)  # a closed one does not block a new draft

    def test_draft_is_saved_resumed_and_slug_is_stable(self):
        user = account("customer")
        data = self.draft(user, specialties=[self.cakes.pk])
        self.assertEqual(data["slug"], "saras-clay")
        again = self.call("patch", API + "application/", user, {"business_name": "Renamed"}).json()
        self.assertEqual(again["slug"], "saras-clay")  # reserved, not renamed
        resumed = self.call("get", API + "application/", user).json()
        self.assertEqual((resumed["business_name"], resumed["status"]), ("Renamed", "draft"))
        other = self.draft(account("customer"))
        self.assertEqual(other["slug"], "saras-clay-2")  # display names may repeat, slugs may not

    def test_clients_cannot_write_server_fields(self):
        user = account("customer")
        self.call("post", API + "application/", user)
        for field, value in [("status", "approved"), ("reviewed_by", 1), ("slug", "x"), ("user", 1),
                             ("applicant_message", "ok"), ("terms_version", "x"), ("decided_at", LATER)]:  # fmt: skip
            self.assertEqual(self.call("patch", API + "application/", user, {field: value}).status_code, 400, field)

    def test_field_validation(self):
        user = account("customer")
        self.call("post", API + "application/", user)
        for body in [{"public_phone": "123"}, {"social_links": {"myspace": "https://x.io"}},
                     {"social_links": {"instagram": "not a url"}}, {"operates_from": "boat"},
                     {"years_experience": -1}, {"business_name": "x" * 151}, {}]:  # fmt: skip
            self.assertEqual(self.call("patch", API + "application/", user, body).status_code, 400, body)
        ok = self.call("patch", API + "application/", user, {"public_phone": "0750 123 4567", "social_links": {"instagram": "https://instagram.com/sara"}})
        self.assertEqual(ok.json()["public_phone"], "+9647501234567")

    def test_specialties_multiple_across_categories_and_validated(self):
        user = account("customer")
        data = self.draft(user, specialties=[self.cakes.pk, self.pottery.pk, self.candles.pk])
        self.assertEqual({s["subcategory"] for s in data["specialties"]}, {self.cakes.pk, self.pottery.pk, self.candles.pk})
        self.assertEqual({s["category"] for s in data["specialties"]}, {self.food.pk, self.craft.pk})
        data = self.call("patch", API + "application/", user, {"specialties": [self.bread.pk]}).json()
        self.assertEqual([s["subcategory"] for s in data["specialties"]], [self.bread.pk])  # replaced
        self.assertCode(self.call("patch", API + "application/", user, {"specialties": [999999]}), "unavailable_specialty", "specialties")
        Subcategory.objects.filter(pk=self.cakes.pk).update(is_active=False)
        Subcategory.objects.filter(pk=self.bread.pk).update(archived_at=LATER)
        Category.objects.filter(pk=self.craft.pk).update(is_active=False)
        for sub in (self.cakes, self.bread, self.pottery):  # inactive, archived, parent inactive
            self.assertCode(self.call("patch", API + "application/", user, {"specialties": [sub.pk]}), "unavailable_specialty", "specialties")

    def test_consents_record_version_and_time_and_can_be_withdrawn(self):
        user = account("customer")
        data = self.draft(user)
        self.assertTrue(data["terms_accepted"] and data["public_phone_consent"])
        self.assertTrue(data["terms_version"].startswith("artisan-terms") and data["public_phone_consent_at"])
        data = self.call("patch", API + "application/", user, {"accept_public_phone": False}).json()
        self.assertFalse(data["public_phone_consent"])
        self.assertEqual(data["public_phone_consent_version"], "")

    def test_a_user_with_a_profile_cannot_apply_again(self):
        user = self.approved_artisan()
        self.assertCode(self.call("post", API + "application/", user), "already_approved")


class SubmissionTests(ArtisanTestCase):
    def test_required_information_and_consents(self):
        user = account("customer")
        self.call("post", API + "application/", user)
        r = self.call("post", API + "application/submit/", user)
        self.assertEqual(r.status_code, 400)
        fields = r.json()["error"]["codes"]
        for name in ("business_name", "description", "operates_from", "city", "district", "public_phone",
                     "accept_public_phone", "accept_terms", "specialties"):  # fmt: skip
            self.assertEqual(fields[name], ["required"], name)
        self.draft(user, specialties=[self.pottery.pk], accept_public_phone=False)
        r = self.call("post", API + "application/submit/", user)
        self.assertEqual(list(r.json()["error"]["codes"]), ["accept_public_phone"])  # no consent, no submission

    def test_submit_lock_withdraw_and_new_application(self):
        user, app_id = self.submitted()
        app = Application.objects.get(pk=app_id)
        self.assertEqual((app.status, bool(app.submitted_at)), ("pending", True))
        self.assertCode(self.call("patch", API + "application/", user, {"city": "Duhok"}), "not_editable")
        self.assertCode(self.call("post", API + "application/submit/", user), "invalid_transition")
        r = self.call("post", API + "application/withdraw/", user)
        self.assertEqual(r.json()["status"], "withdrawn")
        self.assertEqual([h["action"] for h in r.json()["history"]], ["submitted", "withdrawn"])
        fresh = self.call("post", API + "application/", user)
        self.assertEqual(fresh.status_code, 201)
        self.assertNotEqual(fresh.json()["id"], app_id)

    def test_specialty_deactivated_before_submit_is_refused(self):
        user = account("customer")
        self.draft(user, specialties=[self.pottery.pk])
        Subcategory.objects.filter(pk=self.pottery.pk).update(is_active=False)
        self.assertCode(self.call("post", API + "application/submit/", user), "unavailable_specialty", "specialties")

    def test_other_people_cannot_read_or_touch_an_application(self):
        user, app_id = self.submitted()
        other = account("customer")
        self.assertEqual(self.call("get", f"{API}applications/{app_id}/", other).status_code, 404)
        self.assertEqual(self.call("get", f"{API}applications/{app_id}/", user).status_code, 200)
        self.assertEqual(self.call("get", API + "application/", other).status_code, 404)


class ReviewTests(ArtisanTestCase):
    def test_permissions(self):
        _, app_id = self.submitted()
        url = f"{ADMIN}applications/{app_id}/approve/"
        body = self.decisions(self.pottery.pk, self.candles.pk)
        self.assertEqual(self.call("post", url, None, body).status_code, 401)
        no_grant = account("admin", grants=["manage_users", "manage_drivers", "manage_categories"])
        for who in (account("customer"), account("artisan"), account("driver"), no_grant):
            for target in ("summary/", "applications/", f"applications/{app_id}/", "specialty-requests/"):
                self.assertEqual(self.call("get", ADMIN + target, who).status_code, 403, (who.roles, target))
            self.assertEqual(self.call("post", url, who, body).status_code, 403)
        self.assertEqual(Application.objects.get(pk=app_id).status, "pending")
        self.assertEqual(self.approve(app_id, actor=self.boss).status_code, 200)  # the Super Admin may

    def test_approval_creates_profile_specialties_role_audit_and_notice(self):
        user, app_id = self.submitted(specialties=[self.pottery.pk, self.candles.pk, self.cakes.pk])
        self.assertFalse(user.is_artisan)
        self.assertFalse(publishing_eligibility(user).eligible)  # nothing before approval
        r = self.approve(app_id, [self.pottery.pk, self.candles.pk, self.cakes.pk], rejected={self.cakes.pk})
        self.assertEqual(r.status_code, 200, r.content)
        user.refresh_from_db()
        self.assertTrue(user.is_artisan)
        profile = BusinessProfile.objects.get(user=user)
        self.assertEqual(profile.slug, "saras-clay")
        self.assertEqual(set(profile.specialties.values_list("subcategory_id", flat=True)), {self.pottery.pk, self.candles.pk})
        # Partial approval: no category-wide permission, only the approved subcategories.
        self.assertTrue(publishing_eligibility(user, self.pottery).eligible)
        self.assertEqual(publishing_eligibility(user, self.cakes).reasons, ["specialty_not_approved"])
        self.assertEqual(publishing_eligibility(user, self.bread).reasons, ["specialty_not_approved"])
        actions = list(AuditLog.objects.order_by("id").values_list("action", flat=True))
        self.assertIn("application_approved", actions)
        self.assertIn("account_updated", actions)  # the role went through change_account
        entry = AuditLog.objects.get(action="application_approved")
        self.assertEqual((entry.actor, entry.target, entry.object_type), (self.reviewer, user, "application"))
        for private in ("public_phone", "address_detail", "password", "email", "token"):
            self.assertNotIn(private, str(entry.changes))
        notice = self.call("get", API + "notifications/", user).json()
        self.assertEqual(notice[0]["kind"], "application_approved")
        me = self.call("get", API + "me/", user).json()
        self.assertTrue(me["profile"]["eligible_to_publish"])
        rejected = [s for s in me["application"]["specialties"] if s["decision"] == "rejected"]
        self.assertEqual([s["subcategory"] for s in rejected], [self.cakes.pk])

    def test_approval_rules(self):
        user, app_id = self.submitted()
        url = f"{ADMIN}applications/{app_id}/approve/"
        for body, code in [
            (self.decisions(self.pottery.pk), "decision_mismatch"),  # not every specialty decided
            (self.decisions(self.pottery.pk, self.pottery.pk), "decision_mismatch"),
            (self.decisions(self.pottery.pk, self.candles.pk, rejected={self.pottery.pk, self.candles.pk}), "none_approved"),
        ]:  # fmt: skip
            self.assertCode(self.call("post", url, self.reviewer, body), code, "specialties")
        Subcategory.objects.filter(pk=self.candles.pk).update(is_active=False)  # changed since submission
        self.assertCode(self.call("post", url, self.reviewer, self.decisions(self.pottery.pk, self.candles.pk)), "unavailable_specialty", "specialties")
        ok = self.decisions(self.pottery.pk, self.candles.pk, rejected={self.candles.pk})
        self.assertEqual(self.call("post", url, self.reviewer, ok).status_code, 200)
        user.refresh_from_db()
        self.assertTrue(user.is_artisan)
        self.assertEqual(ApprovedSpecialty.objects.count(), 1)

    def test_failed_approval_changes_nothing(self):
        user, app_id = self.submitted()
        Subcategory.objects.filter(pk__in=[self.pottery.pk, self.candles.pk]).update(is_active=False)
        self.assertEqual(self.approve(app_id).status_code, 400)
        user.refresh_from_db()
        self.assertEqual((user.is_artisan, BusinessProfile.objects.count(), ApprovedSpecialty.objects.count()), (False, 0, 0))
        self.assertEqual(Application.objects.get(pk=app_id).status, "pending")

    def test_cannot_approve_your_own_application_or_an_unavailable_account(self):
        app = Application.objects.create(user=self.reviewer, status="pending")  # staff cannot apply by API
        self.assertEqual(self.call("post", f"{ADMIN}applications/{app.pk}/reject/", self.reviewer, {"message": "x"}).status_code, 403)
        user, app_id = self.submitted()
        User.objects.filter(pk=user.pk).update(is_active=False)
        self.assertCode(self.approve(app_id), "applicant_unavailable")

    def test_reject_and_changes_need_a_message_and_close_or_reopen(self):
        user, app_id = self.submitted()
        base = f"{ADMIN}applications/{app_id}/"
        self.assertCode(self.call("post", base + "reject/", self.reviewer, {}), "required", "message")
        r = self.call("post", base + "request-changes/", self.reviewer, {"message": "Add a clearer description", "note": "looks thin"})
        self.assertEqual(r.json()["status"], "changes_requested")
        mine = self.call("get", API + "application/", user).json()
        self.assertEqual(mine["applicant_message"], "Add a clearer description")
        self.assertTrue(mine["editable"])
        blob = str(mine)
        self.assertNotIn("looks thin", blob)  # internal notes never reach the applicant
        self.assertNotIn(self.reviewer.email, blob)  # nor the reviewer's identity
        self.assertIn("looks thin", str(self.call("get", base, self.reviewer).json()))
        self.call("patch", API + "application/", user, {"description": "A much longer, clearer description of my work."})
        r = self.call("post", API + "application/submit/", user)
        self.assertEqual(r.json()["status"], "pending")
        self.assertEqual([h["action"] for h in r.json()["history"]], ["submitted", "changes_requested", "resubmitted"])
        self.assertEqual(self.call("post", base + "reject/", self.reviewer, {"message": "Not a handmade business"}).json()["status"], "rejected")
        self.assertCode(self.call("post", base + "approve/", self.reviewer, self.decisions(self.pottery.pk, self.candles.pk)), "invalid_transition")
        user.refresh_from_db()
        self.assertFalse(user.is_artisan)
        self.assertEqual(self.call("post", API + "application/", user).status_code, 201)  # may apply again
        kinds = [n["kind"] for n in self.call("get", API + "notifications/", user).json()]
        self.assertEqual(kinds, ["application_rejected", "application_changes_requested"])

    def test_notes_are_for_reviewers_and_history_names_them(self):
        _, app_id = self.submitted()
        base = f"{ADMIN}applications/{app_id}/"
        self.call("post", base + "note/", self.reviewer, {"note": "call the applicant"})
        detail = self.call("get", base, self.reviewer).json()
        self.assertEqual(detail["history"][-1]["internal_note"], "call the applicant")
        self.assertEqual(detail["history"][-1]["actor"], self.reviewer.email)

    def test_list_filters_search_order_and_summary(self):
        a, a_id = self.submitted(specialties=[self.pottery.pk])
        b, b_id = self.submitted(specialties=[self.cakes.pk], business_name="Baker Bee")
        self.draft(account("customer"))  # drafts are not for reviewers
        self.approve(a_id, [self.pottery.pk])

        def ids(query):
            r = self.call("get", ADMIN + "applications/" + query, self.reviewer)
            self.assertEqual(r.status_code, 200, r.content)
            return [x["id"] for x in r.json()["results"]]

        self.assertEqual(set(ids("")), {a_id, b_id})
        self.assertEqual(ids("?status=pending"), [b_id])
        self.assertEqual(ids("?search=baker"), [b_id])
        self.assertEqual(ids(f"?search={a.email}"), [a_id])
        self.assertEqual(ids(f"?category={self.food.pk}"), [b_id])
        self.assertEqual(ids(f"?subcategory={self.pottery.pk}"), [a_id])
        self.assertEqual(ids("?ordering=submitted_at"), [a_id, b_id])
        self.assertEqual(ids("?ordering=-submitted_at"), [b_id, a_id])
        self.assertEqual(self.call("get", f"{ADMIN}applications/{b_id}/", self.reviewer).status_code, 200)
        draft_id = Application.objects.filter(status="draft").get().pk
        self.assertEqual(self.call("get", f"{ADMIN}applications/{draft_id}/", self.reviewer).status_code, 404)
        counts = self.call("get", ADMIN + "summary/", self.reviewer).json()
        self.assertEqual(counts, {"total": 2, "pending": 1, "approved": 1, "rejected": 0, "changes_requested": 0, "pending_specialty_requests": 0})


class RoleCompatibilityTests(ArtisanTestCase):
    def test_a_manually_granted_role_is_not_publishing_eligibility(self):
        user = account("customer")
        r = self.call("patch", f"/api/admin/users/{user.pk}/", self.reviewer, {"is_artisan": True})
        self.assertEqual(r.status_code, 200)
        user.refresh_from_db()
        self.assertTrue(user.is_artisan)
        self.assertEqual(publishing_eligibility(user).reasons, ["no_business_profile"])
        self.assertEqual(self.call("get", API + "specialties/", user).status_code, 404)
        self.assertCode(self.call("post", API + "specialties/requests/", user, {"subcategories": [self.cakes.pk]}), "not_an_artisan")
        # ...and such an Artisan can onboard through an application.
        self.draft(user, specialties=[self.cakes.pk])
        self.assertEqual(self.call("post", API + "application/submit/", user).status_code, 200)

    def test_eligibility_follows_account_role_restriction_and_catalog_state(self):
        user = self.approved_artisan()
        self.assertTrue(publishing_eligibility(user, self.pottery).eligible)
        Category.objects.filter(pk=self.craft.pk).update(is_active=False)  # deactivated
        self.assertEqual(publishing_eligibility(user, self.pottery).reasons, ["specialty_unavailable"])
        self.assertEqual(publishing_eligibility(user).reasons, ["no_available_specialty"])
        mine = self.call("get", API + "specialties/", user).json()
        self.assertTrue(all(not s["available"] for s in mine["specialties"]))  # shown, not deleted
        self.assertEqual(ApprovedSpecialty.objects.count(), 2)
        Category.objects.filter(pk=self.craft.pk).update(is_active=True)  # restored
        self.assertTrue(publishing_eligibility(user, self.pottery).eligible)  # works again
        Subcategory.objects.filter(pk=self.pottery.pk).update(archived_at=LATER)
        self.assertFalse(publishing_eligibility(user, self.pottery).eligible)
        self.assertTrue(publishing_eligibility(user, self.candles).eligible)
        User.objects.filter(pk=user.pk).update(is_artisan=False)
        user.refresh_from_db()
        self.assertEqual(publishing_eligibility(user, self.candles).reasons, ["not_artisan"])
        User.objects.filter(pk=user.pk).update(is_artisan=True, is_active=False)
        user.refresh_from_db()
        self.assertEqual(publishing_eligibility(user, self.candles).reasons, ["inactive_account"])

    def test_restriction_blocks_eligibility_and_specialty_requests(self):
        user = self.approved_artisan()
        profile = BusinessProfile.objects.get(user=user)
        url = f"{ADMIN}profiles/{profile.pk}/restriction/"
        self.assertEqual(self.call("post", url, account("admin", grants=["manage_users"]), {"reason": "x"}).status_code, 403)
        self.assertEqual(self.call("post", url, self.reviewer, {"reason": "Complaints"}).status_code, 200)
        self.assertEqual(publishing_eligibility(User.objects.get(pk=user.pk), self.pottery).reasons, ["selling_restricted"])
        self.assertCode(self.call("post", API + "specialties/requests/", user, {"subcategories": [self.cakes.pk]}), "selling_restricted")
        self.assertEqual(self.call("delete", url, self.reviewer).status_code, 200)
        self.assertTrue(publishing_eligibility(User.objects.get(pk=user.pk), self.pottery).eligible)
        actions = AuditLog.objects.filter(object_type="business_profile").order_by("id").values_list("action", flat=True)
        self.assertEqual(list(actions), ["selling_restricted", "selling_restored"])

    def test_suspended_accounts_are_refused_everywhere(self):
        user = self.approved_artisan()
        User.objects.filter(pk=user.pk).update(is_active=False, suspended_at=LATER)
        for method, url in [("get", API + "me/"), ("post", API + "specialties/requests/"), ("get", API + "specialties/"), ("post", API + "application/")]:
            self.assertEqual(self.call(method, url, user, {}).status_code, 401, url)


class SpecialtyRequestTests(ArtisanTestCase):
    def test_request_review_and_history(self):
        user = self.approved_artisan()
        r = self.call("post", API + "specialties/requests/", user, {"subcategories": [self.cakes.pk, self.bread.pk]})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertCode(self.call("post", API + "specialties/requests/", user, {"subcategories": [self.cakes.pk]}), "duplicate_request", "specialties")
        self.assertCode(self.call("post", API + "specialties/requests/", user, {"subcategories": [self.pottery.pk]}), "already_approved", "specialties")
        Subcategory.objects.filter(pk=self.cakes.pk).update(is_active=False)
        self.assertEqual(self.call("get", ADMIN + "summary/", self.reviewer).json()["pending_specialty_requests"], 2)
        pending = self.call("get", ADMIN + "specialty-requests/?status=pending", self.reviewer).json()["results"]
        by_sub = {p["subcategory"]: p["id"] for p in pending}
        base = ADMIN + "specialty-requests/"
        self.assertCode(self.call("post", f"{base}{by_sub[self.cakes.pk]}/approve/", self.reviewer, {}), "unavailable_specialty")
        self.assertCode(self.call("post", f"{base}{by_sub[self.bread.pk]}/reject/", self.reviewer, {}), "required", "message")
        rejected = self.call("post", f"{base}{by_sub[self.cakes.pk]}/reject/", self.reviewer, {"message": "Not available now"})
        self.assertEqual(rejected.json()["status"], "rejected")
        self.assertEqual(self.call("post", f"{base}{by_sub[self.bread.pk]}/approve/", self.reviewer, {}).json()["status"], "approved")
        self.assertCode(self.call("post", f"{base}{by_sub[self.bread.pk]}/approve/", self.reviewer, {}), "invalid_transition")
        mine = self.call("get", API + "specialties/", user).json()
        self.assertEqual({s["subcategory"] for s in mine["specialties"]}, {self.pottery.pk, self.candles.pk, self.bread.pk})
        history = {h["subcategory"]: h for h in self.call("get", API + "specialties/requests/", user).json()}
        self.assertEqual((history[self.cakes.pk]["status"], history[self.cakes.pk]["reason"]), ("rejected", "Not available now"))
        self.assertTrue(publishing_eligibility(user, self.bread).eligible)  # no new account needed
        actions = AuditLog.objects.filter(object_type="specialty_request").values_list("action", flat=True)
        self.assertEqual(sorted(actions), ["specialty_request_approved", "specialty_request_rejected"])
        self.assertEqual(self.call("get", ADMIN + "summary/", self.reviewer).json()["pending_specialty_requests"], 0)
        Subcategory.objects.filter(pk=self.cakes.pk).update(is_active=True)  # a rejected one may be asked again
        self.assertEqual(self.call("post", API + "specialties/requests/", user, {"subcategories": [self.cakes.pk]}).status_code, 201)

    def test_permissions_and_inactive_targets(self):
        user = self.approved_artisan()
        self.call("post", API + "specialties/requests/", user, {"subcategories": [self.bread.pk]})
        req = SpecialtyRequest.objects.get()
        denied = account("admin", grants=["manage_users"])
        self.assertEqual(self.call("post", f"{ADMIN}specialty-requests/{req.pk}/approve/", denied, {}).status_code, 403)
        self.assertEqual(self.call("post", f"{ADMIN}specialty-requests/{req.pk}/approve/", user, {}).status_code, 403)  # not the owner
        Category.objects.filter(pk=self.food.pk).update(archived_at=LATER)
        self.assertCode(self.call("post", API + "specialties/requests/", user, {"subcategories": [self.cakes.pk]}), "unavailable_specialty", "specialties")
        self.assertCode(self.call("post", f"{ADMIN}specialty-requests/{req.pk}/approve/", self.reviewer, {}), "unavailable_specialty")
        self.assertEqual(ApprovedSpecialty.objects.count(), 2)


class ImageTests(ArtisanTestCase):
    def put(self, user, kind, data, name="p.jpg"):
        return self.call("put", f"{API}application/{kind}/", user, {"image": upload(data, name)}, format="multipart")

    def add(self, user, data=None):
        return self.call("post", API + "application/portfolio/", user, {"image": upload(data or picture())}, format="multipart")

    def test_pictures_are_cleaned_private_and_served_only_to_the_right_people(self):
        owner = account("customer")
        self.draft(owner)
        self.assertEqual(self.put(owner, "logo", picture(exif=True)).status_code, 200)
        self.assertEqual(self.put(owner, "cover", picture("PNG"), "c.png").status_code, 200)
        r = self.add(owner, picture(exif=True))
        self.assertEqual(r.status_code, 201, r.content)
        data = r.json()
        self.assertTrue(data["logo"].endswith(f"/applications/{data['id']}/logo/"))
        stored = list(Path(self.dirs[1]).rglob("*.*"))
        self.assertEqual(len(stored), 3)
        self.assertEqual(list(Path(self.dirs[0]).rglob("*.*")), [])  # nothing in the public media folder
        for f in stored:  # re-encoded: no EXIF, no device name
            self.assertNotIn(b"SecretPhone", f.read_bytes())
            self.assertEqual(dict(Image.open(f).getexif()), {})
        item = data["portfolio"][0]
        url = item["url"].replace("http://testserver", "")
        self.assertFalse(item["is_public"])
        r = self.call("get", url, owner)
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r["Cache-Control"], r["X-Content-Type-Options"]), ("private, no-store", "nosniff"))
        self.assertEqual(self.call("get", url).status_code, 401)  # guests
        self.assertEqual(self.call("get", url, account("customer")).status_code, 404)  # other customers
        self.assertEqual(self.call("get", url, self.reviewer).status_code, 404)  # reviewers: not while a draft
        self.assertEqual(self.client.get(f"/media/artisans/{stored[0].name}").status_code, 404)

    def test_reviewers_see_submitted_pictures_only_with_the_permission(self):
        user = account("customer")
        self.draft(user, specialties=[self.pottery.pk])
        data = self.add(user).json()
        self.assertEqual(self.call("post", API + "application/submit/", user).status_code, 200)
        url = data["portfolio"][0]["url"].replace("http://testserver", "")
        self.assertEqual(self.call("get", url, self.reviewer).status_code, 200)
        self.assertEqual(self.call("get", url, self.boss).status_code, 200)
        self.assertEqual(self.call("get", url, account("admin", grants=["manage_users"])).status_code, 404)
        self.assertEqual(self.call("get", url.replace("portfolio", "user"), user).status_code, 404)  # only known kinds
        self.assertEqual(self.put(user, "logo", picture()).status_code, 400)  # locked while pending

    def test_invalid_oversized_and_too_many_pictures_are_refused(self):
        user = account("customer")
        self.draft(user)
        for data, name in [(b"MZ not an image", "a.jpg"), (b"<svg/>", "a.svg"), (b"%PDF-1.4", "a.pdf"), (picture("GIF"), "a.gif")]:
            self.assertEqual(self.put(user, "logo", data, name).status_code, 400, name)
        with self.settings(IMAGE_MAX_BYTES=100):
            self.assertEqual(self.put(user, "cover", picture(size=(300, 300))).json()["error"]["codes"]["image"], ["image_too_large"])
        self.assertEqual(list(Path(self.dirs[1]).rglob("*.*")), [])
        with self.settings(ARTISAN_PORTFOLIO_MAX_IMAGES=2):
            self.assertEqual(self.add(user).status_code, 201)
            self.assertEqual(self.add(user).status_code, 201)
            self.assertEqual(self.add(user).json()["error"]["codes"]["image"], ["too_many_images"])

    def test_remove_deletes_the_file_and_visibility_toggle_is_the_owners(self):
        user = account("customer")
        self.draft(user)
        pid = self.add(user).json()["portfolio"][0]["id"]
        r = self.call("patch", f"{API}application/portfolio/{pid}/", user, {"is_public": True})
        self.assertTrue(r.json()["portfolio"][0]["is_public"])
        self.assertEqual(self.call("patch", f"{API}application/portfolio/{pid}/", account("customer"), {"is_public": False}).status_code, 404)
        self.assertEqual(self.call("delete", f"{API}application/portfolio/{pid}/", user).json()["portfolio"], [])
        self.assertEqual(list(Path(self.dirs[1]).rglob("*.*")), [])
        self.assertEqual(self.call("delete", API + "application/logo/", user).status_code, 200)


class NotificationTests(ArtisanTestCase):
    def test_read_marks_all(self):
        user, app_id = self.submitted()
        self.call("post", f"{ADMIN}applications/{app_id}/reject/", self.reviewer, {"message": "No"})
        self.assertEqual(self.call("get", API + "me/", user).json()["unread_notifications"], 1)
        self.assertEqual(self.call("post", API + "notifications/", user).status_code, 204)
        self.assertEqual(self.call("get", API + "me/", user).json()["unread_notifications"], 0)
        self.assertEqual(self.call("get", API + "notifications/", account("customer")).json(), [])

    def test_audit_log_lists_application_decisions(self):
        user, app_id = self.submitted()
        self.call("post", f"{ADMIN}applications/{app_id}/reject/", self.reviewer, {"message": "No"})
        r = self.call("get", "/api/admin/audit-logs/", self.boss).json()["results"][0]
        self.assertEqual((r["action"], r["object_type"], r["target"]["email"]), ("application_rejected", "application", user.email))


class RestrictionTests(ArtisanTestCase):
    def url(self, user):
        return f"{ADMIN}profiles/{user.business_profile.pk}/restriction/"

    def restrict(self, user, actor=None, reason="Complaints under review"):
        return self.call("post", self.url(user), actor or self.reviewer, {"reason": reason})

    def test_only_reviewers_with_the_permission_may_use_it(self):
        user = self.approved_artisan()
        for who, code in [
            (None, 401), (account("customer"), 403), (user, 403),
            (account("admin", grants=["manage_users"]), 403),
        ]:  # fmt: skip
            self.assertEqual(self.call("get", self.url(user), who).status_code, code)
            self.assertEqual(self.call("post", self.url(user), who, {"reason": "x"}).status_code, code)
            self.assertEqual(self.call("delete", self.url(user), who).status_code, code)
        self.assertEqual(self.call("get", self.url(user), self.boss).status_code, 200)
        self.assertFalse(BusinessProfile.objects.get(user=user).restricted_at)

    def test_reason_is_mandatory(self):
        user = self.approved_artisan()
        for body, code in (({}, "required"), ({"reason": ""}, "blank"), ({"reason": "   "}, "blank")):
            self.assertCode(self.call("post", self.url(user), self.reviewer, body), code, "reason")

    def test_restrict_and_restore_keep_the_account_and_leave_a_trail(self):
        user = self.approved_artisan()
        r = self.restrict(user)
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertTrue(body["restricted"])
        self.assertFalse(body["eligible_to_publish"])
        self.assertIn("selling_restricted", body["ineligible_reasons"])
        user.refresh_from_db()
        self.assertTrue(user.is_active and user.is_artisan)  # the account and the role stay
        self.assertEqual(self.call("get", API + "me/", user).status_code, 200)  # Customer functions stay
        self.assertCode(self.call("post", API + "specialties/requests/", user, {"subcategories": [self.cakes.pk]}), "selling_restricted")
        self.assertCode(self.restrict(user), "invalid_transition")  # twice
        note = Notification.objects.get(user=user, kind="selling_restricted")
        self.assertEqual(note.message, "Complaints under review")
        entry = AuditLog.objects.get(action="selling_restricted")
        self.assertEqual((entry.actor, entry.target), (self.reviewer, user))
        self.assertEqual(entry.changes["reason"], "Complaints under review")

        r = self.call("delete", self.url(user), self.reviewer)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["eligible_to_publish"])
        self.assertTrue(Notification.objects.filter(user=user, kind="selling_restored").exists())
        self.assertTrue(publishing_eligibility(User.objects.get(pk=user.pk)).eligible)  # fresh: no cached profile
        self.assertCode(self.call("delete", self.url(user), self.reviewer), "invalid_transition")
        history = self.call("get", self.url(user), self.boss).json()["history"]
        self.assertEqual([h["restricted"] for h in history], [False, True])
        self.assertEqual(history[1]["reason"], "Complaints under review")
        self.assertEqual(history[1]["actor"], self.reviewer.email)

    def test_restoring_does_not_bypass_other_rules(self):
        user = self.approved_artisan()
        self.restrict(user)
        user.is_active = False
        user.save()
        Subcategory.objects.filter(pk__in=[self.pottery.pk, self.candles.pk]).update(is_active=False)
        r = self.call("delete", self.url(user), self.reviewer)
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertFalse(body["restricted"])
        self.assertFalse(body["eligible_to_publish"])
        self.assertTrue({"inactive_account", "no_available_specialty"} <= set(body["ineligible_reasons"]))

    def test_the_review_screen_gets_the_profile_id_only_once_approved(self):
        user, app_id = self.submitted()
        url = f"{ADMIN}applications/{app_id}/"
        self.assertIsNone(self.call("get", url, self.reviewer).json()["profile_id"])
        self.approve(app_id)
        self.assertEqual(self.call("get", url, self.reviewer).json()["profile_id"], BusinessProfile.objects.get(user=user).pk)


class HistoryAndReuseTests(ArtisanTestCase):
    def test_a_saved_draft_survives_signing_out_and_in_again(self):
        user = self.make_user(email="resume@example.com")
        login = self.log_in("resume@example.com").json()
        auth = self.bearer(login["access"])
        self.client.post(API + "application/", {}, format="json", **auth)
        r = self.client.patch(
            API + "application/", {"business_name": "Half Done", "city": "Erbil", "specialties": [self.pottery.pk]},
            format="json", **auth,
        )  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        self.client.post("/api/auth/logout/", {"refresh": login["refresh"]}, format="json", **auth)
        self.assertEqual(self.client.get(API + "application/", **auth).status_code, 200)  # access token alone lives on
        again = self.bearer(self.log_in("resume@example.com").json()["access"])
        draft = self.client.get(API + "application/", **again).json()
        self.assertEqual((draft["status"], draft["business_name"], draft["city"]), ("draft", "Half Done", "Erbil"))
        self.assertEqual([s["subcategory"] for s in draft["specialties"]], [self.pottery.pk])
        same = self.client.post(API + "application/", {}, format="json", **again)
        self.assertEqual((same.status_code, same.json()["id"]), (200, draft["id"]))  # resumed, not a second draft
        self.assertEqual(Application.objects.filter(user=user).count(), 1)

    def test_rejected_and_withdrawn_applications_stay_visible_to_both_sides(self):
        user, first = self.submitted()
        self.call("post", f"{ADMIN}applications/{first}/reject/", self.reviewer, {"message": "Photos are unclear"})
        second = self.draft(user)["id"]
        self.call("post", API + "application/submit/", user)
        self.call("post", API + "application/withdraw/", user)
        mine = self.call("get", API + "applications/", user).json()
        self.assertEqual([(a["id"], a["status"]) for a in mine], [(second, "withdrawn"), (first, "rejected")])
        self.assertEqual(mine[1]["applicant_message"], "Photos are unclear")
        self.assertEqual(self.call("get", f"{API}applications/{first}/", user).json()["status"], "rejected")
        listed = self.call("get", ADMIN + "applications/", self.reviewer).json()["results"]
        self.assertEqual({a["id"] for a in listed}, {first})  # the second was never submitted (no specialties): private
        self.assertEqual(self.call("get", f"{ADMIN}applications/{first}/", self.reviewer).json()["history"][-1]["action"], "rejected")
        self.assertEqual(self.call("get", API + "applications/", account("customer")).json(), [])
        self.assertEqual(self.call("get", API + "applications/").status_code, 401)

    def test_a_new_application_reuses_details_but_not_decisions_or_consent(self):
        user, first = self.submitted(years_experience=4)
        self.call("post", f"{ADMIN}applications/{first}/reject/", self.reviewer, {"message": "No", "note": "secret"})
        r = self.call("post", API + "application/", user, {"copy_from": first})
        self.assertEqual(r.status_code, 201, r.content)
        new = r.json()
        self.assertNotEqual(new["id"], first)
        self.assertEqual((new["status"], new["business_name"], new["years_experience"], new["city"]), ("draft", "Sara's Clay", 4, "Erbil"))
        self.assertEqual({s["subcategory"] for s in new["specialties"]}, {self.pottery.pk, self.candles.pk})
        self.assertEqual({s["decision"] for s in new["specialties"]}, {"pending"})
        self.assertFalse(new["terms_accepted"] or new["public_phone_consent"])
        self.assertEqual((new["applicant_message"], new["history"], new["portfolio"], new["logo"]), ("", [], [], None))
        self.assertNotEqual(new["slug"], Application.objects.get(pk=first).slug)
        r = self.call("post", API + "application/submit/", user)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"]["codes"]["accept_terms"], ["required"])
        old = self.call("get", f"{API}applications/{first}/", user).json()  # the old one is untouched
        self.assertEqual((old["status"], old["terms_accepted"], len(old["history"])), ("rejected", True, 2))

    def test_reuse_skips_specialties_that_are_gone_and_refuses_foreign_ids(self):
        user, first = self.submitted()
        self.call("post", f"{ADMIN}applications/{first}/reject/", self.reviewer, {"message": "No"})
        Subcategory.objects.filter(pk=self.candles.pk).update(is_active=False)
        new = self.call("post", API + "application/", user, {"copy_from": first}).json()
        self.assertEqual([s["subcategory"] for s in new["specialties"]], [self.pottery.pk])
        other = account("customer")
        r = self.call("post", API + "application/", other, {"copy_from": first})
        self.assertCode(r, "not_found", "copy_from")
        self.assertEqual(Application.objects.filter(user=other).count(), 0)
        self.assertEqual(self.call("post", API + "application/", other, {"copy_from": first, "status": "approved"}).status_code, 400)


class SecurityTests(ArtisanTestCase):
    def test_unauthorised_approval_and_role_escalation(self):
        user, app_id = self.submitted()
        body = self.decisions(self.pottery.pk)
        url = f"{ADMIN}applications/{app_id}/approve/"
        for who, code in [
            (None, 401), (user, 403), (account("customer"), 403),
            (account("admin", grants=["manage_users"]), 403), (account("driver"), 403),
        ]:  # fmt: skip
            self.assertEqual(self.call("post", url, who, body).status_code, code)
        user.refresh_from_db()
        self.assertFalse(user.is_artisan)
        self.assertFalse(BusinessProfile.objects.filter(user=user).exists())
        for field in ("is_artisan", "is_staff", "status", "slug"):
            self.assertEqual(self.call("patch", API + "application/", user, {field: True}).status_code, 400, field)
        self.assertEqual(self.call("post", API + "application/", user, {"is_artisan": True}).status_code, 400)

    def test_a_suspended_account_loses_access_and_eligibility(self):
        user = self.approved_artisan()
        user.is_active = False
        user.save()
        self.assertEqual(self.call("get", API + "me/", user).status_code, 401)
        self.assertEqual(self.call("post", API + "specialties/requests/", user, {"subcategories": [self.cakes.pk]}).status_code, 401)
        self.assertIn("inactive_account", publishing_eligibility(user).reasons)

    def test_specialty_restrictions_hold(self):
        user = self.approved_artisan()
        self.assertTrue(publishing_eligibility(user, self.pottery).eligible)
        self.assertIn("specialty_not_approved", publishing_eligibility(user, self.cakes).reasons)
        Category.objects.filter(pk=self.craft.pk).update(is_active=False)
        self.assertFalse(publishing_eligibility(user, self.pottery).eligible)

    def test_private_pictures_reach_nobody_else(self):
        owner, other = account("customer"), self.approved_artisan()
        self.draft(owner, specialties=[self.pottery.pk])
        item = self.call("post", API + "application/portfolio/", owner, {"image": upload(picture())}, format="multipart").json()["portfolio"][0]
        self.call("post", API + "application/submit/", owner)
        url = item["url"].replace("http://testserver", "")
        for who in (other, account("customer"), account("admin", grants=["manage_users"]), account("driver")):
            self.assertEqual(self.call("get", url, who).status_code, 404)
        r = self.call("get", url, owner)
        self.assertEqual((r.status_code, r["Cache-Control"]), (200, "private, no-store"))
        self.assertEqual(self.call("get", url, self.reviewer).status_code, 200)

    def test_even_the_debug_media_server_cannot_reach_private_files(self):
        from django.http import Http404
        from django.test import RequestFactory
        from django.views.static import serve

        owner = account("customer")
        self.draft(owner)
        self.call("post", API + "application/portfolio/", owner, {"image": upload(picture())}, format="multipart")
        stored = next(Path(self.dirs[1]).rglob("*.*"))
        name = stored.relative_to(self.dirs[1]).as_posix()
        # what urls.py mounts under DEBUG: the public folder only
        with self.assertRaises(Http404):
            serve(RequestFactory().get("/media/" + name), name, document_root=self.dirs[0])
        self.assertNotIn(Path(self.dirs[0]).resolve(), stored.resolve().parents)


class ReviewerVisibilityAndLockTests(ArtisanTestCase):
    def files(self):
        return list(Path(self.dirs[1]).rglob("*.*"))

    def add(self, user):
        return self.call("post", API + "application/portfolio/", user, {"image": upload(picture())}, format="multipart")

    def test_a_draft_withdrawn_unsent_never_reaches_reviewers(self):
        user = account("customer")
        self.draft(user, specialties=[self.pottery.pk])
        data = self.add(user).json()
        url = data["portfolio"][0]["url"].replace("http://testserver", "")
        self.assertEqual(self.call("post", API + "application/withdraw/", user).status_code, 200)
        for who in (self.reviewer, self.boss):
            self.assertEqual(self.call("get", ADMIN + "applications/", who).json()["results"], [])
            self.assertEqual(self.call("get", f"{ADMIN}applications/{data['id']}/", who).status_code, 404)
            self.assertEqual(self.call("get", url, who).status_code, 404)
            self.assertEqual(self.call("post", f"{ADMIN}applications/{data['id']}/note/", who, {"note": "x"}).status_code, 403)
        self.assertEqual(self.call("get", ADMIN + "summary/", self.reviewer).json()["total"], 0)
        self.assertEqual(self.call("get", url, user).status_code, 200)  # the owner still can
        # once submitted and then withdrawn it stays visible: that is history
        other, app_id = self.submitted()
        self.call("post", API + "application/withdraw/", other)
        self.assertEqual(self.call("get", f"{ADMIN}applications/{app_id}/", self.reviewer).status_code, 200)

    def test_an_upload_racing_a_submit_cannot_undo_it(self):
        from unittest import mock

        from . import views

        user = account("customer")
        self.draft(user, specialties=[self.pottery.pk])
        real = views._upload

        def upload_then_submit(request):
            content = real(request)  # the file is cleaned ...
            Application.objects.filter(user=user).update(status="pending")  # ... and meanwhile the applicant submits
            return content

        with mock.patch.object(views, "_upload", upload_then_submit):
            r = self.call("put", API + "application/logo/", user, {"image": upload(picture())}, format="multipart")
            self.assertCode(r, "not_editable")
            r = self.add(user)
            self.assertCode(r, "not_editable")
        # Both refusals roll the request back, including the simulated submit, so what is
        # checked is that the stale copy was not used: refused, nothing stored.
        self.assertFalse(Application.objects.get(user=user).logo)
        self.assertEqual(self.files(), [])  # nothing orphaned

    def test_portfolio_changes_follow_the_lifecycle(self):
        user = account("customer")
        self.draft(user, specialties=[self.pottery.pk])
        item = self.add(user).json()["portfolio"][0]["id"]
        self.call("post", API + "application/submit/", user)
        before = self.files()
        self.assertCode(self.add(user), "not_editable")
        self.assertCode(self.call("delete", f"{API}application/portfolio/{item}/", user), "not_editable")
        self.assertEqual(self.files(), before)  # neither added nor removed
        self.call("post", f"{ADMIN}applications/{Application.objects.get(user=user).pk}/reject/", self.reviewer, {"message": "No"})
        self.assertEqual(self.add(user).status_code, 404)  # nothing open any more
        self.assertEqual(self.files(), before)

    def test_refused_uploads_leave_no_files(self):
        user = account("customer")
        self.draft(user)
        with self.settings(ARTISAN_PORTFOLIO_MAX_IMAGES=1):
            self.assertEqual(self.add(user).status_code, 201)
            kept = self.files()
            self.assertEqual(self.add(user).status_code, 400)  # full
        self.assertEqual(self.files(), kept)
        r = self.call("post", API + "application/portfolio/", user, {"image": upload(b"not an image")}, format="multipart")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.files(), kept)


class ConcurrencyTests(TransactionTestCase):
    def test_two_reviewers_cannot_both_approve(self):
        category = Category.objects.create(slug="c", name_en="C", name_ckb="c", name_ar="c", is_active=True)
        sub = Subcategory.objects.create(category=category, slug="s", name_en="S", name_ckb="s", name_ar="s", is_active=True)
        applicant = account("customer")
        a, b = account("admin", grants=["manage_artisans"]), account("super_admin")
        app = Application.objects.create(
            user=applicant, status="pending", slug="x", business_name="X", description="d",
            operates_from="home", city="Erbil", district="d", public_phone="+9647501234567",
            public_phone_consent_version="v", public_phone_consent_at=LATER,
        )  # fmt: skip
        app.specialties.create(subcategory=sub, label="C / S")
        results, barrier = [], threading.Barrier(2)

        def run(actor):
            try:
                barrier.wait()
                services.approve(actor, app.pk, [{"subcategory": sub.pk, "approved": True}])
                results.append("ok")
            except Exception as error:  # the loser must fail cleanly, not corrupt data
                results.append(type(error).__name__)
            finally:
                connection.close()

        threads = [threading.Thread(target=run, args=(x,)) for x in (a, b)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(results), ["ValidationError", "ok"])
        self.assertEqual((BusinessProfile.objects.count(), ApprovedSpecialty.objects.count()), (1, 1))
        self.assertEqual(AuditLog.objects.filter(action="application_approved").count(), 1)
