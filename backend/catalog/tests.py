import io
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import override_settings
from django.utils import timezone
from PIL import Image
from rest_framework.throttling import SimpleRateThrottle

from accounts.tokens import AccessToken

from accounts.models import AuditLog, User
from accounts.services import change_account
from accounts.test_rbac import account
from accounts.test_api import ApiTestCase
from artisans.eligibility import publishing_eligibility
from artisans.models import Application, BusinessProfile
from artisans.services import set_restriction

from .models import Category, CategorySuggestion, Subcategory

ADMIN = "/api/admin/catalog/"
PUBLIC = "/api/catalog/"
NAMES = {"name_en": "Pottery", "name_ckb": "گڵکاری", "name_ar": "فخار"}


def picture(kind="PNG", size=(100, 80)):
    out = io.BytesIO()
    Image.new("RGB", size, "teal").save(out, kind)
    return out.getvalue()


def upload(content, name="x.png"):
    return SimpleUploadedFile(name, content, "image/png")


class CatalogTestCase(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.super_admin = account("super_admin")
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, True)
        settings = override_settings(MEDIA_ROOT=self.media)
        settings.enable()
        self.addCleanup(settings.disable)

    def call(self, method, url, user=None, data=None, **kw):
        extra = self.bearer(AccessToken.for_user(user)) if user else {}
        kw.setdefault("format", "json")
        with self.captureOnCommitCallbacks(execute=True):  # old files go on commit
            return getattr(self.client, method)(url, data, **kw, **extra)

    def sa(self, method, url, data=None, **kw):
        return self.call(method, ADMIN + url, self.super_admin, data, **kw)

    def make_category(self, **fields):
        r = self.sa("post", "categories/", {**NAMES, "is_active": True, **fields})
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def make_sub(self, category, **fields):
        data = {"name_en": "Bowls", "name_ckb": "قاپ", "name_ar": "أوعية", "is_active": True, **fields}
        r = self.sa("post", f"categories/{category['id']}/subcategories/", data)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def assertCode(self, response, code, field="non_field_errors"):
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["error"]["codes"][field], [code])

    def public_ids(self, url="categories/"):
        r = self.client.get(PUBLIC + url)
        self.assertEqual(r.status_code, 200, r.content)
        return [x["id"] for x in r.json()["results"]]


class CategoryTests(CatalogTestCase):
    def test_create_edit_and_stable_identity(self):
        made = self.make_category(description_en="Clay")
        self.assertEqual(made["slug"], "pottery")
        self.assertEqual(made["status"], "active")
        r = self.sa("patch", f"categories/{made['id']}/", {"name_en": "  Clay   work "})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["name_en"], "Clay work")  # whitespace normalised
        self.assertEqual((r.json()["id"], r.json()["slug"]), (made["id"], "pottery"))

    def test_slug_is_fixed_and_suffixed_on_collision(self):
        self.make_category()
        second = self.make_category(
            name_en="Pottery!", name_ckb="گڵ", name_ar="فخارة"
        )
        self.assertEqual(second["slug"], "pottery-2")
        r = self.sa("patch", f"categories/{second['id']}/", {"slug": "x"})
        self.assertError(r, 400, "validation_error", ["slug"])

    def test_unique_names_ignore_case_and_spacing(self):
        self.make_category()
        for field, value in [
            ("name_en", "  POTTERY "),
            ("name_ckb", "گڵکاری"),
            ("name_ar", "فخار"),
        ]:
            r = self.sa("post", "categories/", {**NAMES, "name_en": "Other", field: value})
            self.assertError(r, 400, "validation_error", [field])
            self.assertEqual(r.json()["error"]["codes"][field], ["duplicate"])

    def test_translations_are_required_to_activate(self):
        r = self.sa("post", "categories/", {"name_en": "Draft", "is_active": True})
        self.assertError(r, 400, "validation_error", ["name_ckb", "name_ar"])
        draft = self.sa("post", "categories/", {"name_en": "Draft"}).json()
        self.assertEqual(draft["status"], "inactive")
        r = self.sa("patch", f"categories/{draft['id']}/", {"is_active": True})
        self.assertEqual(r.status_code, 400)
        r = self.sa(
            "patch",
            f"categories/{draft['id']}/",
            {"is_active": True, "name_ckb": "پێشنووس", "name_ar": "مسودة"},
        )
        self.assertEqual(r.json()["status"], "active")

    def test_database_enforces_the_same_rules(self):
        self.make_category()
        for fields in [
            {"name_en": "pottery", "slug": "z"},  # duplicate under Lower()
            {"name_en": "Z", "slug": "z", "is_active": True},  # active, names blank
            {"name_en": "", "slug": "z"},
        ]:
            with self.assertRaises(IntegrityError), transaction.atomic():
                Category.objects.bulk_create([Category(**fields)])

    def test_unknown_fields_and_bad_values_are_refused(self):
        for body in [
            {**NAMES, "archived_at": "2020-01-01"},
            {**NAMES, "icon": "nope"},
            {**NAMES, "display_order": -1},
            {**NAMES, "name_en": " "},
            {**NAMES, "name_en": "x" * 101},
        ]:
            self.assertEqual(self.sa("post", "categories/", body).status_code, 400)
        made = self.make_category()
        self.assertEqual(self.sa("patch", f"categories/{made['id']}/", {}).status_code, 400)

    def test_icon_and_display_order(self):
        made = self.make_category(icon="cake", display_order=5)
        self.assertEqual((made["icon"], made["display_order"]), ("cake", 5))
        new = self.make_category(name_en="B", name_ckb="ب", name_ar="ب")
        self.assertEqual(new["display_order"], 6)  # appended after the last


