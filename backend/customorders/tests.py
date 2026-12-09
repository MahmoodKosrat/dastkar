"""Shared helpers, and the database's own rules (triggers and constraints), tested with raw writes
that bypass the services on purpose."""

from datetime import timedelta
from django.db import IntegrityError, connection, transaction
from django.utils import timezone
from rest_framework.exceptions import APIException

from accounts.test_rbac import account
from artisans.models import BusinessProfile
from artisans.test_products import ProductCase
from orders.models import MAX_QUANTITY, OrderItem

from . import services
from .models import MAX_BUDGET_IQD, MAX_UNIT_PRICE_IQD, CustomEvent, CustomRequest, Quote, RequestImage

QUOTE = {"unit_price_iqd": 25000, "completion_days": 10, "terms": "Half the paint is mine."}


class CustomCase(ProductCase):
    """An approved Artisan (pottery and candles) whose shop takes custom requests, and a Customer."""

    def setUp(self):
        super().setUp()
        self.shop = self.profile()
        BusinessProfile.objects.filter(pk=self.shop.pk).update(accepts_custom_orders=True)
        self.shop.refresh_from_db()
        self.me = account("customer")

    def data(self, **fields):
        return {"shop": self.shop.pk, "subcategory": self.pottery.pk, "title": "A named bowl", "description": "Blue, with my name.",
                "quantity": 2, **fields}  # fmt: skip

    def mkdraft(self, user=None, **fields):
        return services.create_draft(user or self.me, self.data(**fields))

    def mksubmitted(self, user=None, **fields):
        user = user or self.me
        return services.submit(user, self.mkdraft(user, **fields).pk)

    def mkquoted(self, user=None, **fields):
        request = self.mksubmitted(user, **fields)
        return request, services.offer_quote(self.artisan, request.pk, QUOTE, 0)

    def expect(self, code, call, *args, **kwargs):
        with self.assertRaises(APIException) as caught:
            call(*args, **kwargs)
        self.assertIn(code, str(caught.exception.get_codes()))

    def fresh(self, obj):
        return type(obj).objects.get(pk=obj.pk)


