"""Saved delivery addresses and the shopping cart. Orders themselves come in a later stage;
they will copy what they need, so addresses and cart lines may be changed or deleted freely."""

from django.db import models
from django.db.models import Q

from accounts.models import User
from artisans.models import Product

MAX_ADDRESSES, MAX_LINES, MAX_QUANTITY = 5, 30, 50


class Address(models.Model):
    user = models.ForeignKey(User, models.CASCADE, related_name="+")
    recipient_name = models.CharField(max_length=100)
    phone = models.CharField(max_length=16)
    city = models.CharField(max_length=100)
    district = models.CharField(max_length=100)
    details = models.CharField(max_length=255)  # street, building, landmark
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_default", "id"]
        constraints = [
            models.UniqueConstraint(fields=["user"], condition=Q(is_default=True), name="address_one_default_per_user")
        ]


class Cart(models.Model):
    """One per account. It stores no price and reserves nothing; its shop is the shop of its lines."""

    user = models.OneToOneField(User, models.CASCADE, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)


class CartItem(models.Model):
    cart = models.ForeignKey(Cart, models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, models.CASCADE, related_name="+")
    quantity = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["cart", "product"], name="cart_product_unique"),
            models.CheckConstraint(condition=Q(quantity__gte=1, quantity__lte=MAX_QUANTITY), name="cart_quantity_in_range"),
        ]
