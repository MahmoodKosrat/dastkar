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

    def test_a_writer_first_stops_a_later_submission(self):
        boss = User.objects.get(pk=self.boss.pk)
        me = account("customer")
        draft = self.draft(me)
        artisan_services.set_restriction(boss, self.shop.pk, "x")
        with self.assertRaises(Exception) as caught:
            services.submit(me, draft.pk)
        self.assertIn("selling_restricted", str(caught.exception.get_codes()))
        self.assertEqual(CustomRequest.objects.get(pk=draft.pk).status, "draft")
