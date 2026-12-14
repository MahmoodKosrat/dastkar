"""Saved delivery addresses, the shopping cart and orders. Orders copy what they need, so
addresses and cart lines may be changed or deleted freely."""

from django.db import models
from django.db.models import F, Q

from accounts.models import User
from artisans.models import BusinessProfile, Product

MAX_ADDRESSES, MAX_LINES, MAX_QUANTITY = 5, 30, 50
DRIVER_DISCLOSURES = ("v1",)  # versions of the delivery-information notice a placement may record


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


class Order(models.Model):
    """A placed order. Everything a person agreed to is copied here, so later edits of the shop,
    the products or the addresses change nothing. A database trigger (migration 0002) refuses
    changes to those copies."""

    class Status(models.TextChoices):
        PENDING = "pending"
        CONFIRMED = "confirmed"
        PREPARING = "preparing"
        OUT_FOR_DELIVERY = "out_for_delivery"
        READY_FOR_PICKUP = "ready_for_pickup"
        DELIVERED = "delivered"
        REJECTED = "rejected"
        CANCELLED = "cancelled"

    TERMINAL = ("delivered", "rejected", "cancelled")

    customer = models.ForeignKey(User, models.PROTECT, related_name="+")
    shop = models.ForeignKey(BusinessProfile, models.PROTECT, related_name="+")
    shop_name = models.CharField(max_length=150)
    shop_phone = models.CharField(max_length=16)
    status = models.CharField(max_length=16, choices=Status.choices, default="pending")
    payment_method = models.CharField(max_length=10)  # cod or simulated
    payment_status = models.CharField(max_length=8, default="unpaid")
    # held, released, consumed or lost (written off with a Driver: see `deliveries`)
    stock_state = models.CharField(max_length=8, default="held")
    fulfillment = models.CharField(max_length=8)  # delivery or pickup
    recipient_name = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=16, blank=True)
    city = models.CharField(max_length=100, blank=True)
    district = models.CharField(max_length=100, blank=True)
    details = models.CharField(max_length=255, blank=True)
    # Pickup only; shown to the Customer once the order is confirmed (a later stage).
    pickup_city = models.CharField(max_length=100, blank=True)
    pickup_district = models.CharField(max_length=100, blank=True)
    pickup_address = models.CharField(max_length=255, blank=True)
    pickup_instructions = models.CharField(max_length=500, blank=True)
    subtotal_iqd = models.PositiveBigIntegerField()
    delivery_fee_iqd = models.PositiveIntegerField()
    total_iqd = models.PositiveBigIntegerField()
    # The delivery-information notice shown at placement; blank (and frozen) means no Driver may be given it.
    driver_disclosure = models.CharField(max_length=8, blank=True, default="", db_default="")
    idempotency_key = models.CharField(max_length=64)
    fingerprint = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-id"]
        indexes = [models.Index(fields=["status", "created_at"], name="order_status_age_idx")]  # expiry
        constraints = [
            models.CheckConstraint(
                condition=~Q(payment_method="simulated", status__in=["confirmed", "preparing", "out_for_delivery", "ready_for_pickup", "delivered"])
                | Q(payment_status="paid"),
                name="order_simulated_paid_first",
            ),
            models.CheckConstraint(
                condition=~Q(payment_method="cod") | Q(payment_status__in=["unpaid", "paid", "voided"]), name="order_cod_payment"
            ),
            models.CheckConstraint(
                condition=~Q(payment_method="cod", status="delivered") | Q(payment_status="paid"), name="order_cod_settled"
            ),
            models.CheckConstraint(
                condition=~Q(status__in=["cancelled", "rejected"]) | Q(payment_status__in=["voided", "refunded"]),
                name="order_closed_payment",
            ),
            models.CheckConstraint(
                condition=~Q(payment_status="refunded") | Q(payment_method="simulated"), name="order_refund_simulated"
            ),
            models.UniqueConstraint(fields=["customer", "idempotency_key"], name="order_idempotency_unique"),
            models.CheckConstraint(condition=Q(total_iqd=F("subtotal_iqd") + F("delivery_fee_iqd")), name="order_total_adds_up"),
            models.CheckConstraint(condition=Q(payment_method__in=["cod", "simulated"]), name="order_payment_method_valid"),
            models.CheckConstraint(
                condition=Q(payment_status__in=["unpaid", "paid", "failed", "voided", "refunded"]), name="order_payment_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(status__in=["pending", "confirmed", "preparing", "out_for_delivery", "ready_for_pickup"], stock_state="held")
                | Q(status__in=["rejected", "cancelled"], stock_state="released")
                | Q(status="cancelled", stock_state="lost")
                | Q(status="delivered", stock_state="consumed"),
                name="order_status_matches_stock",
            ),
            models.CheckConstraint(
                condition=Q(driver_disclosure="") | Q(fulfillment="delivery"), name="order_disclosure_delivery_only"
            ),
            models.CheckConstraint(
                condition=Q(driver_disclosure__in=["", *DRIVER_DISCLOSURES]), name="order_disclosure_supported"
            ),
            models.CheckConstraint(
                condition=(
                    Q(fulfillment="delivery", pickup_instructions="", pickup_city="", pickup_district="", pickup_address="")
                    & ~Q(recipient_name="") & ~Q(phone="") & ~Q(city="") & ~Q(district="") & ~Q(details="")
                )
                | (
                    Q(fulfillment="pickup", delivery_fee_iqd=0, recipient_name="", phone="", city="", district="", details="")
                    & ~Q(pickup_instructions="")
                ),
                name="order_fulfillment_details",
            ),
        ]

    @property
    def number(self):
        return f"DK-{self.pk:06d}"


