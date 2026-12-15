"""The database is the last line: hostile SQL against every material constraint and trigger of reviews 0001, and the
delivered-terminal guard on orders. Each refusal is paired with the legitimate operation that stays possible."""

import secrets
from datetime import timedelta

from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from orders.models import Order, OrderEvent

from . import services
from .helpers import Market
from .models import Review


class DbCase(Market, TestCase):
    def setUp(self):
        self.build()
        self.me = self.customer()
        self.t0 = timezone.now() - timedelta(days=10)
        self.order_a = self.deliver(self.me, when=self.t0)
        self.review, _ = services.create(self.me, self.product.pk, 4, "Lovely bowl", now=self.t0 + timedelta(hours=1))

    def sql(self, query, params=()):
        with connection.cursor() as cursor:
            cursor.execute(query, params)
            return cursor.rowcount

    def refused(self, query, params=(), text=None):
        """The statement is refused by PostgreSQL, and nothing it tried stays."""
        with self.assertRaises(IntegrityError) as caught, transaction.atomic():
            self.sql(query, params)
        if text:
            self.assertIn(text, str(caught.exception))

    def update(self, assignments, params=(), text=None):
        self.refused(f"UPDATE reviews_review SET {assignments} WHERE id = %s", [*params, self.review.pk], text)

    def reviewing(self, customer, **fields):
        """A raw INSERT of a review for `customer` from their latest delivered line."""
        item = fields.get("order_item_id") or self.line(self.deliver(customer, when=self.t0)).pk
        values = dict(
            ref=secrets.token_hex(12), customer_id=customer.pk, product_id=self.product.pk, order_item_id=item, anchor_delivered_at=self.t0,
            rating=5, body="", created_at=self.t0 + timedelta(minutes=1), edited_at=None, withdrawn_at=None, hidden_at=None,
            hidden_by_id=None, hidden_reason="", epoch_start=self.t0 + timedelta(minutes=1), epoch_source_id=None, epoch_edits=0, version=1,
        )  # fmt: skip
        values.update(fields)
        columns = ", ".join(values)
        return f"INSERT INTO reviews_review ({columns}) VALUES ({', '.join(['%s'] * len(values))})", list(values.values())

    def hide(self, review=None):
        boss = User.objects.get(is_superuser=True)
        self.sql(
            "UPDATE reviews_review SET hidden_at = now(), hidden_by_id = %s, hidden_reason = 'Abusive', version = version + 1 WHERE id = %s",
            [boss.pk, (review or self.review).pk],
        )


