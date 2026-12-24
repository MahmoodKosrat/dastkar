import io
import json
import threading
from pathlib import Path

from django.db import connection
from django.test import TransactionTestCase, override_settings
from PIL import Image

from accounts.models import AuditLog, User
from accounts.test_rbac import account
from catalog.models import AttributeDefinition, AttributeOption, Category, Subcategory

from .models import ApprovedSpecialty, BusinessProfile, Notification, Product, ProductImage
from .tests import ADMIN, API, ArtisanTestCase, picture, upload

PRODUCTS = API + "products/"
PUBLIC = "/api/products/"
ATTR = "/api/admin/catalog/attributes/"
ME = object()  # the default shop owner; None means a guest
BASE = {"title": "Blue bowl", "description": "A hand-thrown bowl.", "price_iqd": 15000, "stock_quantity": 5}


class ProductCase(ArtisanTestCase):
    def setUp(self):
        super().setUp()
        self.artisan = self.approved_artisan()  # pottery and candles, both approved

    def profile(self, user=None):
        return BusinessProfile.objects.get(user=user or self.artisan)

    def make(self, user=ME, sub=None, **fields):
        body = {"subcategory": (sub or self.pottery).pk, **BASE, **fields}
        return self.call("post", PRODUCTS, self.artisan if user is ME else user, body)

    def newdraft(self, user=ME, **fields):
        r = self.make(user, **fields)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()["id"]

    def img(self, user, pid, data=None):
        return self.call("post", f"{PRODUCTS}{pid}/images/", user, {"image": upload(data or picture())}, format="multipart")

    def live(self, user=None, **fields):
        """A published product with one picture."""
        user = user or self.artisan
        pid = self.newdraft(user, **fields)
        self.assertEqual(self.img(user, pid).status_code, 201)
        r = self.call("post", f"{PRODUCTS}{pid}/publish/", user)
        self.assertEqual(r.status_code, 200, r.content)
        return pid

    def act(self, pid, what, user=None):
        return self.call("post", f"{PRODUCTS}{pid}/{what}/", user or self.artisan)

    def private_files(self):
        return sorted(Path(self.dirs[1]).rglob("products/*"))

    def define(self, **fields):
        body = {"key": "materials", "type": "short_text", "label_en": "Materials", "label_ckb": "ک", "label_ar": "م",
                "category": self.craft.pk, "is_active": True, **fields}
        if body["category"] is None:
            del body["category"]
        r = self.call("post", ATTR, self.boss, body)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def choice(self, key, kind, *options, **fields):
        d = self.define(key=key, type=kind, is_active=False, **fields)
        for o in options:
            self.option(d["id"], o)
        r = self.call("patch", f"{ATTR}{d['id']}/", self.boss, {"is_active": True})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def option(self, definition_id, key, **fields):
        r = self.call("post", f"{ATTR}{definition_id}/options/", self.boss, {"key": key, "label_en": key.title(), "label_ckb": "ک", "label_ar": "م", **fields})
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()


class AccessTests(ProductCase):
    def test_only_an_eligible_artisan_creates_products(self):
        manual = account("customer")
        User.objects.filter(pk=manual.pk).update(is_artisan=True)  # the role without a profile
        manual.refresh_from_db()
        for who, code in [(None, 401), (account("customer"), 403), (account("driver"), 403), (manual, 403), (self.reviewer, 403), (self.boss, 403)]:
            self.assertEqual(self.call("get", PRODUCTS, who).status_code, code)
            self.assertEqual(self.make(who).status_code, code)
        self.assertEqual(Product.objects.count(), 0)

    def test_an_approval_covers_exactly_its_subcategory(self):
        user, app_id = self.submitted(specialties=[self.pottery.pk, self.cakes.pk])
        self.assertEqual(self.approve(app_id, [self.pottery.pk, self.cakes.pk], rejected=(self.cakes.pk,)).status_code, 200)
        self.assertEqual(self.make(user).status_code, 201)
        self.assertEqual(self.make(user, sub=self.cakes).json()["error"]["codes"]["subcategory"], ["specialty_not_approved"])
        woodwork = self.sub(self.craft, "woodwork", "Woodwork")  # a sibling in the approved category
        self.assertEqual(self.make(user, sub=woodwork).json()["error"]["codes"]["subcategory"], ["specialty_not_approved"])
        self.assertEqual(self.call("get", PRODUCTS + "schema/", user).json()["subcategories"][0]["id"], self.pottery.pk)
        self.assertEqual(len(self.call("get", PRODUCTS + "schema/", user).json()["subcategories"]), 1)

    def test_client_supplied_owner_status_and_computed_fields_are_refused(self):
        for field, value in [("profile", 1), ("owner", 1), ("status", "published"), ("published_at", "2020-01-01"), ("effective_price_iqd", 1),
                             ("removed_reason", "x"), ("category", 1), ("id", 99), ("is_cover", True)]:
            r = self.make(**{field: value})
            self.assertEqual(r.status_code, 400, field)
        self.assertEqual(Product.objects.count(), 0)

    def test_nobody_reaches_another_artisans_product(self):
        other = self.approved_artisan()
        pid = self.live()
        image = Product.objects.get(pk=pid).images.get().pk
        self.assertEqual(self.call("get", f"{PRODUCTS}{pid}/", other).status_code, 404)
        self.assertEqual(self.call("patch", f"{PRODUCTS}{pid}/", other, {"title": "x"}).status_code, 404)
        for what in ("publish", "hide", "archive", "duplicate"):
            self.assertEqual(self.act(pid, what, other).status_code, 404, what)
        self.assertEqual(self.img(other, pid).status_code, 404)
        self.assertEqual(self.call("get", f"{PRODUCTS}{pid}/images/{image}/file/", other).status_code, 404)
        self.assertEqual(self.call("delete", f"{PRODUCTS}{pid}/images/{image}/", other).status_code, 404)
        self.assertEqual(self.call("get", PRODUCTS, other).json()["results"], [])
        self.assertEqual(self.call("delete", f"{PRODUCTS}{pid}/", self.artisan).status_code, 405)  # no hard delete

    def test_restricted_and_ineligible_artisans_cannot_sell_but_keep_their_listings(self):
        pid = self.live()
        draft = self.newdraft()
        self.call("post", f"{ADMIN}profiles/{self.profile().pk}/restriction/", self.reviewer, {"reason": "Review"})
        self.assertEqual(self.make().json()["error"]["codes"]["non_field_errors"], ["selling_restricted"])
        self.assertEqual(self.call("patch", f"{PRODUCTS}{draft}/", self.artisan, {"title": "x"}).status_code, 400)
        self.assertEqual(self.act(draft, "publish").status_code, 400)
        self.assertEqual(self.img(self.artisan, draft).status_code, 400)
        self.assertEqual(self.act(draft, "duplicate").status_code, 400)
        self.assertEqual(self.call("get", f"{PRODUCTS}{pid}/", self.artisan).status_code, 200)  # still inspectable
        self.assertEqual(len(self.call("get", PRODUCTS, self.artisan).json()["results"]), 2)
        self.assertEqual(self.act(pid, "hide").status_code, 200)  # non-selling actions stay possible
        self.assertEqual(self.act(draft, "archive").status_code, 200)
        self.assertEqual(self.act(pid, "publish").status_code, 400)  # no republishing around the restriction

    def test_lost_specialty_keeps_the_draft_but_blocks_selling_changes(self):
        draft = self.newdraft()
        Subcategory.objects.filter(pk=self.pottery.pk).update(is_active=False)
        r = self.call("patch", f"{PRODUCTS}{draft}/", self.artisan, {"title": "x"})
        self.assertEqual(r.json()["error"]["codes"]["subcategory"], ["specialty_unavailable"])
        self.assertEqual(self.call("get", f"{PRODUCTS}{draft}/", self.artisan).json()["title"], "Blue bowl")
        self.assertEqual(self.call("get", PRODUCTS + "schema/", self.artisan).json()["subcategories"][0]["id"], self.candles.pk)


