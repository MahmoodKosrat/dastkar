"""Simultaneous requests on separate PostgreSQL connections: limits hold, one change wins, and the
lock order is compatible with the services that already change the same rows."""

import threading
import time
from datetime import timedelta

from django.db import connection, transaction
from django.test import TransactionTestCase

from accounts import services as accounts
from accounts.models import AuditLog, User
from accounts.test_rbac import account
from artisans import services as artisan_services
from artisans import test_products as tp  # a module import, so its tests are not collected again
from artisans.models import BusinessProfile
from artisans.tests import picture, upload
from catalog import services as catalog
from catalog.models import Category, Subcategory

from orders.models import Order

from . import images, services
from .models import CustomRequest, Quote, RequestImage
from .tests import QUOTE


class RaceCase(TransactionTestCase):
    def setUp(self):
        tp.ProductConcurrencyTests.setUp(self)
        BusinessProfile.objects.filter(pk=self.profile.pk).update(accepts_custom_orders=True)
        self.shop = BusinessProfile.objects.get(pk=self.profile.pk)

    run_threads = tp.ProductConcurrencyTests.run_threads

    def data(self, **fields):
        return {"shop": self.shop.pk, "subcategory": self.sub.pk, "title": "Bowl", "description": "Blue", "quantity": 2, **fields}

    def draft(self, user):
        return services.create_draft(user, self.data())

    def submitted(self, user):
        return services.submit(user, self.draft(user).pk)

    def quoted(self, user):
        request = self.submitted(user)
        return request, services.offer_quote(self.user, request.pk, QUOTE, 0)

    def failures(self, results):
        return [r for r in results if isinstance(r, Exception)]

    def assertConsistent(self):
        """No request is quoted without exactly one quotation on offer, and no other one has one."""
        for request in CustomRequest.objects.all():
            offered = Quote.objects.filter(request=request, status="offered").count()
            self.assertEqual(offered, 1 if request.status == "quoted" else 0, (request.pk, request.status))


class LimitTests(RaceCase):
    def test_simultaneous_drafts_respect_the_draft_limit(self):
        me = account("customer")
        results = self.run_threads(*[lambda: self.draft(me) for _ in range(6)])
        self.assertEqual(CustomRequest.objects.filter(customer=me).count(), 3, results)
        self.assertEqual(len(self.failures(results)), 3)
        self.assertTrue(all("draft_limit" in str(e.get_codes()) for e in self.failures(results)))

    def test_simultaneous_submissions_respect_the_limit_for_one_shop(self):
        me = account("customer")
        drafts = [self.draft(me) for _ in range(3)]
        results = self.run_threads(*[lambda d=d: services.submit(me, d.pk) for d in drafts])
        self.assertEqual(CustomRequest.objects.filter(customer=me, status="submitted").count(), 2, results)
        self.assertTrue(all("shop_request_limit" in str(e.get_codes()) for e in self.failures(results)))

    def test_simultaneous_submissions_respect_the_total_limit(self):
        me = account("customer")
        drafts = [self.draft(me) for _ in range(3)]
        from unittest import mock

        with mock.patch.object(services, "MAX_OPEN", 1), mock.patch.object(services, "MAX_OPEN_PER_SHOP", 5):
            results = self.run_threads(*[lambda d=d: services.submit(me, d.pk) for d in drafts])
        self.assertEqual(CustomRequest.objects.filter(customer=me, status="submitted").count(), 1, results)

    def test_simultaneous_pictures_respect_the_picture_limit(self):
        me = account("customer")
        draft = self.draft(me)
        results = self.run_threads(*[lambda: images.add_image(me, draft.pk, upload(picture())) for _ in range(8)])
        self.assertEqual(RequestImage.objects.filter(request=draft).count(), 5, results)
        self.assertEqual(sorted(RequestImage.objects.filter(request=draft).values_list("position", flat=True)), [0, 1, 2, 3, 4])
        self.assertEqual(len(self.failures(results)), 3)


