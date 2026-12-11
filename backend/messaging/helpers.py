"""A small marketplace for the messaging tests: one approved shop (its owner holds the Artisan role), Customers,
a published product, ordinary orders and custom orders. Built on the fixtures of the Phase 4 and 9 tests, and on
temporary media folders (never the project's own)."""

import itertools

from django.utils import timezone

from accounts.models import User
from accounts.test_rbac import account
from artisans.models import BusinessProfile, Product, ProductImage
from customorders import services as custom
from customorders import test_concurrency as cc  # a module import, so its tests are not collected again
from orders import checkout
from orders import services as cart
from orders.models import Order

_keys = itertools.count(1)
_shops = itertools.count(1)


def key():
    return f"key-{next(_keys):016d}"


class World:
    """Mix into a TestCase or TransactionTestCase. `self.owner` runs `self.shop`."""

    def build(self):
        cc.RaceCase.setUp(self)  # the category, subcategory, owner, approved shop and temporary media
        BusinessProfile.objects.filter(pk=self.shop.pk).update(offers_pickup=True, pickup_instructions="Ring", accepts_custom_orders=True)
        self.shop = BusinessProfile.objects.get(pk=self.shop.pk)
        self.owner = User.objects.get(pk=self.user.pk)
        self.product = self.make_product()

    data, draft, submitted, quoted = cc.RaceCase.data, cc.RaceCase.draft, cc.RaceCase.submitted, cc.RaceCase.quoted
    run_threads, failures = cc.RaceCase.run_threads, cc.RaceCase.failures

    def customer(self, **flags):
        return account("customer", **flags)

    def other_shop(self):
        """Another approved shop with its own owner (a different Artisan): returns (owner, profile)."""
        from artisans.models import ApprovedSpecialty, Application

        n = next(_shops)
        owner = account("artisan")
        app = Application.objects.create(user=owner, status="approved", business_name=f"Y{n}", slug=f"y{n}")
        profile = BusinessProfile.objects.create(
            user=owner, application=app, slug=f"y{n}", business_name=f"Y{n}", description="d", operates_from="home", city="E", district="D",
            public_phone="07501234568", public_phone_consent_version="v", public_phone_consent_at=timezone.now(), approved_at=timezone.now(),
        )  # fmt: skip
        ApprovedSpecialty.objects.create(profile=profile, subcategory=self.sub, approved_by=self.boss, source="application")
        return User.objects.get(pk=owner.pk), profile

    def make_product(self, profile=None, **fields):
        product = Product.objects.create(
            profile=profile or self.shop, subcategory=self.sub, title="Bowl", description="D", price_iqd=100, stock_quantity=50,
            status="published", published_at=timezone.now(), **fields,
        )  # fmt: skip
        ProductImage.objects.create(product=product, image="x.jpg", is_cover=True)
        return product

    def order(self, customer, product=None):
        """An ordinary pickup order, cash on delivery: pending, awaiting the shop."""
        product = product or self.product
        cart.add_item(customer, product.pk, 1)
        body = {"fulfillment": "pickup", "address": None, "payment_method": "cod", "delivery_fee_iqd": 0, "total_iqd": 100,
                "items": [{"product": product.pk, "quantity": 1, "unit_price_iqd": 100}]}  # fmt: skip
        placed, _ = checkout.place(customer, key(), body)
        return Order.objects.get(pk=placed.pk)

    def custom_order(self, customer):
        """A request, its quotation, and the order made from it: returns (request, order)."""
        request, quote = self.quoted(customer)
        order, _ = custom.accept_quote(customer, request.pk, quote.pk, cc.PICKUP)
        request.refresh_from_db()
        return request, order
