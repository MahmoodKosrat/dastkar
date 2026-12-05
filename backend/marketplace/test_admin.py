"""Phase 6: the Super Admin overview, audit filters, shop and product oversight."""

from accounts.models import AuditLog, User
from accounts.test_rbac import account
from artisans.models import Product
from artisans.test_products import ME, PRODUCTS, ProductCase

from .models import FavoriteProduct, FavoriteShop

OVERVIEW = "/api/admin/overview/"
AUDIT = "/api/admin/audit-logs/"
SHOPS = "/api/admin/artisans/profiles/"
PRODUCTS_ADMIN = "/api/admin/artisans/products/"


class OverviewTests(ProductCase):
    def get(self, user=ME):
        return self.call("get", OVERVIEW, self.boss if user is ME else user)

    def test_only_the_super_admin_reads_it(self):
        everything = account("admin")  # even with every grant
        for who, code in [(None, 401), (account("customer"), 403), (account("driver"), 403), (self.artisan, 403), (self.reviewer, 403), (everything, 403)]:
            self.assertEqual(self.get(who).status_code, code)
        self.assertEqual(self.get().status_code, 200)

    def test_overlapping_roles_are_never_summed(self):
        account("artisan_driver")
        account("driver")
        account("customer")
        data = self.get().json()["accounts"]
        total = User.objects.count()
        self.assertEqual(data["total"], total)
        self.assertEqual(data["active"] + data["inactive"] + data["suspended"] + data["deleted"], total)  # statuses partition
        self.assertEqual(data["super_admins"], 1)
        self.assertEqual(data["admins"], 1)  # the reviewer
        self.assertEqual(data["marketplace_accounts"], total - 2)
        self.assertEqual(data["artisans_and_drivers"], 1)
        self.assertEqual(data["artisans"], User.objects.filter(is_staff=False, is_artisan=True).count())
        self.assertEqual(data["drivers"], 2)
        # every marketplace account is exactly one of: customer only, artisan only, driver only, both
        parts = data["customers_only"] + (data["artisans"] - data["artisans_and_drivers"]) + (data["drivers"] - data["artisans_and_drivers"]) + data["artisans_and_drivers"]
        self.assertEqual(parts, data["marketplace_accounts"])

    def test_status_breakdown(self):
        suspended = account("customer")
        User.objects.filter(pk=suspended.pk).update(suspended_at="2026-01-01T00:00:00Z", is_active=False)
        gone = account("customer")
        User.objects.filter(pk=gone.pk).update(deleted_at="2026-01-01T00:00:00Z", is_active=False)
        inactive = account("customer", is_active=False)
        data = self.get().json()["accounts"]
        self.assertEqual((data["suspended"], data["deleted"], data["inactive"]), (1, 1, 1))

    def test_marketplace_numbers_are_exact(self):
        live = self.live(title="A")
        self.live(title="B")
        hidden = self.live(title="C")
        self.act(hidden, "hide")
        self.newdraft(title="D")
        customer = account("customer")
        self.call("put", f"/api/favorites/products/{live}/", customer)
        self.call("put", f"/api/favorites/shops/{self.profile().slug}/", customer)
        self.call("put", f"/api/favorites/shops/{self.profile().slug}/", self.artisan)
        d = self.get().json()
        self.assertEqual(d["products"]["by_status"], {"draft": 1, "published": 2, "hidden": 1, "archived": 0, "removed": 0})
        self.assertEqual((d["products"]["total"], d["products"]["publicly_visible"], d["products"]["published_not_visible"]), (4, 2, 0))
        self.assertEqual(d["favorites"], {"products": 1, "shops": 2})
        self.assertEqual((d["shops"]["approved"], d["shops"]["public"], d["shops"]["restricted"]), (1, 1, 0))
        self.assertEqual(d["categories"]["total"], 2)
        self.assertEqual(d["subcategories"]["active"], 4)
        # a restriction makes published products invisible and shows up as items needing attention
        self.call("post", f"/api/admin/artisans/profiles/{self.profile().pk}/restriction/", self.reviewer, {"reason": "x"})
        d = self.get().json()
        self.assertEqual((d["products"]["publicly_visible"], d["products"]["published_not_visible"], d["shops"]["public"], d["shops"]["restricted"]), (0, 2, 0, 1))
        keys = {a["key"]: a["count"] for a in d["attention"]}
        self.assertEqual((keys["restricted_artisans"], keys["published_not_visible"], keys["approved_shops_not_public"]), (1, 2, 1))
        self.assertNotIn("suspended_accounts", keys)  # zero items are not listed

    def test_applications_and_requests_are_counted(self):
        self.submitted()
        d = self.get().json()
        self.assertEqual(d["applications"]["pending"], 1)
        self.assertIn("pending_applications", {a["key"] for a in d["attention"]})

    def test_an_empty_marketplace_is_all_zeros(self):
        FavoriteProduct.objects.all().delete()
        FavoriteShop.objects.all().delete()
        Product.objects.all().delete()
        from artisans.models import Application, ApprovedSpecialty, BusinessProfile

        ApprovedSpecialty.objects.all().delete()
        BusinessProfile.objects.all().delete()
        Application.objects.all().delete()
        d = self.get().json()
        self.assertEqual((d["products"]["total"], d["products"]["publicly_visible"], d["shops"]["approved"], d["shops"]["public"]), (0, 0, 0, 0))
        self.assertEqual((d["favorites"], d["applications"]["pending"]), ({"products": 0, "shops": 0}, 0))
        self.assertEqual(d["attention"], [])
        self.assertEqual(set(d["products"]["by_status"].values()), {0})

    def test_recent_activity_shows_no_private_data(self):
        r = self.get().json()
        for entry in r["recent"]:
            self.assertEqual(set(entry["actor"] or {"id": 0, "email": ""}), {"id", "email"})
        self.assertNotIn("password", self.get().content.decode().lower().replace("credentials_reset", ""))


