"""The notification centre (Stage 10.5): who sees what, what an item holds, ordering and cursors, read state,
the unread counts against messaging's, the legacy endpoints and the query counts."""

import base64
import json
import re
from datetime import timedelta
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient
from accounts.tokens import AccessToken

from accounts import services as accounts
from accounts.models import AuditLog, User
from accounts.test_rbac import account
from artisans import products
from artisans.models import Notification
from customorders import services as custom
from artisans.notices import CONVERSATION, MESSAGE_KINDS
from messaging import services as messaging
from messaging import test_api as ma  # a module import, so its tests are not collected again
from messaging.helpers import key
from messaging.models import Conversation
from orders import checkout, fulfillment
from dastkar.testing import signed_in, unthrottled

from . import serializers
from .audience import AUDIENCES, CUSTOMER, DRIVER, SHOP, audience_q

API = "/api/notifications/"

# Every kind the producers write today. A new producer or kind must be added here, on purpose.
PRODUCED = {
    CUSTOMER: [
        "order_confirmed", "order_preparing", "order_out", "order_ready", "order_delivered", "order_rejected",
        "order_cancelled", "order_admin_cancelled", "order_expired", "order_refunded",
        "order_delivery_failed", "order_delivery_returned", "order_delivery_interrupted",
        "custom_quoted", "custom_quote_revised", "custom_quote_withdrawn", "custom_quote_expired", "custom_declined",
        "custom_expired", "message_new",
        "review_hidden", "review_restored", "report_closed",  # Stage 12.4: review moderation and report closure
    ],
    SHOP: [
        "shop_order_placed", "shop_order_paid", "shop_order_expired", "shop_order_cancelled", "shop_order_admin",
        "shop_order_driver_accepted", "shop_order_driver_declined", "shop_order_driver_released",
        "shop_order_admin_offer", "shop_order_admin_withdraw",
        "shop_order_collected", "shop_order_delivered", "shop_order_delivery_failed", "shop_order_driver_revoked",
        "shop_order_admin_return",
        "shop_custom_new", "shop_custom_quote_declined", "shop_custom_quote_expired", "shop_custom_withdrawn",
        "shop_custom_expired", "shop_message_new",
        "application_approved", "application_rejected", "application_changes_requested", "specialty_approved",
        "specialty_rejected", "selling_restricted", "selling_restored", "product_removed", "product_restored",
    ],
    DRIVER: [
        "delivery_offered", "delivery_withdrawn", "delivery_cancelled", "delivery_ready", "delivery_returned",
        "delivery_recorded", "delivery_written_off",
    ],
}  # fmt: skip
KEYS = {"id", "kind", "audience", "created_at", "activity_at", "read", "can_mark_read", "target", "number"}


class CentreCase(ma.ApiCase):
    def note(self, user, kind, **fields):
        return Notification.objects.create(user=user, kind=kind, **fields)

    def fetch(self, user, side=CUSTOMER, query=""):
        return self.api("get", f"{API}?audience={side}{query}", user)

    def rows(self, user, side=CUSTOMER, query=""):
        return self.ok(self.fetch(user, side, query))["results"]

    def kinds(self, user, side=CUSTOMER):
        return [r["kind"] for r in self.rows(user, side, "&limit=50")]

    def summary(self, user):
        return self.ok(self.api("get", API + "summary/", user))

    def read(self, user, pk, body=None):
        return self.api("post", f"{API}{pk}/read/", user, body)

    def read_all(self, user, side):
        return self.api("post", API + "read/", user, {"audience": side})

    def state(self):
        return list(Notification.objects.order_by("id").values_list("id", "read_at", "activity_at"))

    def conversation(self):
        """A conversation with one unread message on each side; returns its ref."""
        ref = self.talk()  # the Customer writes: the shop has an unread notice
        self.say(self.owner, ref, "an answer")
        return ref


