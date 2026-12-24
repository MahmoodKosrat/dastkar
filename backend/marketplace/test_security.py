"""Phase 7: security review regression tests (attacks, sanitization, integration)."""

from dastkar.testing import signed_in
from django.test import SimpleTestCase

from accounts.audit_safe import safe_changes


class AuditSafeTests(SimpleTestCase):
    def test_pictures_show_only_whether_one_is_set(self):
        out = safe_changes({"image": ["catalog/category/a1b2.png", ""]})
        self.assertEqual(out, {"image": [True, False]})
        self.assertEqual(safe_changes({"image": "C:/private_media/x.jpg"}), {"image": [False, True]})

    def test_unknown_and_secret_keys_are_dropped(self):
        out = safe_changes({"password": "x", "refresh_token": "t", "api_secret": "s", "address_detail": "House 12", "public_phone": "0750", "status": ["active", "suspended"]})
        self.assertEqual(out, {"status": ["active", "suspended"]})

    def test_nested_values_are_not_passed_through(self):
        out = safe_changes({"order": [[1, 2], [2, 1]], "specialties": [[], [{"secret": "x"}]], "reason": {"deep": 1}, "name_en": ["A", {"x": 1}]})
        self.assertEqual(out["order"], [[1, 2], [2, 1]])
        self.assertEqual(out["specialties"], [[], ["[hidden]"]])
        self.assertEqual(out["reason"], "[hidden]")
        self.assertEqual(out["name_en"], ["A", "[hidden]"])

    def test_paths_are_hidden_but_reasons_are_kept(self):
        for bad in ("C:/Users/x/file", "/etc/passwd", ".." + chr(92) + "x", "media/p.jpg", "private_media/a"):
            self.assertEqual(safe_changes({"slug": bad}), {"slug": "[hidden]"}, bad)
        self.assertEqual(safe_changes({"slug": "pottery"}), {"slug": "pottery"})
        self.assertEqual(safe_changes({"reason": "Not handmade/cheap copy at C:/ prices"}), {"reason": "Not handmade/cheap copy at C:/ prices"})

    def test_permissions_only_known_codes_and_language_fields_pass(self):
        out = safe_changes({"permissions": [["manage_users"], ["evil", "manage_artisans"]], "label_ckb": ["a", "b"], "help_ar": [None, "x"], "description_en": ["", "d"]})
        self.assertEqual(out["permissions"], [["manage_users"], ["manage_artisans"]])
        self.assertEqual(set(out), {"permissions", "label_ckb", "help_ar", "description_en"})

    def test_long_text_and_lists_are_capped_and_none_is_safe(self):
        self.assertEqual(len(safe_changes({"reason": "x" * 5000})["reason"]), 500)
        self.assertEqual(len(safe_changes({"order": [list(range(1000)), []]})["order"][0]), 200)
        self.assertEqual(safe_changes(None), {})
        self.assertEqual(safe_changes({"image": None}), {"image": [False, False]})


# --- Phase 6 review items: shop list queries and the SQL state filter -------------------------------

import datetime  # noqa: E402

from django.db import connection  # noqa: E402
from django.test.utils import CaptureQueriesContext  # noqa: E402

from artisans import shop  # noqa: E402
from artisans.models import BusinessProfile, Product  # noqa: E402
from artisans.test_products import ProductCase  # noqa: E402

SHOPS = "/api/admin/artisans/profiles/"


