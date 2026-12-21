"""Two rules the database itself keeps against raw SQL (migration 0002): a delivered attempt's cash is the order's,
and a recorded failure cannot be reworded while its count stands."""

from django.utils import timezone

from orders.models import Order

from .tests import Base, accept, close, collect, offer, step

REFUSED_CASH = "the cash of a delivered attempt must be the order's cash total"
REFUSED_FAILURE = "a recorded delivery failure cannot be rewritten"


class DeliveredCashTests(Base):
    def setUp(self):
        super().setUp()
        self.pk = self.order_for("confirm")
        self.attempt = collect(offer(self.pk, self.driver))
        self.total = Order.objects.get(pk=self.pk).total_iqd

    def test_cash_on_delivery_takes_exactly_the_total(self):
        for cash in (None, 0, self.total - 1, self.total + 1):
            with self.subTest(cash=cash), self.refused(REFUSED_CASH):
                close(self.attempt, "delivered", cash_confirmed_iqd=cash)
        close(self.attempt, "delivered", cash_confirmed_iqd=self.total)
        Order.objects.filter(pk=self.pk).update(status="delivered", payment_status="paid", stock_state="consumed")
        self.assertEqual(self.attempt.cash_confirmed_iqd, self.total)


class RecordedFailureTests(Base):
    def setUp(self):
        super().setUp()
        self.attempt = collect(offer(self.order_for("confirm"), self.driver))
        step(self.attempt, failed_at=timezone.now(), failure_reason="unreachable", failure_count=1)

    def test_reason_and_time_are_fixed_until_the_next_failure_is_counted(self):
        for change in ({"failure_reason": "refused"}, {"failed_at": timezone.now()}):
            with self.subTest(change=list(change)), self.refused(REFUSED_FAILURE):
                step(self.attempt, **change)
        step(self.attempt, failed_at=timezone.now(), failure_reason="refused", failure_count=2)
        self.assertEqual(self.attempt.failure_reason, "refused")