class SubcategoryTests(CatalogTestCase):
    def test_create_edit_belongs_to_one_parent(self):
        cat = self.make_category()
        sub = self.make_sub(cat)
        self.assertEqual(sub["category"], cat["id"])
        r = self.sa("patch", f"subcategories/{sub['id']}/", {"name_en": "Plates"})
        self.assertEqual(r.json()["name_en"], "Plates")
        self.assertError(
            self.sa("patch", f"subcategories/{sub['id']}/", {"category": cat["id"]}),
            400,
            "validation_error",
            ["category"],
        )

    def test_duplicates_are_refused_within_one_parent_only(self):
        a = self.make_category()
        b = self.make_category(name_en="Wood", name_ckb="دار", name_ar="خشب")
        self.make_sub(a)
        r = self.sa(
            "post", f"categories/{a['id']}/subcategories/",
            {"name_en": "BOWLS", "name_ckb": "x", "name_ar": "y"},
        )  # fmt: skip
        self.assertError(r, 400, "validation_error", ["name_en"])
        self.make_sub(b)  # the same names under another parent are fine

    def test_invalid_parents(self):
        self.assertEqual(
            self.sa("post", "categories/999/subcategories/", NAMES).status_code, 404
        )
        cat = self.make_category()
        self.sa("post", f"categories/{cat['id']}/archive/")
        r = self.sa("post", f"categories/{cat['id']}/subcategories/", NAMES)
        self.assertError(r, 400, "validation_error", ["category"])

    def test_nothing_can_be_deleted(self):
        cat = self.make_category()
        sub = self.make_sub(cat)
        for url in (f"categories/{cat['id']}/", f"subcategories/{sub['id']}/"):
            self.assertEqual(self.sa("delete", url).status_code, 405)
        with self.assertRaises(ProtectedError):
            Category.objects.get(pk=cat["id"]).delete()