def immediate():
    """Runs the deferred rules now, inside the open transaction."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")


class DatabaseRulesTests(CustomCase):
    def raw(self, why, call):
        """The change must be refused by the database, for this reason, not by a service."""
        with self.assertRaisesRegex(IntegrityError, why), transaction.atomic():
            call()
            immediate()

    def test_a_request_starts_as_a_draft_and_a_submitted_one_is_frozen(self):
        base = dict(customer=self.me, shop=self.shop, subcategory=self.pottery, title="T", description="D", quantity=1)
        self.raw("starts as a draft", lambda: CustomRequest.objects.create(status="submitted", submitted_at=timezone.now(), **base))
        request = self.mksubmitted()
        for change in ({"title": "Other"}, {"description": "x"}, {"quantity": 3}, {"budget_iqd": 5}, {"instructions": "y"}, {"expires_at": timezone.now()}):
            self.raw("frozen", lambda change=change: CustomRequest.objects.filter(pk=request.pk).update(**change))
        self.raw("frozen", lambda: CustomRequest.objects.filter(pk=request.pk).update(shop=self.shop.pk + 1000))
        self.raw("never deleted", lambda: CustomRequest.objects.filter(pk=request.pk)._raw_delete("default"))
        self.raw("owner of a custom request", lambda: CustomRequest.objects.filter(pk=request.pk).update(customer=self.boss))

    def test_only_listed_transitions_exist(self):
        draft = self.mkdraft()
        self.raw("cannot go from draft to quoted", lambda: CustomRequest.objects.filter(pk=draft.pk).update(status="quoted"))
        request = self.mksubmitted()
        self.raw("frozen|cannot go from submitted to draft", lambda: CustomRequest.objects.filter(pk=request.pk).update(status="draft", submitted_at=None, expires_at=None))
        self.raw("from submitted to ordered", lambda: CustomRequest.objects.filter(pk=request.pk).update(status="ordered", decided_at=timezone.now()))
        services.withdraw(self.me, request.pk)
        for status in ("submitted", "quoted", "declined", "expired", "ordered"):
            self.raw("closed custom request", lambda status=status: CustomRequest.objects.filter(pk=request.pk).update(status=status))
        self.raw("never deleted", lambda: CustomRequest.objects.filter(pk=request.pk)._raw_delete("default"))

    def test_a_closed_request_keeps_no_actionable_quotation(self):
        request, quote = self.mkquoted()
        # the request ends while the quotation stays on offer
        self.raw("quoted exactly|needs a quoted", lambda: CustomRequest.objects.filter(pk=request.pk).update(status="withdrawn", decided_at=timezone.now()))
        self.raw("quoted exactly", lambda: CustomRequest.objects.filter(pk=request.pk).update(status="submitted"))
        # a quoted request needs one
        other = self.mksubmitted(account("customer"))
        self.raw("quoted exactly", lambda: CustomRequest.objects.filter(pk=other.pk).update(status="quoted"))
        # a quotation closes while its request stays quoted
        self.raw("quoted exactly", lambda: Quote.objects.filter(pk=quote.pk).update(status="withdrawn", decided_at=timezone.now()))

    def test_quotation_rules(self):
        request, quote = self.mkquoted()
        for change in ({"unit_price_iqd": 1}, {"completion_days": 2}, {"terms": "x"}, {"quantity": 9}, {"valid_until": quote.valid_until - timedelta(hours=1)}, {"revision": 2}):
            self.raw("frozen", lambda change=change: Quote.objects.filter(pk=quote.pk).update(**change))
        self.raw("never deleted", lambda: Quote.objects.filter(pk=quote.pk)._raw_delete("default"))
        late = dict(request=request, revision=2, unit_price_iqd=1, quantity=2, completion_days=1, valid_until=timezone.now() + timedelta(days=1))
        self.raw("custom_quote_one_offered", lambda: Quote.objects.create(**late))  # a second one on offer
        services.withdraw_quote(self.artisan, request.pk, quote.pk)
        self.raw("numbered in order", lambda: Quote.objects.create(**{**late, "revision": 3}))
        self.raw("keeps the quantity", lambda: Quote.objects.create(**{**late, "quantity": 1}))
        self.raw("ends with its request", lambda: Quote.objects.create(**{**late, "valid_until": request.expires_at + timedelta(seconds=1)}))
        self.raw("custom_quote_validity", lambda: Quote.objects.create(**{**late, "valid_until": timezone.now() - timedelta(days=1)}))
        self.raw("offered on an open request", lambda: Quote.objects.create(**{**late, "status": "withdrawn", "decided_at": timezone.now()}))
        self.raw("closed quotation", lambda: Quote.objects.filter(pk=quote.pk).update(status="offered", decided_at=None))

    def test_amount_limits_fit_the_order_columns(self):
        request = self.mksubmitted()
        base = dict(request=request, revision=1, quantity=2, completion_days=1, valid_until=timezone.now() + timedelta(days=1))
        for price in (0, MAX_UNIT_PRICE_IQD + 1):
            self.raw("custom_quote_price_range", lambda price=price: Quote.objects.create(unit_price_iqd=price, **base))
        for days in (0, 181):
            self.raw("custom_quote_days_range", lambda days=days: Quote.objects.create(unit_price_iqd=1, **{**base, "completion_days": days}))
        # the largest agreement is a legal order line and order total (a later stage copies it)
        self.assertLessEqual(MAX_UNIT_PRICE_IQD, 2**31 - 1)  # unit_price_iqd and list_price_iqd are 32 bit
        self.assertLessEqual(MAX_UNIT_PRICE_IQD * MAX_QUANTITY, 2**63 - 1)  # line and order totals are 64 bit
        self.assertEqual(OrderItem._meta.get_field("unit_price_iqd").get_internal_type(), "PositiveIntegerField")
        self.assertEqual(OrderItem._meta.get_field("line_total_iqd").get_internal_type(), "PositiveBigIntegerField")
        self.assertEqual(CustomRequest._meta.get_field("budget_iqd").get_internal_type(), "PositiveBigIntegerField")
        draft = self.mkdraft()
        for budget in (0, MAX_BUDGET_IQD + 1):
            self.raw("custom_request_budget", lambda budget=budget: CustomRequest.objects.filter(pk=draft.pk).update(budget_iqd=budget))
        CustomRequest.objects.filter(pk=draft.pk).update(budget_iqd=MAX_BUDGET_IQD)  # accepted

    def test_pictures_are_frozen_with_the_request_and_capped(self):
        draft = self.mkdraft()
        for n in range(5):
            RequestImage.objects.create(request=draft, image=f"customorders/requests/{n}.jpg", position=n)
        self.raw("at most 5 pictures", lambda: RequestImage.objects.create(request=draft, image="customorders/requests/x.jpg", position=5))
        RequestImage.objects.filter(request=draft, position=4).delete()
        self.raw("custom_image_position_unique", lambda: RequestImage.objects.create(request=draft, image="customorders/requests/x.jpg", position=0))
        RequestImage.objects.create(request=draft, image="customorders/requests/y.jpg", position=4)
        services.submit(self.me, draft.pk)
        one = RequestImage.objects.filter(request=draft).first()
        self.raw("are kept", lambda: RequestImage.objects.filter(pk=one.pk)._raw_delete("default"))
        self.raw("frozen", lambda: RequestImage.objects.filter(pk=one.pk).update(image="customorders/requests/z.jpg"))
        self.raw("frozen", lambda: RequestImage.objects.create(request=draft, image="customorders/requests/w.jpg", position=0))
        self.assertEqual(RequestImage.objects.filter(request=draft).count(), 5)

    def test_history_is_never_edited(self):
        request, quote = self.mkquoted()
        event = CustomEvent.objects.filter(request=request).first()
        self.raw("never edited", lambda: CustomEvent.objects.filter(pk=event.pk).update(note="x"))
        self.raw("never edited", lambda: CustomEvent.objects.filter(pk=event.pk)._raw_delete("default"))
        self.raw("custom_event_quote_named", lambda: CustomEvent.objects.create(request=request, subject="quote", to_status="offered"))
        self.raw("custom_event_subject_valid", lambda: CustomEvent.objects.create(request=request, quote=quote, subject="other", to_status="offered"))


class ConversionKeyTests(CustomCase):
    def test_the_key_space_cannot_collide_with_checkout(self):
        from orders import checkout

        key = services.conversion_key(12)
        self.assertEqual(key, "custom:12")
        self.assertIsNone(checkout.KEY.fullmatch(key))  # an ordinary or abandoned key can never be one
        self.assertIsNone(checkout.KEY.fullmatch(services.conversion_key(10**9)))
        self.assertLessEqual(len(services.conversion_key(2**63)), 64)  # the order column's width