class ShopListTests(ProductCase):
    def listing(self, query="", user=None):
        r = self.call("get", SHOPS + ("?" + query if query else ""), user or self.reviewer)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_query_count_does_not_grow_with_the_page(self):
        with signed_in(self.reviewer):
            self.listing()  # warm up caches such as content types and permissions
            with CaptureQueriesContext(connection) as one:
                self.listing()
        for _ in range(5):
            self.live(self.approved_artisan())
        with signed_in(self.reviewer), CaptureQueriesContext(connection) as six:
            data = self.listing()
        self.assertEqual(data["count"], 6)
        self.assertEqual(len(six), len(one), [q["sql"][:80] for q in six.captured_queries])  # no query per row
        self.assertLessEqual(len(six), 12)

    def test_the_sql_state_matches_shop_state_on_every_boundary(self):
        profile = self.profile()
        today = shop._local().date()
        day = datetime.timedelta(days=1)
        cases = [
            {"availability": "open"}, {"availability": "closed"},
            {"availability": "vacation"},  # no dates: always away
            {"availability": "vacation", "vacation_start": today, "vacation_end": today},  # first and last day
            {"availability": "vacation", "vacation_start": today + day, "vacation_end": today + 2 * day},  # starts tomorrow: still open
            {"availability": "vacation", "vacation_start": today - 2 * day, "vacation_end": today - day},  # ended yesterday: open
            {"availability": "vacation", "vacation_start": today - day, "vacation_end": None},
            {"availability": "vacation", "vacation_start": None, "vacation_end": today},
            {"availability": "vacation", "vacation_start": None, "vacation_end": today - day},
            {"availability": "closed", "vacation_start": today, "vacation_end": today},
        ]
        stamp = profile.created_at
        for restricted in (None, stamp):  # a restriction wins over everything
            for fields in cases:
                BusinessProfile.objects.filter(pk=profile.pk).update(
                    restricted_at=restricted, **{"vacation_start": None, "vacation_end": None, **fields}
                )
                fresh = BusinessProfile.objects.get(pk=profile.pk)
                expected = shop.shop_state(fresh)["state"]
                got = [s for s in ("open", "temporarily_closed", "vacation", "restricted") if BusinessProfile.objects.filter(pk=profile.pk).filter(shop.state_q(s)).exists()]
                self.assertEqual(got, [expected], (restricted, fields))

    def test_state_filter_pages_are_exact(self):
        owners = [self.approved_artisan() for _ in range(6)]
        today = shop._local().date()
        BusinessProfile.objects.filter(user=owners[0]).update(availability="closed")
        BusinessProfile.objects.filter(user=owners[1]).update(availability="vacation", vacation_start=today, vacation_end=today)
        BusinessProfile.objects.filter(user=owners[2]).update(availability="vacation", vacation_start=today + datetime.timedelta(days=3))
        BusinessProfile.objects.filter(user=owners[3]).update(restricted_at=self.profile().created_at, availability="closed")
        counts = {s: BusinessProfile.objects.filter(shop.state_q(s)).count() for s in ("open", "temporarily_closed", "vacation", "restricted")}
        self.assertEqual(counts, {"open": 4, "temporarily_closed": 1, "vacation": 1, "restricted": 1})  # six new shops and the fixture
        for state, total in counts.items():
            seen = []
            for page in range(1, 5):
                r = self.call("get", f"{SHOPS}?state={state}&page_size=2&page={page}", self.reviewer)
                if r.status_code == 404:
                    break
                body = r.json()
                self.assertEqual(body["count"], total, state)
                self.assertLessEqual(len(body["results"]), 2)
                seen += [row["id"] for row in body["results"]]
                self.assertTrue(all(row["state"] == state for row in body["results"]), state)
            self.assertEqual((len(seen), len(set(seen))), (total, total), state)


# --- Security review: attack cases not covered elsewhere ---------------------------------------------

from datetime import timedelta  # noqa: E402

from accounts.tokens import AccessToken  # noqa: E402

from accounts.models import AuditLog, User  # noqa: E402
from catalog.models import AttributeOption  # noqa: E402
from accounts.test_rbac import account  # noqa: E402
from artisans.test_products import PRODUCTS  # noqa: E402

PUBLIC = "/api/products/"