class LifecycleTests(CatalogTestCase):
    def test_visibility_follows_the_parent_without_changing_children(self):
        cat = self.make_category()
        on = self.make_sub(cat)
        off = self.make_sub(cat, name_en="Off", name_ckb="o", name_ar="o")
        self.sa("patch", f"subcategories/{off['id']}/", {"is_active": False})
        self.assertEqual(self.public_ids(f"categories/{cat['id']}/subcategories/"), [on["id"]])

        self.sa("patch", f"categories/{cat['id']}/", {"is_active": False})
        self.assertEqual(self.public_ids(), [])
        self.assertEqual(self.client.get(f"{PUBLIC}subcategories/{on['id']}/").status_code, 404)
        self.assertEqual(
            self.client.get(f"{PUBLIC}categories/{cat['id']}/subcategories/").status_code, 404
        )
        kept = self.sa("get", f"subcategories/{on['id']}/").json()
        self.assertTrue(kept["is_active"])  # state kept...
        self.assertFalse(kept["is_public"])  # ...but not available

        self.sa("patch", f"categories/{cat['id']}/", {"is_active": True})
        # Reactivating the parent does not wake the child that was switched off.
        self.assertEqual(self.public_ids(f"categories/{cat['id']}/subcategories/"), [on["id"]])

    def test_archive_and_restore_keep_data_and_state(self):
        cat = self.make_category()
        sub = self.make_sub(cat)
        r = self.sa("post", f"categories/{cat['id']}/archive/")
        self.assertEqual(r.json()["status"], "archived")
        self.assertTrue(r.json()["is_active"])  # untouched
        self.assertEqual(len(r.json()["subcategories"]), 1)
        self.assertEqual(self.public_ids(), [])
        self.assertEqual(self.client.get(f"{PUBLIC}subcategories/{sub['id']}/").status_code, 404)
        self.assertCode(self.sa("post", f"categories/{cat['id']}/archive/"), "already_archived")
        self.assertCode(self.sa("patch", f"categories/{cat['id']}/", {"name_en": "New"}), "archived")
        self.assertEqual(self.sa("post", f"categories/{cat['id']}/restore/").json()["status"], "active")
        self.assertEqual(self.public_ids(), [cat["id"]])
        self.assertCode(self.sa("post", f"categories/{cat['id']}/restore/"), "not_archived")

    def test_subcategory_cannot_be_restored_under_an_archived_parent(self):
        cat = self.make_category()
        sub = self.make_sub(cat)
        self.sa("post", f"subcategories/{sub['id']}/archive/")
        self.sa("post", f"categories/{cat['id']}/archive/")
        self.assertCode(self.sa("post", f"subcategories/{sub['id']}/restore/"), "parent_archived")
        self.sa("post", f"categories/{cat['id']}/restore/")
        self.assertEqual(
            self.sa("post", f"subcategories/{sub['id']}/restore/").json()["status"], "active"
        )

    def test_reorder(self):
        ids = [
            self.make_category(name_en=n, name_ckb=n, name_ar=n)["id"]
            for n in ("A", "B", "C")
        ]
        self.sa("post", f"categories/{ids[0]}/archive/")
        order = [ids[2], ids[0], ids[1]]
        self.assertEqual(self.sa("post", "categories/reorder/", {"ids": order}).status_code, 204)
        listed = self.sa("get", "categories/").json()["results"]
        self.assertEqual([c["id"] for c in listed], order)
        self.assertEqual(self.public_ids(), [ids[2], ids[1]])
        for bad in ([ids[0]], order + [order[0]], order + [9999]):
            self.assertError(
                self.sa("post", "categories/reorder/", {"ids": bad}), 400, "validation_error", ["ids"]
            )

    def test_reorder_subcategories(self):
        cat = self.make_category()
        a = self.make_sub(cat)
        b = self.make_sub(cat, name_en="B", name_ckb="b", name_ar="b")
        url = f"categories/{cat['id']}/subcategories/reorder/"
        self.assertEqual(self.sa("post", url, {"ids": [b["id"], a["id"]]}).status_code, 204)
        self.assertEqual(
            self.public_ids(f"categories/{cat['id']}/subcategories/"), [b["id"], a["id"]]
        )
        self.assertEqual(self.sa("post", url, {"ids": [a["id"]]}).status_code, 400)


class SearchFilterAndSummaryTests(CatalogTestCase):
    def test_search_any_language_and_status_filter_and_summary(self):
        a = self.make_category()
        b = self.make_category(name_en="Wood", name_ckb="دار", name_ar="خشب", is_active=False)
        c = self.make_category(name_en="Old", name_ckb="کۆن", name_ar="قديم")
        self.make_sub(a)
        self.sa("post", f"categories/{c['id']}/archive/")

        def ids(query):
            r = self.sa("get", "categories/" + query)
            self.assertEqual(r.status_code, 200, r.content)
            return [x["id"] for x in r.json()["results"]]

        self.assertEqual(ids("?search=دار"), [b["id"]])
        self.assertEqual(ids("?search=pott"), [a["id"]])
        self.assertEqual(ids("?search=فخار"), [a["id"]])
        self.assertEqual(ids("?status=active"), [a["id"]])
        self.assertEqual(ids("?status=inactive"), [b["id"]])
        self.assertEqual(ids("?status=archived"), [c["id"]])
        self.assertEqual(self.sa("get", "categories/?status=x").status_code, 400)
        counts = self.sa("get", "summary/").json()
        self.assertEqual(
            counts["categories"], {"total": 3, "active": 1, "inactive": 1, "archived": 1}
        )
        self.assertEqual(counts["subcategories"]["total"], 1)
        self.assertEqual(self.sa("get", "categories/")["Content-Type"], "application/json")
        self.assertEqual(self.sa("get", f"categories/{a['id']}/").json()["subcategory_count"], 1)


class PublicApiTests(CatalogTestCase):
    def test_guests_see_one_language_and_no_private_fields(self):
        cat = self.make_category(description_ckb="قور")
        self.make_sub(cat)
        for lang, name in [("en", "Pottery"), ("ckb", "گڵکاری"), ("ar", "فخار"), (None, "Pottery")]:
            r = self.client.get(f"{PUBLIC}categories/{cat['id']}/", {"lang": lang} if lang else {})
            body = r.json()
            self.assertEqual(body["name"], name)
            self.assertEqual(body["subcategories"][0]["category"], cat["id"])
        self.assertEqual(
            set(body),
            {"id", "slug", "name", "description", "icon", "image", "display_order", "subcategories"},
        )
        self.assertEqual(self.client.get(f"{PUBLIC}categories/?lang=fr").status_code, 400)
        self.assertEqual(self.client.get(PUBLIC + "categories/").json()["count"], 1)

    def test_a_stale_token_does_not_block_guests(self):
        r = self.client.get(PUBLIC + "categories/", HTTP_AUTHORIZATION="Bearer junk")
        self.assertEqual(r.status_code, 200)

    def test_missing_translation_falls_back_to_english_description(self):
        cat = self.make_category(description_en="Clay")
        r = self.client.get(f"{PUBLIC}categories/{cat['id']}/", {"lang": "ar"})
        self.assertEqual(r.json()["description"], "Clay")