class ClassificationTests(CentreCase):
    def test_every_produced_kind_belongs_to_exactly_one_audience(self):
        everything = PRODUCED[CUSTOMER] + PRODUCED[SHOP] + PRODUCED[DRIVER]
        self.assertEqual(len(everything), len(set(everything)))
        for n, kind in enumerate(everything):
            fields = {"target_type": CONVERSATION, "target_id": 1000 + n} if kind in MESSAGE_KINDS else {}
            self.note(self.me, kind, **fields)
        for side in AUDIENCES:
            found = set(Notification.objects.filter(audience_q(side)).values_list("kind", flat=True))
            self.assertEqual(found, set(PRODUCED[side]), side)

    def test_the_inventory_matches_the_producers(self):
        """Every place that writes a notice, counted: a new one makes this fail until its kinds are listed."""
        root = Path(settings.BASE_DIR)
        sites = {}
        for path in root.rglob("*.py"):
            name = path.relative_to(root).as_posix()
            if name.startswith((".venv", "e2e/", "notifications/")) or "/migrations/" in name or Path(name).name.startswith("test"):
                continue
            found = len(re.findall(r"Notification\.objects\.create\(|(?<!def )\b_notify\((?!conversation)", path.read_text(encoding="utf-8")))
            if found:
                sites[name] = found
        self.assertEqual(sites, {
            "orders/checkout.py": 1, "customorders/services.py": 1, "messaging/services.py": 1, "deliveries/services.py": 1,
            "artisans/products.py": 2, "artisans/services.py": 5,  # the helper's create and its four callers
            "moderation/reviewmod.py": 2, "moderation/resolution.py": 1,  # hide, restore; a report's closure
        })  # fmt: skip
        self.assertLessEqual(set(checkout.CUSTOMER_KIND.values()), set(PRODUCED[CUSTOMER]))

    def test_nothing_outside_the_app_imports_it(self):
        root = Path(settings.BASE_DIR)
        for path in root.rglob("*.py"):
            name = path.relative_to(root).as_posix()
            # push (Stage 13.1) is the one other app that may: it sends only what `audience.visible` shows.
            if not name.startswith((".venv", "notifications/", "push/")):
                self.assertNotRegex(path.read_text(encoding="utf-8"), r"(?m)^\s*(from notifications|import notifications)", name)

    def test_an_unknown_kind_falls_to_the_shop_side_as_in_the_legacy_default_scope(self):
        self.note(self.me, "something_new", message="secret")
        row = self.rows(self.me, SHOP)[0]
        self.assertEqual((row["kind"], row["number"], row["target"]), ("something_new", None, None))
        self.assertEqual(self.kinds(self.me), [])


class AccessTests(CentreCase):
    def routes(self, pk):
        return [("get", API), ("get", API + "summary/"), ("post", API + "read/"), ("post", f"{API}{pk}/read/")]

    def test_guests_and_staff_are_refused_everywhere(self):
        mine = self.note(self.me, "order_confirmed")
        admin = account("admin")
        for method, url in self.routes(mine.pk):
            body = {"audience": "customer"} if url.endswith("/api/notifications/read/") else None
            self.assertEqual(self.api(method, url, None, body).status_code, 401, url)
            for staff in (self.boss, admin):
                self.assertEqual(self.api(method, url, staff, body).status_code, 403, url)
        self.assertIsNone(Notification.objects.get(pk=mine.pk).read_at)

    def test_accounts_that_can_no_longer_sign_in(self):
        for how in ("suspended", "deactivated", "deleted"):
            user = self.customer()
            mine = self.note(user, "order_confirmed")
            token = f"Bearer {AccessToken.for_user(user)}"
            if how == "deleted":
                accounts.delete_account(self.boss, user.pk)
            elif how == "suspended":
                accounts.change_account(self.boss, user.pk, AuditLog.Action.ACCOUNT_UPDATED, {"status": "suspended"})
            else:
                User.objects.filter(pk=user.pk).update(is_active=False)
            for method, url in self.routes(mine.pk):
                r = getattr(APIClient(), method)(url, {"audience": "customer"} if method == "post" else None, format="json", HTTP_AUTHORIZATION=token)
                self.assertEqual(r.status_code, 401, (how, url))

    def test_another_accounts_notice_is_not_there(self):
        other = self.customer()
        theirs = self.note(other, "order_confirmed")
        hidden_message = self.note(other, "message_new", target_type=CONVERSATION, target_id=999)
        for pk in (theirs.pk, hidden_message.pk, 999999, 0, 99999999999999999999):
            self.assertEqual(self.read(self.me, pk).status_code, 404, pk)
        self.assertEqual(self.read_all(self.me, CUSTOMER).status_code, 200)
        self.assertIsNone(Notification.objects.get(pk=theirs.pk).read_at)

    def test_a_cursor_reaches_only_the_accounts_own_rows(self):
        other = self.customer()
        for n in range(3):
            self.note(other, "order_confirmed", message=f"OTHER-{n}")
            self.note(self.me, "order_ready", message=f"MINE-{n}")
        theirs = self.ok(self.fetch(other, CUSTOMER, "&limit=1"))["next"]
        numbers = [r["number"] for r in self.rows(self.me, CUSTOMER, f"&cursor={theirs}")]
        self.assertTrue(all(n.startswith("MINE") for n in numbers), numbers)