class TransitionTests(RaceCase):
    def test_a_double_tap_makes_one_quotation(self):
        request = self.submitted(account("customer"))
        results = self.run_threads(*[lambda: services.offer_quote(self.user, request.pk, QUOTE, 0) for _ in range(4)])
        self.assertEqual(Quote.objects.filter(request=request).count(), 1, results)
        self.assertTrue(all("quote_changed" in str(e.get_codes()) for e in self.failures(results)))
        self.assertConsistent()

    def test_the_customer_declining_and_the_artisan_withdrawing_make_one_outcome(self):
        me = account("customer")
        request, quote = self.quoted(me)
        results = self.run_threads(
            lambda: services.decline_quote(me, request.pk, quote.pk), lambda: services.withdraw_quote(self.user, request.pk, quote.pk)
        )
        self.assertEqual(len(self.failures(results)), 1, results)
        self.assertEqual(CustomRequest.objects.get(pk=request.pk).status, "submitted")
        self.assertIn(Quote.objects.get(pk=quote.pk).status, ("declined", "withdrawn"))
        self.assertConsistent()

    def test_a_new_version_against_withdrawing_the_one_on_offer(self):
        for _ in range(3):
            request, quote = self.quoted(account("customer"))
            results = self.run_threads(
                lambda: services.offer_quote(self.user, request.pk, QUOTE, 1), lambda: services.withdraw_quote(self.user, request.pk, quote.pk)
            )
            self.assertConsistent()
            versions = Quote.objects.filter(request=request).count()
            # either the revision superseded it (and the withdrawal then refused), or it was withdrawn first
            # and the revision, still allowed, made version 2 on offer
            self.assertEqual(versions, 2, results)
            self.assertEqual(Quote.objects.get(pk=quote.pk).status in ("superseded", "withdrawn"), True)

    def test_simultaneous_declines_tell_the_customer_once(self):
        from artisans.models import Notification

        request = self.submitted(account("customer"))
        self.run_threads(*[lambda: services.decline_request(self.user, request.pk, "no") for _ in range(4)])
        self.assertEqual(Notification.objects.filter(kind="custom_declined").count(), 1)

    def test_withdrawing_the_request_against_a_new_quotation(self):
        for _ in range(3):
            me = account("customer")
            request = self.submitted(me)
            self.run_threads(lambda: services.withdraw(me, request.pk), lambda: services.offer_quote(self.user, request.pk, QUOTE, 0))
            self.assertConsistent()
            self.assertFalse(Quote.objects.filter(request__status="withdrawn", status="offered").exists())

    def test_expiry_by_many_callers_happens_once(self):
        request, quote = self.quoted(account("customer"))
        late = request.expires_at + timedelta(seconds=1)
        results = self.run_threads(*[lambda: services.expire_overdue(now=late) for _ in range(4)])
        self.assertEqual(sum(results), 1, results)
        self.assertEqual(request.events.filter(to_status="expired", subject="request").count(), 1)
        self.assertConsistent()

    def test_an_expiry_against_a_new_quotation(self):
        me = account("customer")
        request, quote = self.quoted(me)
        late = quote.valid_until + timedelta(seconds=1)
        self.run_threads(lambda: services.expire_overdue(now=late), lambda: services.withdraw(me, request.pk))
        self.assertConsistent()


PICKUP = {"fulfillment": "pickup", "address": None, "payment_method": "cod", "unit_price_iqd": 25000, "quantity": 2,
          "delivery_fee_iqd": 0, "total_iqd": 50000}  # fmt: skip