class LifecycleAndFieldTests(ProductCase):
    def test_publish_needs_a_valid_complete_listing(self):
        pid = self.newdraft()
        r = self.act(pid, "publish")
        self.assertEqual(r.json()["error"]["codes"]["images"], ["required"])
        self.img(self.artisan, pid)
        self.assertEqual(self.act(pid, "publish").status_code, 200)
        empty = self.call("post", PRODUCTS, self.artisan, {"subcategory": self.pottery.pk}).json()["id"]
        self.img(self.artisan, empty)
        codes = self.act(empty, "publish").json()["error"]["codes"]
        self.assertEqual({k: v for k, v in codes.items()}, {"title": ["required"], "description": ["required"], "price_iqd": ["required"], "stock_quantity": ["required"]})
        self.assertEqual(Product.objects.get(pk=empty).status, "draft")

    def test_lifecycle_transitions_are_enforced(self):
        pid = self.live()
        self.assertEqual(self.act(pid, "publish").json()["error"]["codes"]["non_field_errors"], ["invalid_transition"])  # already published
        self.assertEqual(self.act(pid, "hide").json()["status"], "hidden")
        self.assertEqual(self.act(pid, "hide").status_code, 400)
        self.assertEqual(self.act(pid, "publish").json()["status"], "published")  # republish
        self.assertEqual(self.act(pid, "archive").json()["status"], "archived")
        for what in ("publish", "hide", "archive"):
            self.assertEqual(self.act(pid, what).status_code, 400, what)
        self.assertEqual(self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"title": "x"}).status_code, 400)
        draft = self.newdraft()
        self.assertEqual(self.act(draft, "hide").status_code, 400)  # a draft is published, not hidden
        self.assertEqual(self.act(draft, "archive").status_code, 200)

    def test_prices_are_whole_positive_dinars_and_the_discount_is_lower(self):
        for bad in (0, -5, 1.5, "12.5", "abc", True, 100_000_001):
            self.assertEqual(self.make(price_iqd=bad).status_code, 400, bad)
        pid = self.newdraft()
        for discount in (15000, 20000, 0, -1, 7.5):
            self.assertEqual(self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"discount_price_iqd": discount}).status_code, 400, discount)
        r = self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"discount_price_iqd": 12000})
        self.assertEqual((r.json()["price_iqd"], r.json()["discount_price_iqd"], r.json()["effective_price_iqd"]), (15000, 12000, 12000))
        self.assertEqual(self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"price_iqd": 11000}).status_code, 400)  # would break the discount
        self.assertEqual(self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"discount_price_iqd": None}).json()["effective_price_iqd"], 15000)
        self.assertEqual(self.make(price_iqd=None, discount_price_iqd=100).status_code, 400)

    def test_the_database_refuses_what_the_api_would(self):
        from django.db import IntegrityError, transaction

        pid = self.newdraft()
        for fields in ({"price_iqd": 0}, {"discount_price_iqd": 15000}, {"status": "published", "title": ""}, {"status": "removed"}, {"status": "weird"}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Product.objects.filter(pk=pid).update(**fields)

    def test_stock_preparation_time_and_customisation_are_independent(self):
        self.assertEqual(self.make(stock_quantity=-1).status_code, 400)
        self.assertEqual(self.make(stock_quantity=2_000_000).status_code, 400)
        self.assertEqual(self.make(production_mode="made_to_order").json()["error"]["codes"]["stock_quantity"], ["not_applicable"])
        r = self.make(production_mode="made_to_order", stock_quantity=None, prep_time_value=3, prep_time_unit="days", is_customizable=True)
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertEqual((d["stock_quantity"], d["prep_time"], d["is_customizable"], d["in_stock"]), (None, {"value": 3, "unit": "days"}, True, True))
        self.assertEqual(self.make(production_mode="made_to_order", stock_quantity=None, prep_time_value=0).status_code, 400)
        self.assertEqual(self.make(production_mode="made_to_order", stock_quantity=None, prep_time_value=3).status_code, 400)  # no unit
        self.assertEqual(self.make(prep_time_value=3, prep_time_unit="days").json()["error"]["codes"]["prep_time_value"], ["not_applicable"])
        ready = self.make(is_customizable=True).json()  # customisation with a ready-made product
        self.assertEqual((ready["production_mode"], ready["is_customizable"], ready["prep_time"]), ("ready_made", True, None))
        pid = ready["id"]
        self.img(self.artisan, pid)
        self.assertEqual(self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"stock_quantity": None, "expected_stock_quantity": 5}).status_code, 200)
        self.assertEqual(self.act(pid, "publish").json()["error"]["codes"]["stock_quantity"], ["required"])
        mode = self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"production_mode": "made_to_order", "prep_time_value": 2, "prep_time_unit": "hours"})
        self.assertEqual((mode.json()["stock_quantity"], mode.json()["prep_time"]["unit"]), (None, "hours"))
        self.assertEqual(self.act(pid, "publish").status_code, 200)

    def test_a_published_listing_cannot_be_edited_into_an_invalid_one(self):
        pid = self.live()
        for bad in ({"title": ""}, {"description": " "}, {"price_iqd": None}, {"production_mode": "made_to_order", "expected_stock_quantity": 5}):
            self.assertEqual(self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, bad).status_code, 400, bad)
        self.assertEqual(Product.objects.get(pk=pid).title, "Blue bowl")  # nothing half saved
        self.assertEqual(self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"title": "Better bowl"}).status_code, 200)

    def test_duplicate_makes_an_independent_draft_without_pictures(self):
        d = self.define(key="materials", is_required=True)
        pid = self.newdraft(attributes={"materials": "Clay"})
        self.img(self.artisan, pid)
        r = self.act(pid, "duplicate")
        self.assertEqual(r.status_code, 201, r.content)
        copy = r.json()
        self.assertNotEqual(copy["id"], pid)
        self.assertEqual((copy["status"], copy["title"], copy["images"], copy["attributes"]), ("draft", "Blue bowl", [], {"materials": "Clay"}))
        self.assertEqual(Product.objects.get(pk=pid).images.count(), 1)  # the original keeps its picture
        self.assertEqual(self.private_files().__len__(), 1)
        self.assertEqual(self.act(copy["id"], "publish").json()["error"]["codes"]["images"], ["required"])