class OrderItem(models.Model):
    """A catalog line (a product) or, for an order made from a custom quotation, the one custom line:
    no product, `production_mode` "custom" (so it holds no stock) and `custom`, the agreed request and
    quotation copied at acceptance. The database ties the three together and refuses any rewrite."""

    order = models.ForeignKey(Order, models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, models.PROTECT, related_name="+", null=True)
    title = models.CharField(max_length=150)
    subcategory_names = models.JSONField()  # {"en", "ckb", "ar"}
    list_price_iqd = models.PositiveIntegerField()
    unit_price_iqd = models.PositiveIntegerField()
    quantity = models.PositiveSmallIntegerField()
    line_total_iqd = models.PositiveBigIntegerField()
    production_mode = models.CharField(max_length=14)  # only ready_made lines hold stock; custom: no product
    prep_time_value = models.PositiveSmallIntegerField(null=True)
    prep_time_unit = models.CharField(max_length=5, blank=True)
    custom = models.JSONField(null=True)  # custom lines only: what was agreed (see customorders.services)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["order", "product"], name="order_product_unique"),
            models.CheckConstraint(
                condition=Q(production_mode="custom", product__isnull=True, custom__isnull=False)
                | (~Q(production_mode="custom") & Q(product__isnull=False, custom__isnull=True)),
                name="order_item_custom_shape",
            ),
            models.CheckConstraint(condition=Q(quantity__gte=1, quantity__lte=MAX_QUANTITY), name="order_quantity_in_range"),
            models.CheckConstraint(condition=Q(line_total_iqd=F("unit_price_iqd") * F("quantity")), name="order_line_adds_up"),
        ]


class OrderEvent(models.Model):
    """The timeline: one row per status or payment change, never edited."""

    order = models.ForeignKey(Order, models.CASCADE, related_name="events")
    actor = models.ForeignKey(User, models.PROTECT, related_name="+", null=True)  # null: the system (expiry, or a custom order confirmed by its payment)
    from_status = models.CharField(max_length=16, blank=True)
    to_status = models.CharField(max_length=16)
    reason = models.CharField(max_length=500, blank=True)
    # The capacity the actor acted in, for an account that holds several. Blank: inferred from the ids.
    actor_role = models.CharField(max_length=8, blank=True, default="", db_default="")
    from_payment = models.CharField(max_length=8, blank=True)
    to_payment = models.CharField(max_length=8, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(actor_role__in=["", "customer", "shop", "driver", "admin", "system"]), name="event_actor_role_known"
            )
        ]


class AbandonedCheckout(models.Model):
    """A key the Customer gave up on, so a request still on its way cannot place an order."""

    user = models.ForeignKey(User, models.CASCADE, related_name="+")
    key = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "key"], name="abandoned_key_unique")]