class AudienceTests(CentreCase):
    def fill_shop(self, user):
        for kind in ("shop_order_placed", "shop_custom_new", "application_approved", "product_removed", "selling_restricted"):
            self.note(user, kind, message="DK-1")

    def test_a_dual_role_account_keeps_the_two_apart(self):
        self.note(self.owner, "order_confirmed", message="DK-2")
        self.fill_shop(self.owner)
        self.assertEqual(self.kinds(self.owner), ["order_confirmed"])
        self.assertEqual(len(self.kinds(self.owner, SHOP)), 5)
        self.assertEqual(self.summary(self.owner), {"customer": {"unread": 1, "unread_messages": 0}, "shop": {"unread": 5, "unread_messages": 0}})

    def test_an_applicant_sees_decisions_without_the_artisan_role(self):
        for kind in ("application_rejected", "application_changes_requested"):
            self.note(self.me, kind, message="Please add a photo")
        r = self.fetch(self.me, SHOP)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.kinds(self.me, SHOP), ["application_changes_requested", "application_rejected"])
        self.assertNotIn("photo", r.content.decode())

    def test_a_former_artisan_keeps_decisions_and_loses_the_shops_work_until_the_role_returns(self):
        self.fill_shop(self.owner)
        ref = self.talk()
        before = self.state()
        self.assertEqual(len(self.kinds(self.owner, SHOP)), 6)
        self.update_owner(is_artisan=False)
        self.refresh()
        self.assertEqual(self.kinds(self.owner, SHOP), ["selling_restricted", "product_removed", "application_approved"])
        self.assertEqual(self.summary(self.owner)["shop"], {"unread": 3, "unread_messages": 0})
        for row in Notification.objects.filter(user=self.owner, kind__in=["shop_order_placed", "shop_custom_new", "shop_message_new"]):
            self.assertEqual(self.read(self.owner, row.pk).status_code, 404, row.kind)
        self.assertEqual(self.state(), before, "hiding changes nothing")
        self.assertEqual(self.read_all(self.owner, SHOP).status_code, 200)
        hidden = Notification.objects.filter(user=self.owner, kind__in=["shop_order_placed", "shop_custom_new", "shop_message_new"])
        self.assertEqual([n.read_at for n in hidden], [None, None, None], "mark all reaches only what is shown")
        self.update_owner(is_artisan=True)
        self.refresh()
        self.assertEqual(self.summary(self.owner)["shop"], {"unread": 3, "unread_messages": 1})
        self.assertEqual(self.rows(self.owner, SHOP)[0]["target"], {"type": CONVERSATION, "ref": ref})


