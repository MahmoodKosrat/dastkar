"""Rating aggregates, the rating sort and the minimum filter on the marketplace list: inclusion rules, exact
ordering, deterministic ties, unrated last, rounding, and a query count that does not grow with the list."""

from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import User
from artisans.models import Product

from . import ratings, services
from .helpers import Market
from .models import Review

DAY = timedelta(days=1)
LIST = "/api/products/"


class RatingCase(Market, APITestCase):
    def setUp(self):
        self.build()
        self.when = timezone.now() - 5 * DAY
        self.fans = []

    def product_with(self, *stars, title="P"):
        """A new public product rated `stars` by as many different Customers."""
        product = self.make_product()
        Product.objects.filter(pk=product.pk).update(title=title)
        for rating in stars:
            self.rate(product, rating)
        return product

    def rate(self, product, rating):
        who = self.customer()
        self.deliver(who, product, when=self.when)
        review, _ = services.create(who, product.pk, rating, "", now=self.when + DAY)
        return review

    def ids(self, query=""):
        r = self.client.get(f"{LIST}?{query}")
        self.assertEqual(r.status_code, 200, r.content)
        return [p["id"] for p in r.json()["results"]], r.json()

    def hide(self, review):
        boss = User.objects.get(is_superuser=True)
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE reviews_review SET hidden_at = now(), hidden_by_id = %s, hidden_reason = 'x', version = version + 1 WHERE id = %s", [boss.pk, review.pk]
            )


class SortAndFilterTests(RatingCase):
    def setUp(self):
        super().setUp()
        Product.objects.filter(pk=self.product.pk).update(status="draft")  # the base product stays out of the lists
        self.five_one = self.product_with(5)  # 5.0 from one review
        self.five_three = self.product_with(5, 5, 5)  # 5.0 from three
        self.four_two = self.product_with(4, 4)  # 4.0
        self.four_five = self.product_with(5, 4)  # 4.5
        self.none_a = self.product_with()
        self.none_b = self.product_with()
        self.low = self.product_with(1, 2)  # 1.5

    def test_highest_average_then_most_reviews_then_the_newest_and_unrated_last(self):
        ids, _ = self.ids("sort=rating")
        self.assertEqual(
            ids, [self.five_three.pk, self.five_one.pk, self.four_five.pk, self.four_two.pk, self.low.pk, self.none_b.pk, self.none_a.pk]
        )
        self.assertEqual(self.ids("sort=rating")[0], ids)  # repeatable

    def test_pages_of_the_rating_sort_have_no_gaps_or_repeats(self):
        pages = [self.ids(f"sort=rating&page={p}&page_size=3")[0] for p in (1, 2, 3)]
        flat = [i for page in pages for i in page]
        self.assertEqual(flat, self.ids("sort=rating")[0])
        self.assertEqual(len(set(flat)), 7)

    def test_the_minimum_filter_uses_the_exact_average_and_never_matches_an_unrated_product(self):
        self.assertEqual(set(self.ids("min_rating=5")[0]), {self.five_one.pk, self.five_three.pk})
        self.assertEqual(set(self.ids("min_rating=4")[0]), {self.five_one.pk, self.five_three.pk, self.four_five.pk, self.four_two.pk})
        self.assertEqual(set(self.ids("min_rating=2")[0]), {self.five_one.pk, self.five_three.pk, self.four_five.pk, self.four_two.pk})  # 1.5 < 2
        self.assertNotIn(self.none_a.pk, self.ids("min_rating=1")[0])
        self.assertEqual(len(self.ids("min_rating=1&sort=rating")[0]), 5)  # the five rated products, not the two unrated ones
        self.assertEqual(self.ids("min_rating=5&sort=rating")[0], [self.five_three.pk, self.five_one.pk])

    def test_the_list_shows_the_rounded_average_and_the_count(self):
        _, data = self.ids("sort=rating")
        first = data["results"][0]
        self.assertEqual(first["rating"], {"average": 5.0, "count": 3})
        unrated = data["results"][-1]
        self.assertEqual(unrated["rating"], {"average": None, "count": 0})

    def test_bad_values_are_client_errors(self):
        for query in ("sort=stars", "min_rating=0", "min_rating=6", "min_rating=x", "min_rating=4.5", "min_rating=-1", "min_rating=%00", "min_rating=" + "9" * 30, "min_rating=٤"):
            self.assertEqual(self.client.get(f"{LIST}?{query}").status_code, 400, query)
        self.assertEqual(self.client.get(f"{LIST}?sort=newest").status_code, 200)
        self.assertEqual(self.client.get(f"{LIST}?min_rating=").status_code, 200)

    def test_it_combines_with_the_other_filters(self):
        Product.objects.filter(pk=self.four_five.pk).update(price_iqd=900)
        self.assertEqual(self.ids("min_rating=4&min_price=800&max_price=1000")[0], [self.four_five.pk])