class PermissionTests(CatalogTestCase):
    def test_only_super_admin_and_granted_admins(self):
        cat = self.make_category()
        sub = self.make_sub(cat)
        urls = [
            ("get", "categories/"), ("get", f"categories/{cat['id']}/"),
            ("get", "summary/"), ("get", f"subcategories/{sub['id']}/"),
            ("post", "categories/"), ("patch", f"categories/{cat['id']}/"),
            ("post", f"categories/{cat['id']}/archive/"),
            ("post", "categories/reorder/"), ("put", f"categories/{cat['id']}/image/"),
        ]  # fmt: skip
        self.assertEqual(self.client.get(ADMIN + "categories/").status_code, 401)
        denied = [
            account(kind, grants=["manage_users", "manage_artisans", "manage_drivers"])
            for kind in ("customer", "artisan", "driver", "artisan_driver", "admin")
        ]
        for user in denied:
            for method, url in urls:
                r = self.call(method, ADMIN + url, user, {})
                self.assertEqual(r.status_code, 403, (user.roles, url))
        before = Category.objects.count()
        self.assertEqual(Category.objects.count(), before)
        self.assertFalse(AuditLog.objects.filter(action="category_updated").exists())

        granted = account("admin", grants=["manage_categories"])
        self.assertEqual(self.call("get", ADMIN + "categories/", granted).status_code, 200)
        r = self.call("post", ADMIN + "categories/", granted, {"name_en": "Mine"})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(AuditLog.objects.get(action="category_created", actor=granted).actor, granted)

    def test_permission_can_be_granted_through_the_admin_api(self):
        admin = account("admin", grants=[])
        r = self.call(
            "put", f"/api/admin/admins/{admin.pk}/", self.super_admin,
            {"permissions": ["manage_categories"]},
        )  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["permissions"], ["manage_categories"])
        me = self.call("get", "/api/auth/me/", admin).json()
        self.assertEqual(me["permissions"], ["manage_categories"])
        self.assertEqual(self.call("get", ADMIN + "categories/", admin).status_code, 200)

    def test_public_endpoints_are_read_only(self):
        r = self.client.post(PUBLIC + "categories/", NAMES, format="json")
        self.assertEqual(r.status_code, 405)


class AuditTests(CatalogTestCase):
    def actions(self):
        return list(AuditLog.objects.order_by("id").values_list("action", flat=True))

    def test_every_change_is_recorded_with_actor_and_values(self):
        AuditLog.objects.all().delete()
        cat = self.make_category()
        sub = self.make_sub(cat)
        self.sa("patch", f"categories/{cat['id']}/", {"name_en": "Clay"})
        self.sa("patch", f"categories/{cat['id']}/", {"is_active": False})
        self.sa("post", f"categories/{cat['id']}/archive/")
        self.sa("post", f"categories/{cat['id']}/restore/")
        self.sa("post", f"categories/{cat['id']}/subcategories/reorder/", {"ids": [sub["id"]]})
        self.sa("patch", f"subcategories/{sub['id']}/", {"is_active": False})
        self.assertEqual(
            self.actions(),
            ["category_created", "subcategory_created", "category_updated",
             "category_status_changed", "category_archived", "category_restored",
             "subcategory_status_changed"],
        )  # fmt: skip
        entry = AuditLog.objects.get(action="category_updated")
        self.assertEqual(entry.actor, self.super_admin)
        self.assertIsNone(entry.target)
        self.assertEqual((entry.object_type, entry.object_id), ("category", cat["id"]))
        self.assertEqual(entry.changes["name_en"], ["Pottery", "Clay"])

    def test_reordering_is_recorded_only_when_it_changes_something(self):
        a = self.make_category()["id"]
        b = self.make_category(name_en="B", name_ckb="b", name_ar="b")["id"]
        AuditLog.objects.all().delete()
        self.sa("post", "categories/reorder/", {"ids": [a, b]})
        self.assertEqual(self.actions(), [])
        self.sa("post", "categories/reorder/", {"ids": [b, a]})
        entry = AuditLog.objects.get()
        self.assertEqual((entry.action, entry.changes["order"]), ("categories_reordered", [[a, b], [b, a]]))

    def test_failed_requests_leave_no_entry(self):
        before = AuditLog.objects.count()
        self.sa("post", "categories/", {"name_en": "x", "is_active": True})
        self.assertEqual(AuditLog.objects.count(), before)

    def test_audit_api_lists_catalog_entries(self):
        self.make_category()
        r = self.call("get", "/api/admin/audit-logs/", self.super_admin).json()
        entry = r["results"][0]
        self.assertEqual((entry["action"], entry["target"], entry["object_type"]), ("category_created", None, "category"))