class PayloadTests(CentreCase):
    def test_orders_custom_requests_and_moderation_carry_their_targets(self):
        order = self.order(self.me)
        fulfillment.act(self.owner, order.pk, "confirm")
        request, quote = self.quoted(self.me)
        products.remove_product(self.boss, self.product.pk, "A private reason")
        customer = {r["kind"]: r for r in self.rows(self.me)}
        shop = {r["kind"]: r for r in self.rows(self.owner, SHOP)}
        self.assertEqual((customer["order_confirmed"]["target"], customer["order_confirmed"]["number"]), ({"type": "order", "id": order.pk}, order.number))
        self.assertEqual(shop["shop_order_placed"]["target"], {"type": "order", "id": order.pk})
        for row in (customer["custom_quoted"], shop["shop_custom_new"]):
            self.assertEqual((row["target"], row["number"]), ({"type": "custom_request", "id": request.pk}, request.number))
        self.assertEqual((shop["product_removed"]["target"], shop["product_removed"]["number"]), ({"type": "product", "id": self.product.pk}, None))
        body = self.fetch(self.owner, SHOP).content.decode()
        for secret in ("A private reason", self.me.email, self.me.full_name, self.me.phone_number):
            self.assertNotIn(secret, body)
        for row in list(customer.values()) + list(shop.values()):
            self.assertEqual(set(row), KEYS)

    def test_a_message_notice_holds_only_the_opaque_reference(self):
        ref = self.talk(self.me)
        self.say(self.me, ref, "my private words 12345")
        Conversation.objects.filter(ref=ref).update(customer_read_seq=0)
        response = self.fetch(self.owner, SHOP)
        row = self.ok(response)["results"][0]
        self.assertEqual(set(row), KEYS)
        self.assertEqual(row["target"], {"type": "conversation", "ref": ref})
        self.assertEqual((row["kind"], row["can_mark_read"], row["number"], row["read"]), ("shop_message_new", False, None, False))
        for secret in ("private words", self.me.email, self.me.full_name, self.me.phone_number):
            self.assertNotIn(secret, response.content.decode())

    def test_an_older_notice_without_a_target_has_none(self):
        self.note(self.me, "order_confirmed", message="DK-000001")
        row = self.rows(self.me)[0]
        self.assertEqual((row["target"], row["number"], row["can_mark_read"]), (None, "DK-000001", True))
        self.assertEqual(row["activity_at"], row["created_at"])

    def test_a_repeated_action_writes_no_second_notice(self):
        ref = self.talk()
        idem = key()
        for _ in range(2):
            messaging.send(self.me, ref, {"body": "once"}, idem)
        order = self.order(self.me)
        before = Notification.objects.count()
        checkout.cancel_pending(self.me, order.pk)
        after = Notification.objects.count()
        checkout.cancel_pending(self.me, order.pk)
        self.assertEqual((Notification.objects.count(), after - before), (after, 1))
        self.assertEqual(Notification.objects.filter(kind="shop_message_new").count(), 1)


class ProducerTests(CentreCase):
    """A notice is written in the transaction of the change it reports: a failure after it leaves neither."""

    def fails_after_the_notice(self, work):
        real = Notification.objects.create

        def create(**fields):
            real(**fields)
            raise RuntimeError("something failed after the notice")

        before = (Notification.objects.count(), self.state())
        with mock.patch.object(Notification.objects, "create", create), self.assertRaises(RuntimeError):
            work()
        self.assertEqual((Notification.objects.count(), self.state()), before)

    def test_no_producer_leaves_an_orphan(self):
        order = self.order(self.me)
        request = self.draft(self.me)
        owner = User.objects.get(pk=self.owner.pk)
        self.fails_after_the_notice(lambda: self.order(self.me))
        self.fails_after_the_notice(lambda: fulfillment.act(owner, order.pk, "confirm"))
        self.fails_after_the_notice(lambda: checkout.cancel_pending(self.me, order.pk))
        self.fails_after_the_notice(lambda: custom.submit(self.me, request.pk))
        self.fails_after_the_notice(lambda: products.remove_product(self.boss, self.product.pk, "x"))
        order.refresh_from_db()
        request.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual((order.status, request.status, self.product.status), ("pending", "draft", "published"))
        products.remove_product(self.boss, self.product.pk, "x")
        self.fails_after_the_notice(lambda: products.restore_product(self.boss, self.product.pk))
        self.product.refresh_from_db()
        self.assertEqual(self.product.status, "removed")

    def test_a_repeated_moderation_writes_no_second_notice(self):
        for work in (lambda: products.remove_product(self.boss, self.product.pk, "x"), lambda: products.restore_product(self.boss, self.product.pk)):
            work()
            before = Notification.objects.count()
            with self.assertRaises(ValidationError):
                work()
            self.assertEqual(Notification.objects.count(), before)
        kinds = sorted(Notification.objects.filter(user=self.owner).values_list("kind", flat=True))
        self.assertEqual(kinds, ["product_removed", "product_restored"])