class InsertTests(DbCase):
    def test_a_legitimate_review_is_stored_as_the_service_wrote_it(self):
        r = Review.objects.get(pk=self.review.pk)
        self.assertEqual((r.rating, r.version, r.epoch_edits, r.anchor_delivered_at), (4, 1, 0, self.t0))
        self.assertEqual(len(r.ref), 24)

    def test_a_raw_insert_that_follows_the_rules_works(self):
        other = self.customer()
        query, params = self.reviewing(other)
        self.sql(query, params)
        self.assertEqual(Review.objects.filter(customer=other).count(), 1)

    def test_forged_purchase_relationships_are_refused(self):
        other, third = self.customer(), self.customer()
        mine = self.line(self.order_a)
        for label, fields in {
            "another Customer's purchase": {"order_item_id": mine.pk, "customer_id": other.pk},
            "another product": {"product_id": self.make_product().pk},
            "a missing line": {"order_item_id": 10**9},
        }.items():
            with self.subTest(label):
                query, params = self.reviewing(third, **fields)
                self.refused(query, params, "belongs to the Customer and the product of its purchase")

    def test_an_undelivered_order_cannot_be_reviewed(self):
        other = self.customer()
        line = self.line(self.order(other))
        query, params = self.reviewing(other, order_item_id=line.pk)
        self.refused(query, params, "only a delivered order")

    def test_the_shop_owner_cannot_review_their_own_shop(self):
        order = self.forged_order(self.owner, event_at=self.t0)
        query, params = self.reviewing(self.owner, order_item_id=self.line(order).pk)
        self.refused(query, params, "their own shop")

    def test_a_delivery_time_must_be_the_delivery_events(self):
        other = self.customer()
        none = self.forged_order(other, event_at=None)
        query, params = self.reviewing(other, order_item_id=self.line(none).pk)
        self.refused(query, params, "delivery time")  # no event at all: nothing is manufactured
        query, params = self.reviewing(other, anchor_delivered_at=self.t0 + timedelta(seconds=1))
        self.refused(query, params, "delivery time")

    def test_a_review_starts_clean(self):
        for fields in ({"version": 2}, {"epoch_edits": 1}, {"withdrawn_at": self.t0}, {"edited_at": self.t0}, {"ref": "XYZ"}):
            with self.subTest(fields):
                query, params = self.reviewing(self.customer(), **fields)
                self.refused(query, params)

    def test_one_review_per_customer_and_product(self):
        query, params = self.reviewing(self.me, ref="b" * 24)
        self.refused(query, params)  # the same Customer and product again (its second purchase is a fresh line)

    def test_rating_and_body_rules(self):
        for fields in ({"rating": 0}, {"rating": 6}, {"body": "ab"}, {"body": "x" * 1001}):
            with self.subTest(fields):
                query, params = self.reviewing(self.customer(), **fields)
                self.refused(query, params)
        for fields in ({"rating": 1}, {"body": "abc"}, {"body": "x" * 1000}):
            with self.subTest(ok=fields), transaction.atomic():
                query, params = self.reviewing(self.customer(), **fields)
                self.sql(query, params)

    def test_hidden_fields_must_agree(self):
        boss = User.objects.get(is_superuser=True)
        for fields in ({"hidden_at": self.t0}, {"hidden_reason": "x"}, {"hidden_by_id": boss.pk}):
            with self.subTest(fields):
                query, params = self.reviewing(self.customer(), **fields)
                self.refused(query, params)  # also refused by the clean-start rule

    def test_the_epoch_fields_are_checked(self):
        self.update("epoch_edits = 4, version = version + 1")
        self.update("epoch_start = created_at - interval '1 second', version = version + 1")
        self.update("epoch_source_id = %s, version = version + 1", [self.line(self.order_a).pk])  # a source at the creation instant