class ConversionRaceTests(RaceCase):
    """Accepting a quotation against everything that can change it at the same moment."""

    def setUp(self):
        super().setUp()
        BusinessProfile.objects.filter(pk=self.shop.pk).update(offers_pickup=True, pickup_instructions="Ring")

    def accept(self, user, request, quote, **changes):
        return lambda: services.accept_quote(user, request.pk, quote.pk, {**PICKUP, **changes})

    def assertOneOutcome(self, request, results, codes):
        """Either the order was made (and the other change refused or harmless) or the other change won."""
        self.assertConsistent()
        request = CustomRequest.objects.get(pk=request.pk)
        made = Order.objects.filter(idempotency_key__startswith="custom:", customer=request.customer)
        self.assertEqual(made.count(), 1 if request.status == "ordered" else 0, results)
        self.assertLessEqual(len(self.failures(results)), 1, results)
        for failure in self.failures(results):
            self.assertTrue(any(code in str(failure.get_codes()) for code in codes), failure.get_codes())

    def test_a_double_tap_makes_one_order(self):
        me = account("customer")
        request, quote = self.quoted(me)
        results = self.run_threads(*[self.accept(me, request, quote) for _ in range(4)])
        self.assertEqual(sorted(created for _, created in results), [False, False, False, True], results)
        self.assertEqual(len({order.pk for order, _ in results}), 1)
        self.assertEqual(Order.objects.count(), 1)

    def test_two_devices_with_different_choices_make_one_order(self):
        me = account("customer")
        request, quote = self.quoted(me)
        results = self.run_threads(self.accept(me, request, quote), self.accept(me, request, quote, payment_method="simulated"))
        self.assertEqual(Order.objects.count(), 1, results)
        self.assertTrue(all("idempotency_conflict" in str(e.get_codes()) for e in self.failures(results)), results)

    def test_against_everything_that_changes_the_quotation(self):
        for name, other, codes in (
            ("revision", lambda r, q, me: services.offer_quote(self.user, r.pk, QUOTE, 1), ["quote_changed", "request_ordered"]),
            ("withdrawal", lambda r, q, me: services.withdraw_quote(self.user, r.pk, q.pk), ["quote_withdrawn", "request_ordered"]),
            ("customer", lambda r, q, me: services.withdraw(me, r.pk), ["request_withdrawn", "request_ordered"]),
            ("decline", lambda r, q, me: services.decline_request(self.user, r.pk, "No"), ["request_declined", "request_ordered"]),
            ("expiry", lambda r, q, me: services.expire_overdue(now=r.expires_at + timedelta(seconds=1)), ["request_expired"]),
        ):  # fmt: skip
            for _ in range(2):
                me = account("customer")
                request, quote = self.quoted(me)
                results = self.run_threads(self.accept(me, request, quote), lambda: other(request, quote, me))
                self.assertOneOutcome(request, results, codes)

    def test_against_a_restriction_or_a_suspension(self):
        boss = User.objects.get(pk=self.boss.pk)
        for writer, code in (
            (lambda: artisan_services.set_restriction(boss, self.shop.pk, "x"), "selling_restricted"),
            (lambda: accounts.change_account(boss, self.user.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "suspended"}), "inactive_account"),
        ):  # fmt: skip
            me = account("customer")
            request, quote = self.quoted(me)
            results = self.run_threads(self.accept(me, request, quote), writer)
            self.assertOneOutcome(request, results, [code])
            BusinessProfile.objects.filter(pk=self.shop.pk).update(restricted_at=None, restriction_reason="")
            User.objects.filter(pk=self.user.pk).update(is_active=True, suspended_at=None)

    def test_ordinary_checkout_and_acceptance_share_the_cap(self):
        from unittest import mock

        from django.utils import timezone

        from artisans.models import Product, ProductImage
        from orders import checkout
        from orders import services as cart

        product = Product.objects.create(
            profile=self.shop, subcategory=self.sub, title="T", description="D", price_iqd=100, stock_quantity=5,
            status="published", published_at=timezone.now(),
        )  # fmt: skip
        ProductImage.objects.create(product=product, image="x.jpg", is_cover=True)
        body = {"fulfillment": "pickup", "address": None, "payment_method": "cod", "delivery_fee_iqd": 0, "total_iqd": 100,
                "items": [{"product": product.pk, "quantity": 1, "unit_price_iqd": 100}]}  # fmt: skip
        for _ in range(3):
            me = account("customer")
            request, quote = self.quoted(me)
            cart.add_item(me, product.pk, 1)
            with mock.patch.object(checkout, "MAX_ACTIVE", 1):
                results = self.run_threads(self.accept(me, request, quote), lambda: checkout.place(me, "key-0000000000000001", body))
            self.assertEqual(Order.objects.filter(customer=me).count(), 1, results)
            self.assertEqual([str(f.get_codes()) for f in self.failures(results)], ["order_limit"])