class PrivacyTests(CentreCase):
    def test_only_the_named_kinds_carry_a_number_or_a_target(self):
        self.assertEqual(serializers.ORDERS | serializers.REQUESTS,
                         {k for side in AUDIENCES for k in PRODUCED[side] if k.startswith(("order_", "shop_order_", "custom_", "shop_custom_"))})
        self.assertEqual(serializers.PRODUCTS, {"product_removed", "product_restored"})

    def test_an_unknown_kind_exposes_nothing_and_stays_with_its_recipient(self):
        other = self.customer()
        unknown = ["order_new_thing", "custom_new_thing", "shop_order_new_thing", "shop_custom_new_thing", "product_new_thing", "new_thing"]
        for kind in unknown:
            for target in serializers.TARGET_OF:
                self.note(self.owner, kind, message="free text 07501234567", target_type=target, target_id=1)
        found = self.rows(self.owner) + self.rows(self.owner, SHOP)
        self.assertEqual(len(found), len(unknown) * len(serializers.TARGET_OF))
        self.assertEqual({(r["number"], r["target"]) for r in found}, {(None, None)})
        self.assertNotIn("07501234567", json.dumps(found))
        self.assertEqual(self.rows(other) + self.rows(other, SHOP), [])

    def test_an_unknown_message_kind_is_not_shown_and_cannot_be_marked(self):
        row = self.note(self.me, "message_new_thing", message="text")
        self.assertEqual(self.kinds(self.me) + self.kinds(self.me, SHOP), [])
        self.assertEqual(self.summary(self.me)["customer"], {"unread": 0, "unread_messages": 0})
        self.assertEqual(self.read(self.me, row.pk).status_code, 404)
        self.ok(self.read_all(self.me, CUSTOMER))
        self.assertIsNone(Notification.objects.get(pk=row.pk).read_at)

    def test_a_former_artisan_keeps_moderation_history_without_the_product(self):
        products.remove_product(self.boss, self.product.pk, "A private reason")
        target = {"type": "product", "id": self.product.pk}
        self.assertEqual(self.rows(self.owner, SHOP)[0]["target"], target)
        self.update_owner(is_artisan=False)
        self.refresh()
        row = self.rows(self.owner, SHOP)[0]
        self.assertEqual((row["kind"], row["target"], row["number"]), ("product_removed", None, None))
        self.assertEqual(self.read(self.owner, row["id"]).json()["target"], None)
        self.update_owner(is_artisan=True)
        self.refresh()
        self.assertEqual(self.rows(self.owner, SHOP)[0]["target"], target)

    def test_a_target_never_opens_what_the_account_may_not_see(self):
        order = self.order(self.me)
        request, _ = self.quoted(self.me)
        products.remove_product(self.boss, self.product.pk, "x")
        self.update_owner(is_artisan=False)
        self.refresh()
        stranger = self.customer()
        for user, url, status in (
            (self.owner, f"/api/artisans/orders/{order.pk}/", 403), (self.owner, f"/api/custom/shop/requests/{request.pk}/", 403),
            (self.owner, f"/api/artisans/products/{self.product.pk}/", 403),
            (stranger, f"/api/orders/{order.pk}/", 404), (stranger, f"/api/custom/requests/{request.pk}/", 404),
        ):  # fmt: skip
            self.assertEqual(self.api("get", url, user).status_code, status, url)

    def test_message_items_hold_nothing_that_links_two_conversations(self):
        request, _ = self.quoted(self.me)
        general = self.talk()
        private = messaging.start(self.me, {"kind": "custom", "request": request.pk, "body": "About it"}, key()).conversation.ref
        items = [r for r in self.rows(self.owner, SHOP) if r["kind"] == "shop_message_new"]
        self.assertEqual(sorted(r["target"]["ref"] for r in items), sorted([general, private]))
        for row in items:
            self.assertEqual((set(row["target"]), row["number"]), ({"type", "ref"}, None))
        differing = {"id", "created_at", "activity_at", "target"}
        self.assertEqual({k: items[0][k] for k in KEYS - differing}, {k: items[1][k] for k in KEYS - differing})
        body = json.dumps(items)
        for secret in (request.number, self.me.email, self.me.full_name, self.me.phone_number, "About it", '"customer"', "conversation_id"):
            self.assertNotIn(secret, body)