class UpdateTests(DbCase):
    def test_the_identity_and_the_purchase_are_frozen(self):
        other = self.customer()
        for column, value in {
            "ref": "'" + "c" * 24 + "'", "customer_id": other.pk, "product_id": self.make_product().pk,
            "order_item_id": self.line(self.deliver(other)).pk, "anchor_delivered_at": "now()", "created_at": "now()",
        }.items():
            with self.subTest(column):
                self.update(f"{column} = {value}, version = version + 1", text="never change")

    def test_the_version_rises_by_exactly_one(self):
        for assignment in ("rating = 5", "rating = 5, version = version", "rating = 5, version = version + 2", "rating = 5, version = 1"):
            with self.subTest(assignment):
                self.update(assignment + ", edited_at = now(), epoch_edits = 1" if "version" in assignment else assignment, text="version")

    def test_an_edit_records_when_and_spends_exactly_one_edit(self):
        self.update("rating = 5, version = version + 1", text="records when")  # no edited_at
        self.update("rating = 5, edited_at = now(), version = version + 1", text="exactly one edit")  # edit not spent
        self.update("rating = 5, edited_at = now(), epoch_edits = 2, version = version + 1", text="exactly one edit")
        self.assertEqual(self.sql("UPDATE reviews_review SET rating = 5, edited_at = now(), epoch_edits = 1, version = version + 1 WHERE id = %s", [self.review.pk]), 1)
        self.update("rating = 2, edited_at = now() + interval '1 second', epoch_edits = 0, version = version + 1", text="exactly one edit")  # a decrease

    def test_an_update_must_change_something(self):
        self.update("version = version + 1", text="must change something")

    def test_a_withdrawal_changes_nothing_else_and_may_not_be_moved(self):
        self.update("withdrawn_at = now(), rating = 1, edited_at = now(), epoch_edits = 1, version = version + 1", text="withdrawal changes nothing else")
        self.update("withdrawn_at = now(), epoch_edits = 1, version = version + 1", text="withdrawal changes nothing else")
        self.sql("UPDATE reviews_review SET withdrawn_at = now(), version = version + 1 WHERE id = %s", [self.review.pk])
        self.update("withdrawn_at = withdrawn_at + interval '1 hour', version = version + 1", text="time of a withdrawal")
        self.update("rating = 1, edited_at = now(), epoch_edits = 1, version = version + 1", text="withdrawn review cannot be edited")

    def test_a_republication_spends_one_edit_and_is_not_a_content_edit(self):
        self.sql("UPDATE reviews_review SET withdrawn_at = now(), version = version + 1 WHERE id = %s", [self.review.pk])
        self.update("withdrawn_at = NULL, version = version + 1", text="exactly one edit")
        self.update("withdrawn_at = NULL, epoch_edits = 1, edited_at = now(), version = version + 1", text="does not edit")
        self.update("withdrawn_at = NULL, epoch_edits = 1, rating = 1, edited_at = now(), version = version + 1", text="withdrawn review cannot be edited")
        self.assertEqual(self.sql("UPDATE reviews_review SET withdrawn_at = NULL, epoch_edits = 1, version = version + 1 WHERE id = %s", [self.review.pk]), 1)

    def test_a_hidden_review_keeps_its_content_and_the_authors_state(self):
        self.hide()
        for assignment, text in {
            "rating = 1, edited_at = now(), epoch_edits = 1": "hidden review keeps",
            "body = 'Changed'": "hidden review keeps",
            "withdrawn_at = now()": "hidden review keeps",
            "epoch_edits = 1": "hidden review keeps",
            "edited_at = now()": "hidden review keeps",
        }.items():
            with self.subTest(assignment):
                self.update(assignment + ", version = version + 1", text=text)

    def test_restoring_cannot_clear_a_voluntary_withdrawal_and_restoring_alone_works(self):
        self.sql("UPDATE reviews_review SET withdrawn_at = now(), version = version + 1 WHERE id = %s", [self.review.pk])
        self.hide()
        self.update("hidden_at = NULL, hidden_by_id = NULL, hidden_reason = '', withdrawn_at = NULL, epoch_edits = 1, version = version + 1", text="hidden review keeps")
        self.assertEqual(
            self.sql("UPDATE reviews_review SET hidden_at = NULL, hidden_by_id = NULL, hidden_reason = '', version = version + 1 WHERE id = %s", [self.review.pk]), 1
        )
        row = Review.objects.get(pk=self.review.pk)
        self.assertIsNotNone(row.withdrawn_at)  # still withdrawn
        self.assertIsNone(row.hidden_at)

    def test_hide_fields_must_agree_on_update(self):
        self.update("hidden_at = now(), version = version + 1")
        self.update("hidden_reason = 'x', version = version + 1")
        self.hide()
        self.update("hidden_reason = '', version = version + 1")  # still hidden, no reason

    def test_a_review_cannot_be_deleted(self):
        self.refused("DELETE FROM reviews_review WHERE id = %s", [self.review.pk], "never deleted")
        self.hide()
        self.refused("DELETE FROM reviews_review WHERE id = %s", [self.review.pk], "never deleted")
        self.assertTrue(Review.objects.filter(pk=self.review.pk).exists())