class ConversionMigrationTests(RaceCase):
    def test_reversing_the_conversion_migrations_keeps_every_order(self):
        """orders 0005 and customorders 0002 set aside the custom lines and the quotation links, and bring them back."""
        from django.db.migrations.executor import MigrationExecutor
        from django.utils import timezone

        from artisans.models import Product, ProductImage
        from orders import checkout
        from orders import services as cart
        from orders.models import OrderItem

        BusinessProfile.objects.filter(pk=self.shop.pk).update(offers_pickup=True, pickup_instructions="Ring")
        product = Product.objects.create(
            profile=self.shop, subcategory=self.sub, title="T", description="D", price_iqd=100, stock_quantity=5,
            status="published", published_at=timezone.now(),
        )  # fmt: skip
        ProductImage.objects.create(product=product, image="x.jpg", is_cover=True)
        me = account("customer")
        cart.add_item(me, product.pk, 1)
        checkout.place(me, "key-0000000000000001", {
            "fulfillment": "pickup", "address": None, "payment_method": "cod", "delivery_fee_iqd": 0, "total_iqd": 100,
            "items": [{"product": product.pk, "quantity": 1, "unit_price_iqd": 100}],
        })  # fmt: skip
        request, quote = self.quoted(me)
        services.accept_quote(me, request.pk, quote.pk, PICKUP)
        items = list(OrderItem.objects.order_by("id").values())
        quotes = list(Quote.objects.order_by("id").values())
        orders = list(Order.objects.order_by("id").values("id", "status", "total_iqd"))

        def migrate(*target):
            executor = MigrationExecutor(connection)
            executor.migrate(list(target) or executor.loader.graph.leaf_nodes())

        self.addCleanup(migrate)
        for _ in range(2):
            migrate(("orders", "0004_keep_history_on_reversal"))
            with connection.cursor() as cursor:
                cursor.execute("SELECT product_id FROM orders_orderitem ORDER BY id")
                self.assertEqual(cursor.fetchall(), [(product.pk,)])  # the ordinary line is untouched
                cursor.execute("SELECT count(*) FROM orders_kept_custom_item")
                self.assertEqual(cursor.fetchone(), (1,))
                cursor.execute("SELECT quote_id, order_id FROM customorders_kept_quote_order")
                self.assertEqual(cursor.fetchall(), [(quote.pk, quotes[0]["order_id"])])
                cursor.execute("SELECT id, status, total_iqd FROM orders_order ORDER BY id")
                self.assertEqual(cursor.fetchall(), [tuple(o.values()) for o in orders])  # no order is lost
            migrate()
            self.assertEqual(list(OrderItem.objects.order_by("id").values()), items)
            self.assertEqual(list(Quote.objects.order_by("id").values()), quotes)
            with connection.cursor() as cursor:
                cursor.execute("SELECT to_regclass('orders_kept_custom_item'), to_regclass('customorders_kept_quote_order')")
                self.assertEqual(cursor.fetchone(), (None, None))
        with self.assertRaisesRegex(Exception, "closed quotation"):  # the guard is on again
            Quote.objects.filter(pk=quote.pk).update(order=None)