class OrderingTests(CentreCase):
    def pages(self, user, side, limit):
        seen, query = [], f"&limit={limit}"
        while True:
            page = self.ok(self.fetch(user, side, query))
            seen += [r["id"] for r in page["results"]]
            self.assertLessEqual(len(page["results"]), limit)
            if page["next"] is None:
                return seen
            query = f"&limit={limit}&cursor={page['next']}"

    def test_newest_activity_first_with_ties_by_id_and_no_repeats_across_pages(self):
        now = timezone.now()
        made = [self.note(self.me, "order_confirmed") for _ in range(7)]
        Notification.objects.update(created_at=now - timedelta(hours=1))
        Notification.objects.filter(pk=made[1].pk).update(activity_at=now)  # bumped: an old row, newest activity
        Notification.objects.filter(pk=made[0].pk).update(created_at=now - timedelta(hours=2))
        expected = [made[i].pk for i in (1, 6, 5, 4, 3, 2, 0)]
        for limit in (1, 2, 3, 7, 50):
            self.assertEqual(self.pages(self.me, CUSTOMER, limit), expected, limit)

    def test_a_row_bumped_while_paging_moves_to_the_front_and_a_reload_shows_it_once(self):
        ref = self.talk()
        for n in range(3):
            self.note(self.owner, "application_approved")
        first = self.ok(self.fetch(self.owner, SHOP, "&limit=2"))
        self.say(self.me, ref, "again")  # bumps the grouped notice, already on page two
        second = self.ok(self.fetch(self.owner, SHOP, f"&limit=2&cursor={first['next']}"))
        message = Notification.objects.get(kind="shop_message_new").pk
        # not a snapshot: the bumped row left the older range, so this walk misses it and a reload finds it first
        self.assertNotIn(message, [r["id"] for r in second["results"]])
        reloaded = self.pages(self.owner, SHOP, 2)
        self.assertEqual((reloaded[0], reloaded.count(message), len(reloaded)), (message, 1, 4))

    def test_the_default_page_is_bounded(self):
        for _ in range(55):
            self.note(self.me, "order_confirmed")
        self.assertEqual(len(self.ok(self.api("get", API, self.me))["results"]), 20)
        self.assertEqual(len(self.rows(self.me, CUSTOMER, "&limit=50")), 50)

    def test_bad_cursors_and_parameters_are_400(self):
        def cursor(*value):
            return base64.urlsafe_b64encode(json.dumps(list(value)).encode()).decode().rstrip("=")

        self.note(self.me, "order_confirmed")
        good = "2026-01-01T00:00:00+00:00"
        bad = [
            "x", "%00", "A" * 121, "", cursor(good), cursor(good, "1"), cursor(good, True), cursor(good, 0), cursor(good, -1),
            cursor(good, 2**63), cursor("2026-01-01T00:00:00", 1), cursor("yesterday", 1), cursor(1, 1), cursor(good, 1, 1),
            base64.urlsafe_b64encode(b"\xff\xfe").decode().rstrip("="), base64.urlsafe_b64encode(b"[" * 60).decode().rstrip("="),
        ]  # fmt: skip
        for value in bad:
            r = self.fetch(self.me, CUSTOMER, f"&cursor={value}")
            self.assertEqual((r.status_code, self.field(r, "cursor")), (400, "invalid_cursor"), value)
        for moment in ("0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-14:00"):
            self.assertIn(self.fetch(self.me, CUSTOMER, f"&cursor={cursor(moment, 1)}").status_code, (200, 400), moment)
        for query, name in (("limit=0", "limit"), ("limit=51", "limit"), ("limit=%D9%A3", "limit"), ("limit=" + "9" * 5000, "limit"),
                            ("limit=-1", "limit"), ("audience=staff", "audience"), ("audience=%00", "audience"), ("user=1", "user"),
                            ("audience=customer&recipient=2", "recipient")):  # fmt: skip
            r = self.api("get", f"{API}?{query}", self.me)
            self.assertEqual(r.status_code, 400, query)
            self.assertIn(name, self.code(r), query)