class AttackTests(ProductCase):
    def setUp(self):
        super().setUp()
        self.rival = self.approved_artisan()
        self.pid = self.live()

    def test_an_expired_access_token_is_refused_everywhere(self):
        token = AccessToken.for_user(self.artisan)
        token.set_exp(from_time=token.current_time - timedelta(hours=1), lifetime=timedelta(minutes=1))
        for url in (PRODUCTS, "/api/artisans/shop/", "/api/favorites/ids/", "/api/auth/me/"):
            r = self.client.get(url, **self.bearer(str(token)))
            self.assertEqual(r.status_code, 401, url)

    def test_a_token_for_another_signing_key_or_garbage_is_refused(self):
        for bad in ("garbage", "a.b.c", ""):
            self.assertEqual(self.client.get(PRODUCTS, **self.bearer(bad)).status_code, 401)

    def test_a_rival_artisan_cannot_touch_my_product_in_any_way(self):
        base = f"{PRODUCTS}{self.pid}/"
        image = self.call("get", base, self.artisan).json()["images"][0]["id"]
        for method, url, body in [
            ("get", base, None), ("patch", base, {"title": "hijack"}), ("post", base + "publish/", None), ("post", base + "hide/", None),
            ("post", base + "archive/", None), ("post", base + "duplicate/", None), ("get", f"{base}images/{image}/file/", None),
            ("delete", f"{base}images/{image}/", None), ("post", f"{base}images/{image}/cover/", None), ("post", base + "images/order/", {"ids": [image]}),
        ]:
            r = self.call(method, url, self.rival, body)
            self.assertIn(r.status_code, (403, 404), (method, url, r.status_code))
        self.assertEqual(Product.objects.get(pk=self.pid).title, "Blue bowl")

    def test_protected_fields_cannot_be_forged_on_shop_and_account_writes(self):
        profile = self.profile()
        for field, value in [("slug", "stolen"), ("restricted_at", None), ("approved_at", "2020-01-01T00:00:00Z"), ("user", self.rival.pk), ("application", 1), ("restriction_reason", ""), ("address_public_at", None), ("id", 99)]:
            r = self.call("patch", "/api/artisans/shop/", self.artisan, {field: value})
            self.assertEqual(r.status_code, 400, field)
        for field in ("is_staff", "is_superuser", "is_artisan", "is_driver", "is_active", "status", "permissions", "email_verified"):
            self.call("patch", "/api/auth/me/", self.rival, {field: True})
        rival = User.objects.get(pk=self.rival.pk)
        self.assertEqual((rival.is_staff, rival.is_superuser, rival.is_driver, rival.is_active), (False, False, False, True))
        self.assertEqual(BusinessProfile.objects.get(pk=profile.pk).slug, profile.slug)

    def test_only_an_approved_specialty_can_host_a_product_even_after_an_edit(self):
        woodwork = self.sub(self.craft, "woodwork", "Woodwork")  # a sibling that was never approved
        self.assertEqual(self.call("patch", f"{PRODUCTS}{self.pid}/", self.artisan, {"subcategory": woodwork.pk}).status_code, 400)
        self.assertEqual(self.make(sub=woodwork).status_code, 400)
        self.assertEqual(Product.objects.get(pk=self.pid).subcategory_id, self.pottery.pk)

    def test_known_urls_stop_working_when_the_product_leaves_the_market(self):
        r = self.call("get", PUBLIC + f"{self.pid}/")
        picture = r.json()["images"][0]["url"].replace("http://testserver", "")
        self.assertEqual(self.client.get(picture).status_code, 200)
        for how in ("hide", "archive"):
            pid = self.live()
            image = self.call("get", f"{PUBLIC}{pid}/").json()["images"][0]["url"].replace("http://testserver", "")
            self.assertEqual(self.client.get(image).status_code, 200)
            self.act(pid, how)
            self.assertEqual(self.client.get(image).status_code, 404, how)
            self.assertEqual(self.call("get", f"{PUBLIC}{pid}/").status_code, 404, how)
        # restriction, a deactivated category and removal all take the old picture URL away too
        self.call("post", f"/api/admin/artisans/profiles/{self.profile().pk}/restriction/", self.reviewer, {"reason": "x"})
        self.assertEqual(self.client.get(picture).status_code, 404)
        self.call("delete", f"/api/admin/artisans/profiles/{self.profile().pk}/restriction/", self.reviewer)
        self.assertEqual(self.client.get(picture).status_code, 200)
        self.craft.is_active = False
        self.craft.save()
        self.assertEqual(self.client.get(picture).status_code, 404)
        self.craft.is_active = True
        self.craft.save()
        self.call("post", f"/api/admin/artisans/products/{self.pid}/remove/", self.boss, {"reason": "x"})
        self.assertEqual(self.client.get(picture).status_code, 404)

    def test_the_admin_without_super_powers_cannot_escalate(self):
        admin = account("admin", grants=["manage_users"])
        for method, url, body in [
            ("put", f"/api/admin/admins/{admin.pk}/", {"permissions": ["manage_users", "manage_artisans", "manage_categories"]}),
            ("patch", f"/api/admin/users/{self.boss.pk}/", {"status": "suspended"}),
            ("patch", f"/api/admin/users/{self.artisan.pk}/", {"is_staff": True}),
            ("delete", f"/api/admin/users/{self.boss.pk}/", None),
            ("get", "/api/admin/overview/", None), ("get", "/api/admin/audit-logs/", None),
            ("get", "/api/admin/catalog/attributes/", None), ("get", "/api/admin/artisans/products/", None),
        ]:
            r = self.call(method, url, admin, body)
            self.assertIn(r.status_code, (400, 403, 404), (method, url))
        self.assertFalse(User.objects.get(pk=self.artisan.pk).is_staff)
        self.assertEqual(list(User.objects.get(pk=admin.pk).user_permissions.values_list("codename", flat=True)), ["manage_users"])
        self.assertEqual(User.objects.filter(is_superuser=True).count(), 1)

    def test_page_size_is_capped_and_hostile_pages_do_not_crash(self):
        self.assertLessEqual(len(self.call("get", PUBLIC + "?page_size=100000").json()["results"]), 100)
        for q in ("page=0", "page=-1", "page=abc", "page_size=-5", "page_size=abc"):
            self.assertIn(self.call("get", PUBLIC + "?" + q).status_code, (200, 404), q)


