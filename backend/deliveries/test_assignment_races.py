"""Deterministic races between offers, Driver actions, cancellation and revocation: the first transaction is
held open until the second is seen waiting on a lock. A deadlock or a server error would surface as the result."""

from unittest import mock

from django.utils import timezone
from rest_framework.test import APIClient
from accounts.tokens import AccessToken

from accounts.models import User
from accounts.test_rbac import account
from artisans.models import Application, BusinessProfile, Product
from orders import checkout, fulfillment
from orders.models import Order
from orders.services import Conflict

from . import assignment, driver
from .models import Delivery, DriverProfile, PickupPoint
from .test_concurrency import Race
from .tests import accept, offer


class AssignmentRace(Race):
    """One confirmed, preparing, disclosed delivery order, a shop with a pickup point, and an available Driver."""

    def setUp(self):
        super().setUp()
        Product.objects.filter(pk=self.product.pk).update(stock_quantity=20)
        PickupPoint.objects.create(shop=self.profile, city="E", district="D", address="A")
        self.ref = self.available(self.driver)
        self.copies = 0

    def available(self, user):
        return DriverProfile.objects.create(
            user=user, available=True, work_phone="+9647501112222", consent_version="driver-phone-v1", consent_at=timezone.now()
        ).ref

    def shop_of(self, pk):
        return BusinessProfile.objects.select_related("user").get(pk=Order.objects.get(pk=pk).shop_id)

    def copy(self, shop=None):
        """Another order like the first, for this shop or another."""
        self.copies += 1
        order = Order.objects.get(pk=self.pk)
        order.pk, order._state.adding, order.idempotency_key = None, True, f"key-race-{self.copies:013d}"
        order.shop = shop or order.shop
        order.save()
        return order.pk

    def new_shop(self):
        owner = account("artisan")
        self.copies += 1
        slug = f"shop-{self.copies}"
        application = Application.objects.create(user=owner, status="approved", business_name=slug, slug=slug)
        mine = BusinessProfile.objects.get(pk=self.profile.pk)
        fields = {f.attname: getattr(mine, f.attname) for f in BusinessProfile._meta.concrete_fields if f.name not in ("id", "user", "slug", "application")}
        shop = BusinessProfile.objects.create(user=owner, slug=slug, application=application, **fields)
        PickupPoint.objects.create(shop=shop, city="E", district="D", address="A")
        return shop

    def offering(self, pk=None, ref=None, attempt=1):
        pk = pk or self.pk

        def job():
            shop = self.shop_of(pk)
            return assignment.offer(shop.user, pk, ref or self.ref, attempt, shop=shop)[0]

        return job

    def withdrawing(self):
        def job():
            shop = self.shop_of(self.pk)
            return assignment.withdraw(shop.user, self.pk, 1, shop=shop)

        return job

    def driving(self, action, attempt=None, data=None):
        def job():
            row = attempt or Delivery.objects.get(order_id=self.pk).pk
            return driver.act(User.objects.get(pk=self.driver.pk), row, action, data)

        return job

    def cancelling(self):
        return lambda: fulfillment.act(User.objects.get(pk=self.user.pk), self.pk, "cancel", "No clay")

    def assertRefused(self, result, code):
        self.assertIsInstance(result, Conflict, repr(result))
        self.assertEqual(result.detail.code, code)

    def assertOk(self, *results):
        for r in results:
            self.assertNotIsInstance(r, Exception, repr(r))


class OfferRaceTests(AssignmentRace):
    def test_two_offers_for_one_order(self):
        second = account("driver")
        ref = self.available(second)
        first, late = self.interleave(self.offering(), self.offering(ref=ref))
        self.assertOk(first)
        self.assertRefused(late, "delivery_changed")
        self.assertEqual(Delivery.objects.count(), 1)

    def test_two_orders_of_one_shop_for_one_driver(self):
        other = self.copy()
        first, second = self.interleave(self.offering(), self.offering(other))
        self.assertOk(first)
        self.assertRefused(second, "driver_unavailable")

    def test_the_fifth_outstanding_offer_goes_to_one_shop(self):
        for _ in range(4):
            offer(self.copy(self.new_shop()), self.driver)
        other = self.copy(self.new_shop())
        first, second = self.interleave(self.offering(), self.offering(other))
        self.assertOk(first)
        self.assertRefused(second, "driver_unavailable")
        self.assertEqual(Delivery.objects.offers().count(), 5)

    def test_parallel_acceptances_at_four_deliveries(self):
        for _ in range(4):
            accept(offer(self.copy(self.new_shop()), self.driver))
        one = offer(self.pk, self.driver).pk
        two = offer(self.copy(self.new_shop()), self.driver).pk
        first, second = self.interleave(self.driving("accept", one), self.driving("accept", two))
        self.assertOk(first)
        self.assertRefused(second, "delivery_limit")
        self.assertEqual(Delivery.objects.load().count(), 5)