class ReadTests(CentreCase):
    def test_one_notice_is_marked_once(self):
        mine = self.note(self.me, "order_confirmed", message="DK-1")
        first = self.ok(self.read(self.me, mine.pk))
        self.assertEqual((first["read"], first["audience"], set(first)), (True, CUSTOMER, KEYS))
        stamp = Notification.objects.get(pk=mine.pk).read_at
        self.ok(self.read(self.me, mine.pk))
        self.assertEqual(Notification.objects.get(pk=mine.pk).read_at, stamp)

    def test_a_body_or_a_forged_owner_is_refused(self):
        mine = self.note(self.me, "order_confirmed")
        for body in ({"user": 1}, {"read": False}, [1], "x"):
            self.assertEqual(self.read(self.me, mine.pk, body).status_code, 400, body)
        for body in ({}, {"audience": "customer", "user": 2}, {"audience": "all"}, {"audience": ["customer"]}, {"audience": "\x00"}, [1], "customer"):
            self.assertEqual(self.api("post", API + "read/", self.me, body).status_code, 400, body)
        self.assertIsNone(Notification.objects.get(pk=mine.pk).read_at)
        self.assertEqual(self.api("get", f"{API}{mine.pk}/read/", self.me).status_code, 405)

    def test_a_message_notice_is_refused_and_nothing_changes(self):
        ref = self.conversation()
        notice = Notification.objects.get(kind="message_new")
        before = self.markers(ref)
        responses = []
        with signed_in(self.me):
            self.assertEqual(self.writes(lambda: responses.append(self.read(self.me, notice.pk))), [])
        self.assertEqual((responses[0].status_code, self.code(responses[0])["_"]), (409, "message_notice"))
        self.assertEqual(self.markers(ref), before)

    def test_mark_all_is_scoped_to_one_audience_and_never_touches_messages(self):
        self.conversation()
        mine = self.note(self.owner, "order_confirmed")
        shop = self.note(self.owner, "shop_order_placed")
        decision = self.note(self.owner, "product_restored")
        other = self.note(self.me, "order_confirmed")
        answer = self.ok(self.read_all(self.owner, SHOP))
        self.assertEqual(answer, {"customer": {"unread": 1, "unread_messages": 0}, "shop": {"unread": 1, "unread_messages": 1}})
        read = {n.pk for n in Notification.objects.exclude(read_at=None)}
        self.assertEqual(read, {shop.pk, decision.pk})
        self.ok(self.read_all(self.owner, CUSTOMER))
        self.assertIsNotNone(Notification.objects.get(pk=mine.pk).read_at)
        self.assertIsNone(Notification.objects.get(pk=other.pk).read_at)
        self.assertEqual(Notification.objects.filter(kind__in=MESSAGE_KINDS, read_at=None).count(), 2)


class CountTests(CentreCase):
    def assert_counts_agree(self, when):
        """Accessible unread message notices = unread conversations = unread inbox rows, for both audiences."""
        for user in (self.me, self.owner):
            user = User.objects.get(pk=user.pk)
            centre = self.summary(user)
            messages = self.ok(self.api("get", "/api/messages/summary/", user))
            for side in (CUSTOMER, SHOP):  # messaging has no Driver side
                inbox = self.api("get", f"/api/messages/conversations/?audience={side}", user)
                unread = sum(r["unread"] for r in inbox.json()["results"]) if inbox.status_code == 200 else 0
                listed = sum(1 for r in self.rows(user, side, "&limit=50") if r["kind"] in MESSAGE_KINDS and not r["read"])
                figures = (centre[side]["unread_messages"], listed, messages[f"{side}_unread_conversations"], unread)
                self.assertEqual(len(set(figures)), 1, (when, side, figures))

    def test_the_centre_agrees_with_messaging_at_every_step(self):
        self.assert_counts_agree("empty")
        ref = self.talk()
        self.say(self.me, ref, "two")
        self.assert_counts_agree("sent")
        self.say(self.owner, ref, "answer")
        self.assert_counts_agree("answered")
        messaging.acknowledge(self.owner, ref, 2)
        self.assert_counts_agree("shop read")
        messaging.acknowledge(self.me, ref, 3)
        self.assert_counts_agree("customer read")
        self.say(self.me, ref, "another burst")
        self.assert_counts_agree("new burst")
        self.assertEqual(Notification.objects.filter(kind="shop_message_new").count(), 2, "a read notice stays as history")
        messaging.close(self.me, ref)
        self.assert_counts_agree("closed")
        before = self.state()
        self.update_owner(is_artisan=False)
        self.assert_counts_agree("role lost")
        self.update_owner(is_artisan=True)
        self.assert_counts_agree("role restored")
        self.assertEqual(self.state(), before)

    def test_reading_writes_nothing_and_opening_the_centre_reads_no_conversation(self):
        ref = self.conversation()
        self.note(self.me, "order_confirmed")
        before = self.markers(ref)
        with signed_in(self.me, self.owner):
            self.assertEqual(self.writes(lambda: (self.rows(self.me), self.rows(self.owner, SHOP), self.summary(self.me))), [])
        self.assertEqual(self.markers(ref), before)

    def test_the_query_count_does_not_grow_with_the_list(self):
        def queries(url):
            with signed_in(self.owner), CaptureQueriesContext(connection) as captured:
                self.ok(self.api("get", url, self.owner))
            return len(unthrottled(captured))

        counts = {}
        for total in (1, 10, 50):
            while Notification.objects.filter(user=self.owner).count() < total:
                n = Notification.objects.filter(user=self.owner).count()
                if n % 3 == 0:
                    self.talk(self.customer())  # a conversation with its own notice
                else:
                    self.note(self.owner, "shop_order_placed", message=f"DK-{n}", target_type="order", target_id=n)
            counts[total] = (queries(f"{API}?audience=shop&limit=50"), queries(API + "summary/"))
        self.assertEqual(len(set(counts.values())), 1, counts)
        listing, summary = counts[50]
        self.assertLessEqual(listing, 4, counts)  # account, session, rows, conversation references
        self.assertLessEqual(summary, 3, counts)  # one more than before Phase A.5: the session