class AuditFilterTests(ProductCase):
    def setUp(self):
        super().setUp()
        self.customer = account("customer")
        self.call("patch", f"/api/admin/users/{self.customer.pk}/", self.boss, {"status": "suspended"})
        self.pid = self.live()
        self.call("post", f"{PRODUCTS_ADMIN}{self.pid}/remove/", self.boss, {"reason": "Not handmade"})

    def rows(self, query="", user=None, status=200):
        r = self.call("get", AUDIT + ("?" + query if query else ""), user or self.boss)
        self.assertEqual(r.status_code, status, r.content)
        return r.json()["results"] if status == 200 else r

    def test_only_the_super_admin(self):
        for who, code in [(None, 401), (account("customer"), 403), (self.artisan, 403), (self.reviewer, 403)]:
            self.rows(user=who, status=code) if who else self.assertEqual(self.call("get", AUDIT).status_code, 401)

    def test_filters(self):
        self.assertEqual({r["action"] for r in self.rows("action=product_removed")}, {"product_removed"})
        removed = self.rows("action=product_removed")[0]
        self.assertEqual((removed["actor"]["email"], removed["changes"]["reason"]), (self.boss.email, "Not handmade"))  # reasons are visible to the Super Admin
        self.assertEqual({r["object_type"] for r in self.rows("object_type=product")}, {"product"})
        self.assertTrue(all(r["target"] and r["target"]["id"] == self.customer.pk for r in self.rows(f"target={self.customer.pk}")))
        self.assertTrue(all(r["actor"]["id"] == self.boss.pk for r in self.rows(f"actor={self.boss.pk}")))
        self.assertEqual(len(self.rows(f"search={self.customer.email}")), len(self.rows(f"target={self.customer.pk}")))
        self.assertEqual(self.rows("date_from=2999-01-01"), [])
        self.assertEqual(self.rows("date_to=2000-01-01"), [])
        self.assertTrue(self.rows("date_from=2000-01-01&date_to=2999-12-31"))
        self.assertEqual(self.rows("action=product_removed&actor=999999"), [])

    def test_malformed_values_are_refused(self):
        for q in ("action=nope", "actor=x", "target=-1", "date_from=yesterday", "date_to=2026-13-40"):
            self.rows(q, status=400)

    def test_secrets_and_paths_never_appear(self):
        AuditLog.objects.create(
            actor=self.boss, target=self.customer, action="account_updated",
            changes={"status": ["active", "suspended"], "password": "hunter2", "refresh_token": "t", "file_path": "C:/private_media/x.jpg"},
        )  # fmt: skip
        text = self.call("get", AUDIT, self.boss).content.decode()
        for secret in ("hunter2", "refresh_token", "private_media", "file_path"):
            self.assertNotIn(secret, text)
        self.assertIn("suspended", text)

    def test_history_is_read_only(self):
        for method in ("post", "put", "patch", "delete"):
            self.assertEqual(self.call(method, AUDIT, self.boss, {}).status_code, 405)