class AttributeTests(ProductCase):
    def test_the_schema_is_effective_ordered_and_comes_from_the_database(self):
        a = self.define(key="materials", is_required=True, display_order=2)
        b = self.define(key="weight", type="measurement", unit="g", label_en="Weight", display_order=1)
        self.choice("glaze", "single", "matte", subcategory=self.pottery.pk, category=None)
        other = self.define(key="flavour", category=self.food.pk, label_en="Flavour")
        schema = self.call("get", PRODUCTS + "schema/", self.artisan).json()["subcategories"]
        pottery = next(s for s in schema if s["id"] == self.pottery.pk)["schema"]
        self.assertEqual([x["key"] for x in pottery], ["weight", "materials", "glaze"])  # category first, by order, then the subcategory's
        self.assertEqual(pottery[2]["options"][0]["key"], "matte")  # the subcategory's own field comes last
        self.assertNotIn("flavour", [x["key"] for x in next(s for s in schema if s["id"] == self.candles.pk)["schema"] + pottery])
        self.assertEqual(self.call("get", ATTR + "?subcategory=" + str(self.pottery.pk), self.boss).json()["count"], 3)

    def test_required_attributes_are_needed_to_publish_not_to_save_a_draft(self):
        self.define(key="materials", is_required=True)
        pid = self.newdraft()
        self.img(self.artisan, pid)
        self.assertEqual(self.act(pid, "publish").json()["error"]["codes"]["attributes.materials"], ["required"])
        self.assertEqual(self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"attributes": {"materials": "Clay"}}).status_code, 200)
        self.assertEqual(self.act(pid, "publish").status_code, 200)
        self.assertEqual(self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"attributes": {"materials": None}}).status_code, 400)  # not while live

    def test_values_are_validated_by_their_declared_type(self):
        self.define(key="materials", max_length=10)
        self.define(key="weight", type="measurement", unit="g", min_value=1, max_value=500)
        self.define(key="handmade", type="boolean")
        self.choice("finish", "single", "glossy")
        self.choice("tags", "multiple", "red", "blue")
        pid = self.newdraft()

        def put(**values):
            return self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"attributes": values})

        for bad in ({"materials": 5}, {"materials": "x" * 11}, {"weight": 0}, {"weight": 501}, {"weight": "heavy"}, {"weight": True}, {"weight": "1.2345"},
                    {"handmade": "yes"}, {"finish": "matte"}, {"finish": ["glossy"]}, {"tags": "red"}, {"tags": ["red", "red"]}, {"tags": ["green"]}, {"nonsense": 1}):
            self.assertEqual(put(**bad).status_code, 400, bad)
        r = put(materials="Clay", weight="250.5", handmade=True, finish="glossy", tags=["red", "blue"])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["attributes"], {"materials": "Clay", "weight": 250.5, "handmade": True, "finish": "glossy", "tags": ["red", "blue"]})
        self.assertEqual(put(weight=None).json()["attributes"].get("weight"), None)  # clearing is allowed in a draft

    def test_unrelated_category_attributes_are_refused(self):
        self.define(key="flavour", category=self.food.pk, label_en="Flavour")
        r = self.call("patch", f"{PRODUCTS}{self.newdraft()}/", self.artisan, {"attributes": {"flavour": "sweet"}})
        self.assertEqual(r.json()["error"]["codes"]["attributes.flavour"], ["unknown_attribute"])

    def test_archived_options_are_kept_but_cannot_be_chosen_again(self):
        d = self.choice("finish", "multiple", "glossy", "matte")
        o1 = d["options"][0]
        pid = self.newdraft(attributes={"finish": ["glossy", "matte"]})
        self.assertEqual(self.call("post", f"/api/admin/catalog/attribute-options/{o1['id']}/archive/", self.boss).status_code, 200)
        r = self.call("get", f"{PRODUCTS}{pid}/", self.artisan).json()
        self.assertEqual(r["attributes"]["finish"], ["glossy", "matte"])  # the history stays
        self.assertEqual([o["key"] for o in r["schema"][0]["options"]], ["matte"])  # but only usable ones are offered
        keep = self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"attributes": {"finish": ["glossy", "matte"]}})
        self.assertEqual(keep.status_code, 200, keep.content)  # resending what it already holds is fine
        other = self.newdraft()
        new = self.call("patch", f"{PRODUCTS}{other}/", self.artisan, {"attributes": {"finish": ["glossy"]}})
        self.assertEqual(new.json()["error"]["codes"]["attributes.finish"], ["invalid_option"])

    def archive_option(self, definition, key):
        option = next(o for o in definition["options"] if o["key"] == key)
        self.assertEqual(self.call("post", f"/api/admin/catalog/attribute-options/{option['id']}/archive/", self.boss).status_code, 200)

    def test_archived_options_follow_the_same_rules_for_single_and_multiple_choices(self):
        for kind in ("single", "multiple"):
            wrap = (lambda k: [k]) if kind == "multiple" else (lambda k: k)
            d = self.choice(f"finish_{kind}", kind, "glossy", "matte")
            mine, other = self.newdraft(attributes={d["key"]: wrap("glossy")}), self.newdraft()
            self.archive_option(d, "glossy")
            put = lambda pid, v: self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"attributes": {d["key"]: v}})
            self.assertEqual(put(mine, wrap("glossy")).status_code, 200, kind)  # a held selection may stay
            self.assertEqual(put(other, wrap("glossy")).json()["error"]["codes"][f"attributes.{d['key']}"], ["invalid_option"], kind)  # not newly
            self.assertEqual(put(mine, wrap("matte")).status_code, 200, kind)  # active options work, replacing it
            self.assertEqual(put(mine, wrap("glossy")).status_code, 400, kind)  # removed: it cannot come back
            self.assertEqual(self.call("get", f"{PRODUCTS}{mine}/", self.artisan).json()["attributes"][d["key"]], wrap("matte"))

    def test_option_eligibility_does_not_transfer_between_definitions_that_share_a_key(self):
        # 1. archive a category-wide definition, then create a subcategory one with the same key
        old = self.choice("finish", "multiple", "glossy")
        pid = self.newdraft(attributes={"finish": ["glossy"]})
        self.assertEqual(self.call("post", f"{ATTR}{old['id']}/archive/", self.boss).status_code, 200)
        new = self.choice("finish", "multiple", "glossy", "matte", subcategory=self.pottery.pk, category=None)
        self.archive_option(new, "glossy")
        r = self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"attributes": {"finish": ["glossy"]}})
        self.assertEqual(r.json()["error"]["codes"]["attributes.finish"], ["invalid_option"])
        self.assertEqual(self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"attributes": {"finish": ["matte"]}}).status_code, 200)
        self.assertEqual(Product.objects.get(pk=pid).values.filter(definition_id=old["id"]).count(), 1)  # the history is kept
        # 2. a product moves to another subcategory whose own definition reuses the key
        a = self.choice("shine", "single", "glossy", "matte", subcategory=self.candles.pk, category=None)
        self.archive_option(a, "glossy")
        self.choice("shine", "single", "glossy", subcategory=self.pottery.pk, category=None)
        moved = self.newdraft(attributes={"shine": "glossy"})  # held under the pottery definition
        r = self.call("patch", f"{PRODUCTS}{moved}/", self.artisan, {"subcategory": self.candles.pk, "attributes": {"shine": "glossy"}})
        self.assertEqual(r.json()["error"]["codes"]["attributes.shine"], ["invalid_option"])  # the candles definition archived it

    def test_apply_values_itself_refuses_options_of_another_definition(self):
        from catalog import attributes
        from rest_framework.exceptions import ValidationError

        a = self.choice("one", "single", "x")
        b = self.choice("two", "single", "x")
        pid = self.newdraft()
        product = Product.objects.get(pk=pid)
        from django.db import transaction

        with self.assertRaises(ValidationError), transaction.atomic():  # as in production, the row is rolled back
            attributes.apply_values(product, {AttributeDefinition.objects.get(pk=a["id"]): ["nope"]})
        attributes.apply_values(product, {AttributeDefinition.objects.get(pk=b["id"]): ["x"]})
        self.assertEqual([o.definition_id for o in product.values.get().options.all()], [b["id"]])

    def test_changing_the_subcategory_hides_incompatible_values_without_deleting_them(self):
        sub = self.call("post", ATTR, self.boss, {"key": "glaze", "type": "short_text", "label_en": "Glaze", "label_ckb": "ک", "label_ar": "م", "subcategory": self.pottery.pk, "is_active": True})
        self.assertEqual(sub.status_code, 201)
        pid = self.newdraft(attributes={"glaze": "blue"})
        r = self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"subcategory": self.candles.pk})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["attributes"], {})  # not shown for candles
        self.assertEqual(Product.objects.get(pk=pid).values.count(), 1)  # still stored
        self.assertEqual(self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"attributes": {"glaze": "x"}}).status_code, 400)
        back = self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"subcategory": self.pottery.pk}).json()
        self.assertEqual(back["attributes"], {"glaze": "blue"})
        self.assertEqual(self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"subcategory": self.cakes.pk}).status_code, 400)  # not approved

    def test_a_new_required_attribute_does_not_unpublish_but_is_flagged_and_enforced_on_edit(self):
        pid = self.live()
        self.define(key="materials", is_required=True)
        self.assertEqual(self.call("get", f"{PUBLIC}{pid}/").status_code, 200)  # still public
        item = self.call("get", PRODUCTS, self.artisan).json()["results"][0]
        self.assertEqual(item["issues"], {"attributes.materials": "required"})
        self.assertEqual(self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"title": "x"}).status_code, 400)  # current rules apply to edits
        self.assertEqual(self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"attributes": {"materials": "Clay"}}).status_code, 200)

    def test_definitions_in_use_are_protected(self):
        d = self.define(key="materials")
        self.newdraft(attributes={"materials": "Clay"})
        for change in ({"type": "long_text"}, {"unit": "cm"}):
            r = self.call("patch", f"{ATTR}{d['id']}/", self.boss, change)
            self.assertEqual(r.status_code, 400, change)
        self.assertEqual(self.call("patch", f"{ATTR}{d['id']}/", self.boss, {"label_en": "Stuff", "display_order": 5, "is_required": True}).status_code, 200)
        self.assertEqual(self.call("patch", f"{ATTR}{d['id']}/", self.boss, {"key": "other"}).status_code, 400)  # the key never changes
        self.assertEqual(self.call("post", f"{ATTR}{d['id']}/archive/", self.boss).status_code, 200)
        self.assertEqual(AttributeDefinition.objects.get(pk=d["id"]).product_values.count(), 1)  # history stays
        self.assertEqual(self.call("delete", f"{ATTR}{d['id']}/", self.boss).status_code, 405)
        self.assertEqual(self.call("patch", f"{ATTR}{d['id']}/", self.boss, {"label_en": "x"}).status_code, 400)  # archived
        self.assertEqual(self.call("post", f"{ATTR}{d['id']}/restore/", self.boss).status_code, 200)

    def test_keys_cannot_clash_across_the_category_chain(self):
        self.define(key="materials")
        r = self.call("post", ATTR, self.boss, {"key": "materials", "type": "short_text", "label_en": "M", "subcategory": self.pottery.pk})
        self.assertEqual(r.json()["error"]["codes"]["key"], ["duplicate_key"])
        sub = self.call("post", ATTR, self.boss, {"key": "glaze", "type": "short_text", "label_en": "G", "subcategory": self.pottery.pk})
        self.assertEqual(sub.status_code, 201)
        r = self.call("post", ATTR, self.boss, {"key": "glaze", "type": "short_text", "label_en": "G", "category": self.craft.pk})
        self.assertEqual(r.json()["error"]["codes"]["key"], ["duplicate_key"])
        self.assertEqual(self.call("post", ATTR, self.boss, {"key": "x", "type": "short_text", "label_en": "G"}).status_code, 400)  # needs a scope
        self.assertEqual(self.call("post", ATTR, self.boss, {"key": "Bad Key", "type": "short_text", "label_en": "G", "category": self.craft.pk}).status_code, 400)

    def test_definition_rules_and_permissions(self):
        for body in ({"type": "measurement"}, {"type": "short_text", "unit": "cm"}, {"type": "number", "min_value": 5, "max_value": 1},
                     {"type": "number", "max_length": 5}, {"type": "single", "is_active": True}):
            r = self.call("post", ATTR, self.boss, {"key": "k", "label_en": "K", "label_ckb": "ک", "label_ar": "م", "category": self.craft.pk, **body})
            self.assertEqual(r.status_code, 400, body)
        r = self.call("post", ATTR, self.boss, {"key": "k", "type": "short_text", "label_en": "K", "category": self.craft.pk, "is_active": True})
        self.assertEqual(r.json()["error"]["codes"]["label_ckb"], ["required_to_activate"])
        admin = account("admin", grants=["manage_categories", "manage_artisans", "manage_users"])
        for who, code in [(None, 401), (self.artisan, 403), (self.reviewer, 403), (admin, 403)]:
            self.assertEqual(self.call("get", ATTR, who).status_code, code)
            self.assertEqual(self.call("post", ATTR, who, {"key": "k", "type": "short_text", "label_en": "K", "category": self.craft.pk}).status_code, code)
        d = self.define(key="finish", type="single", is_active=False)
        self.assertEqual(self.call("patch", f"{ATTR}{d['id']}/", self.boss, {"is_active": True}).json()["error"]["codes"]["is_active"], ["needs_options"])
        self.assertEqual(AuditLog.objects.filter(action="attribute_created").count(), 1)

    def seed_categories(self):
        slugs = {"homemade-food", "art-and-paintings", "handmade-crafts", "accessories-and-jewelry", "clothing-and-embroidery", "personalized-gifts", "other-handmade-products"}
        for i, slug in enumerate(slugs):
            Category.objects.get_or_create(slug=slug, defaults=dict(name_en=f"C{i}", name_ckb=f"ک{i}", name_ar=f"ع{i}", is_active=True))

    def test_seed_conflicts_fail_safely_without_partial_changes(self):
        from django.core.management import CommandError, call_command

        self.seed_categories()
        crafts = Category.objects.get(slug="handmade-crafts")
        sub = Subcategory.objects.create(category=crafts, slug="pots", name_en="Pots", name_ckb="پ", name_ar="ف", is_active=True)
        AttributeDefinition.objects.create(subcategory=sub, key="materials", type="short_text", label_en="Mine", label_ckb="م", label_ar="م", is_active=True)
        before = AttributeDefinition.objects.count()
        with self.assertRaises(CommandError) as raised:
            call_command("seed_attributes", stdout=io.StringIO())
        self.assertIn("materials", str(raised.exception))
        self.assertEqual(AttributeDefinition.objects.count(), before)  # not even the other categories' rows

    def test_the_seed_is_idempotent_and_never_overwrites(self):
        from django.core.management import call_command

        self.seed_categories()
        call_command("seed_attributes", stdout=io.StringIO())
        first = AttributeDefinition.objects.count()
        self.assertGreater(first, 25)
        d = AttributeDefinition.objects.get(category__slug="homemade-food", key="ingredients")
        d.label_en, d.is_active = "My label", False
        d.save()
        AttributeDefinition.objects.filter(category__slug="art-and-paintings", key="framing").update(archived_at=d.updated_at)
        call_command("seed_attributes", stdout=io.StringIO())
        self.assertEqual(AttributeDefinition.objects.count(), first)
        d.refresh_from_db()
        self.assertEqual((d.label_en, d.is_active), ("My label", False))
        self.assertIsNotNone(AttributeDefinition.objects.get(category__slug="art-and-paintings", key="framing").archived_at)
        self.assertEqual(AttributeDefinition.objects.filter(is_active=True, label_ckb="").count(), 0)
        self.assertEqual(AttributeOption.objects.filter(label_ar="").count(), 0)
        for row in AttributeDefinition.objects.filter(type="measurement"):
            self.assertIsNotNone(row.min_value, row.key)  # sensible limits, not zero to a billion
            self.assertLess(row.max_value, 100001, row.key)
        keys = AttributeDefinition.objects.values_list("category__slug", "key")
        self.assertEqual(len(set(keys)), len(list(keys)))  # no duplicates within a category


