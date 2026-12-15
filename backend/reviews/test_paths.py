"""Every way an order legitimately becomes `delivered` makes its line reviewable, and the ways it does not become
delivered never do: shop delivery, pickup, the Driver, the Super Admin's recorded delivery, and a write-off."""

from deliveries.test_fulfillment import FulfillCase
from orders.models import Order

from . import eligibility, services
from .models import Review


class DeliveryPathTests(FulfillCase):
    def reviewable(self):
        return [i.product_id for i in eligibility.qualifying(self.me.pk)]

    def review(self):
        return services.create(self.me, self.pid, 5, "")[0]

    def anchor_matches_the_event(self, review):
        from orders.models import OrderEvent

        event = OrderEvent.objects.filter(order=review.order_item.order, to_status="delivered").earliest("created_at")
        self.assertEqual(review.anchor_delivered_at, event.created_at)

    def test_pickup_and_shop_delivery(self):
        for how, steps in (("pickup", ("confirm", "prepare", "ready", "complete")), ("delivery", ("confirm", "prepare", "dispatch", "complete"))):
            with self.subTest(how):
                pk = self.order(*steps, how=how)
                self.assertEqual(Order.objects.get(pk=pk).status, "delivered")
                self.assertIn(self.pid, self.reviewable())

    def test_a_driver_delivery_qualifies(self):
        pk, row = self.collected()
        self.assertEqual(self.reviewable(), [])  # out for delivery is not delivered
        self.ok(self.drive(row, "deliver", {"cash_iqd": self.the(pk).total_iqd}))
        review = self.review()
        self.anchor_matches_the_event(review)

    def test_a_super_admin_recorded_delivery_qualifies(self):
        pk, _ = self.failed()
        self.assertEqual(self.reviewable(), [])
        self.ok(self.step(pk, "delivered", {"attempt": 1, "confirm": True, "reason": "Parcel lost in traffic", "cash_iqd": self.the(pk).total_iqd}, admin=True))
        self.anchor_matches_the_event(self.review())

    def test_a_written_off_order_never_qualifies(self):
        pk, _ = self.failed()
        self.ok(self.step(pk, "write-off", {"attempt": 1, "confirm": True, "reason": "Lost for good"}, admin=True))
        self.assertEqual((self.the(pk).status, self.the(pk).stock_state), ("cancelled", "lost"))
        self.assertEqual(self.reviewable(), [])
        with self.assertRaises(Exception) as caught:
            self.review()
        self.assertEqual(caught.exception.get_codes(), "review_not_eligible")

    def test_cancelled_and_failed_orders_never_qualify(self):
        pk, _ = self.failed()  # a failed delivery keeps the order out for delivery
        self.assertEqual(self.reviewable(), [])
        pending = self.order()
        self.assertEqual(self.the(pending).status, "pending")
        self.assertEqual(self.reviewable(), [])