class ImageTests(CatalogTestCase):
    def setUp(self):
        super().setUp()
        self.cat = self.make_category()

    def put(self, content, name="x.png", user=None, kind="categories", pk=None):
        url = f"{ADMIN}{kind}/{pk or self.cat['id']}/image/"
        return self.call(
            "put", url, user or self.super_admin, {"image": upload(content, name)},
            format="multipart",
        )  # fmt: skip

    def files(self, pattern="*.*"):
        return sorted(p.suffix for p in Path(self.media).rglob(pattern))

    def test_valid_images_are_stored_under_a_random_name(self):
        for kind, ext in (("PNG", "png"), ("JPEG", "jpg"), ("WEBP", "webp")):
            r = self.put(picture(kind), "evil.exe")  # name and extension are ignored
            self.assertEqual(r.status_code, 200, r.content)
            url = r.json()["image"]
            self.assertTrue(url.endswith("." + ext), url)
            self.assertNotIn("evil", url)
            self.assertEqual(self.files(), ["." + ext])  # the previous one was removed

    def test_removing_deletes_the_file(self):
        self.put(picture())
        r = self.sa("delete", f"categories/{self.cat['id']}/image/")
        self.assertIsNone(r.json()["image"])
        self.assertEqual(self.files(), [])

    def test_bad_files_are_rejected_by_content(self):
        cases = [
            (b"MZ-fake executable, not an image", "invalid_image"),
            (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "invalid_image"),
            (b"%PDF-1.4 hello", "invalid_image"),
            (picture("GIF"), "unsupported_image_format"),
            (picture("PNG")[:-20], "invalid_image"),  # truncated
            (picture(size=(10, 10)), "image_dimensions"),
            (picture(size=(5000, 70)), "image_dimensions"),
        ]
        for content, code in cases:
            r = self.put(content, "photo.png")
            self.assertEqual(r.status_code, 400, code)
            self.assertEqual(r.json()["error"]["codes"]["image"], [code])
        self.assertEqual(self.files(), [])

    @override_settings(IMAGE_MAX_BYTES=100)
    def test_size_limit_is_configurable(self):
        r = self.put(picture(size=(300, 300)))
        self.assertEqual(r.json()["error"]["codes"]["image"], ["image_too_large"])

    def test_missing_file_and_other_roles(self):
        url = f"{ADMIN}categories/{self.cat['id']}/image/"
        r = self.call("put", url, self.super_admin, {}, format="multipart")
        self.assertEqual(r.json()["error"]["codes"]["image"], ["required"])
        self.assertEqual(self.put(picture(), user=account("artisan")).status_code, 403)

    def test_a_refused_upload_is_never_decoded_and_uploads_are_limited(self):
        with patch.dict(SimpleRateThrottle.THROTTLE_RATES, {"picture_minute": "3/min"}):
            with patch("PIL.Image.open", wraps=Image.open) as opened:
                self.assertEqual(self.put(picture(), pk=999999).status_code, 404)
                self.sa("post", f"categories/{self.cat['id']}/archive/")
                self.assertCode(self.put(picture()), "archived")
                self.sa("post", f"categories/{self.cat['id']}/restore/")
            self.assertFalse(opened.called)
            self.assertEqual(self.put(picture()).status_code, 200)  # the third try of this minute
            self.assertEqual(self.put(picture()).status_code, 429)

    def test_archived_records_keep_their_picture_and_refuse_changes(self):
        self.put(picture())
        self.sa("post", f"categories/{self.cat['id']}/archive/")
        r = self.sa("delete", f"categories/{self.cat['id']}/image/")
        self.assertCode(r, "archived")
        self.assertEqual(self.files(), [".png"])

    def test_subcategory_image_and_public_url(self):
        sub = self.make_sub(self.cat)
        r = self.put(picture(), kind="subcategories", pk=sub["id"])
        self.assertEqual(r.status_code, 200, r.content)
        public = self.client.get(f"{PUBLIC}subcategories/{sub['id']}/").json()
        self.assertTrue(public["image"].startswith("http"))