class InclusionTests(RatingCase):
    def test_withdrawn_hidden_reviews_and_nonpublic_products_do_not_count_and_come_back_with_the_product(self):
        product = self.make_product()
        keep, withdraw, hide = self.rate(product, 5), self.rate(product, 1), self.rate(product, 1)
        who = User.objects.get(pk=withdraw.customer_id)
        services.withdraw(who, withdraw.ref, 1)
        self.hide(hide)
        _, data = self.ids("sort=rating")
        mine = next(p for p in data["results"] if p["id"] == product.pk)
        self.assertEqual(mine["rating"], {"average": 5.0, "count": 1})
        self.assertEqual(ratings.distribution(product.pk)["distribution"], {"1": 0, "2": 0, "3": 0, "4": 0, "5": 1})
        Product.objects.filter(pk=product.pk).update(status="hidden")
        self.assertNotIn(product.pk, self.ids()[0])
        self.assertEqual(Review.objects.filter(product=product).count(), 3)  # nothing was deleted or changed by it
        Product.objects.filter(pk=product.pk).update(status="published")
        self.assertIn(product.pk, self.ids()[0])
        self.assertEqual(next(p for p in self.ids()[1]["results"] if p["id"] == product.pk)["rating"]["count"], 1)

    def test_a_reviewer_who_is_suspended_or_deleted_still_counts(self):
        product = self.make_product()
        review = self.rate(product, 4)
        User.objects.filter(pk=review.customer_id).update(is_active=False)
        self.assertEqual(ratings.distribution(product.pk)["count"], 1)

    def test_a_withdrawn_review_does_not_come_back_with_a_restored_product_or_a_visibility_change(self):
        product = self.make_product()
        review = self.rate(product, 2)
        services.withdraw(User.objects.get(pk=review.customer_id), review.ref, 1)
        for status in ("archived", "published"):
            Product.objects.filter(pk=product.pk).update(status=status)
        self.assertEqual(ratings.distribution(product.pk)["count"], 0)

    def test_a_joined_count_is_never_distorted(self):
        """Attribute filters and search join other tables; the review count must stay exact."""
        product = self.product_with(5, 5, 4)
        r = self.client.get(f"{LIST}?search=P&sort=rating")
        row = next(p for p in r.json()["results"] if p["id"] == product.pk)
        self.assertEqual(row["rating"]["count"], 3)


class RoundingTests(RatingCase):
    def test_one_decimal_half_up_from_the_exact_value_and_exact_ordering(self):
        a = self.product_with(4, 5, 4, 4)  # 4.25 shows as 4.3 (float rounding would say 4.2)
        b = self.product_with(4, 4, 5)  # 4.333 shows as 4.3 as well, but ranks higher
        _, data = self.ids("sort=rating")
        shown = {p["id"]: p["rating"]["average"] for p in data["results"]}
        self.assertEqual((shown[a.pk], shown[b.pk]), (4.3, 4.3))
        self.assertLess(self.ids("sort=rating")[0].index(b.pk), self.ids("sort=rating")[0].index(a.pk))
        self.assertEqual(self.ids("min_rating=5")[0], [])
        self.assertEqual(ratings.shown(None), None)
        self.assertEqual(ratings.shown(__import__("decimal").Decimal("3.45")), 3.5)


class QueryCountTests(RatingCase):
    def count(self, url):
        with CaptureQueriesContext(connection) as q:
            self.assertEqual(self.client.get(url).status_code, 200)
        return len(q)

    def test_the_lists_cost_the_same_for_three_products_as_for_ten(self):
        self.product_with(5, 4)
        self.product_with(3)
        self.product_with()
        shop = f"/api/shops/{self.shop.slug}/products/"
        small = (self.count(LIST + "?sort=rating"), self.count(shop))
        for _ in range(7):
            self.product_with(4)
        self.assertEqual((self.count(LIST + "?sort=rating"), self.count(shop)), small)

    def test_the_authors_lists_cost_the_same_for_one_review_as_for_five(self):
        who = self.customer()
        products = [self.make_product() for _ in range(5)]
        for p in products:
            self.deliver(who, p, when=self.when)
        services.create(who, products[0].pk, 5, "", now=self.when + DAY)
        from rest_framework.test import APIClient

        from accounts.tokens import AccessToken

        auth = {"HTTP_AUTHORIZATION": f"Bearer {AccessToken.for_user(who)}"}
        with CaptureQueriesContext(connection) as one:
            self.client.get("/api/reviews/mine/", **auth)
        for p in products[1:]:
            services.create(who, p.pk, 4, "", now=self.when + DAY)
        with CaptureQueriesContext(connection) as five:
            self.assertEqual(self.client.get("/api/reviews/mine/", **auth).json()["count"], 5)
        self.assertEqual(len(one), len(five))