class MediaTests(ProductCase):
    def test_pictures_are_cleaned_private_and_limited(self):
        pid = self.newdraft()
        r = self.img(self.artisan, pid, picture(exif=True))
        self.assertEqual(r.status_code, 201, r.content)
        files = self.private_files()
        self.assertEqual(len(files), 1)
        self.assertNotIn(b"SecretPhone", files[0].read_bytes())
        self.assertEqual(dict(Image.open(files[0]).getexif()), {})
        self.assertEqual(list(Path(self.dirs[0]).rglob("*.*")), [])  # nothing under the public media folder
        self.assertTrue(r.json()["images"][0]["is_cover"])
        self.assertNotIn("private_media", json.dumps(r.json()))
        for data in (b"MZ not an image", b"<svg/>", b"%PDF-1.4", picture("GIF")):
            self.assertEqual(self.img(self.artisan, pid, data).status_code, 400)
        with self.settings(IMAGE_MAX_BYTES=100):
            self.assertEqual(self.img(self.artisan, pid, picture(size=(300, 300))).json()["error"]["codes"]["image"], ["image_too_large"])
        self.assertEqual(len(self.private_files()), 1)
        with override_settings(PRODUCT_MAX_IMAGES=2):
            self.assertEqual(self.img(self.artisan, pid).status_code, 201)
            kept = self.private_files()
            self.assertEqual(self.img(self.artisan, pid).json()["error"]["codes"]["image"], ["too_many_images"])
            self.assertEqual(self.private_files(), kept)

    def test_cover_reorder_replace_and_remove(self):
        pid = self.newdraft()
        ids = [self.img(self.artisan, pid).json()["images"][-1]["id"] for _ in range(3)]
        base = f"{PRODUCTS}{pid}/images/"
        other = self.live(self.approved_artisan())
        foreign = ProductImage.objects.get(product_id=other).pk
        self.assertEqual(self.call("post", f"{base}{foreign}/cover/", self.artisan).status_code, 404)  # another product's picture
        r = self.call("post", f"{base}{ids[2]}/cover/", self.artisan).json()
        self.assertEqual([i["id"] for i in r["images"] if i["is_cover"]], [ids[2]])
        for bad in ({"ids": ids[:2]}, {"ids": ids + [foreign]}, {"ids": [ids[0]] * 3}):
            self.assertCode(self.call("post", base + "order/", self.artisan, bad), "invalid_order", "ids")
        self.assertEqual([i["id"] for i in self.call("post", base + "order/", self.artisan, {"ids": ids[::-1]}).json()["images"]], ids[::-1])
        before = self.private_files()
        r = self.call("put", f"{base}{ids[0]}/", self.artisan, {"image": upload(picture("PNG"))}, format="multipart")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(self.private_files()), len(before))  # the old file is gone after the commit
        self.assertEqual(self.call("delete", f"{base}{ids[2]}/", self.artisan).status_code, 200)  # the cover
        left = self.call("get", f"{PRODUCTS}{pid}/", self.artisan).json()["images"]
        self.assertEqual(sum(i["is_cover"] for i in left), 1)  # another one was promoted
        self.assertEqual(len(self.private_files()), 3)  # two of this product and the other shop's

    def test_the_last_picture_of_a_live_product_cannot_be_removed(self):
        pid = self.live()
        image = Product.objects.get(pk=pid).images.get().pk
        self.assertEqual(self.call("delete", f"{PRODUCTS}{pid}/images/{image}/", self.artisan).json()["error"]["codes"]["image"], ["last_image"])
        self.act(pid, "hide")
        self.assertEqual(self.call("delete", f"{PRODUCTS}{pid}/images/{image}/", self.artisan).status_code, 200)
        self.assertEqual(self.private_files(), [])
        self.assertEqual(self.act(pid, "publish").json()["error"]["codes"]["images"], ["required"])

    def test_owner_and_public_picture_access(self):
        pid = self.newdraft()
        self.img(self.artisan, pid)
        image = ProductImage.objects.get(product_id=pid).pk
        owner, public = f"{PRODUCTS}{pid}/images/{image}/file/", f"{PUBLIC}{pid}/images/{image}/"
        r = self.call("get", owner, self.artisan)
        self.assertEqual((r.status_code, r["Cache-Control"], r["X-Content-Type-Options"]), (200, "private, no-store", "nosniff"))
        self.assertEqual(self.call("get", owner).status_code, 401)
        self.assertEqual(self.call("get", owner, account("customer")).status_code, 403)
        self.assertEqual(self.call("get", public).status_code, 404)  # a draft is never public
        self.assertEqual(self.call("get", public, self.artisan).status_code, 404)  # not even with the owner's token
        self.act(pid, "publish")
        self.assertEqual(self.call("get", public).status_code, 200)
        self.assertEqual(self.client.get(f"/media/products/{Path(ProductImage.objects.get().image.name).name}").status_code, 404)
        self.act(pid, "hide")
        self.assertEqual(self.call("get", public).status_code, 404)  # the known URL stops working
        self.assertEqual(self.call("get", owner, self.artisan).status_code, 200)  # the owner still sees it
        self.assertEqual(self.call("get", f"{PUBLIC}{pid}/images/99999/").status_code, 404)