class SeedTests(CatalogTestCase):
    def run_seed(self):
        call_command("seed_catalog", stdout=io.StringIO())

    def test_creates_the_taxonomy_once(self):
        self.run_seed()
        self.run_seed()
        self.assertEqual((Category.objects.count(), Subcategory.objects.count()), (7, 37))
        self.assertEqual(Category.objects.filter(is_active=True).count(), 7)
        for model in (Category, Subcategory):
            for row in model.objects.all():
                self.assertTrue(row.name_ckb and row.name_ar, row.slug)

    def test_keeps_administrative_changes(self):
        self.run_seed()
        food = Category.objects.get(slug="homemade-food")
        cakes = food.subcategories.get(slug="cakes-and-desserts")
        food.name_en, food.name_ckb, food.is_active = "Food", "خۆراک", False
        food.image = "catalog/category/mine.png"
        food.save()
        cakes.archived_at = food.created_at
        cakes.save()
        food.subcategories.filter(slug="homemade-meals").update(display_order=99)
        self.run_seed()
        food.refresh_from_db()
        cakes.refresh_from_db()
        self.assertEqual((food.name_en, food.name_ckb, food.is_active), ("Food", "خۆراک", False))
        self.assertEqual(food.image.name, "catalog/category/mine.png")
        self.assertIsNotNone(cakes.archived_at)  # not restored
        self.assertEqual(food.subcategories.get(slug="homemade-meals").display_order, 99)
        self.assertEqual((Category.objects.count(), Subcategory.objects.count()), (7, 37))

    def test_a_renamed_record_is_found_by_its_slug_not_its_name(self):
        self.run_seed()
        Category.objects.filter(slug="art-and-paintings").update(
            name_en="Fine Art", name_ckb="هونەری جوان", name_ar="فنون"
        )
        Subcategory.objects.filter(slug="portraits").update(name_en="Faces")
        self.run_seed()
        self.assertEqual((Category.objects.count(), Subcategory.objects.count()), (7, 37))
        self.assertFalse(Category.objects.filter(name_en="Art and Paintings").exists())
        self.assertEqual(Category.objects.get(slug="art-and-paintings").name_en, "Fine Art")

    def test_a_missing_seed_record_is_added_back(self):
        self.run_seed()
        Subcategory.objects.filter(slug="candles").delete()
        self.run_seed()
        self.assertEqual(Subcategory.objects.count(), 37)

    def test_a_name_clash_stops_everything_with_a_clear_message(self):
        Category.objects.create(slug="mine", name_en="Art and Paintings")
        Category.objects.create(slug="other", name_en="x", name_ar="طعام منزلي")
        with self.assertRaises(CommandError) as caught:
            self.run_seed()
        message = str(caught.exception)
        self.assertIn("Nothing was changed", message)
        self.assertIn("'art-and-paintings': the English name 'Art and Paintings' is already used by 'mine'", message)
        self.assertIn("'homemade-food': the Arabic name", message)
        self.assertEqual((Category.objects.count(), Subcategory.objects.count()), (2, 0))  # rolled back

    def test_a_failure_halfway_rolls_back(self):
        from unittest import mock

        real = Subcategory.objects.create
        calls = []

        def fail_on_tenth(**kw):
            calls.append(1)
            if len(calls) == 10:
                raise RuntimeError("disk full")
            return real(**kw)

        with mock.patch.object(Subcategory.objects, "create", fail_on_tenth):
            with self.assertRaises(RuntimeError):
                self.run_seed()
        self.assertEqual((Category.objects.count(), Subcategory.objects.count()), (0, 0))