class LockOrderTests(RaceCase):
    """A submission is held open; every writer of a row it read must wait for it, then finish.
    A deadlock would end in a timeout or an error, not in two finished transactions."""

    def hold(self, first, second):
        held, release, results = threading.Event(), threading.Event(), {}

        def holder():
            try:
                with transaction.atomic():
                    results["first"] = first()
                    held.set()
                    release.wait(30)
            except Exception as e:  # noqa: BLE001
                results["first"] = e
            finally:
                held.set()
                connection.close()

        def waiter():
            try:
                results["second"] = second()
            except Exception as e:  # noqa: BLE001
                results["second"] = e
            finally:
                connection.close()

        a, b = threading.Thread(target=holder), threading.Thread(target=waiter)
        a.start()
        self.assertTrue(held.wait(30))
        b.start()
        blocked = False
        for _ in range(200):
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'")
                blocked = cursor.fetchone()[0] > 0
            if blocked or not b.is_alive():
                break
            time.sleep(0.05)
        release.set()
        a.join(30)
        b.join(30)
        self.assertFalse(a.is_alive() or b.is_alive(), "a deadlock")
        self.assertTrue(blocked, f"the writer did not wait: {results}")
        return results["first"], results["second"]

    def writers(self):
        boss, action = User.objects.get(pk=self.boss.pk), AuditLog.Action.ACCOUNT_UPDATED
        return {
            "category": lambda: catalog.update(boss, Category, self.sub.category_id, {"is_active": False}),
            "subcategory": lambda: catalog.update(boss, Subcategory, self.sub.pk, {"is_active": False}),
            "archive": lambda: catalog.set_archived(boss, Subcategory, self.sub.pk, True),
            "artisan": lambda: accounts.change_account(boss, self.user.pk, action, {"status": "suspended"}),
            "role": lambda: accounts.change_account(boss, self.user.pk, action, {"is_artisan": False}),
            "restriction": lambda: artisan_services.set_restriction(boss, self.shop.pk, "x"),
        }

    def test_a_submission_makes_every_rule_writer_wait(self):
        for name, writer in self.writers().items():
            me = account("customer")
            draft = self.draft(me)
            first, second = self.hold(lambda: services.submit(me, draft.pk), writer)
            self.assertEqual(first.status, "submitted", (name, first))  # the submission saw the rules it locked
            self.assertNotIsInstance(second, Exception, (name, second))
            self.tearDownRules()

    def tearDownRules(self):
        Category.objects.filter(pk=self.sub.category_id).update(is_active=True)
        Subcategory.objects.filter(pk=self.sub.pk).update(is_active=True, archived_at=None)
        User.objects.filter(pk=self.user.pk).update(is_active=True, is_artisan=True, suspended_at=None)
        BusinessProfile.objects.filter(pk=self.shop.pk).update(restricted_at=None, restriction_reason="")
        for request in list(CustomRequest.objects.filter(status="submitted")):
            services.withdraw(request.customer, request.pk)

    def test_a_quotation_makes_every_rule_writer_wait(self):
        for name, writer in self.writers().items():
            request = self.submitted(account("customer"))
            first, second = self.hold(lambda: services.offer_quote(self.user, request.pk, QUOTE, 0), writer)
            self.assertEqual(first.status, "offered", (name, first))
            self.assertNotIsInstance(second, Exception, (name, second))
            self.tearDownRules()

    def test_an_acceptance_makes_every_rule_writer_wait(self):
        BusinessProfile.objects.filter(pk=self.shop.pk).update(offers_pickup=True, pickup_instructions="Ring")
        for name, writer in self.writers().items():
            me = account("customer")
            request, quote = self.quoted(me)
            first, second = self.hold(lambda: services.accept_quote(me, request.pk, quote.pk, PICKUP)[0], writer)
            self.assertEqual(first.status, "confirmed", (name, first))
            self.assertNotIsInstance(second, Exception, (name, second))
            self.tearDownRules()

    def test_a_writer_first_stops_a_later_submission(self):
        boss = User.objects.get(pk=self.boss.pk)
        me = account("customer")
        draft = self.draft(me)
        artisan_services.set_restriction(boss, self.shop.pk, "x")
        with self.assertRaises(Exception) as caught:
            services.submit(me, draft.pk)
        self.assertIn("selling_restricted", str(caught.exception.get_codes()))
        self.assertEqual(CustomRequest.objects.get(pk=draft.pk).status, "draft")


