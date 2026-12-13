"""Oversized numbers in the query filters of the catalog, shop and administration lists (Stage 10.7): every one is
a `400`, never a server error, and ordinary values filter as before. The messaging ones are in
`messaging/test_api.py`."""

from django.core.cache import cache
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from accounts.test_rbac import account
from catalog.models import AttributeDefinition, AttributeOption, Category
from django.test import TestCase

LONG = "9" * 5000  # more digits than Python will convert
PAST_ID = str(2**63)  # one past the largest id PostgreSQL can hold

PUBLIC = {
    "/api/products/": ("category", "subcategory", "min_price", "max_price"),
    "/api/shops/": ("specialty", "category"),
}
ADMIN = {
    "/api/admin/audit-logs/": ("actor", "target"),
    "/api/admin/artisans/applications/": ("category", "subcategory"),
    "/api/admin/artisans/profiles/": ("specialty", "category"),
    "/api/admin/artisans/products/": ("shop", "category", "subcategory"),
    "/api/admin/catalog/attributes/": ("category", "subcategory"),
}


class OversizedNumberTests(TestCase):
    def setUp(self):
        cache.clear()
        self.boss = account("super_admin")
        self.category = Category.objects.create(slug="c", name_en="C", name_ckb="c", name_ar="c", is_active=True)
        self.definition = AttributeDefinition.objects.create(
            category=self.category, key="color", type="single", label_en="Color", label_ckb="a", label_ar="b", is_active=True
        )
        self.option = AttributeOption.objects.create(definition=self.definition, key="blue", label_en="Blue", label_ckb="a", label_ar="b")

    def get(self, url, user=None):
        headers = {"HTTP_AUTHORIZATION": f"Bearer {AccessToken.for_user(user)}"} if user else {}
        client = APIClient(raise_request_exception=False)  # a server error is an answer to judge, not a crash
        return client.get(url, **headers)

    def test_every_numeric_filter_refuses_an_oversized_number(self):
        for routes, user in ((PUBLIC, None), (ADMIN, self.boss)):
            for path, names in routes.items():
                for name in names:
                    for value in (LONG, PAST_ID):
                        with self.subTest(path=path, name=name, digits=len(value)):
                            r = self.get(f"{path}?{name}={value}", user)
                            self.assertEqual(r.status_code, 400, r.content[:200])
                            self.assertEqual(r.json()["error"]["code"], "validation_error")

    def test_the_attribute_filter_refuses_an_oversized_number(self):
        base = f"/api/products/?category={self.category.pk}&attr="
        for attr in (f"{LONG}:1", f"{self.definition.pk}:{LONG}", f"{self.definition.pk}:{PAST_ID}"):
            with self.subTest(attr=attr[:30]):
                self.assertEqual(self.get(base + attr).status_code, 400)
        self.assertEqual(self.get(f"{base}{self.definition.pk}:{self.option.pk}").status_code, 200)

    def test_an_oversized_page_is_a_client_error(self):
        for path in (*PUBLIC, *ADMIN):
            with self.subTest(path=path):
                user = None if path in PUBLIC else self.boss
                self.assertIn(self.get(f"{path}?page={LONG}", user).status_code, (400, 404))
                self.assertEqual(self.get(f"{path}?page_size={LONG}", user).status_code, 200)

    def test_ordinary_values_filter_as_before(self):
        for routes, user in ((PUBLIC, None), (ADMIN, self.boss)):
            for path, names in routes.items():
                for name in names:
                    value = str(self.category.pk) if name == "category" else "999999"
                    with self.subTest(path=path, name=name):
                        status = self.get(f"{path}?{name}={value}", user).status_code
                        # an unknown subcategory is refused or not found, as it always was
                        self.assertIn(status, (200, 400, 404) if name == "subcategory" else (200,))
        # text that is not a number keeps each list's own rule: ignored by some, refused by others
        self.assertEqual(self.get("/api/shops/?category=abc").status_code, 200)
        self.assertEqual(self.get("/api/admin/artisans/products/?shop=%C2%B2", self.boss).status_code, 200)  # a superscript two
        self.assertEqual(self.get("/api/products/?category=abc").status_code, 400)
        self.assertEqual(self.get("/api/admin/audit-logs/?actor=abc", self.boss).status_code, 400)

    def test_permissions_are_judged_before_the_number(self):
        customer = account("customer")
        for path, names in ADMIN.items():
            with self.subTest(path=path):
                self.assertEqual(self.get(f"{path}?{names[0]}={LONG}").status_code, 401)
                self.assertEqual(self.get(f"{path}?{names[0]}={LONG}", customer).status_code, 403)

    def test_the_order_and_request_shop_filters(self):
        """`²` counts as a digit but is not a number: it answered 500 on these two lists."""
        admin, customer = account("admin"), account("customer")
        for path in ("/api/admin/orders/", "/api/admin/custom/requests/"):
            for value, status in (("%C2%B2", 400), ("1%C2%B2", 400), ("abc", 400), (LONG, 400), ("999999", 200), ("%D9%A1", 200)):
                with self.subTest(path=path, value=value[:12]):
                    r = self.get(f"{path}?shop={value}", self.boss)
                    self.assertEqual(r.status_code, status, r.content[:200])
                    if status == 400:
                        self.assertEqual(r.json()["error"]["codes"]["shop"], ["invalid"])
            for user, status in ((None, 401), (customer, 403), (admin, 403)):
                with self.subTest(path=path, refused=status):
                    self.assertEqual(self.get(f"{path}?shop=%C2%B2", user).status_code, status)