class RenewalTests(DbCase):
    """The epoch moves only to a later delivery of this Customer's purchase of this product, with its first edit."""

    def setUp(self):
        super().setUp()
        self.t1 = self.t0 + timedelta(days=3)
        self.order_b = self.deliver(self.me, when=self.t1)
        self.line_b = self.line(self.order_b)

    def renew(self, start=None, source=None, edits=1, extra="", params=(), rating=5, later=1):
        start = start or self.t1
        source = source or self.line_b.pk
        return (
            "rating = %s, edited_at = %s, epoch_start = %s, epoch_source_id = %s, epoch_edits = %s, version = version + 1" + extra,
            [rating, start + timedelta(hours=later), start, source, edits, *params],
        )

    def test_a_later_delivery_opens_a_new_window_with_its_first_edit_in_one_update(self):
        assignments, params = self.renew()
        self.assertEqual(self.sql(f"UPDATE reviews_review SET {assignments} WHERE id = %s", [*params, self.review.pk]), 1)
        row = Review.objects.get(pk=self.review.pk)
        self.assertEqual((row.epoch_start, row.epoch_source_id, row.epoch_edits), (self.t1, self.line_b.pk, 1))

    def test_a_renewed_window_starts_with_exactly_one_edit(self):
        for edits in (0, 2):
            with self.subTest(edits=edits):
                assignments, params = self.renew(edits=edits)
                self.update(assignments, params, text="starts with one edit")

    def test_a_forged_start_or_source_is_refused(self):
        other = self.customer()
        foreign = self.line(self.deliver(other, when=self.t1))
        elsewhere = self.line(self.deliver(self.me, product=self.make_product(), when=self.t1))
        undelivered = self.line(self.order(self.me))
        cases = {
            "a forged timestamp": self.renew(start=self.t1 + timedelta(seconds=1)),
            "another Customer's purchase": self.renew(source=foreign.pk),
            "another product's purchase": self.renew(source=elsewhere.pk),
            "a purchase not delivered": self.renew(source=undelivered.pk),
            "no source": ("rating = 5, edited_at = now(), epoch_start = %s, epoch_edits = 1, version = version + 1", [self.t1]),
        }
        for label, (assignments, params) in cases.items():
            with self.subTest(label):
                self.update(assignments, params)

    def test_the_window_never_moves_back_and_an_event_cannot_reset_it_twice(self):
        assignments, params = self.renew()
        self.sql(f"UPDATE reviews_review SET {assignments} WHERE id = %s", [*params, self.review.pk])
        # the same delivery again, a reset with an older event (the anchor's own), and a backwards move
        again, params = self.renew(rating=2, later=2)
        self.update(again, params, text="exactly one edit")  # same start: it is one more edit, not a reset to one
        older = self.line(self.order_a)
        assignments, params = self.renew(start=self.t0, source=older.pk, rating=3, later=3)
        self.update(assignments, params)
        self.update("epoch_start = created_at, rating = 5, edited_at = now() + interval '2 hours', epoch_edits = 1, epoch_source_id = NULL, version = version + 1")

    def test_unauthorised_decreases_and_source_swaps_are_refused(self):
        assignments, params = self.renew()
        self.sql(f"UPDATE reviews_review SET {assignments} WHERE id = %s", [*params, self.review.pk])
        self.update("rating = 1, edited_at = now() + interval '2 hours', epoch_edits = 0, version = version + 1", text="exactly one edit")
        self.update("rating = 1, edited_at = now() + interval '2 hours', epoch_edits = 2, epoch_source_id = %s, version = version + 1", [self.line(self.order_a).pk], text="exactly one edit")


class DeliveredTerminalTests(DbCase):
    def test_a_delivered_order_cannot_leave_delivered_even_with_its_stock_state(self):
        order = self.order_a
        for assignments, text in {
            "status = 'cancelled'": "stays delivered",
            "status = 'cancelled', stock_state = 'released', payment_status = 'voided'": "stays delivered",
            "status = 'cancelled', stock_state = 'lost', payment_status = 'voided'": "stays delivered",
            "status = 'pending', stock_state = 'held'": "stays delivered",
        }.items():
            with self.subTest(assignments):
                self.refused(f"UPDATE orders_order SET {assignments} WHERE id = %s", [order.pk], text)
        self.assertEqual(Order.objects.get(pk=order.pk).status, "delivered")

    def test_other_updates_stay_possible(self):
        order = self.order_a
        self.assertEqual(self.sql("UPDATE orders_order SET updated_at = now() WHERE id = %s", [order.pk]), 1)
        self.assertEqual(self.sql("UPDATE orders_order SET status = 'delivered' WHERE id = %s", [order.pk]), 1)  # a no-op status
        pending = self.order(self.customer())
        self.assertEqual(self.sql("UPDATE orders_order SET status = 'cancelled', stock_state = 'released', payment_status = 'voided' WHERE id = %s", [pending.pk]), 1)
        self.assertEqual(Order.objects.get(pk=pending.pk).status, "cancelled")
        self.assertTrue(OrderEvent.objects.filter(order=order, to_status="delivered").exists())

    def test_the_older_order_and_stock_rules_still_refuse_on_their_own(self):
        """`LostStockTests` can no longer reach these for a delivered order (the guard answers first), so the
        guard is switched off for this transaction only (DDL is transactional and the test rolls back)."""
        order = self.order_a
        self.sql("SET CONSTRAINTS ALL IMMEDIATE")  # the set-up's deferred checks run now: ALTER TABLE refuses pending trigger events
        self.sql("ALTER TABLE orders_order DISABLE TRIGGER orders_order_delivered_terminal")
        self.refused(
            "UPDATE orders_order SET status = 'cancelled', stock_state = 'lost', payment_status = 'voided' WHERE id = %s", [order.pk],
            "lost stock and a written-off delivery attempt go together",
        )
        self.refused("UPDATE orders_order SET status = 'cancelled', payment_status = 'voided' WHERE id = %s", [order.pk], "order_status_matches_stock")