class PublicTests(ProductCase):
    def test_a_published_product_is_public_with_an_allowlisted_shape(self):
        self.define(key="materials", label_en="Materials", label_ckb="کەرەستە", label_ar="مواد")
        pid = self.live(attributes={"materials": "Clay"}, discount_price_iqd=12000, is_customizable=True)
        d = self.call("get", f"{PUBLIC}{pid}/?lang=ckb").json()
        self.assertEqual((d["title"], d["effective_price_iqd"], d["price_iqd"], d["is_customizable"]), ("Blue bowl", 12000, 15000, True))
        self.assertEqual(d["attributes"], [{"key": "materials", "label": "کەرەستە", "type": "short_text", "unit": "", "value": "Clay"}])
        self.assertEqual(d["subcategory"]["name"], "Potteryk")
        self.assertEqual(d["shop"]["slug"], self.profile().slug)
        self.assertEqual(self.call("get", f"{PUBLIC}{pid}/?lang=xx").status_code, 400)
        text = json.dumps(d)
        for secret in (self.artisan.email, self.artisan.phone_number, "House 12", "private", "restriction", "removed", "status", "internal"):
            self.assertNotIn(secret, text.replace("is_available", ""))
        self.assertTrue(d["images"][0]["url"].endswith(f"/api/products/{pid}/images/{d['images'][0]['id']}/"))
        listing = self.call("get", f"/api/shops/{self.profile().slug}/products/?lang=ar").json()
        self.assertEqual([r["id"] for r in listing["results"]], [pid])
        self.assertEqual(set(listing["results"][0]), {"id", "title", "subcategory", "price_iqd", "discount_price_iqd", "effective_price_iqd", "production_mode", "in_stock", "is_available", "cover", "rating"})

    def test_only_published_products_are_public(self):
        pid = self.live()
        draft, archived = self.newdraft(), self.live()
        self.act(archived, "archive")
        for q in (draft, archived):
            self.assertEqual(self.call("get", f"{PUBLIC}{q}/").status_code, 404)
        self.act(pid, "hide")
        self.assertEqual(self.call("get", f"{PUBLIC}{pid}/").status_code, 404)
        self.assertEqual(self.call("get", f"/api/shops/{self.profile().slug}/products/").json()["results"], [])
        self.assertEqual(self.call("get", f"{PUBLIC}99999/").status_code, 404)

    def test_visibility_follows_eligibility_and_comes_back_without_republishing_hidden_ones(self):
        live, hidden = self.live(), self.live()
        self.act(hidden, "hide")
        url = f"{PUBLIC}{live}/"
        profile = self.profile()
        self.call("post", f"{ADMIN}profiles/{profile.pk}/restriction/", self.reviewer, {"reason": "x"})
        self.assertEqual(self.call("get", url).status_code, 404)
        self.assertEqual(self.call("get", f"/api/shops/{profile.slug}/products/").status_code, 404)
        self.call("delete", f"{ADMIN}profiles/{profile.pk}/restriction/", self.reviewer)
        self.assertEqual(self.call("get", url).status_code, 200)  # back, nothing was changed
        self.assertEqual(self.call("get", f"{PUBLIC}{hidden}/").status_code, 404)  # the hidden one stays hidden
        User.objects.filter(pk=self.artisan.pk).update(is_active=False)
        self.assertEqual(self.call("get", url).status_code, 404)
        User.objects.filter(pk=self.artisan.pk).update(is_active=True, is_artisan=False)
        self.assertEqual(self.call("get", url).status_code, 404)
        User.objects.filter(pk=self.artisan.pk).update(is_artisan=True)
        self.assertEqual(self.call("get", url).status_code, 200)
        ApprovedSpecialty.objects.filter(profile=profile, subcategory=self.pottery).delete()
        self.assertEqual(self.call("get", url).status_code, 404)  # the exact subcategory is no longer approved

    def test_a_deactivated_subcategory_or_category_hides_and_restoring_shows(self):
        pid = self.live()
        url = f"{PUBLIC}{pid}/"
        for model, pk in ((Subcategory, self.pottery.pk), (Category, self.craft.pk)):
            model.objects.filter(pk=pk).update(is_active=False)
            self.assertEqual(self.call("get", url).status_code, 404)
            self.assertEqual(Product.objects.get(pk=pid).title, "Blue bowl")  # nothing destroyed
            model.objects.filter(pk=pk).update(is_active=True)
            self.assertEqual(self.call("get", url).status_code, 200)
        Subcategory.objects.filter(pk=self.pottery.pk).update(archived_at=self.pottery.created_at)
        self.assertEqual(self.call("get", url).status_code, 404)

    def test_closed_and_unavailable_products_stay_listed_with_their_state(self):
        pid = self.live(stock_quantity=0)
        self.call("patch", API + "shop/", self.artisan, {"availability": "vacation", "availability_message": "Away"})
        d = self.call("get", f"{PUBLIC}{pid}/").json()
        self.assertEqual((d["in_stock"], d["shop"]["availability"]), (False, {"state": "vacation", "message": "Away"}))
        self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"is_available": False})
        item = self.call("get", f"/api/shops/{self.profile().slug}/products/").json()["results"][0]
        self.assertEqual((item["is_available"], item["in_stock"]), (False, False))
        self.assertEqual(self.call("get", f"{PUBLIC}{pid}/").status_code, 200)  # availability is not visibility

    def test_availability_never_acts_like_unpublishing_and_media_follows_visibility(self):
        pid = self.live(stock_quantity=0)
        image = ProductImage.objects.get(product_id=pid).pk
        url, picture_url = f"{PUBLIC}{pid}/", f"{PUBLIC}{pid}/images/{image}/"
        self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"is_available": False})
        for setting in ("open", "closed", "vacation"):  # every shop state, product unavailable and out of stock
            self.call("patch", API + "shop/", self.artisan, {"availability": setting})
            d = self.call("get", url)
            self.assertEqual(d.status_code, 200, setting)
            self.assertEqual((d.json()["is_available"], d.json()["in_stock"]), (False, False))
            self.assertEqual(self.call("get", picture_url).status_code, 200, setting)  # pictures follow the same predicate
            self.assertEqual(len(self.call("get", f"/api/shops/{self.profile().slug}/products/").json()["results"]), 1)
        r = self.call("get", picture_url)
        self.assertEqual((r["Cache-Control"], r["X-Content-Type-Options"]), ("private, no-store", "nosniff"))
        # the causes that do hide a product hide its pictures too, and the picture returns with the cause removed
        profile = self.profile()
        causes = [
            (lambda: Product.objects.filter(pk=pid).update(status="hidden"), lambda: Product.objects.filter(pk=pid).update(status="published")),
            (lambda: Product.objects.filter(pk=pid).update(status="archived"), lambda: Product.objects.filter(pk=pid).update(status="published")),
            (lambda: BusinessProfile.objects.filter(pk=profile.pk).update(restricted_at=profile.created_at), lambda: BusinessProfile.objects.filter(pk=profile.pk).update(restricted_at=None)),
            (lambda: User.objects.filter(pk=self.artisan.pk).update(is_active=False), lambda: User.objects.filter(pk=self.artisan.pk).update(is_active=True)),
            (lambda: Subcategory.objects.filter(pk=self.pottery.pk).update(is_active=False), lambda: Subcategory.objects.filter(pk=self.pottery.pk).update(is_active=True)),
            (lambda: Category.objects.filter(pk=self.craft.pk).update(is_active=False), lambda: Category.objects.filter(pk=self.craft.pk).update(is_active=True)),
        ]
        for cause, undo in causes:
            cause()
            self.assertEqual(self.call("get", url).status_code, 404)
            self.assertEqual(self.call("get", picture_url).status_code, 404)
            undo()
            self.assertEqual(self.call("get", picture_url).status_code, 200)
        self.call("post", f"{ADMIN}products/{pid}/remove/", self.boss, {"reason": "x"})
        self.assertEqual(self.call("get", picture_url).status_code, 404)
        self.artisan = User.objects.get(pk=self.artisan.pk)  # signs in again: the deactivation above ended the old session
        owner = self.call("get", f"{PRODUCTS}{pid}/images/{image}/file/", self.artisan)
        self.assertEqual((owner.status_code, owner["Cache-Control"]), (200, "private, no-store"))  # the owner keeps access

    def test_the_shop_list_does_not_query_per_product(self):
        for _ in range(4):
            self.live()
        slug = self.profile().slug
        with self.assertNumQueries(4):  # shop, count, page with pictures: the same however many products
            self.call("get", f"/api/shops/{slug}/products/")

    def test_preview_is_owner_only_and_private(self):
        pid = self.newdraft()
        self.img(self.artisan, pid)
        d = self.call("get", f"{PRODUCTS}{pid}/", self.artisan).json()
        self.assertEqual(d["preview"]["title"], "Blue bowl")
        self.assertIn("/api/artisans/products/", d["preview"]["images"][0]["url"])
        self.assertFalse(d["publicly_visible"])