class PaymentRaceTests(RaceCase):
    """Deterministic: `hold` keeps the first transaction open until the second is seen waiting on a lock."""

    hold = LockOrderTests.hold

    def setUp(self):
        super().setUp()
        BusinessProfile.objects.filter(pk=self.shop.pk).update(offers_pickup=True, pickup_instructions="Ring")

    def unpaid(self):
        """A simulated custom order, pending and unpaid, and its Customer."""
        me = account("customer")
        request, quote = self.quoted(me)
        order, _ = services.accept_quote(me, request.pk, quote.pk, {**PICKUP, "payment_method": "simulated"})
        return me, order

    def state(self, order):
        from orders.models import OrderEvent

        o = Order.objects.get(pk=order.pk)
        return o.status, o.payment_status, OrderEvent.objects.filter(order=o).count()

    def writers(self):
        boss, action = User.objects.get(pk=self.boss.pk), AuditLog.Action.ACCOUNT_UPDATED
        return {
            "selling_restricted": lambda: artisan_services.set_restriction(boss, self.shop.pk, "x"),
            "inactive_account": lambda: accounts.change_account(boss, self.user.pk, action, {"status": "suspended"}),
            "not_artisan": lambda: accounts.change_account(boss, self.user.pk, action, {"is_artisan": False}),
        }

    def restore(self):
        BusinessProfile.objects.filter(pk=self.shop.pk).update(restricted_at=None, restriction_reason="")
        User.objects.filter(pk=self.user.pk).update(is_active=True, is_artisan=True, suspended_at=None)

    def test_a_payment_first_confirms_and_the_writer_waits(self):
        from orders import checkout

        for name, writer in self.writers().items():
            me, order = self.unpaid()
            paid, written = self.hold(lambda: checkout.pay(me, order.pk, "success"), writer)
            self.assertNotIsInstance(written, Exception, (name, written))
            self.assertEqual(self.state(order), ("confirmed", "paid", 3), name)  # placed, paid, confirmed together
            self.restore()

    def test_a_writer_first_makes_the_payment_wait_then_refuses_it(self):
        from orders import checkout

        for name, writer in self.writers().items():
            me, order = self.unpaid()
            _, refused = self.hold(writer, lambda: checkout.pay(me, order.pk, "success"))
            self.assertIn(name, str(getattr(refused, "get_codes", lambda: refused)()), name)
            self.assertEqual(self.state(order), ("pending", "unpaid", 1), name)  # never newly paid, still pending
            self.restore()
            self.assertEqual(checkout.pay(me, order.pk, "success").status, "confirmed")  # a later retry may pay

    def test_payment_against_the_shops_rejection(self):
        from orders import checkout, fulfillment

        me, order = self.unpaid()
        paid, rejected = self.hold(lambda: checkout.pay(me, order.pk, "success"), lambda: fulfillment.act(self.user, order.pk, "reject", "No"))
        self.assertIn("invalid_transition", str(rejected.get_codes()))
        self.assertEqual(self.state(order)[:2], ("confirmed", "paid"))
        me, order = self.unpaid()
        _, refused = self.hold(lambda: fulfillment.act(self.user, order.pk, "reject", "No"), lambda: checkout.pay(me, order.pk, "success"))
        self.assertIn("invalid_transition", str(refused.get_codes()))
        self.assertEqual(self.state(order)[:2], ("rejected", "voided"))


class BoundaryTests(RaceCase):
    """The clock is set exactly at a deadline, and a microsecond before it, for both racing callers."""

    def setUp(self):
        super().setUp()
        BusinessProfile.objects.filter(pk=self.shop.pk).update(offers_pickup=True, pickup_instructions="Ring")

    def at(self, moment):
        from unittest import mock

        return mock.patch("django.utils.timezone.now", return_value=moment)

    def test_payment_at_its_deadline(self):
        from orders import checkout

        for shift, outcome in ((timedelta(microseconds=-1), ("confirmed", "paid")), (timedelta(0), ("cancelled", "voided"))):
            me = account("customer")
            request, quote = self.quoted(me)
            order, _ = services.accept_quote(me, request.pk, quote.pk, {**PICKUP, "payment_method": "simulated"})
            due = checkout.deadline(Order.objects.get(pk=order.pk))
            with self.at(due + shift):
                results = self.run_threads(lambda: checkout.pay(me, order.pk, "success"), lambda: checkout.expire_overdue())
            o = Order.objects.get(pk=order.pk)
            self.assertEqual((o.status, o.payment_status), outcome, results)
            if shift:
                self.assertIn(0, results)  # nothing was due
                self.assertFalse(self.failures(results), results)
            else:
                self.assertEqual([str(f.get_codes()) for f in self.failures(results)], ["order_expired"])

    def test_acceptance_at_the_quotations_and_the_requests_deadline(self):
        for field, code in (("valid_until", "quote_expired"), ("expires_at", "request_expired")):
            for shift in (timedelta(microseconds=-1), timedelta(0)):
                me = account("customer")
                request = self.submitted(me)
                # the request's own deadline: a quotation valid as long as the request (clamped); else 3 days
                quote = services.offer_quote(self.user, request.pk, {**QUOTE, "valid_days": 14 if field == "expires_at" else 3}, 0)
                deadline = getattr(quote if field == "valid_until" else CustomRequest.objects.get(pk=request.pk), field)
                with self.at(deadline + shift):
                    results = self.run_threads(
                        lambda: services.accept_quote(me, request.pk, quote.pk, PICKUP), lambda: services.expire_overdue()
                    )
                made = Order.objects.filter(customer=me).count()
                if shift:
                    self.assertEqual((made, CustomRequest.objects.get(pk=request.pk).status), (1, "ordered"), results)
                else:
                    self.assertEqual(made, 0, results)
                    self.assertEqual([str(f.get_codes()) for f in self.failures(results)], [code])
                self.assertConsistent()