# --- The whole implemented lifecycle, through the API only ----------------------------------------------

from artisans.tests import ADMIN, API, FULL  # noqa: E402

OVERVIEW = "/api/admin/overview/"
ATTR = "/api/admin/catalog/attributes/"


class LifecycleTests(ProductCase):
    def stats(self):
        return self.call("get", OVERVIEW, self.boss).json()

    def kinds(self, user):
        return [n["kind"] for n in self.call("get", API + "notifications/", user).json()]

    def listed(self, query=""):
        r = self.call("get", PUBLIC + ("?" + query if query else ""))
        return [p["id"] for p in r.json()["results"]]

    def test_registration_to_restoration(self):
        # 1. a Customer registers and applies for Pottery and Cakes; Cakes is declined at first
        body = {"email": "new@example.com", "full_name": "New Maker", "phone_number": "+9647509998877", "password": "Str0ng-pass-9"}
        reg = self.client.post("/api/auth/register/", body, format="json")
        self.assertEqual(reg.status_code, 201, reg.content)
        maker = User.objects.get(email="new@example.com")
        self.assertFalse(maker.is_artisan)
        self.assertEqual(self.call("post", API + "application/", maker).status_code, 201)
        self.call("patch", API + "application/", maker, {**FULL, "business_name": "Lifecycle Studio", "specialties": [self.pottery.pk, self.cakes.pk]})
        app_id = self.call("post", API + "application/submit/", maker).json()["id"]
        self.assertEqual(self.stats()["applications"]["pending"], 1)
        self.assertIn("pending_applications", {a["key"] for a in self.stats()["attention"]})
        # 2. partial approval, then the second specialty through a request
        self.assertEqual(self.approve(app_id, [self.pottery.pk, self.cakes.pk], rejected=(self.cakes.pk,)).status_code, 200)
        maker = User.objects.get(pk=maker.pk)
        self.assertTrue(maker.is_artisan)
        self.assertEqual(self.make(maker, sub=self.cakes).status_code, 400)  # not approved yet
        self.assertEqual(self.call("post", API + "specialties/requests/", maker, {"subcategories": [self.cakes.pk]}).status_code, 201)
        request_id = self.call("get", ADMIN + "specialty-requests/?status=pending", self.reviewer).json()["results"][0]["id"]
        self.assertEqual(self.call("post", f"{ADMIN}specialty-requests/{request_id}/approve/", self.reviewer, {}).status_code, 200)
        self.assertEqual(self.make(maker, sub=self.cakes).status_code, 201)  # the expansion works
        self.assertEqual(self.stats()["applications"]["pending"], 0)
        self.assertTrue({"application_approved", "specialty_approved"} <= set(self.kinds(maker)))
        # 3. shop set-up and a dynamic product that needs an attribute
        color = self.choice("color", "single", "blue", "red")
        self.assertEqual(self.call("patch", API + "shop/", maker, {"bio": "Potter for ten years"}).status_code, 200)
        draft = self.call("post", PRODUCTS, maker, {"subcategory": self.pottery.pk, "title": "Lifecycle bowl", "description": "Hand-thrown", "price_iqd": 20000, "discount_price_iqd": 15000, "stock_quantity": 3, "attributes": {"color": "blue"}})
        self.assertEqual(draft.status_code, 201, draft.content)
        pid = draft.json()["id"]
        self.assertEqual(self.listed(), [])  # a draft is not discoverable
        self.assertEqual(self.call("post", f"{PRODUCTS}{pid}/publish/", maker).status_code, 400)  # no picture yet
        self.assertEqual(self.img(maker, pid).status_code, 201)
        self.assertEqual(self.call("post", f"{PRODUCTS}{pid}/publish/", maker).status_code, 200)
        s = self.stats()
        self.assertEqual((s["products"]["publicly_visible"], s["shops"]["public"], s["products"]["by_status"]["published"]), (1, 2, 1))  # plus the fixture shop
        # 4. a guest discovers it; a Customer searches, filters by the exact attribute option and saves it
        self.assertEqual(self.listed("search=lifecycle"), [pid])
        blue = AttributeOption.objects.get(definition_id=color["id"], key="blue").pk
        self.assertEqual(self.listed(f"category={self.craft.pk}&attr={color['id']}:{blue}"), [pid])
        self.assertEqual(self.listed("max_price=15000&sort=price_asc"), [pid])  # the discounted price counts
        customer = account("customer")
        slug = BusinessProfile.objects.get(user=maker).slug
        self.assertEqual(self.call("put", f"/api/favorites/products/{pid}/", customer).status_code, 200)
        self.assertEqual(self.call("put", f"/api/favorites/shops/{slug}/", customer).status_code, 200)
        self.assertEqual(self.stats()["favorites"], {"products": 1, "shops": 1})
        # 5. closed and unavailable are not invisible
        self.call("patch", API + "shop/", maker, {"availability": "closed", "availability_message": "Back soon"})
        self.call("patch", f"{PRODUCTS}{pid}/", maker, {"is_available": False})
        item = self.call("get", PUBLIC).json()["results"][0]
        self.assertEqual((item["id"], item["is_available"], item["shop"]["state"]), (pid, False, "temporarily_closed"))
        self.call("patch", API + "shop/", maker, {"availability": "open"})
        self.call("patch", f"{PRODUCTS}{pid}/", maker, {"is_available": True})
        # 6. an administrative restriction hides everything, favorites keep a bare placeholder
        profile_id = BusinessProfile.objects.get(user=maker).pk
        self.assertEqual(self.call("post", f"{ADMIN}profiles/{profile_id}/restriction/", self.reviewer, {"reason": "Check this shop"}).status_code, 200)
        self.assertEqual(self.listed(), [])
        self.assertEqual(self.call("get", f"/api/shops/{slug}/").status_code, 404)
        stub = self.call("get", "/api/favorites/products/", customer).json()["results"][0]
        self.assertEqual(set(stub), {"available", "id", "saved_at"})
        self.assertEqual(self.call("get", "/api/favorites/ids/", customer).json(), {"products": [], "shops": []})
        s = self.stats()
        self.assertEqual((s["products"]["publicly_visible"], s["products"]["published_not_visible"], s["shops"]["restricted"]), (0, 1, 1))
        self.assertIn("selling_restricted", self.kinds(maker))
        self.assertEqual(self.call("post", PRODUCTS, maker, {"subcategory": self.pottery.pk}).status_code, 400)  # cannot create while restricted
        self.assertEqual(self.call("delete", f"{ADMIN}profiles/{profile_id}/restriction/", self.reviewer).status_code, 200)
        self.assertEqual(self.listed(), [pid])
        self.assertEqual(self.call("get", "/api/favorites/ids/", customer).json()["products"], [pid])  # the bookmark returns with its target
        # 7. category deactivation and restoration
        self.craft.is_active = False
        self.craft.save()
        self.assertEqual(self.listed(), [])
        self.craft.is_active = True
        self.craft.save()
        self.assertEqual(self.listed(), [pid])
        # 8. attribute changes after publication: a new required attribute does not unpublish; archiving hides the value
        self.call("post", ATTR, self.boss, {"key": "origin", "type": "short_text", "label_en": "Origin", "label_ckb": "k", "label_ar": "m", "category": self.craft.pk, "is_required": True, "is_active": True})
        self.assertEqual(self.listed(), [pid])
        self.call("post", f"{ATTR}{color['id']}/archive/", self.boss)
        detail = self.call("get", f"{PUBLIC}{pid}/").json()
        self.assertNotIn("Color", [a["label"] for a in detail["attributes"]])  # kept in the database, not shown
        self.assertEqual(self.listed(), [pid])
        # 9. removal by the Super Admin, restoration returns it hidden, republishing brings it back
        self.assertEqual(self.call("post", f"/api/admin/artisans/products/{pid}/remove/", self.boss, {"reason": "Test removal"}).status_code, 200)
        self.assertEqual(self.listed(), [])
        self.assertIn("product_removed", self.kinds(maker))
        self.call("post", f"/api/admin/artisans/products/{pid}/restore/", self.boss)
        self.assertEqual(Product.objects.get(pk=pid).status, "hidden")
        self.assertEqual(self.listed(), [])
        self.assertEqual(self.call("post", f"{PRODUCTS}{pid}/publish/", maker).status_code, 400)  # the new required attribute now applies
        self.assertEqual(self.call("patch", f"{PRODUCTS}{pid}/", maker, {"attributes": {"origin": "Erbil"}}).status_code, 200)
        self.assertEqual(self.call("post", f"{PRODUCTS}{pid}/publish/", maker).status_code, 200)
        self.assertEqual(self.listed(), [pid])
        # 10. every administrative step is in the audit log, once, with its reason
        actions = list(AuditLog.objects.filter(object_id__in=[profile_id, pid]).values_list("action", flat=True))
        for expected in ("selling_restricted", "selling_restored", "product_removed", "product_restored"):
            self.assertEqual(actions.count(expected), 1, expected)
        reasons = {e["action"]: e["changes"].get("reason") for e in self.call("get", "/api/admin/audit-logs/?action=product_removed", self.boss).json()["results"]}
        self.assertEqual(reasons, {"product_removed": "Test removal"})
        s = self.stats()
        self.assertEqual((s["products"]["publicly_visible"], s["products"]["total"], s["favorites"]["products"]), (1, 2, 1))  # the second is the Cakes draft from step 2