class WithdrawalAndCancellationRaceTests(AssignmentRace):
    def setUp(self):
        super().setUp()
        self.offering()()

    def row(self):
        return Delivery.objects.get(order_id=self.pk)

    def test_acceptance_first_then_withdrawal(self):
        first, second = self.interleave(self.driving("accept"), self.withdrawing())
        self.assertOk(first, second)
        self.assertEqual((self.row().outcome, self.row().accepted_at is not None), ("withdrawn", True))

    def test_withdrawal_first_refuses_the_acceptance(self):
        first, second = self.interleave(self.withdrawing(), self.driving("accept"))
        self.assertOk(first)
        self.assertRefused(second, "delivery_closed")

    def test_acceptance_first_then_cancellation(self):
        first, second = self.interleave(self.driving("accept"), self.cancelling())
        self.assertOk(first, second)
        self.assertEqual((self.row().outcome, Order.objects.get(pk=self.pk).status), ("order_cancelled", "cancelled"))

    def test_cancellation_first_refuses_the_acceptance(self):
        first, second = self.interleave(self.cancelling(), self.driving("accept"))
        self.assertOk(first)
        self.assertRefused(second, "delivery_closed")

    def test_cancellation_first_then_revocation(self):
        first, second = self.interleave(self.cancelling(), self.revoke())
        self.assertOk(first, second)
        self.assertEqual(self.row().outcome, "order_cancelled")

    def test_revocation_first_then_cancellation(self):
        first, second = self.interleave(self.revoke(), self.cancelling())
        self.assertOk(first, second)
        self.assertEqual((self.row().outcome, Order.objects.get(pk=self.pk).status), ("revoked", "cancelled"))

    def test_acceptance_first_then_revocation(self):
        first, second = self.interleave(self.driving("accept"), self.revoke())
        self.assertOk(first, second)
        self.assertEqual(self.row().outcome, "revoked")

    def test_revocation_first_hides_the_offer(self):
        first, second = self.interleave(self.revoke(), self.driving("accept"))
        self.assertOk(first)
        self.assertIsInstance(second, Exception)
        self.assertNotIsInstance(second, Conflict)  # access ended: not found, or not allowed
        self.assertIsNone(self.row().accepted_at)


class OfferAgainstRevocationAndCancellationTests(AssignmentRace):
    def test_offer_first_is_revoked(self):
        first, second = self.interleave(self.offering(), self.revoke())
        self.assertOk(first, second)
        self.assertEqual(Delivery.objects.get().outcome, "revoked")

    def test_revocation_first_refuses_the_offer(self):
        first, second = self.interleave(self.revoke(), self.offering())
        self.assertOk(first)
        self.assertRefused(second, "driver_unavailable")

    def test_offer_first_is_closed_by_the_cancellation(self):
        first, second = self.interleave(self.offering(), self.cancelling())
        self.assertOk(first, second)
        self.assertEqual(Delivery.objects.get().outcome, "order_cancelled")

    def test_cancellation_first_refuses_the_offer(self):
        first, second = self.interleave(self.cancelling(), self.offering())
        self.assertOk(first)
        self.assertRefused(second, "order_not_assignable")
        self.assertEqual(Delivery.objects.count(), 0)


class CommitRefusalTests(AssignmentRace):
    def test_a_guard_that_fires_only_at_commit_still_answers_409(self):
        """The order guards are deferred, so only a real commit reaches them. As if the services forgot to close the
        attempt: the answer is a conflict and nothing changes."""
        self.offering()()
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(self.user)}")
        with mock.patch.object(checkout, "_close_attempts", lambda order: []):
            r = client.post(f"/api/artisans/orders/{self.pk}/cancel/", {"reason": "x"}, format="json")
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (409, "driver_assigned"), r.content)
        self.assertEqual((Order.objects.get(pk=self.pk).status, Delivery.objects.get().closed_at), ("preparing", None))
        self.assertEqual(self.state()[2], 1)  # still reserved