class PictureRaceTests(RaceCase):
    """Uploads against submission, deletion, withdrawal and the orphan sweep, on separate connections. The
    pictures go to the test's own temporary folders; nothing outside them is read or removed."""

    def stored(self):
        from pathlib import Path

        from artisans.models import private

        folder = Path(private.path(images.FOLDER))
        return sorted(f"{images.FOLDER}/{f.name}" for f in folder.iterdir()) if folder.is_dir() else []

    def rows(self):
        return sorted(RequestImage.objects.values_list("image", flat=True))

    def uploads(self, me, draft, n):
        return [lambda: images.add_image(me, draft.pk, upload(picture())) for _ in range(n)]

    def test_uploads_against_the_submission(self):
        for _ in range(3):
            me = account("customer")
            draft = self.draft(me)
            results = self.run_threads(*self.uploads(me, draft, 4), lambda: services.submit(me, draft.pk))
            request = CustomRequest.objects.get(pk=draft.pk)
            self.assertEqual(request.status, "submitted", results)
            late = [r for r in self.failures(results) if "not_a_draft" in str(getattr(r, "get_codes", lambda: r)())]
            self.assertEqual(RequestImage.objects.filter(request=request).count() + len(late), 4, results)
        self.assertEqual(self.stored(), self.rows())  # every file has its row; a refused upload stored nothing

    def test_uploads_against_deleting_the_draft(self):
        for _ in range(3):
            me = account("customer")
            draft = self.draft(me)
            self.run_threads(*self.uploads(me, draft, 4), lambda: services.delete_draft(me, draft.pk))
            self.assertFalse(CustomRequest.objects.filter(pk=draft.pk).exists())
        self.assertEqual((self.stored(), self.rows()), ([], []))  # files removed after the deleting commit, none left behind

    def test_uploads_against_the_withdrawal_of_a_submitted_request(self):
        me = account("customer")
        request = self.submitted(me)
        results = self.run_threads(*self.uploads(me, request, 3), lambda: services.withdraw(me, request.pk))
        self.assertEqual(CustomRequest.objects.get(pk=request.pk).status, "withdrawn")
        self.assertEqual(len(self.failures(results)), 3, results)  # pictures of a submitted request are final
        self.assertEqual((self.stored(), self.rows()), ([], []))

    def test_eight_uploads_at_once_keep_five(self):
        me = account("customer")
        draft = self.draft(me)
        self.run_threads(*self.uploads(me, draft, 8))
        self.assertEqual(RequestImage.objects.filter(request=draft).count(), 5)
        self.assertEqual(self.stored(), self.rows())

    def test_the_orphan_sweep_against_uploads_removes_only_orphans(self):
        import os
        import time
        from pathlib import Path

        from artisans.models import private

        images.pair_media()  # the test's own temporary folder, paired with the test database
        folder = Path(private.path(images.FOLDER))
        folder.mkdir(parents=True, exist_ok=True)
        orphan = folder / "left-behind.jpg"
        orphan.write_bytes(b"x")
        old = time.time() - 2 * 3600
        os.utime(orphan, (old, old))
        me = account("customer")
        draft = self.draft(me)
        results = self.run_threads(*self.uploads(me, draft, 4), lambda: images.sweep_orphans(delete=True), lambda: images.sweep_orphans(delete=True))
        self.assertEqual(RequestImage.objects.filter(request=draft).count(), 4, results)
        self.assertEqual(self.stored(), self.rows())  # every uploaded picture kept its file; the old orphan is gone
        self.assertFalse(orphan.exists())

    def test_a_deletion_refused_without_pairing_or_against_another_database(self):
        from pathlib import Path

        from artisans.models import private

        with self.assertRaises(images.Unpaired):
            images.sweep_orphans(delete=True)  # never paired
        marker = Path(private.path(images.MARKER))
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("1:dastkar", encoding="utf-8")  # a folder that belongs to another database
        with self.assertRaises(images.Unpaired):
            images.sweep_orphans(delete=True)
        with self.assertRaises(images.Unpaired):
            images.pair_media()  # and a marker is never overwritten