class ShopOversightTests(ProductCase):
    def test_permission_boundaries(self):
        no_grant = account("admin", grants=["manage_users"])
        for who, code in [(None, 401), (account("customer"), 403), (self.artisan, 403), (no_grant, 403), (self.reviewer, 200), (self.boss, 200)]:
            self.assertEqual(self.call("get", SHOPS, who).status_code, code)

    def test_list_shows_state_counts_and_filters(self):
        self.live(title="One")
        draft = self.newdraft(title="Two")
        other = self.approved_artisan()
        rows = self.call("get", SHOPS, self.reviewer).json()["results"]
        mine = next(r for r in rows if r["id"] == self.profile().pk)
        self.assertEqual(mine["products"], {"total": 2, "published": 1, "publicly_visible": 1})
        self.assertEqual((mine["eligible_to_publish"], mine["publicly_visible"], mine["restricted"], mine["state"]), (True, True, False, "open"))
        self.assertEqual(set(mine["specialties"]), {"Pottery", "Candles"})
        self.assertEqual(mine["applicant"]["email"], self.artisan.email)
        self.assertNotIn("address_detail", str(mine))  # no private address, phone or notes in the list
        self.call("post", f"{SHOPS}{self.profile(other).pk}/restriction/", self.reviewer, {"reason": "Check"})
        q = lambda s: [r["id"] for r in self.call("get", f"{SHOPS}?{s}", self.reviewer).json()["results"]]
        self.assertEqual(q("restricted=true"), [self.profile(other).pk])
        self.assertEqual(q("restricted=false"), [self.profile().pk])
        self.assertEqual(q("public=true"), [self.profile().pk])
        self.assertEqual(q("public=false"), [self.profile(other).pk])
        self.assertEqual(q("state=restricted"), [self.profile(other).pk])
        self.assertEqual(q("state=open"), [self.profile().pk])
        self.assertEqual(q(f"specialty={self.pottery.pk}&search=Clay"), sorted([self.profile().pk, self.profile(other).pk]))
        self.assertEqual(q(f"category={self.food.pk}"), [])
        for bad in ("restricted=maybe", "public=1", "state=nope"):
            self.assertEqual(self.call("get", f"{SHOPS}?{bad}", self.reviewer).status_code, 400, bad)
        detail = self.call("get", f"{SHOPS}{self.profile(other).pk}/restriction/", self.reviewer).json()
        self.assertEqual((detail["restricted"], detail["history"][0]["reason"]), (True, "Check"))

    def test_restriction_restore_and_audit_through_existing_actions(self):
        pk = self.profile().pk
        self.assertEqual(self.call("post", f"{SHOPS}{pk}/restriction/", self.reviewer, {"reason": ""}).status_code, 400)  # a reason is mandatory
        self.assertEqual(self.call("post", f"{SHOPS}{pk}/restriction/", self.reviewer, {"reason": "Why"}).status_code, 200)
        self.assertEqual(self.call("delete", f"{SHOPS}{pk}/restriction/", self.reviewer).status_code, 200)
        actions = list(AuditLog.objects.filter(object_type="profile").values_list("action", flat=True)) or list(AuditLog.objects.filter(action__in=["selling_restricted", "selling_restored"]).values_list("action", flat=True))
        self.assertEqual(sorted(actions), ["selling_restored", "selling_restricted"])  # one entry each, no duplicates

    def test_generic_edits_of_artisan_authored_data_are_refused(self):
        pk = self.profile().pk
        for method in ("patch", "put", "post", "delete"):
            r = self.call(method, f"{SHOPS}{pk}/", self.boss, {"business_name": "Changed", "public_phone": "0750"})
            self.assertEqual(r.status_code, 405, method)
        self.assertEqual(self.profile().business_name, "Sara's Clay")