class LegacyTests(CentreCase):
    def legacy(self):
        me = self.ok(self.api("get", "/api/artisans/me/", self.owner))
        counters = {k: v for k, v in me.items() if k.startswith("unread")}
        lists = {s: self.ok(self.api("get", f"/api/artisans/notifications/?scope={s}", self.owner)) for s in ("", "orders", "shop_orders", "custom", "shop_custom")}
        return counters, lists

    def test_the_legacy_counters_and_lists_are_what_they_were(self):
        self.conversation()
        for kind in ("order_confirmed", "shop_order_placed", "custom_quoted", "shop_custom_new", "application_approved"):
            self.note(self.owner, kind, message="DK-1")
        counters, lists = self.legacy()
        self.assertEqual(set(counters.values()), {1})
        self.assertEqual(len(counters), 5)
        self.assertEqual([len(v["items"] if isinstance(v, dict) else v) for v in lists.values()], [1, 1, 1, 1, 1])
        self.assertEqual(set(lists[""][0]), {"id", "kind", "message", "created_at", "read"})
        self.rows(self.owner)
        self.summary(self.owner)
        self.assertEqual(self.legacy(), (counters, lists), "looking changes nothing")
        self.read_all(self.owner, SHOP)
        after, _ = self.legacy()
        self.assertEqual(sorted(after.items()), sorted({
            "unread_notifications": 0, "unread_order_notices": 1, "unread_shop_order_notices": 0,
            "unread_custom_notices": 1, "unread_shop_custom_notices": 0}.items()))  # fmt: skip

    def test_the_legacy_list_keeps_its_order_by_id(self):
        first = self.note(self.owner, "application_approved")
        second = self.note(self.owner, "application_rejected")
        Notification.objects.filter(pk=first.pk).update(activity_at=timezone.now() + timedelta(days=1))
        legacy = self.ok(self.api("get", "/api/artisans/notifications/", self.owner))
        self.assertEqual([n["id"] for n in legacy], [second.pk, first.pk])
        self.assertEqual([r["id"] for r in self.rows(self.owner, SHOP)], [first.pk, second.pk])


class ThrottleTests(CentreCase):
    def test_the_centre_has_its_own_budget(self):
        statuses = [self.api("get", API + "summary/", self.me).status_code for _ in range(121)]
        self.assertEqual((statuses[:120] == [200] * 120, statuses[120]), (True, 429))
        response = self.api("get", API, self.me)
        self.assertEqual((response.status_code, "Retry-After" in response), (429, True))
        self.assertEqual(self.api("get", "/api/messages/summary/", self.me).status_code, 200)