class SuggestionTests(CatalogTestCase):
    MINE = "/api/catalog/suggestions/"

    def setUp(self):
        super().setUp()
        self.artisan = account("artisan")

    def send(self, name="Soap", reason="I make soap", user=None):
        return self.call("post", self.MINE, user or self.artisan, {"name": name, "reason": reason})

    def test_an_artisan_suggests_and_sees_only_their_own(self):
        r = self.send("  Hand   made soap ")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual((r.json()["name"], r.json()["status"]), ("Hand made soap", "pending"))
        other = account("artisan", email="second@example.com", phone_number="+9647509998877")
        self.send("Wool", user=other)
        rows = self.call("get", self.MINE, self.artisan).json()["results"]
        self.assertEqual([row["name"] for row in rows], ["Hand made soap"])
        self.assertNotIn("artisan_name", rows[0])

    def test_only_an_artisan_may_suggest(self):
        for user in (None, account("customer"), self.super_admin):
            self.assertIn(self.call("post", self.MINE, user, {"name": "Soap", "reason": "x"}).status_code, (401, 403))

    def test_blank_unknown_repeated_and_too_many_are_refused(self):
        self.assertEqual(self.send(" ").status_code, 400)
        self.assertEqual(self.call("post", self.MINE, self.artisan, {"name": "a", "reason": "b", "status": "approved"}).status_code, 400)
        self.send("Soap")
        self.assertEqual(self.send("SOAP").json()["error"]["codes"]["name"], ["already_suggested"])
        for name in ("b", "c", "d", "e"):
            self.assertEqual(self.send(name).status_code, 201)
        self.assertEqual(self.send("f").json()["error"]["codes"]["name"], ["suggestion_limit"])

    def test_a_category_manager_answers_once_and_it_is_audited(self):
        pk = self.send().json()["id"]
        url = f"suggestions/{pk}/decide/"
        listed = self.sa("get", "suggestions/?status=pending").json()["results"]
        self.assertEqual([(row["id"], row["artisan_name"]) for row in listed], [(pk, self.artisan.full_name)])
        r = self.sa("post", url, {"decision": "approved", "note": "Good idea"})
        self.assertEqual((r.status_code, r.json()["status"], r.json()["note"]), (200, "approved", "Good idea"))
        self.assertEqual(self.sa("post", url, {"decision": "approved", "note": "Good idea"}).status_code, 200)
        self.assertEqual(self.sa("post", url, {"decision": "rejected", "note": "No"}).json()["error"]["codes"]["decision"], ["already_decided"])
        entries = AuditLog.objects.filter(action="category_suggestion_decided")
        self.assertEqual([(e.object_type, e.object_id) for e in entries], [("categorysuggestion", pk)])
        self.assertFalse(Category.objects.filter(name_en="Soap").exists())
        self.assertEqual(self.call("get", self.MINE, self.artisan).json()["results"][0]["note"], "Good idea")

    def test_others_cannot_read_or_answer(self):
        pk = self.send().json()["id"]
        for user in (self.artisan, account("admin", grants=())):
            self.assertEqual(self.call("get", ADMIN + "suggestions/", user).status_code, 403)
            self.assertEqual(self.call("post", ADMIN + f"suggestions/{pk}/decide/", user, {"decision": "approved"}).status_code, 403)
        self.assertEqual(self.sa("get", "suggestions/?status=nope").status_code, 400)

    def decide(self, pk, decision, note="", user=None):
        return self.call("post", ADMIN + f"suggestions/{pk}/decide/", user or self.super_admin, {"decision": decision, "note": note})

    def code(self, r, field):
        return r.status_code, r.json()["error"]["codes"][field]

    def test_approving_creates_no_category(self):
        before = (Category.objects.count(), Subcategory.objects.count())
        self.assertEqual(self.decide(self.send().json()["id"], "approved").status_code, 200)  # no note needed
        self.assertEqual((Category.objects.count(), Subcategory.objects.count()), before)

    def test_a_rejection_needs_a_reason(self):
        pk = self.send().json()["id"]
        url = ADMIN + f"suggestions/{pk}/decide/"
        for body in ({"decision": "rejected"}, {"decision": "rejected", "note": ""}, {"decision": "rejected", "note": " \n\t "}):
            self.assertEqual(self.code(self.call("post", url, self.super_admin, body), "note"), (400, ["blank"]), body)
        self.assertEqual(CategorySuggestion.objects.get(pk=pk).status, "pending")
        self.assertFalse(AuditLog.objects.filter(object_type="categorysuggestion").exists())
        self.assertEqual(self.decide(pk, "rejected", "Candles covers it").status_code, 200)
        with self.assertRaises(IntegrityError), transaction.atomic():  # the database holds the rule too
            CategorySuggestion.objects.filter(pk=pk).update(note="")

    def test_a_restricted_artisan_can_still_suggest(self):
        application = Application.objects.create(user=self.artisan, status="approved", business_name="X", slug="x")
        profile = BusinessProfile.objects.create(
            user=self.artisan, application=application, slug="x", business_name="X", description="d", operates_from="home", city="E", district="D",
            public_phone="07501234567", public_phone_consent_version="v", public_phone_consent_at=timezone.now(), approved_at=timezone.now(),
        )  # fmt: skip
        set_restriction(self.super_admin, profile.pk, "Repeated complaints")
        self.assertIn("selling_restricted", publishing_eligibility(User.objects.get(pk=self.artisan.pk)).reasons)
        self.assertEqual(self.send().status_code, 201)

    def test_only_the_super_admin_and_category_managers_review(self):
        pk = self.send().json()["id"]
        url = ADMIN + f"suggestions/{pk}/decide/"
        suspended = account("admin")
        change_account(self.super_admin, suspended.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "suspended"})
        others = account("admin", grants=("manage_users", "manage_artisans", "manage_drivers"))
        for user, expected in (
            (None, 401), (suspended, 401), (account("customer"), 403), (self.artisan, 403), (account("driver"), 403),
            (account("admin", grants=()), 403), (others, 403),
        ):  # fmt: skip
            self.assertEqual(self.call("get", ADMIN + "suggestions/", user).status_code, expected, user)
            self.assertEqual(self.call("post", url, user, {"decision": "approved"}).status_code, expected, user)
        manager = account("admin", grants=("manage_categories",))
        self.assertEqual(self.call("get", ADMIN + "suggestions/", manager).status_code, 200)
        self.assertEqual(self.decide(pk, "approved", user=manager).status_code, 200)
        manager.user_permissions.clear()  # taken away: the next request is refused
        self.assertEqual(self.decide(pk, "approved", user=manager).status_code, 403)

    def test_only_the_identical_answer_may_be_sent_again(self):
        pk = self.send().json()["id"]
        other = account("admin", grants=("manage_categories",))
        self.assertEqual(self.decide(pk, "rejected", "Covered").status_code, 200)
        self.assertEqual(self.decide(pk, "rejected", "Covered").status_code, 200)  # a lost answer sent again
        for decision, note, user in (("rejected", "Another reason", None), ("rejected", "Covered", other), ("approved", "", None)):
            self.assertEqual(self.code(self.decide(pk, decision, note, user), "decision"), (400, ["already_decided"]), (decision, note, user))
        self.assertEqual(CategorySuggestion.objects.get(pk=pk).note, "Covered")
        self.assertEqual(AuditLog.objects.filter(object_type="categorysuggestion").count(), 1)
        self.assertEqual(self.decide(999999, "approved").status_code, 404)

    def test_the_audit_entry_says_nothing_about_the_artisan(self):
        pk = self.send("Soap", "My own private reason").json()["id"]
        self.decide(pk, "rejected", "Covered")
        entry = AuditLog.objects.get(object_type="categorysuggestion")
        self.assertIsNone(entry.target)
        self.assertEqual(sorted(entry.changes), ["reason", "status", "suggestion"])
        url = "/api/admin/audit-logs/?object_type=categorysuggestion"
        self.assertEqual(self.call("get", url, account("admin")).status_code, 403)  # every grant, but not the Super Admin
        r = self.call("get", url, self.super_admin)
        self.assertEqual(r.json()["results"][0]["changes"], {"suggestion": "Soap", "status": ["pending", "rejected"], "reason": "Covered"})
        for secret in (self.artisan.email, self.artisan.full_name, self.artisan.phone_number, "My own private reason"):
            self.assertNotIn(secret, r.content.decode())

    def test_one_account_cannot_touch_another(self):
        pk = self.send().json()["id"]
        other = account("artisan")
        for extra in ({"artisan": other.pk}, {"status": "approved"}, {"note": "x"}, {"decided_by": self.artisan.pk}):
            body = {"name": "Wool", "reason": "r", **extra}
            self.assertEqual(self.call("post", self.MINE, self.artisan, body).status_code, 400, extra)
        self.assertEqual(CategorySuggestion.objects.count(), 1)
        self.assertEqual(self.call("get", f"{self.MINE}?artisan={self.artisan.pk}", other).json()["results"], [])
        self.assertEqual(self.decide(pk, "approved", user=other).status_code, 403)

    def test_a_revoked_or_suspended_artisan_is_refused(self):
        change_account(self.super_admin, self.artisan.pk, AuditLog.Action.ACCOUNT_UPDATED, {"is_artisan": False})
        self.assertEqual(self.send().status_code, 403)
        self.assertEqual(self.call("get", self.MINE, self.artisan).status_code, 403)
        change_account(self.super_admin, self.artisan.pk, AuditLog.Action.ACCOUNT_UPDATED, {"is_artisan": True, "status": "suspended"})
        self.assertEqual(self.send().status_code, 401)

    def test_a_name_repeats_whatever_its_spacing_or_case_and_only_while_it_waits(self):
        pk = self.send("Hand made soap").json()["id"]
        for again in ("hand MADE soap", "  Hand   made soap "):
            self.assertEqual(self.code(self.send(again), "name"), (400, ["already_suggested"]), again)
        for name in ("سابوونی دەستی", "صابون يدوي"):
            self.assertEqual(self.send(name).status_code, 201, name)
            self.assertEqual(self.code(self.send(f" {name} "), "name"), (400, ["already_suggested"]), name)
        self.assertEqual(self.send("Hand made soap", user=account("artisan")).status_code, 201)  # another Artisan's own
        self.decide(pk, "approved")
        self.assertEqual(self.send("Hand made soap").status_code, 201)

    def test_an_answered_suggestion_frees_a_place(self):
        ids = [self.send(f"n{i}").json()["id"] for i in range(5)]
        self.assertEqual(self.code(self.send("six"), "name"), (400, ["suggestion_limit"]))
        self.decide(ids[0], "rejected", "No")
        self.assertEqual(self.send("six").status_code, 201)