class AdminTests(ProductCase):
    def test_removal_is_super_admin_only_and_immediately_effective(self):
        pid = self.live()
        base = f"{ADMIN}products/"
        for who, code in [(None, 401), (self.artisan, 403), (self.reviewer, 403), (account("admin", grants=["manage_categories", "manage_artisans", "manage_users"]), 403)]:
            self.assertEqual(self.call("get", base, who).status_code, code)
            self.assertEqual(self.call("post", f"{base}{pid}/remove/", who, {"reason": "x"}).status_code, code)
        for bad in ({}, {"reason": ""}, {"reason": "   "}):
            self.assertEqual(self.call("post", f"{base}{pid}/remove/", self.boss, bad).status_code, 400)
        self.assertEqual(Product.objects.get(pk=pid).status, "published")
        image = ProductImage.objects.get(product_id=pid).pk
        self.assertEqual(self.call("get", f"{PUBLIC}{pid}/images/{image}/").status_code, 200)
        r = self.call("post", f"{base}{pid}/remove/", self.boss, {"reason": "Not handmade"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["status"], r.json()["removed_reason"]), ("removed", "Not handmade"))
        self.assertEqual(self.call("get", f"{PUBLIC}{pid}/").status_code, 404)
        self.assertEqual(self.call("get", f"{PUBLIC}{pid}/images/{image}/").status_code, 404)
        entry = AuditLog.objects.get(action="product_removed")
        self.assertEqual((entry.actor, entry.target, entry.object_type, entry.object_id, entry.changes), (self.boss, self.artisan, "product", pid, {"status": ["published", "removed"], "reason": "Not handmade"}))
        note = Notification.objects.get(user=self.artisan, kind="product_removed")
        self.assertIn("Not handmade", note.message)
        mine = self.call("get", f"{PRODUCTS}{pid}/", self.artisan).json()
        self.assertEqual((mine["status"], mine["removed_reason"]), ("removed", "Not handmade"))  # the owner may read it
        self.assertEqual(self.call("post", f"{base}{pid}/remove/", self.boss, {"reason": "again"}).status_code, 400)

    def test_an_artisan_cannot_get_around_a_removal(self):
        pid = self.live()
        self.call("post", f"{ADMIN}products/{pid}/remove/", self.boss, {"reason": "No"})
        self.assertEqual(self.call("patch", f"{PRODUCTS}{pid}/", self.artisan, {"title": "x", "status": "published"}).status_code, 400)
        for what in ("publish", "hide", "archive", "duplicate"):
            self.assertEqual(self.act(pid, what).status_code, 400, what)
        self.assertEqual(self.img(self.artisan, pid).status_code, 400)
        self.assertEqual(Product.objects.get(pk=pid).status, "removed")
        self.assertEqual(Product.objects.filter(profile=self.profile()).count(), 1)  # no copy was made

    def test_restoring_returns_a_safe_hidden_listing_that_still_needs_publishing(self):
        pid = self.live()
        self.call("post", f"{ADMIN}products/{pid}/remove/", self.boss, {"reason": "No"})
        self.assertEqual(self.call("post", f"{ADMIN}products/{pid}/restore/", self.reviewer).status_code, 403)
        r = self.call("post", f"{ADMIN}products/{pid}/restore/", self.boss)
        self.assertEqual((r.json()["status"], r.json()["removed_reason"]), ("hidden", ""))
        self.assertEqual(self.call("get", f"{PUBLIC}{pid}/").status_code, 404)
        self.assertEqual(self.act(pid, "publish").status_code, 200)
        self.assertTrue(AuditLog.objects.filter(action="product_restored").exists())
        self.assertEqual(self.call("post", f"{ADMIN}products/{pid}/restore/", self.boss).status_code, 400)

    def test_the_list_detail_and_filters(self):
        a, b = self.live(), self.newdraft()
        other = self.approved_artisan()
        c = self.live(other, title="Candle holder")
        rows = self.call("get", ADMIN + "products/", self.boss).json()["results"]
        self.assertEqual({r["id"] for r in rows}, {a, b, c})
        q = lambda s: {r["id"] for r in self.call("get", ADMIN + "products/" + s, self.boss).json()["results"]}
        self.assertEqual(q("?status=draft"), {b})
        self.assertEqual(q(f"?shop={self.profile(other).pk}"), {c})
        self.assertEqual(q(f"?category={self.craft.pk}"), {a, b, c})
        self.assertEqual(q("?search=candle"), {c})
        d = self.call("get", f"{ADMIN}products/{a}/", self.boss).json()
        self.assertEqual((d["shop"]["slug"], d["publicly_visible"]), (self.profile().slug, True))
        self.assertIn("/api/admin/artisans/products/", d["images"][0]["url"])
        self.assertEqual(self.call("get", d["images"][0]["url"].replace("http://testserver", ""), self.boss).status_code, 200)
        self.assertEqual(self.call("get", d["images"][0]["url"].replace("http://testserver", ""), self.reviewer).status_code, 403)


