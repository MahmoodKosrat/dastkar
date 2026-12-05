from django.db import models

from accounts.models import User
from artisans.models import BusinessProfile, Product


class FavoriteProduct(models.Model):
    """A bookmark. It survives its target losing visibility (it is then shown without any
    listing data) and is never created for a target that is not public at that moment."""

    user = models.ForeignKey(User, models.CASCADE, related_name="+")
    product = models.ForeignKey(Product, models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "product"], name="favorite_product_unique")]
        indexes = [models.Index(fields=["user", "-created_at", "-id"])]


class FavoriteShop(models.Model):
    user = models.ForeignKey(User, models.CASCADE, related_name="+")
    profile = models.ForeignKey(BusinessProfile, models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "profile"], name="favorite_shop_unique")]
        indexes = [models.Index(fields=["user", "-created_at", "-id"])]
