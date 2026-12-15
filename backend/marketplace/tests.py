from django.test import TransactionTestCase
from django.utils import timezone

from accounts.test_rbac import account
from artisans.models import BusinessProfile, Product
from artisans.test_products import ME, PRODUCTS, ProductCase, ProductConcurrencyTests
from catalog.models import AttributeDefinition, AttributeOption

from .models import FavoriteProduct, FavoriteShop

LIST = "/api/products/"
FAV = "/api/favorites/"
ADMIN_PRODUCTS = "/api/admin/artisans/products/"


class Market(ProductCase):
    def ids(self, query="", user=None, status=200):
        r = self.call("get", LIST + ("?" + query if query else ""), user)
        self.assertEqual(r.status_code, status, r.content)
        return [p["id"] for p in r.json()["results"]] if status == 200 else r

    def other_shop(self):
        return self.approved_artisan()

    def attr_defs(self):
        """A category-wide single choice, a subcategory-only boolean and a measurement."""
        color = self.choice("color", "single", "blue", "red")
        glaze = self.define(key="glazed", type="boolean", category=None, subcategory=self.pottery.pk)
        width = self.define(key="width", type="measurement", unit="cm", category=self.craft.pk, min_value=1, max_value=100)
        return color, glaze, width

    def opt(self, definition, key):
        return AttributeOption.objects.get(definition_id=definition["id"], key=key).pk


class VisibilityTests(Market):
    def test_only_public_listings_appear_everywhere(self):
        live = self.live(title="Live bowl")
        draft = self.newdraft(title="Draft")
        hidden = self.live(title="Hidden")
        self.act(hidden, "hide")
        archived = self.live(title="Archived")
        self.act(archived, "archive")
        removed = self.live(title="Removed")
        self.call("post", f"{ADMIN_PRODUCTS}{removed}/remove/", self.boss, {"reason": "no"})
        restricted_owner = self.other_shop()
        gone = self.live(restricted_owner, title="Restricted shop")
        self.call("post", f"/api/admin/artisans/profiles/{self.profile(restricted_owner).pk}/restriction/", self.reviewer, {"reason": "x"})
        for query in ("", "search=bowl", "sort=price_asc", "page_size=1", f"category={self.craft.pk}"):
            seen = set()
            for page in (1, 2, 3):
                r = self.call("get", f"{LIST}?{query}&page={page}" if query else f"{LIST}?page={page}")
                if r.status_code == 200:
                    seen |= {p["id"] for p in r.json()["results"]}
            self.assertLessEqual(seen, {live}, query)
        self.assertEqual(self.ids(), [live])
        for pid in (draft, hidden, archived, removed, gone):
            self.assertNotIn(pid, self.ids("search=" + Product.objects.get(pk=pid).title.split()[0]))
        # a lost approval, an inactive category and a suspended owner fall out the same way
        from artisans.models import ApprovedSpecialty

        approvals = list(ApprovedSpecialty.objects.filter(profile=self.profile(), subcategory=self.pottery).values())
        ApprovedSpecialty.objects.filter(profile=self.profile(), subcategory=self.pottery).delete()
        self.assertEqual(self.ids(), [])
        ApprovedSpecialty.objects.create(**approvals[0])
        self.assertEqual(self.ids(), [live])
        self.craft.is_active = False
        self.craft.save()
        self.assertEqual(self.ids(), [])
        self.craft.is_active = True
        self.craft.save()
        self.assertEqual(self.ids(), [live])

    def test_closed_vacation_and_unavailable_stay_with_their_state(self):
        a = self.live(title="One", stock_quantity=0)
        self.call("patch", "/api/artisans/shop/", self.artisan, {"availability": "vacation", "availability_message": "Away"})
        r = self.call("get", LIST).json()["results"]
        self.assertEqual([(p["id"], p["in_stock"], p["shop"]["state"]) for p in r], [(a, False, "vacation")])
        self.call("patch", f"{PRODUCTS}{a}/", self.artisan, {"is_available": False})
        self.assertEqual(self.ids(), [a])
        self.assertEqual(self.ids("available=true"), [])
        self.assertEqual(self.ids("available=false"), [a])

    def test_items_expose_no_private_data(self):
        self.live()
        text = self.call("get", LIST).content.decode()
        for secret in (self.artisan.email, self.artisan.phone_number, "House 12", "removed", "restriction", "status", "internal", "stock_quantity"):
            self.assertNotIn(secret, text)

    def test_stale_token_does_not_break_browsing_and_media_follows_visibility(self):
        pid = self.live()
        r = self.client.get(LIST, HTTP_AUTHORIZATION="Bearer garbage")
        self.assertEqual(r.status_code, 200)
        cover = self.call("get", LIST).json()["results"][0]["cover"]
        self.assertEqual(self.client.get(cover).status_code, 200)
        self.act(pid, "hide")
        self.assertEqual(self.client.get(cover).status_code, 404)