# --- Concurrency on separate PostgreSQL connections (the schema-change race is covered in artisans) ----------

from django.core.files.base import ContentFile  # noqa: E402
from django.test import TransactionTestCase  # noqa: E402

from artisans import products as product_services, services as artisan_services  # noqa: E402
from artisans.models import ProductImage  # noqa: E402
from artisans.test_products import ProductConcurrencyTests  # noqa: E402
from artisans.tests import picture  # noqa: E402


class RaceTests(TransactionTestCase):
    """Reuses the shop fixture of the product concurrency tests without inheriting their tests."""

    setUp = ProductConcurrencyTests.setUp
    run_threads = ProductConcurrencyTests.run_threads
    draft_ready = ProductConcurrencyTests.draft_ready

    def test_publishing_against_a_selling_restriction_never_leaves_it_public(self):
        for _ in range(3):
            pid = self.draft_ready()
            Product.objects.filter(pk=pid).update(status="draft")
            results = self.run_threads(
                lambda: product_services.publish(self.user, pid),
                lambda: artisan_services.set_restriction(self.boss, self.profile.pk, "Race"),
            )
            self.assertTrue(BusinessProfile.objects.get(pk=self.profile.pk).restricted_at)
            self.assertFalse(product_services.public_products().filter(pk=pid).exists(), results)  # restricted wins either way
            artisan_services.set_restriction(self.boss, self.profile.pk, "")

    def test_removal_against_an_edit_always_ends_removed_and_edits_never_revive_it(self):
        for _ in range(3):
            pid = self.draft_ready()
            product_services.publish(self.user, pid)
            results = self.run_threads(
                lambda: product_services.update_product(self.user, pid, {"title": "Edited"}),
                lambda: product_services.remove_product(self.boss, pid, "Race removal"),
            )
            product = Product.objects.get(pk=pid)
            self.assertEqual(product.status, "removed", results)
            self.assertEqual(product.removed_reason, "Race removal")
            self.assertEqual(AuditLog.objects.filter(action="product_removed", object_id=pid).count(), 1)

    def test_cover_selection_against_deleting_that_picture_keeps_exactly_one_cover(self):
        pid = self.draft_ready()
        product_services.add_image(self.user, pid, ContentFile(picture(), name="b.jpg"))
        first, second = list(ProductImage.objects.filter(product_id=pid).order_by("position"))
        self.run_threads(
            lambda: product_services.set_cover(self.user, pid, second.pk),
            lambda: product_services.delete_image(self.user, pid, second.pk),
        )
        images = ProductImage.objects.filter(product_id=pid)
        self.assertEqual(images.filter(is_cover=True).count(), 1)
        self.assertGreaterEqual(images.count(), 1)

    def test_simultaneous_suspension_and_role_change_leave_a_consistent_account(self):
        from accounts import services as account_services

        target = account("customer")
        results = self.run_threads(
            lambda: account_services.change_account(self.boss, target.pk, "account_updated", {"status": "suspended"}),
            lambda: account_services.change_account(self.boss, target.pk, "account_updated", {"is_driver": True}),
        )
        fresh = User.objects.get(pk=target.pk)
        self.assertEqual((fresh.status, fresh.is_driver), ("suspended", True), results)  # both applied, neither lost
        self.assertEqual(AuditLog.objects.filter(target=fresh, action="account_updated").count(), 2)


class PublicListQueryTests(ProductCase):
    def count(self, url, user=None):
        with signed_in(*([user] if user else [])):
            self.call("get", url, user)  # warm up
            with CaptureQueriesContext(connection) as q:
                r = self.call("get", url, user)
        self.assertEqual(r.status_code, 200)
        return len(q), r.json()

    def test_public_shop_and_favorite_lists_do_not_query_per_row(self):
        customer = account("customer")
        small, _ = self.count("/api/shops/")
        for _ in range(4):
            owner = self.approved_artisan()
            self.call("put", f"/api/favorites/shops/{self.profile(owner).slug}/", customer)
        n, body = self.count("/api/shops/")
        self.assertEqual((body["count"], n), (5, small))
        saved_n, saved = self.count("/api/favorites/shops/", customer)
        self.assertEqual(saved["count"], 4)
        self.assertLessEqual(saved_n, 8)
        self.live(self.approved_artisan())
        products = self.count("/api/products/")[0]
        for _ in range(3):
            self.live(self.approved_artisan())
        self.assertEqual(self.count("/api/products/")[0], products)