class ProductOversightTests(ProductCase):
    def test_filters_history_and_restoration(self):
        a, b = self.live(title="Visible"), self.live(title="Removed one")
        draft = self.newdraft(title="Draft one")
        url = lambda s="": self.call("get", f"{PRODUCTS_ADMIN}?{s}", self.boss).json()["results"]
        self.assertEqual({r["id"] for r in url("visible=true")}, {a, b})
        self.assertEqual({r["id"] for r in url("visible=false")}, {draft})
        self.assertEqual(self.call("get", f"{PRODUCTS_ADMIN}?visible=x", self.boss).status_code, 400)
        self.assertEqual({r["id"] for r in url(f"shop={self.profile().pk}&status=published")}, {a, b})
        self.assertEqual([r["id"] for r in url("search=Removed")], [b])
        self.assertEqual(self.call("post", f"{PRODUCTS_ADMIN}{b}/remove/", self.boss, {"reason": ""}).status_code, 400)
        self.call("post", f"{PRODUCTS_ADMIN}{b}/remove/", self.boss, {"reason": "Not handmade"})
        self.call("post", f"{PRODUCTS_ADMIN}{b}/restore/", self.boss)
        detail = self.call("get", f"{PRODUCTS_ADMIN}{b}/", self.boss).json()
        self.assertEqual(detail["status"], "hidden")  # restored products stay hidden until republished
        self.assertEqual([(h["action"], h["reason"]) for h in detail["moderation_history"]], [("product_restored", ""), ("product_removed", "Not handmade")])  # newest first
        self.assertFalse(next(r for r in url(f"search=Removed"))["publicly_visible"])
        self.assertEqual(AuditLog.objects.filter(action="product_removed", object_id=b).count(), 1)  # one audit entry per action
        self.assertTrue(detail["is_available"] and "in_stock" in detail)
        self.assertEqual(self.call("delete", f"{PRODUCTS_ADMIN}{b}/", self.boss).status_code, 405)  # no hard deletion
        self.assertEqual(self.call("get", f"{PRODUCTS_ADMIN}", self.reviewer).status_code, 403)  # Super Admin only, not widened


class SingletonTests(ProductCase):
    def test_a_second_super_admin_cannot_be_made_or_the_first_changed(self):
        r = self.call("post", "/api/admin/admins/", self.boss, {"email": "x@example.com", "full_name": "X", "phone_number": "+9647501112233", "password": "Str0ng-pass-9", "is_superuser": True})
        self.assertEqual(r.status_code, 400)
        for who in (self.reviewer, self.artisan):
            self.assertIn(self.call("patch", f"/api/admin/users/{self.boss.pk}/", who, {"status": "suspended"}).status_code, (403, 404))
        self.assertEqual(self.call("patch", f"/api/admin/users/{self.boss.pk}/", self.boss, {"status": "suspended"}).status_code, 403)
        self.assertEqual(User.objects.filter(is_superuser=True).count(), 1)