class SearchAndFilterTests(Market):
    def test_unicode_search_in_three_languages_and_fields(self):
        kurdish = self.live(title="کاسەی گڵ", description="دروستکراوی دەست")
        arabic = self.live(title="وعاء فخاري", description="صناعة يدوية")
        english = self.live(title="Blue Bowl", description="plain")
        self.assertEqual(self.ids("search=" + "کاسە"), [kurdish])
        self.assertEqual(self.ids("search=" + "فخاري"), [arabic])
        self.assertEqual(self.ids("search=" + "فَخَّاري"), [arabic])  # typed with vowel marks
        self.assertEqual(self.ids("search=bLUe"), [english])
        self.assertEqual(self.ids("search=Pottery"), [english, arabic, kurdish])  # taxonomy name
        self.assertEqual(self.ids("search=Potteryk"), [english, arabic, kurdish])  # Kurdish name of the subcategory
        self.assertEqual(self.ids("search=" + "Sara"), [english, arabic, kurdish])  # shop name
        self.assertEqual(self.ids("search=blue+plain"), [english])  # every word must match
        self.assertEqual(self.ids("search=%25"), [])  # a pattern character is just text
        self.assertEqual(self.ids("search=_"), [])
        self.assertEqual(self.ids("search=" + "x" * 101, status=400).status_code, 400)

    def test_marks_in_stored_text_match_queries_with_and_without_marks(self):
        marked = self.live(title="هذا أُسْطَة صانع", description="وصف")
        self.assertEqual(self.ids("search=" + "أُسْطَة"), [marked])  # exactly as stored
        self.assertEqual(self.ids("search=" + "أسطة"), [marked])  # without the marks
        self.assertEqual(self.ids("search=" + "اسطة"), [])  # a different letter is a different word
        shop = self.call("get", f"/api/shops/?search={'أسطة'}")
        self.assertEqual(shop.status_code, 200)

    def test_kurdish_and_arabic_letter_variants_match_each_other(self):
        kurdish = self.live(title="کاسەی گڵ")  # کاسەی گڵ with Kurdish kaf and yeh
        arabic = self.live(title="كاس عربي", description="x")  # كاس عربي with Arabic kaf and yeh
        self.assertEqual(self.ids("search=كاس"), [arabic, kurdish])  # Arabic kaf finds both
        self.assertEqual(self.ids("search=کاس"), [arabic, kurdish])  # Kurdish kaf finds both
        self.assertEqual(self.ids("search=عربی"), [arabic])  # Kurdish yeh finds the Arabic yeh
        self.assertEqual(self.ids("search=عربي"), [arabic])
        self.assertEqual(self.ids("search=كاسەي"), [kurdish])  # mixed variants in one word
        self.assertEqual(Product.objects.get(pk=kurdish).title, "کاسەی گڵ")  # stored text untouched
        BusinessProfile.objects.filter(pk=self.profile().pk).update(business_name="مطبخ علي")  # Arabic yeh
        shops = self.call("get", "/api/shops/?search=%DB%8C%D9%84%DB%8C")  # not a match (different word)
        self.assertEqual(shops.json()["count"], 0)
        shops = self.call("get", "/api/shops/?search=%D8%B9%D9%84%DB%8C")  # علی with the Kurdish yeh
        self.assertEqual(shops.json()["count"], 1)

    def test_price_filters_and_sorting_use_the_effective_price(self):
        cheap = self.live(title="Cheap", price_iqd=5000)
        sale = self.live(title="Sale", price_iqd=20000, discount_price_iqd=3000)
        dear = self.live(title="Dear", price_iqd=9000)
        self.assertEqual(self.ids("sort=price_asc"), [sale, cheap, dear])
        self.assertEqual(self.ids("sort=price_desc"), [dear, cheap, sale])
        self.assertEqual(self.ids("min_price=4000&max_price=9000&sort=price_asc"), [cheap, dear])
        self.assertEqual(self.ids("max_price=3000"), [sale])  # not the list price of 20000
        self.assertEqual(self.ids("min_price=10000"), [])
        self.assertEqual(self.ids(), [dear, sale, cheap])  # newest first

    def test_category_location_mode_and_customization(self):
        bowl = self.live(title="Bowl")
        order = self.live(title="Made", sub=self.candles, stock_quantity=None, production_mode="made_to_order", prep_time_value=3, prep_time_unit="days", is_customizable=True)
        self.assertEqual(self.ids(f"subcategory={self.candles.pk}"), [order])
        self.assertEqual(self.ids(f"category={self.craft.pk}"), [order, bowl])
        self.assertEqual(self.ids(f"category={self.food.pk}"), [])
        self.assertEqual(self.ids("mode=made_to_order"), [order])
        self.assertEqual(self.ids("mode=ready_made"), [bowl])
        self.assertEqual(self.ids("customizable=true"), [order])
        self.assertEqual(self.ids("customizable=false"), [bowl])
        self.assertEqual(self.ids("available=true"), [order, bowl])
        self.assertEqual(self.ids("city=erbil&district=ANKAWA"), [order, bowl])
        self.assertEqual(self.ids("city=Duhok"), [])

    def test_malformed_parameters_are_refused(self):
        self.live()
        for query in ("category=abc", "category=-1", "subcategory=9999", "category=9999", "min_price=x", "min_price=1.5", "max_price=100000001",
                      "min_price=10&max_price=5", "sort=stars", "min_rating=0", "min_rating=6", "mode=custom", "customizable=yes", "available=1", "lang=xx",
                      f"category={self.food.pk}&subcategory={self.pottery.pk}", "attr=abc", "attr=1:true"):
            self.assertEqual(self.call("get", f"{LIST}?{query}").status_code, 400, query)
        self.assertEqual(self.call("get", f"{LIST}?page=9").status_code, 404)

    def test_pagination_is_deterministic_without_duplicates(self):
        made = [self.live(title=f"Same {i}", price_iqd=1000) for i in range(7)]  # equal prices and near-equal times
        for sort in ("newest", "price_asc", "price_desc"):
            seen = []
            for page in range(1, 5):
                seen += self.ids(f"sort={sort}&page_size=2&page={page}")
            self.assertEqual(sorted(seen), sorted(made), sort)
            self.assertEqual(len(seen), len(set(seen)))
        r = self.call("get", LIST + "?page_size=2").json()
        self.assertEqual((r["count"], len(r["results"])), (7, 2))