class ProductConcurrencyTests(TransactionTestCase):
    def setUp(self):
        import shutil
        import tempfile

        self.tmp = [tempfile.mkdtemp(), tempfile.mkdtemp()]  # never the project's own media folders
        self.addCleanup(lambda: [shutil.rmtree(d, True) for d in self.tmp])
        ctx = override_settings(MEDIA_ROOT=self.tmp[0], PRIVATE_MEDIA_ROOT=self.tmp[1])
        ctx.enable()
        self.addCleanup(ctx.disable)
        cat = Category.objects.create(slug="c", name_en="C", name_ckb="c", name_ar="c", is_active=True)
        self.sub = Subcategory.objects.create(category=cat, slug="s", name_en="S", name_ckb="s", name_ar="s", is_active=True)
        self.boss = account("super_admin")
        self.user = account("customer")
        User.objects.filter(pk=self.user.pk).update(is_artisan=True)
        from django.utils import timezone

        from .models import Application

        app = Application.objects.create(user=self.user, status="approved", business_name="X", slug="x")
        self.profile = BusinessProfile.objects.create(
            user=self.user, application=app, slug="x", business_name="X", description="d", operates_from="home", city="E", district="D",
            public_phone="07501234567", public_phone_consent_version="v", public_phone_consent_at=timezone.now(), approved_at=timezone.now(),
        )  # fmt: skip
        ApprovedSpecialty.objects.create(profile=self.profile, subcategory=self.sub, approved_by=self.boss, source="application")
        self.user = User.objects.get(pk=self.user.pk)

    def run_threads(self, *jobs):
        results, barrier = [], threading.Barrier(len(jobs))

        def run(job):
            try:
                barrier.wait()
                results.append(job())
            except Exception as e:  # noqa: BLE001
                results.append(e)
            finally:
                connection.close()

        threads = [threading.Thread(target=run, args=(j,)) for j in jobs]
        [t.start() for t in threads]
        [t.join() for t in threads]
        return results

    def test_parallel_picture_uploads_respect_the_limit(self):
        from django.core.files.base import ContentFile

        from . import products

        with override_settings(PRODUCT_MAX_IMAGES=1):
            pid = products.create_product(self.user, {"subcategory": self.sub.pk, "title": "T"}).pk
            jobs = [lambda: products.add_image(self.user, pid, ContentFile(picture(), name="a.jpg")) for _ in range(3)]
            results = self.run_threads(*jobs)
        self.assertEqual(ProductImage.objects.filter(product_id=pid).count(), 1)
        self.assertEqual(sum(isinstance(r, Exception) for r in results), 2)
        self.assertEqual(ProductImage.objects.get(product_id=pid).is_cover, True)

    def draft_ready(self):
        from django.core.files.base import ContentFile

        from . import products

        pid = products.create_product(self.user, {"subcategory": self.sub.pk, "title": "T", "description": "D", "price_iqd": 100, "stock_quantity": 1}).pk
        products.add_image(self.user, pid, ContentFile(picture(), name="a.jpg"))
        return pid

    def required_attribute(self):
        from catalog import attributes

        return attributes.create_definition(self.boss, {
            "key": "materials", "type": "short_text", "label_en": "Materials", "label_ckb": "م", "label_ar": "م",
            "is_required": True, "is_active": True, "category": self.sub.category_id,
        })  # fmt: skip

    def test_a_schema_change_waits_for_a_publish_in_flight_and_does_not_unpublish_it(self):
        from unittest import mock

        from . import products

        pid = self.draft_ready()
        inside, release, out = threading.Event(), threading.Event(), {}
        real = products.listing_errors

        def paused(product):  # the publish holds its locks here until the test lets it go
            inside.set()
            release.wait(15)
            return real(product)

        def publish():
            try:
                with mock.patch.object(products, "listing_errors", paused):
                    out["publish"] = products.publish(self.user, pid)
            finally:
                connection.close()

        def change():
            try:
                self.required_attribute()
                out["schema"] = True
            finally:
                connection.close()

        a = threading.Thread(target=publish)
        a.start()
        self.assertTrue(inside.wait(15))
        b = threading.Thread(target=change)
        b.start()
        b.join(1.5)
        self.assertTrue(b.is_alive())  # blocked on the category row, not racing
        self.assertNotIn("schema", out)
        release.set()
        a.join(15)
        b.join(15)
        self.assertEqual(Product.objects.get(pk=pid).status, "published")  # valid against the schema as it was
        self.assertIn("schema", out)  # the change went through afterwards
        item = Product.objects.get(pk=pid)
        self.assertEqual(products.listing_errors(item), {"attributes.materials": "required"})  # flagged, not unpublished

    def test_a_publish_waits_for_a_schema_change_in_flight_and_sees_it(self):
        from django.db import transaction as tx
        from rest_framework.exceptions import ValidationError

        from . import products

        pid = self.draft_ready()
        started, release, out = threading.Event(), threading.Event(), {}

        def change():
            try:
                with tx.atomic():  # the new required attribute is not committed until released
                    self.required_attribute()
                    started.set()
                    release.wait(15)
            finally:
                connection.close()

        def publish():
            try:
                products.publish(self.user, pid)
                out["result"] = "published"
            except ValidationError as e:
                out["result"] = {k: [c.code for c in v] for k, v in e.detail.items()}
            finally:
                connection.close()

        a = threading.Thread(target=change)
        a.start()
        self.assertTrue(started.wait(15))
        b = threading.Thread(target=publish)
        b.start()
        b.join(1.5)
        self.assertTrue(b.is_alive())  # waits for the schema change instead of validating the old schema
        release.set()
        a.join(15)
        b.join(15)
        self.assertEqual(out["result"], {"attributes.materials": ["required"]})  # refused with a meaningful answer
        self.assertEqual(Product.objects.get(pk=pid).status, "draft")

    def test_the_cover_stays_single_under_parallel_changes(self):
        from django.core.files.base import ContentFile

        from . import products

        pid = self.draft_ready()
        for _ in range(2):
            products.add_image(self.user, pid, ContentFile(picture(), name="a.jpg"))
        ids = list(ProductImage.objects.filter(product_id=pid).values_list("pk", flat=True))
        results = self.run_threads(*[(lambda i=i: products.set_cover(self.user, pid, i)) for i in ids * 2])
        self.assertEqual([r for r in results if isinstance(r, Exception)], [])
        self.assertEqual(ProductImage.objects.filter(product_id=pid, is_cover=True).count(), 1)

    def test_publishing_while_an_administrator_removes_always_ends_removed(self):
        from django.core.files.base import ContentFile

        from . import products

        for _ in range(3):
            pid = products.create_product(self.user, {"subcategory": self.sub.pk, "title": "T", "description": "D", "price_iqd": 100, "stock_quantity": 1}).pk
            products.add_image(self.user, pid, ContentFile(picture(), name="a.jpg"))
            self.run_threads(lambda: products.publish(self.user, pid), lambda: products.remove_product(self.boss, pid, "No"))
            self.assertEqual(Product.objects.get(pk=pid).status, "removed")