class AttributeFilterTests(Market):
    def test_filters_use_definition_and_option_identity(self):
        color, glaze, width = self.attr_defs()
        blue = self.live(title="B", attributes={"color": "blue", "glazed": True, "width": 10})
        red = self.live(title="R", attributes={"color": "red", "glazed": False, "width": 50})
        plain = self.live(title="P", sub=self.candles)
        c = lambda d, spec: f"attr={d['id']}:{spec}"
        self.assertEqual(self.ids(f"category={self.craft.pk}&" + c(color, self.opt(color, "blue"))), [blue])
        self.assertEqual(self.ids(f"category={self.craft.pk}&" + c(color, f"{self.opt(color, 'blue')},{self.opt(color, 'red')}")), [red, blue])
        self.assertEqual(self.ids(f"subcategory={self.pottery.pk}&" + c(glaze, "true")), [blue])
        self.assertEqual(self.ids(f"subcategory={self.pottery.pk}&" + c(glaze, "false")), [red])
        self.assertEqual(self.ids(f"category={self.craft.pk}&" + c(width, "5~20")), [blue])
        self.assertEqual(self.ids(f"category={self.craft.pk}&" + c(width, "20~")), [red])
        self.assertEqual(self.ids(f"subcategory={self.pottery.pk}&" + c(color, self.opt(color, "red")) + "&" + c(width, "~60")), [red])
        self.assertEqual(self.ids(f"category={self.craft.pk}"), [plain, red, blue])  # no attribute filter: everything

    def test_combined_filters_match_exact_identities_and_never_expose_nonpublic_products(self):
        color, glaze, width = self.attr_defs()
        both = {"color": "blue", "glazed": True, "width": 10}
        shown = self.live(title="Shown", attributes=both)
        self.live(title="Wrong width", attributes={**both, "width": 90})
        hidden = self.live(title="Hidden", attributes=both)
        self.act(hidden, "hide")
        draft = self.newdraft(title="Draft", attributes=both)
        removed = self.live(title="Removed", attributes=both)
        self.call("post", f"{ADMIN_PRODUCTS}{removed}/remove/", self.boss, {"reason": "no"})
        # another category reuses the key "color" for a different definition; its id must not match here
        other = self.call("post", "/api/admin/catalog/attributes/", self.boss, {"key": "color", "type": "boolean", "label_en": "Color", "label_ckb": "ک", "label_ar": "م", "category": self.food.pk, "is_active": True}).json()
        query = f"subcategory={self.pottery.pk}&attr={color['id']}:{self.opt(color, 'blue')}&attr={glaze['id']}:true&attr={width['id']}:5~20"
        self.assertEqual(self.ids(query), [shown])
        for pid in (hidden, draft, removed):
            self.assertNotIn(pid, self.ids(query))
        self.assertEqual(self.call("get", f"{LIST}?category={self.food.pk}&attr={color['id']}:{self.opt(color, 'blue')}").status_code, 400)
        self.assertEqual(self.call("get", f"{LIST}?category={self.craft.pk}&attr={other['id']}:true").status_code, 400)

    def test_unrelated_or_invalid_filters_are_rejected(self):
        color, glaze, width = self.attr_defs()
        text = self.define(key="notes", type="short_text")
        other = self.choice("shape", "single", "round")  # same category; fine
        food_def = self.call("post", "/api/admin/catalog/attributes/", self.boss, {"key": "color", "type": "boolean", "label_en": "Color", "label_ckb": "ک", "label_ar": "م", "category": self.food.pk, "is_active": True}).json()
        blue = self.opt(color, "blue")
        base = f"category={self.craft.pk}&"
        for query in (
            f"category={self.food.pk}&attr={color['id']}:{blue}",  # a definition of another category, though the key is reused
            f"category={self.craft.pk}&attr={food_def['id']}:true",
            f"category={self.craft.pk}&attr={glaze['id']}:true",  # subcategory-only needs the subcategory
            f"subcategory={self.candles.pk}&attr={glaze['id']}:true",  # a sibling's definition
            base + f"attr={text['id']}:x",  # not filterable
            base + f"attr={color['id']}:99999",
            base + f"attr={color['id']}:{self.opt(other, 'round')}",  # another definition's option
            base + f"attr={color['id']}:abc",
            base + f"attr={width['id']}:20~5",
            base + f"attr={width['id']}:~",
            base + f"attr={width['id']}:x~2",
            base + f"attr={color['id']}:{blue}&attr={color['id']}:{blue}",
            "attr=" + str(color["id"]) + ":" + str(blue),  # no category at all
        ):
            self.assertEqual(self.call("get", f"{LIST}?{query}").status_code, 400, query)

    def test_archived_options_and_definitions_cannot_be_filtered_but_products_keep_them(self):
        color, glaze, width = self.attr_defs()
        pid = self.live(attributes={"color": "blue"})
        blue = self.opt(color, "blue")
        self.assertEqual(self.call("post", f"/api/admin/catalog/attribute-options/{blue}/archive/", self.boss).status_code, 200)
        r = self.call("get", f"{LIST}?category={self.craft.pk}&attr={color['id']}:{blue}")
        self.assertEqual(r.status_code, 400)
        schema = self.call("get", f"{LIST}filters/?category={self.craft.pk}").json()["attributes"]
        self.assertEqual([[o["id"] for o in a["options"]] for a in schema if a["id"] == color["id"]], [[self.opt(color, "red")]])
        self.assertEqual(self.ids(f"category={self.craft.pk}"), [pid])

    def test_filter_schema_follows_inheritance(self):
        color, glaze, width = self.attr_defs()
        self.define(key="notes", type="short_text")
        by_cat = self.call("get", f"{LIST}filters/?category={self.craft.pk}").json()["attributes"]
        self.assertEqual({a["id"] for a in by_cat}, {color["id"], width["id"]})
        by_sub = self.call("get", f"{LIST}filters/?subcategory={self.pottery.pk}&lang=ckb").json()["attributes"]
        self.assertEqual({a["id"] for a in by_sub}, {color["id"], width["id"], glaze["id"]})
        self.assertEqual(self.call("get", f"{LIST}filters/?subcategory={self.candles.pk}").json()["attributes"][-1]["id"], width["id"])
        self.assertEqual(self.call("get", f"{LIST}filters/").json(), {"attributes": []})
        self.assertEqual(self.call("get", f"{LIST}filters/?category=999").status_code, 400)


class FavoriteTests(Market):
    def setUp(self):
        super().setUp()
        self.customer = account("customer")
        self.slug = self.profile().slug

    def save(self, pid, user=ME, status=200):
        r = self.call("put", f"{FAV}products/{pid}/", self.customer if user is ME else user)
        self.assertEqual(r.status_code, status, r.content)
        return r

    def listed(self, kind="products", user=None):
        r = self.call("get", f"{FAV}{kind}/", user or self.customer)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["results"]

    def test_who_may_favorite(self):
        pid = self.live()
        for who, code in [(None, 401), (self.boss, 403), (self.reviewer, 403), (account("inactive"), 401)]:
            self.assertEqual(self.call("put", f"{FAV}products/{pid}/", who).status_code, code)
            self.assertEqual(self.call("put", f"{FAV}shops/{self.slug}/", who).status_code, code)
            self.assertEqual(self.call("get", f"{FAV}products/", who).status_code, code)
        for who in (account("customer"), account("driver"), account("artisan"), self.artisan):
            self.save(pid, who)
        self.assertEqual(FavoriteProduct.objects.count(), 4)

    def test_save_is_idempotent_and_account_isolated(self):
        pid = self.live()
        self.save(pid)
        self.save(pid)
        self.assertEqual(FavoriteProduct.objects.count(), 1)
        other = account("customer")
        self.assertEqual(self.listed(user=other), [])
        self.assertEqual(self.call("get", FAV + "ids/", other).json(), {"products": [], "shops": []})
        self.call("delete", f"{FAV}products/{pid}/", other)  # another account's delete changes nothing of mine
        self.assertEqual(len(self.listed()), 1)
        self.assertEqual(self.call("delete", f"{FAV}products/{pid}/", self.customer).status_code, 204)
        self.assertEqual(self.call("delete", f"{FAV}products/{pid}/", self.customer).status_code, 204)
        self.assertEqual(self.listed(), [])
        self.assertEqual(self.call("delete", f"{FAV}products/99999/", self.customer).status_code, 204)

    def test_nonpublic_targets_cannot_be_newly_saved(self):
        draft = self.newdraft()
        hidden = self.live()
        self.act(hidden, "hide")
        for pid in (draft, hidden, 99999):
            self.save(pid, status=404)
        self.assertEqual(self.call("put", f"{FAV}shops/nobody/", self.customer).status_code, 404)
        self.assertEqual(FavoriteProduct.objects.count(), 0)

    def test_a_retained_favorite_hides_its_listing_and_returns_with_it(self):
        pid = self.live(title="Secret title")
        self.call("put", f"{FAV}shops/{self.slug}/", self.customer)
        self.save(pid)
        self.assertEqual(self.listed()[0]["title"], "Secret title")
        self.act(pid, "hide")
        self.call("post", f"/api/admin/artisans/profiles/{self.profile().pk}/restriction/", self.reviewer, {"reason": "x"})
        stub = self.listed()[0]
        self.assertEqual(set(stub), {"available", "id", "saved_at"})
        self.assertEqual(self.listed("shops")[0]["available"], False)
        self.assertNotIn("Secret", self.call("get", f"{FAV}products/", self.customer).content.decode())
        self.assertEqual(self.call("get", FAV + "ids/", self.customer).json(), {"products": [], "shops": []})
        self.save(pid, status=404)  # not re-saved through a hidden target
        self.call("delete", f"{self.rest(self.profile())}", self.reviewer)
        self.assertEqual(self.listed("shops")[0]["available"], True)
        self.assertFalse(self.listed()[0]["available"])  # the product is still hidden
        self.act(pid, "publish")
        self.assertEqual(self.listed()[0]["title"], "Secret title")
        self.assertEqual(self.call("delete", f"{FAV}products/{pid}/", self.customer).status_code, 204)
        self.assertEqual(FavoriteProduct.objects.count(), 0)

    def rest(self, profile):
        return f"/api/admin/artisans/profiles/{profile.pk}/restriction/"

    def test_retained_favorite_can_be_removed_while_hidden(self):
        pid = self.live()
        self.save(pid)
        self.act(pid, "archive")
        self.assertEqual(self.call("delete", f"{FAV}products/{pid}/", self.customer).status_code, 204)
        self.assertEqual(FavoriteProduct.objects.count(), 0)

    def test_favorite_pages_are_paginated_newest_first(self):
        made = [self.live(title=f"P{i}") for i in range(5)]
        for pid in made:
            self.save(pid)
        page1 = self.call("get", FAV + "products/?page_size=2", self.customer).json()
        self.assertEqual((page1["count"], [p["id"] for p in page1["results"]]), (5, made[::-1][:2]))
        shop = self.call("put", f"{FAV}shops/{self.slug}/", self.customer)
        self.assertEqual(shop.status_code, 200)
        self.assertEqual(self.listed("shops")[0]["slug"], self.slug)
        self.assertEqual(self.call("get", FAV + "ids/", self.customer).json()["shops"], [self.slug])


class FavoriteConcurrencyTests(TransactionTestCase):
    """Reuses the shop fixture of the product concurrency tests (an approved shop with one subcategory)
    without inheriting their tests."""

    setUp = ProductConcurrencyTests.setUp
    run_threads = ProductConcurrencyTests.run_threads

    def test_two_simultaneous_saves_leave_one_row(self):
        from rest_framework.test import APIClient

        customer = account("customer")
        product = Product.objects.create(
            profile=self.profile, subcategory=self.sub, title="T", description="D", price_iqd=100,
            stock_quantity=1, status="published", published_at=timezone.now(),
        )  # fmt: skip

        def save():
            client = APIClient()
            client.force_authenticate(customer)
            return client.put(f"{FAV}products/{product.pk}/").status_code

        self.assertEqual(self.run_threads(save, save, save), [200, 200, 200])
        self.assertEqual(FavoriteProduct.objects.filter(user=customer, product=product).count(), 1)
