"""The messaging REST API (Stage 10.3): every endpoint, who may call it, what it returns, how it pages, what it
refuses and how it is throttled. The rules themselves are tested through the services (test_services.py); here the
point is that the HTTP layer adds none, leaks nothing and writes nothing on a read."""

import ast
import base64
import inspect
import json
from pathlib import Path

from django.conf import settings
from dastkar.testing import signed_in, unthrottled
from dastkar.throttling import prune
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient
from accounts.tokens import AccessToken

from accounts import services as accounts
from accounts.models import User
from accounts.test_rbac import account
from artisans.models import Notification, Product
from artisans.notices import MESSAGE_KINDS
from customorders import services as custom
from orders import fulfillment

from . import reading, serializers, services, views
from .helpers import key
from .models import Conversation, Message
from .test_services import ServiceCase

API = "/api/messages/"
CONVERSATIONS = API + "conversations/"
SECRET = "my private words 12345"

# Every field a shop-facing answer may carry, as dotted paths (list items share their list's path).
_STATE = ["read_seq", "last_seq", "first_unread_seq", "unread", "closed_by_me", "closed_by_other"]
_DETAIL = [
    "ref", "kind", "side", "counterpart", "context", "writable", "read_only_reason", "created_at", "last_activity_at", "order_exception", *_STATE,
    "counterpart.kind", "counterpart.name", "counterpart.code", "context.type", "context.shop", "context.request", "context.order",
    *(f"context.request.{k}" for k in ("id", "number", "status")), *(f"context.order.{k}" for k in ("type", "available", "id", "number", "status")),
]  # fmt: skip
_MESSAGE = ["seq", "side", "mine", "body", "created_at", "reference", "prev_seq",
            *(f"reference.{k}" for k in ("type", "available", "id", "number", "status", "title", "price_iqd"))]  # fmt: skip
SHOP_FIELDS = {
    *_DETAIL, "conversation", *(f"conversation.{k}" for k in _DETAIL), "message", *(f"message.{k}" for k in _MESSAGE), "replayed",
    "state", *(f"state.{k}" for k in _STATE), "results", "has_older", "has_newer", "before", "after", "next",
    *(f"results.{k}" for k in _MESSAGE), "customer_unread_conversations", "shop_unread_conversations",
    *(f"results.{k}" for k in ("ref", "kind", "side", "counterpart", "preview", "last_from_me", "last_activity_at", "last_seq", "unread",
                               "unread_count", "writable", "read_only_reason", "closed_by_me", "closed_by_other")),
    *(f"results.counterpart.{k}" for k in ("kind", "name", "code")),
}  # fmt: skip


def walk(value, path=""):
    """(dotted path, key, value) of every field of a JSON answer, however deep."""
    if isinstance(value, dict):
        for name, inner in value.items():
            here = f"{path}.{name}" if path else name
            yield here, name, inner
            yield from walk(inner, here)
    elif isinstance(value, list):
        for inner in value:
            yield from walk(inner, path)


class ApiCase(ServiceCase):
    def setUp(self):
        super().setUp()
        prune(everything=True)  # throttle counters live in the cache

    def api(self, method, url, user=None, data=None, idem=None, **extra):
        headers = {"HTTP_AUTHORIZATION": f"Bearer {AccessToken.for_user(user)}"} if user else {}
        if idem:
            headers["HTTP_IDEMPOTENCY_KEY"] = idem
        return getattr(APIClient(), method)(url, data, format="json", **headers, **extra)

    def post_start(self, user=None, idem=None, **body):
        body = {"kind": "shop", "shop": self.shop.slug, "body": "Hello", **body}
        return self.api("post", CONVERSATIONS, user or self.me, body, idem or key())

    def post_send(self, ref_, user=None, idem=None, **body):
        return self.api("post", f"{CONVERSATIONS}{ref_}/messages/", user or self.me, {"body": "Text", **body}, idem or key())

    def code(self, response):
        error = response.json()["error"]
        return {**error.get("codes", {}), "_": error["code"]}

    def field(self, response, name):
        return response.json()["error"]["codes"][name][0]

    def ok(self, response, status=200):
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def fill(self, ref, count):
        """`count` messages alternating between the Customer and the shop (never near the unanswered limit)."""
        for n in range(count):
            self.say(self.me if n % 2 == 0 else self.owner, ref, f"m{n}")

    def owner_now(self):
        return User.objects.get(pk=self.owner.pk)

    def assert_anonymous(self, response, customer, *elsewhere):
        """A shop-facing answer holds only listed fields; its counterpart is a nameless label; no field holds the
        Customer's id or contact details, or any of `elsewhere` (another conversation's reference)."""
        self.assertIn(response.status_code, (200, 201), response.content)
        data = response.json()
        for path, name, value in walk(data):
            self.assertIn(path, SHOP_FIELDS, path)
            if name == "counterpart":
                self.assertEqual((set(value), value["kind"], value["name"]), ({"kind", "name", "code"}, "customer", None), path)
            if name == "shop":
                self.assertIsNone(value, path)  # the shop's own side never needs it
            if not isinstance(value, (dict, list)):
                if name in ("id", "code", "number"):
                    self.assertNotIn(value, (customer.pk, str(customer.pk)), path)
                for private in (customer.email, customer.full_name, customer.phone_number, *elsewhere):
                    self.assertNotIn(private, str(value), path)

    def writes(self, work):
        """The data-changing statements `work` made."""
        with CaptureQueriesContext(connection) as queries:
            work()
        return [q["sql"][:60] for q in unthrottled(queries) if q["sql"].split()[0].upper() in ("INSERT", "UPDATE", "DELETE")]

    def markers(self, ref):
        c = Conversation.objects.get(ref=ref)
        return (c.customer_read_seq, c.shop_read_seq, c.last_seq), list(Notification.objects.order_by("id").values_list("id", "read_at", "activity_at"))


class AccessTests(ApiCase):
    def routes(self, ref):
        return [
            ("get", API + "summary/"), ("get", CONVERSATIONS), ("get", CONVERSATIONS + "lookup/?shop=x"),
            ("post", CONVERSATIONS), ("get", f"{CONVERSATIONS}{ref}/"), ("get", f"{CONVERSATIONS}{ref}/messages/"),
            ("post", f"{CONVERSATIONS}{ref}/messages/"), ("post", f"{CONVERSATIONS}{ref}/read/"), ("post", f"{CONVERSATIONS}{ref}/close/"),
            ("post", f"{CONVERSATIONS}{ref}/reopen/"), ("get", API + "submissions/" + key() + "/"),
        ]  # fmt: skip

    def test_a_guest_is_refused_everywhere(self):
        ref = self.talk()
        for method, url in self.routes(ref):
            self.assertEqual(self.api(method, url, None, {} if method == "post" else None).status_code, 401, url)

    def test_staff_including_the_super_admin_have_no_private_messaging(self):
        ref = self.talk()
        for who in (account("admin"), self.boss):
            for method, url in self.routes(ref):
                r = self.api(method, url, who, {"body": "x"} if method == "post" else None, key())
                self.assertEqual((r.status_code, self.code(r)["_"]), (403, "permission_denied"), url)
        self.assertEqual(Message.objects.count(), 1)

    def test_a_suspended_account_cannot_use_a_token_it_still_holds(self):
        ref = self.talk()
        token = f"Bearer {AccessToken.for_user(self.me)}"
        User.objects.filter(pk=self.me.pk).update(is_active=False)
        for method, url in self.routes(ref):
            r = getattr(APIClient(), method)(url, {}, format="json", HTTP_AUTHORIZATION=token)
            self.assertEqual(r.status_code, 401, url)

    def test_a_stranger_cannot_tell_a_conversation_from_a_missing_one(self):
        ref, stranger, ghost = self.talk(), self.customer(), "AAAAAAAAAAAAAAAA"
        for method, tail, body in (("get", "", None), ("get", "messages/", None), ("post", "messages/", {"body": "x"}), ("post", "read/", {"through": 1}),
                                   ("post", "close/", {}), ("post", "reopen/", {})):  # fmt: skip
            real = self.api(method, f"{CONVERSATIONS}{ref}/{tail}", stranger, body, key())
            missing = self.api(method, f"{CONVERSATIONS}{ghost}/{tail}", stranger, body, key())
            self.assertEqual((real.status_code, real.json()), (404, missing.json()), tail)
            self.assertEqual(missing.status_code, 404)
        c = Conversation.objects.get(ref=ref)
        self.assertEqual((c.customer_closed_at, c.shop_closed_at, c.last_seq, c.customer_read_seq), (None, None, 1, 0))

    def test_a_driver_keeps_the_customer_side_and_a_former_artisan_loses_the_shop_side(self):
        driver = account("driver")
        self.ok(self.post_start(driver), 201)
        ref = self.talk()
        self.say(self.owner, ref, "Reply")
        self.assertEqual(self.ok(self.api("get", CONVERSATIONS + "?audience=shop", self.owner))["results"][0]["ref"], ref)
        self.update_owner(is_artisan=False)
        self.assertEqual(self.api("get", f"{CONVERSATIONS}{ref}/", self.owner_now()).status_code, 404)
        self.assertEqual(self.api("get", CONVERSATIONS + "?audience=shop", self.owner_now()).status_code, 403)
        self.assertEqual(self.ok(self.api("get", API + "summary/", self.owner_now())), {"customer_unread_conversations": 0, "shop_unread_conversations": 0})
        self.assertEqual(self.ok(self.api("get", CONVERSATIONS + "?audience=customer", self.owner_now()))["results"], [])  # his Customer side is intact


class DeletedAccountTests(ApiCase):
    """A token issued before the account was soft-deleted opens nothing; the other side keeps read-only history."""

    def check(self, gone, stays, stays_side):
        ref = self.talk()
        k = key()
        self.ok(self.post_send(ref, gone, k), 201)
        token = f"Bearer {AccessToken.for_user(User.objects.get(pk=gone.pk))}"
        accounts.delete_account(self.boss, gone.pk)
        for method, url, body in (("get", CONVERSATIONS, None), ("get", f"{CONVERSATIONS}{ref}/", None), ("get", f"{CONVERSATIONS}{ref}/messages/", None),
                                  ("post", f"{CONVERSATIONS}{ref}/messages/", {"body": "x"}), ("post", CONVERSATIONS, {"kind": "shop", "shop": self.shop.slug, "body": "x"}),
                                  ("get", f"{API}submissions/{k}/", None)):  # fmt: skip
            r = getattr(APIClient(), method)(url, body, format="json", HTTP_AUTHORIZATION=token, HTTP_IDEMPOTENCY_KEY=k)
            self.assertEqual(r.status_code, 401, (method, url))
        stays = User.objects.get(pk=stays.pk)
        history = self.ok(self.api("get", f"{CONVERSATIONS}{ref}/messages/", stays))
        self.assertEqual(len(history["results"]), 2)
        header = self.ok(self.api("get", f"{CONVERSATIONS}{ref}/", stays))
        self.assertEqual((header["side"], header["writable"], header["read_only_reason"]), (stays_side, False, "participant_unavailable"))
        r = self.post_send(ref, stays)
        self.assertEqual((r.status_code, self.code(r)["_"]), (409, "read_only"))
        self.assertEqual(Message.objects.count(), 2)

    def test_a_deleted_customer(self):
        self.check(self.me, self.owner, "shop")

    def test_a_deleted_shop_owner(self):
        self.check(self.owner, self.me, "customer")


class UnauthorizedReferenceTests(ApiCase):
    def test_a_former_artisan_learns_nothing_more_about_a_referenced_order(self):
        ref = self.talk()
        order = self.order(self.me)
        k = key()
        self.ok(self.post_send(ref, self.owner, k, order=order.pk), 201)
        self.update_owner(is_artisan=False)
        for url in (f"{CONVERSATIONS}{ref}/", f"{CONVERSATIONS}{ref}/messages/", f"{API}submissions/{k}/", CONVERSATIONS + f"lookup/?order={order.pk}", CONVERSATIONS):
            r = self.api("get", url, self.owner_now())
            text = r.content.decode()
            self.assertNotIn(order.number, text, url)
            if "lookup" in url:
                self.assertEqual(r.json(), {"conversation": None})
            elif url != CONVERSATIONS:  # their own Customer inbox is empty, not missing
                self.assertEqual(r.status_code, 404, url)

    def test_a_reference_outside_the_conversations_pair_is_a_placeholder(self):
        # The database forbids such a row; the builder judges it again anyway.
        ref = self.talk()
        order = self.order(self.customer())
        c = reading.rows().get(ref=ref)
        stray = Message(conversation=c, seq=9, side="shop", body="x", created_at=timezone.now(), order=order)
        for side in ("customer", "shop"):
            self.assertEqual(serializers.messages([stray], c, side)[0]["reference"], {"type": "order", "available": False})


class CustomLookupPrivacyTests(ApiCase):
    def test_every_contextual_path_of_a_custom_order_hides_the_customer(self):
        self.me = account("customer", id=987654321)  # no request or order id can equal it by chance
        ordinary = self.talk()
        request, order = self.custom_order(self.me)
        start = lambda body: self.api("post", CONVERSATIONS, self.owner, {"body": "Hi", **body}, key())  # noqa: E731
        made = start({"kind": "shop", "order": order.pk})
        ref = self.ok(made, 201)["conversation"]["ref"]
        self.assertNotEqual(ref, ordinary)
        responses = [made, start({"kind": "custom", "request": request.pk})]
        responses += [self.api("get", url, self.owner) for url in (
            CONVERSATIONS + f"lookup/?order={order.pk}", CONVERSATIONS + f"lookup/?request={request.pk}", CONVERSATIONS + f"lookup/?shop={self.shop.slug}",
            f"{CONVERSATIONS}{ref}/", f"{CONVERSATIONS}{ref}/messages/")]  # fmt: skip
        self.assertEqual(responses[-3].json(), {"conversation": None})  # a slug is the Customer side only
        for r in responses:
            self.assert_anonymous(r, self.me, ordinary, ordinary[:6])


class MalformedIdentifierTests(ApiCase):
    def test_a_malformed_reference_never_reaches_a_query(self):
        self.talk()
        for bad in ("x" * 25, "a.b", "a%20b"):
            for method, tail, data in (("get", "", None), ("get", "messages/", None), ("post", "messages/", {"body": "x"}), ("post", "read/", {"through": 1}),
                                       ("post", "close/", {}), ("post", "reopen/", {})):  # fmt: skip
                with CaptureQueriesContext(connection) as queries:
                    r = self.api(method, f"{CONVERSATIONS}{bad}/{tail}", self.me, data, key())
                self.assertEqual(r.status_code, 404, (bad, tail))
                self.assertEqual([q["sql"][:80] for q in queries if 'FROM "messaging_conversation"' in q["sql"]], [], (bad, tail))

    def test_extreme_cursor_times_do_not_crash(self):
        self.talk()
        for moment in ("0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-14:00"):
            cursor = base64.urlsafe_b64encode(json.dumps([moment, "x"]).encode()).decode().rstrip("=")
            self.assertIn(self.api("get", CONVERSATIONS + f"?cursor={cursor}", self.me).status_code, (200, 400), moment)


class CreateTests(ApiCase):
    def test_creating_a_conversation_returns_it_with_its_first_message(self):
        r = self.post_start(body=SECRET)
        data = self.ok(r, 201)
        self.assertEqual(set(data), {"message", "replayed", "conversation"})
        self.assertEqual((data["replayed"], data["message"]["seq"], data["message"]["prev_seq"], data["message"]["mine"], data["message"]["body"]), (False, 1, 0, True, SECRET))
        c = data["conversation"]
        self.assertEqual((c["kind"], c["side"], c["writable"], c["read_only_reason"], c["read_seq"], c["last_seq"], c["first_unread_seq"]), ("shop", "customer", True, None, 0, 1, None))
        self.assertEqual(c["counterpart"], {"kind": "shop", "name": self.shop.business_name, "code": self.shop.slug})
        self.assertEqual(len(c["ref"]), 16)
        self.assertEqual(set(data["message"]), {"seq", "side", "mine", "body", "created_at", "reference", "prev_seq"})

    def test_the_same_key_replays_with_200_and_writes_nothing(self):
        k = key()
        first = self.ok(self.post_start(idem=k), 201)
        before = (Message.objects.count(), Notification.objects.count())
        second = self.ok(self.post_start(idem=k), 200)
        self.assertEqual((second["replayed"], second["message"]["seq"], second["conversation"]["ref"]), (True, 1, first["conversation"]["ref"]))
        self.assertEqual((Message.objects.count(), Notification.objects.count()), before)
        r = self.post_start(idem=k, body="Something else")
        self.assertEqual((r.status_code, self.code(r)["_"]), (409, "idempotency_conflict"))
        r = self.post_start(idem=k, product=self.product.pk)  # a different reference is a different submission
        self.assertEqual((r.status_code, self.code(r)["_"]), (409, "idempotency_conflict"))

    def test_the_key_is_required_and_checked(self):
        for bad in (None, "", "short", "x" * 65, "has spaces in it 1234", "ünïcode-key-1234567"):
            r = self.api("post", CONVERSATIONS, self.me, {"kind": "shop", "shop": self.shop.slug, "body": "x"}, bad)
            self.assertEqual((r.status_code, self.field(r, "idempotency_key")), (400, "invalid"), bad)
        self.assertEqual(Conversation.objects.count(), 0)

    def test_a_failed_first_message_leaves_no_conversation(self):
        for body in ({"body": ""}, {"body": "\u2800\u200b"}, {"body": "x" * 2001}, {"body": 5}, {"body": None}, {"body": "a\x00b"}, {"body": "\u202eabc"}):
            self.assertEqual(self.post_start(**body).status_code, 400, body)
        self.assertEqual((Conversation.objects.count(), Message.objects.count(), Notification.objects.count()), (0, 0, 0))

    def test_body_codes(self):
        self.assertEqual(self.field(self.post_start(body="  "), "body"), "required")
        self.assertEqual(self.field(self.post_start(body="\u0301"), "body"), "required")
        self.assertEqual(self.field(self.post_start(body="x" * 2001), "body"), "too_long")
        self.assertEqual(self.field(self.post_start(body="a\u202eb"), "body"), "invalid_characters")
        self.ok(self.post_start(body="ڕەنگی شین \u200c 🙂"), 201)  # ZWNJ and emoji are kept

    def test_unknown_forged_and_malformed_input_is_refused(self):
        forged = {"sender": self.owner.pk, "side": "shop", "seq": 9, "customer": self.owner.pk, "customer_id": 1, "read_seq": 5, "shop_read_seq": 1,
                  "created_at": "2020-01-01T00:00:00Z", "conversation": 1, "ref": "AAAA", "is_staff": True, "closed": False, "fingerprint": "x", "id": 1}  # fmt: skip
        for name, value in forged.items():
            prune(everything=True)  # each try is a request, and creating is limited to 10 an hour
            r = self.post_start(**{name: value})
            self.assertEqual((r.status_code, self.field(r, name)), (400, "unknown"), name)
        ref = self.talk()
        for name, value in forged.items():
            prune(everything=True)
            r = self.post_send(ref, **{name: value})
            self.assertEqual((r.status_code, self.field(r, name)), (400, "unknown"), name)
        self.assertEqual(Message.objects.count(), 1)
        for payload in ([], "text", 5, [{"body": "x"}]):
            r = self.api("post", CONVERSATIONS, self.me, payload, key())
            self.assertEqual((r.status_code, self.field(r, "non_field_errors")), (400, "invalid"), payload)
        r = APIClient().post(CONVERSATIONS, "{not json", content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(self.me)}", HTTP_IDEMPOTENCY_KEY=key())
        self.assertEqual((r.status_code, self.code(r)["_"]), (400, "parse_error"))
        r = APIClient().post(CONVERSATIONS, "body=x", content_type="application/x-www-form-urlencoded", HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(self.me)}", HTTP_IDEMPOTENCY_KEY=key())
        self.assertEqual(r.status_code, 415)

    def test_invalid_references_and_targets(self):
        for body in ({"kind": "shop", "shop": "no-such-shop"}, {"kind": "custom", "request": 99999}, {"kind": "shop", "shop": None, "order": 99999}):
            r = self.api("post", CONVERSATIONS, self.me, {"body": "x", **body}, key())
            self.assertEqual(r.status_code, 404, body)
        for body in ({"kind": "shop"}, {"kind": "other", "shop": self.shop.slug}, {"kind": "shop", "shop": self.shop.slug, "order": 1},
                     {"kind": "shop", "shop": self.shop.slug, "product": "a"}, {"kind": "shop", "shop": self.shop.slug, "product": True},
                     {"kind": "shop", "shop": self.shop.slug, "product": -1}, {"kind": "custom", "request": "1"}):  # fmt: skip
            self.assertEqual(self.api("post", CONVERSATIONS, self.me, {"body": "x", **body}, key()).status_code, 400, body)
        self.assertEqual(Conversation.objects.count(), 0)

    def test_starting_from_an_order_and_from_a_request(self):
        order = self.order(self.me)
        ordinary = self.ok(self.api("post", CONVERSATIONS, self.owner, {"kind": "shop", "order": order.pk, "body": "Ready soon"}, key()), 201)
        self.assertEqual((ordinary["conversation"]["side"], ordinary["message"]["reference"]["number"]), ("shop", order.number))
        request = self.submitted(self.me)
        custom = self.ok(self.api("post", CONVERSATIONS, self.owner, {"kind": "custom", "request": request.pk, "body": "Questions"}, key()), 201)
        self.assertEqual(custom["conversation"]["kind"], "custom")
        mine = self.ok(self.api("post", CONVERSATIONS, self.me, {"kind": "custom", "request": request.pk, "body": "Answers"}, key()), 201)
        self.assertEqual((mine["conversation"]["ref"], mine["message"]["seq"]), (custom["conversation"]["ref"], 2))

    def test_a_custom_order_resolves_to_its_requests_conversation(self):
        request, order = self.custom_order(self.me)
        made = self.ok(self.api("post", CONVERSATIONS, self.me, {"kind": "shop", "order": order.pk, "body": "About my order"}, key()), 201)
        self.assertEqual((made["conversation"]["kind"], made["conversation"]["context"]["request"]["number"]), ("custom", request.number))
        again = self.ok(self.api("post", CONVERSATIONS, self.owner, {"kind": "shop", "order": order.pk, "body": "Yes"}, key()), 201)
        self.assertEqual(again["conversation"]["ref"], made["conversation"]["ref"])
        self.assertEqual(Conversation.objects.count(), 1)


class HostileTextTests(ApiCase):
    def test_nul_and_surrogate_characters_are_refused_not_crashed_on(self):
        ref = self.talk()
        headers = {"HTTP_AUTHORIZATION": f"Bearer {AccessToken.for_user(self.me)}"}

        def send(url, data):  # ASCII escapes, as a hostile client would put them on the wire
            return APIClient().post(url, json.dumps(data), content_type="application/json", HTTP_IDEMPOTENCY_KEY=key(), **headers).status_code

        for bad in ("a\x00b", "a\ud800b"):
            self.assertEqual(send(CONVERSATIONS, {"kind": "shop", "shop": bad, "body": "x"}), 404, ascii(bad))
        self.assertEqual(self.api("get", CONVERSATIONS + "lookup/?shop=%00", self.me).status_code, 400)
        for tail, data in (("messages/", {"body": "x"}), ("read/", {"through": 1}), ("close/", {}), ("reopen/", {})):
            self.assertEqual(send(f"{CONVERSATIONS}a%00b/{tail}", data), 404, tail)
        self.assertEqual(self.api("get", f"{CONVERSATIONS}a%00b/messages/", self.me).status_code, 404)
        c = Conversation.objects.get(ref=ref)
        self.assertEqual((Conversation.objects.count(), c.last_seq, c.customer_closed_at), (1, 1, None))


class HostileNumberTests(ApiCase):
    """Numbers no row can have, in every place a client puts one: a refusal with a code, never a server error."""

    HUGE = (2**31, 2**63 - 1, 2**63, 2**64 + 1, 10**30)

    def refused(self, response, *statuses):
        self.assertIn(response.status_code, statuses or (400, 404), response.content)
        self.assertIn("code", response.json()["error"])

    def test_identifiers_in_a_body(self):
        ref = self.talk()
        request, _ = self.custom_order(self.me)
        custom_ref = self.ok(self.api("post", CONVERSATIONS, self.me, {"kind": "custom", "request": request.pk, "body": "Hi"}, key()), 201)["conversation"]["ref"]
        stranger = self.customer()
        for n in self.HUGE:
            prune(everything=True)
            for target in (ref, custom_ref):
                self.refused(self.post_send(target, order=n))
                self.refused(self.post_send(target, product=n))
            self.refused(self.post_start(product=n))  # an existing conversation
            self.refused(self.post_start(stranger, product=n))  # a new one
            self.refused(self.api("post", CONVERSATIONS, self.me, {"kind": "shop", "order": n, "body": "x"}, key()))
            self.refused(self.api("post", CONVERSATIONS, self.me, {"kind": "custom", "request": n, "body": "x"}, key()))
            self.refused(self.api("post", f"{CONVERSATIONS}{ref}/read/", self.me, {"through": n}), 400)
        self.assertEqual(Conversation.objects.count(), 2)
        self.assertEqual(Message.objects.count(), 2)

    def test_numbers_in_an_address(self):
        ref = self.talk()
        digits = "9" * 5000  # longer than Python will convert to a number
        for url in (f"{CONVERSATIONS}?limit={digits}", f"{CONVERSATIONS}{ref}/messages/?limit={digits}",
                    f"{CONVERSATIONS}{ref}/messages/?before={digits}", f"{CONVERSATIONS}{ref}/messages/?after={digits}",
                    f"{CONVERSATIONS}lookup/?order={digits}", f"{CONVERSATIONS}lookup/?request={digits}", f"/api/notifications/?limit={digits}"):  # fmt: skip
            self.refused(self.api("get", url, self.me), 400)
        for n in (*self.HUGE, digits):
            self.refused(self.api("post", f"/api/notifications/{n}/read/", self.me), 404)
        forged = base64.urlsafe_b64encode(json.dumps(["2026-01-01T00:00:00+00:00", 10**30]).encode()).decode().rstrip("=")
        self.refused(self.api("get", f"/api/notifications/?cursor={forged}", self.me), 400)


class LookupTests(ApiCase):
    def lookup(self, query, user=None):
        return self.ok(self.api("get", CONVERSATIONS + "lookup/" + query, user or self.me))["conversation"]

    def test_lookup_finds_without_creating(self):
        counts = lambda: (Conversation.objects.count(), Message.objects.count(), Notification.objects.count())  # noqa: E731
        self.assertIsNone(self.lookup(f"?shop={self.shop.slug}"))
        self.assertEqual(counts(), (0, 0, 0))
        ref = self.talk()
        order = self.order(self.me)
        before = counts()
        self.assertEqual(self.lookup(f"?shop={self.shop.slug}")["ref"], ref)
        self.assertEqual(self.lookup(f"?order={order.pk}")["ref"], ref)
        self.assertEqual(self.lookup(f"?order={order.pk}", self.owner)["ref"], ref)
        self.assertEqual(counts(), before)
        with signed_in(self.me):
            self.assertEqual(self.writes(lambda: self.api("get", CONVERSATIONS + f"lookup/?order={order.pk}", self.me)), [])

    def test_a_custom_request_and_its_order(self):
        request, order = self.custom_order(self.me)
        self.assertIsNone(self.lookup(f"?request={request.pk}"))
        ref = self.ok(self.api("post", CONVERSATIONS, self.me, {"kind": "custom", "request": request.pk, "body": "Hi"}, key()), 201)["conversation"]["ref"]
        self.assertEqual(self.lookup(f"?request={request.pk}")["ref"], ref)
        self.assertEqual(self.lookup(f"?order={order.pk}")["ref"], ref)  # never the general conversation
        self.assertEqual(self.lookup(f"?request={request.pk}", self.owner)["ref"], ref)

    def test_a_stranger_learns_nothing(self):
        self.talk()
        order, stranger = self.order(self.me), self.customer()
        request = self.submitted(self.me)
        self.ok(self.api("post", CONVERSATIONS, self.me, {"kind": "custom", "request": request.pk, "body": "Hi"}, key()), 201)
        for query in (f"?shop={self.shop.slug}", f"?order={order.pk}", f"?request={request.pk}", "?shop=no-such", "?order=99999", "?request=99999"):
            self.assertIsNone(self.lookup(query, stranger), query)
        self.assertIsNone(self.lookup(f"?order={order.pk}", account("artisan")))

    def test_the_shop_owner_finds_their_own_shops_conversations_and_nobody_elses(self):
        ref = self.talk()
        order, request = self.order(self.me), self.submitted(self.me)
        custom_ref = self.ok(self.api("post", CONVERSATIONS, self.me, {"kind": "custom", "request": request.pk, "body": "Hi"}, key()), 201)["conversation"]["ref"]
        other, profile = self.other_shop()
        self.assertEqual(self.lookup(f"?order={order.pk}", self.owner)["ref"], ref)
        self.assertEqual(self.lookup(f"?request={request.pk}", self.owner)["ref"], custom_ref)
        self.assertIsNone(self.lookup(f"?shop={self.shop.slug}", self.owner))  # a slug is the Customer side only
        for query in (f"?order={order.pk}", f"?request={request.pk}"):
            self.assertIsNone(self.lookup(query, other), query)
        # the owner as a Customer of the other shop: their own conversation, never that shop's others
        self.ok(self.post_start(self.me, shop=profile.slug), 201)
        self.assertIsNone(self.lookup(f"?shop={profile.slug}", self.owner_now()))
        mine = self.ok(self.post_start(self.owner, shop=profile.slug), 201)["conversation"]["ref"]
        found = self.lookup(f"?shop={profile.slug}", self.owner_now())
        self.assertEqual((found["ref"], found["side"]), (mine, "customer"))

    def test_lookup_input_is_strict(self):
        for query in ("", "?shop=a&order=1", "?order=abc", "?order=-1", "?order=0", "?request=1.5", "?request=" + "9" * 30, "?shop=" + "x" * 61, "?other=1", "?shop=a&other=1"):
            self.assertEqual(self.api("get", CONVERSATIONS + "lookup/" + query, self.me).status_code, 400, query)


class DetailPrivacyTests(ApiCase):
    DETAIL = {"ref", "kind", "side", "counterpart", "context", "writable", "read_only_reason", "created_at", "last_activity_at", "read_seq", "last_seq",
              "first_unread_seq", "unread", "closed_by_me", "closed_by_other", "order_exception"}  # fmt: skip

    def test_the_detail_for_each_side(self):
        ref = self.talk()
        mine = self.ok(self.api("get", f"{CONVERSATIONS}{ref}/", self.me))
        theirs = self.ok(self.api("get", f"{CONVERSATIONS}{ref}/", self.owner))
        self.assertEqual((set(mine), set(theirs)), (self.DETAIL, self.DETAIL))
        self.assertEqual((mine["side"], theirs["side"], mine["unread"], theirs["unread"], theirs["first_unread_seq"]), ("customer", "shop", False, True, 1))
        self.assertEqual(theirs["counterpart"], {"kind": "customer", "name": None, "code": ref[:6]})
        self.assertEqual((mine["context"], theirs["context"]), ({"type": "shop", "shop": {"slug": self.shop.slug, "name": self.shop.business_name}}, {"type": "shop", "shop": None}))

    def test_the_shop_never_learns_who_a_custom_customer_is(self):
        self.me = account("customer", id=987654321)  # no timestamp or counter can contain this by chance
        request = self.submitted(self.me)
        ordinary = self.talk()
        custom = self.ok(self.api("post", CONVERSATIONS, self.me, {"kind": "custom", "request": request.pk, "body": SECRET}, key()), 201)["conversation"]["ref"]
        pages = [
            self.api("get", f"{CONVERSATIONS}{custom}/", self.owner), self.api("get", f"{CONVERSATIONS}{custom}/messages/", self.owner),
            self.api("get", CONVERSATIONS + "?audience=shop", self.owner), self.api("get", CONVERSATIONS + f"lookup/?request={request.pk}", self.owner),
            self.api("post", f"{CONVERSATIONS}{custom}/messages/", self.owner, {"body": "Reply"}, key()), self.api("get", API + "summary/", self.owner),
            self.api("post", f"{CONVERSATIONS}{custom}/read/", self.owner, {"through": 1}), self.api("post", CONVERSATIONS, self.owner, {"kind": "custom", "request": request.pk, "body": "More"}, key()),
            self.api("get", f"{CONVERSATIONS}{custom}/messages/?after=99", self.owner),
        ]  # fmt: skip
        pages.append(self.api("get", "/api/messages/submissions/" + Message.objects.filter(sender=self.owner).first().idempotency_key + "/", self.owner))
        for r in pages:
            inbox = "audience=shop" in r.request["QUERY_STRING"]  # the inbox lists both threads, separately
            self.assert_anonymous(r, self.me, *(() if inbox else (ordinary, ordinary[:6])))
        detail = self.ok(self.api("get", f"{CONVERSATIONS}{custom}/", self.owner))
        self.assertEqual(detail["counterpart"], {"kind": "customer", "name": None, "code": request.number})
        self.assertEqual(detail["context"]["request"], {"id": request.pk, "number": request.number, "status": "submitted"})
        inbox = self.ok(self.api("get", CONVERSATIONS + "?audience=shop", self.owner))["results"]
        self.assertEqual({row["ref"] for row in inbox}, {custom, ordinary})
        self.assertEqual([row["counterpart"]["code"] for row in inbox if row["kind"] == "custom"], [request.number])

    def test_no_internal_identifier_is_ever_returned(self):
        ref = self.talk()
        m = Message.objects.get(conversation__ref=ref)
        for user in (self.me, self.owner):
            for url in (f"{CONVERSATIONS}{ref}/", f"{CONVERSATIONS}{ref}/messages/", CONVERSATIONS + ("" if user == self.me else "?audience=shop")):
                for path, name, value in walk(self.api("get", url, user).json()):
                    self.assertNotIn(name, ("sender", "sender_id", "conversation_id", "customer_id", "shop_id", "user", "fingerprint", "idempotency_key"), (url, path))
                    if isinstance(value, str):
                        self.assertNotIn(m.fingerprint, value, (url, path))
                        self.assertNotIn(m.idempotency_key, value, (url, path))
                    if name == "id":
                        self.assertIn(path.rsplit(".", 2)[-2], ("request", "order", "reference"), (url, path))  # never a conversation or message

    def test_an_inaccessible_product_becomes_a_placeholder(self):
        ref = self.talk()
        self.ok(self.post_send(ref, product=self.product.pk), 201)
        shown = self.ok(self.api("get", f"{CONVERSATIONS}{ref}/messages/", self.owner))["results"][-1]["reference"]
        self.assertEqual((shown["available"], shown["title"], shown["id"]), (True, "Bowl", self.product.pk))
        Product.objects.filter(pk=self.product.pk).update(status="hidden")
        for user in (self.me, self.owner):
            r = self.api("get", f"{CONVERSATIONS}{ref}/messages/", user)
            self.assertEqual(r.json()["results"][-1]["reference"], {"type": "product", "available": False})
            self.assertNotIn("Bowl", r.content.decode())

    def test_an_order_reference_shows_its_number_and_status_to_both_sides(self):
        ref = self.talk()
        order = self.order(self.me)
        self.ok(self.post_send(ref, order=order.pk), 201)
        for user in (self.me, self.owner):
            reference = self.api("get", f"{CONVERSATIONS}{ref}/messages/", user).json()["results"][-1]["reference"]
            self.assertEqual(reference, {"type": "order", "available": True, "id": order.pk, "number": order.number, "status": "pending"})
        stranger_order = self.order(self.customer())
        r = self.post_send(ref, order=stranger_order.pk)
        self.assertEqual((r.status_code, self.field(r, "order")), (400, "invalid_reference"))
        r = self.post_send(ref, order=order.pk, product=self.product.pk)
        self.assertEqual((r.status_code, self.field(r, "order")), (400, "invalid_reference"))


class SendTests(ApiCase):
    def test_send_returns_seq_and_prev_seq_and_replays(self):
        ref = self.talk()
        k = key()
        data = self.ok(self.post_send(ref, self.owner, k), 201)
        self.assertEqual((data["message"]["seq"], data["message"]["prev_seq"], data["message"]["mine"], data["message"]["side"], data["replayed"]), (2, 1, True, "shop", False))
        self.assertEqual(set(data), {"message", "replayed", "state"})
        again = self.ok(self.post_send(ref, self.owner, k), 200)
        self.assertEqual((again["message"]["seq"], again["replayed"]), (2, True))
        r = self.post_send(ref, self.owner, k, body="Changed")
        self.assertEqual((r.status_code, self.code(r)["_"]), (409, "idempotency_conflict"))
        self.assertEqual(Message.objects.count(), 2)
        other = self.ok(self.post_send(ref, self.me), 201)["message"]
        self.assertEqual((other["seq"], other["prev_seq"], other["mine"]), (3, 2, True))

    def test_the_same_key_cannot_be_used_in_another_conversation(self):
        owner2, profile2 = self.other_shop()
        a = self.talk()
        b = self.ok(self.api("post", CONVERSATIONS, self.me, {"kind": "shop", "shop": profile2.slug, "body": "Hi"}, key()), 201)["conversation"]["ref"]
        k = key()
        self.ok(self.post_send(a, idem=k), 201)
        r = self.post_send(b, idem=k)
        self.assertEqual((r.status_code, self.code(r)["_"]), (409, "idempotency_conflict"))

    def test_a_sender_never_acknowledges_by_sending(self):
        ref = self.talk()
        self.say(self.owner, ref, "Reply")
        before = self.markers(ref)[0]
        self.ok(self.post_send(ref), 201)
        self.assertEqual(self.markers(ref)[0][:2], before[:2])  # neither marker moved

    def test_the_services_limits_surface_as_409(self):
        ref = self.talk()
        for _ in range(services.UNANSWERED - 1):
            self.ok(self.post_send(ref), 201)
        r = self.post_send(ref)
        self.assertEqual((r.status_code, self.code(r)["_"]), (409, "awaiting_reply"))

    def test_closed_restricted_and_replay_after_authorization_loss(self):
        ref = self.talk()
        k = key()
        self.ok(self.post_send(ref, idem=k), 201)
        self.ok(self.api("post", f"{CONVERSATIONS}{ref}/close/", self.owner, {}), 200)
        r = self.post_send(ref)
        self.assertEqual((r.status_code, self.code(r)["_"]), (409, "conversation_closed"))
        self.assertEqual(self.ok(self.post_send(ref, idem=k), 200)["replayed"], True)  # a replay needs only read access
        self.ok(self.api("post", f"{CONVERSATIONS}{ref}/reopen/", self.owner, {}), 200)
        self.update_shop(restricted_at=timezone.now(), restriction_reason="x")
        r = self.post_send(ref)
        self.assertEqual((r.status_code, self.code(r)["_"]), (409, "read_only"))
        self.assertEqual(self.ok(self.api("get", f"{CONVERSATIONS}{ref}/", self.me))["read_only_reason"], "shop_not_public")
        self.update_shop(restricted_at=None, restriction_reason="")
        User.objects.filter(pk=self.me.pk).update(is_active=False)
        self.assertEqual(self.api("post", f"{CONVERSATIONS}{ref}/messages/", self.me, {"body": "x"}, k).status_code, 401)

    def test_a_shop_owner_who_lost_the_role_cannot_replay_or_recover(self):
        ref = self.talk()
        k = key()
        self.ok(self.post_send(ref, self.owner, k), 201)
        self.update_owner(is_artisan=False)
        self.assertEqual(self.post_send(ref, self.owner_now(), k).status_code, 404)
        self.assertEqual(self.api("get", f"{API}submissions/{k}/", self.owner_now()).status_code, 404)

    def test_terminal_orders_follow_the_public_shop_rule(self):
        ref = self.talk()
        active, finished = self.order(self.me), self.order(self.me)
        fulfillment.act(self.owner, finished.pk, "reject", {"reason": "no"})
        self.update_shop(restricted_at=timezone.now(), restriction_reason="x")
        self.ok(self.post_send(ref, order=active.pk), 201)  # the structural exception
        detail = self.ok(self.api("get", f"{CONVERSATIONS}{ref}/", self.me))
        self.assertEqual((detail["writable"], detail["read_only_reason"], detail["order_exception"]), (False, "shop_not_public", True))
        r = self.post_send(ref, order=finished.pk)
        self.assertEqual((r.status_code, self.code(r)["_"]), (409, "read_only"))
        r = self.post_send(ref)
        self.assertEqual((r.status_code, self.code(r)["_"]), (409, "read_only"))


class HintMatchesSendTests(ApiCase):
    """`writable` and `read_only_reason` are a hint; a real send must agree with them in every state."""

    def outcome(self, ref, user):
        r = self.post_send(ref, user)
        if r.status_code == 201:
            return True, None
        error = self.code(r)
        return False, (self.reason_of(r) if error["_"] == "read_only" else error["_"])

    def reason_of(self, response):
        return self.api("get", f"{CONVERSATIONS}{self.current_ref}/", self.me).json()["read_only_reason"]

    def check(self, ref, sides):
        self.current_ref = ref
        for user in sides:
            hint = self.ok(self.api("get", f"{CONVERSATIONS}{ref}/", user))
            before = Message.objects.count()
            ok, reason = self.outcome(ref, user)
            self.assertEqual((hint["writable"], hint["read_only_reason"]), (ok, reason), hint)
            if not ok:
                self.assertEqual(Message.objects.count(), before)

    def test_general_conversation(self):
        ref = self.talk()
        self.check(ref, [self.me, self.owner])
        self.update_shop(restricted_at=timezone.now(), restriction_reason="x")
        self.check(ref, [self.me, self.owner])
        self.update_shop(restricted_at=None, restriction_reason="")
        User.objects.filter(pk=self.owner.pk).update(is_active=False)
        self.check(ref, [self.me])  # the Customer reads a conversation whose shop account is suspended
        User.objects.filter(pk=self.owner.pk).update(is_active=True)
        self.owner = User.objects.get(pk=self.owner.pk)  # signs in again: suspension ended the old session
        self.ok(self.api("post", f"{CONVERSATIONS}{ref}/close/", self.me, {}))
        self.check(ref, [self.me, self.owner])

    def test_custom_conversation(self):
        request = self.submitted(self.me)
        ref = self.ok(self.api("post", CONVERSATIONS, self.me, {"kind": "custom", "request": request.pk, "body": "Hi"}, key()), 201)["conversation"]["ref"]
        self.check(ref, [self.me, self.owner])
        self.update_shop(restricted_at=timezone.now(), restriction_reason="x")
        self.check(ref, [self.me, self.owner])
        self.assertEqual(self.ok(self.api("get", f"{CONVERSATIONS}{ref}/", self.me))["read_only_reason"], "not_eligible")
        self.update_shop(restricted_at=None, restriction_reason="")
        custom.withdraw(self.me, request.pk)
        self.check(ref, [self.me, self.owner])
        self.assertEqual(self.ok(self.api("get", f"{CONVERSATIONS}{ref}/", self.me))["read_only_reason"], "context_closed")

    def test_converted_custom_conversation_until_its_order_finishes(self):
        request, order = self.custom_order(self.me)
        ref = self.ok(self.api("post", CONVERSATIONS, self.me, {"kind": "shop", "order": order.pk, "body": "Hi"}, key()), 201)["conversation"]["ref"]
        self.check(ref, [self.me, self.owner])
        self.update_shop(restricted_at=timezone.now(), restriction_reason="x")
        self.check(ref, [self.me, self.owner])  # a restricted shop may still finish its order
        self.assertEqual(self.ok(self.api("get", f"{CONVERSATIONS}{ref}/", self.me))["context"]["order"]["number"], order.number)
        fulfillment.act(self.owner, order.pk, "cancel", "x")
        self.check(ref, [self.me, self.owner])


class HistoryTests(ApiCase):
    def page(self, ref, query="", user=None):
        return self.ok(self.api("get", f"{CONVERSATIONS}{ref}/messages/{query}", user or self.me))

    def seqs(self, page):
        return [m["seq"] for m in page["results"]]

    def test_latest_before_and_after(self):
        ref = self.talk()
        self.fill(ref, 74)  # 75 messages
        latest = self.page(ref)
        self.assertEqual((self.seqs(latest)[0], self.seqs(latest)[-1], len(latest["results"]), latest["has_older"], latest["has_newer"], latest["before"], latest["after"]), (46, 75, 30, True, False, 46, 75))
        older = self.page(ref, "?before=46")
        self.assertEqual((self.seqs(older), older["has_older"], older["has_newer"], older["before"]), (list(range(16, 46)), True, True, 16))
        oldest = self.page(ref, "?before=16")
        self.assertEqual((self.seqs(oldest), oldest["has_older"], oldest["before"]), (list(range(1, 16)), False, None))
        newer = self.page(ref, "?after=60&limit=50")
        self.assertEqual((self.seqs(newer), newer["has_newer"], newer["has_older"], newer["after"]), (list(range(61, 76)), False, True, 75))
        first = self.page(ref, "?after=0&limit=50")
        self.assertEqual((self.seqs(first), first["has_newer"], first["has_older"]), (list(range(1, 51)), True, False))
        self.assertEqual(self.seqs(self.page(ref, "?limit=1")), [75])
        empty = self.page(ref, "?after=75")
        self.assertEqual((empty["results"], empty["has_newer"], empty["has_older"], empty["after"]), ([], False, True, 75))
        self.assertEqual(self.page(ref, "?before=1")["results"], [])
        self.assertEqual((self.page(ref, "?before=9999")["has_newer"], len(self.page(ref, "?before=9999")["results"])), (False, 30))

    def test_invalid_pagination_has_stable_codes(self):
        ref = self.talk()
        for query, name, code in (("?before=0", "before", "invalid_cursor"), ("?before=-1", "before", "invalid_cursor"), ("?before=abc", "before", "invalid_cursor"),
                                  ("?after=1.5", "after", "invalid_cursor"), ("?after=-1", "after", "invalid_cursor"), ("?after=", "after", "invalid_cursor"),
                                  ("?before=" + "9" * 20, "before", "invalid_cursor"), ("?after=%20", "after", "invalid_cursor"), ("?before=1&after=1", "after", "incompatible_cursor"),
                                  ("?limit=0", "limit", "invalid"), ("?limit=51", "limit", "invalid"), ("?limit=x", "limit", "invalid"), ("?limit=-1", "limit", "invalid"),
                                  ("?cursor=1", "cursor", "unknown")):  # fmt: skip
            r = self.api("get", f"{CONVERSATIONS}{ref}/messages/{query}", self.me)
            self.assertEqual((r.status_code, self.field(r, name)), (400, code), query)

    def test_a_message_that_arrives_between_pages_is_neither_repeated_nor_lost(self):
        ref = self.talk()
        self.fill(ref, 49)  # 50
        latest = self.page(ref)
        self.fill(ref, 5)  # 51 to 55 arrive meanwhile (a new first message by the shop, then alternating)
        older = self.page(ref, f"?before={latest['before']}")
        self.assertEqual(self.seqs(older), list(range(1, 21)))
        self.assertEqual(set(self.seqs(older)) & set(self.seqs(latest)), set())
        fresh = self.page(ref, f"?after={latest['after']}")
        self.assertEqual(self.seqs(fresh), [51, 52, 53, 54, 55])
        every = self.seqs(older) + self.seqs(latest) + self.seqs(fresh)
        self.assertEqual(every, list(range(1, 56)))

    def test_reading_never_acknowledges_or_writes(self):
        ref = self.talk()
        self.say(self.owner, ref, "Reply")
        before = self.markers(ref)
        with signed_in(self.me):
            for url in (f"{CONVERSATIONS}{ref}/messages/", f"{CONVERSATIONS}{ref}/messages/?after=0", f"{CONVERSATIONS}{ref}/", CONVERSATIONS, API + "summary/",
                        CONVERSATIONS + f"lookup/?shop={self.shop.slug}"):  # fmt: skip
                self.assertEqual(self.writes(lambda: self.api("get", url, self.me)), [], url)
        self.assertEqual(self.markers(ref), before)
        self.assertEqual(self.ok(self.api("get", f"{CONVERSATIONS}{ref}/", self.me))["first_unread_seq"], 2)

    def test_query_count_does_not_grow_with_the_page(self):
        ref = self.talk()
        counts = {}
        for total in (4, 44):
            self.fill(ref, total - Conversation.objects.get(ref=ref).last_seq)
            self.ok(self.post_send(ref, product=self.product.pk), 201)
            with CaptureQueriesContext(connection) as queries:
                self.page(ref, "?limit=50")
            counts[total] = len(unthrottled(queries))
        self.assertEqual(counts[4], counts[44], counts)
        self.assertLessEqual(counts[4], 8)


class InboxTests(ApiCase):
    def inbox(self, query="", user=None):
        return self.ok(self.api("get", CONVERSATIONS + query, user or self.me))

    def test_row_fields_and_unread(self):
        ref = self.talk()
        self.say(self.owner, ref, "A")
        self.say(self.owner, ref, "B")
        row = self.inbox()["results"][0]
        self.assertEqual(set(row), {"ref", "kind", "side", "counterpart", "preview", "last_from_me", "last_activity_at", "last_seq", "unread", "unread_count", "writable",
                                    "read_only_reason", "closed_by_me", "closed_by_other"})  # fmt: skip
        self.assertEqual((row["ref"], row["preview"], row["last_from_me"], row["unread"], row["unread_count"], row["last_seq"], row["writable"]), (ref, "B", False, True, 2, 3, True))
        mine = self.inbox("?audience=shop", self.owner)["results"][0]
        self.assertEqual((mine["unread_count"], mine["last_from_me"], mine["side"]), (1, True, "shop"))
        self.ok(self.api("post", f"{CONVERSATIONS}{ref}/read/", self.me, {"through": 2}))
        self.assertEqual(self.inbox()["results"][0]["unread_count"], 1)

    def make_many(self, n):
        """n conversations of the shop with n different Customers, newest activity last."""
        for i in range(n):
            self.shop_start(self.customer(), f"c{i}")

    def test_keyset_pages_cover_everything_once(self):
        self.make_many(7)
        Conversation.objects.update(last_activity_at=timezone.now())  # every row ties: the reference orders them
        seen, cursor = [], None
        while True:
            page = self.inbox("?audience=shop&limit=3" + (f"&cursor={cursor}" if cursor else ""), self.owner)
            seen += [row["ref"] for row in page["results"]]
            cursor = page["next"]
            if not cursor:
                break
        self.assertEqual((len(seen), len(set(seen))), (7, 7))
        self.assertEqual(seen, list(Conversation.objects.order_by("-last_activity_at", "ref").values_list("ref", flat=True)))

    def test_the_cursor_is_opaque_and_validated(self):
        self.make_many(3)
        cursor = self.inbox("?audience=shop&limit=1", self.owner)["next"]
        padded = cursor + "=" * (-len(cursor) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
        self.assertEqual(len(payload), 2)
        self.assertTrue(Conversation.objects.filter(ref=payload[1]).exists())
        for pk in Conversation.objects.values_list("pk", flat=True):  # no internal id is in it
            self.assertNotIn(f'"{pk}"', json.dumps(payload))
        forged = lambda raw: base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")  # noqa: E731
        for bad in ("!!", "abc", forged("not json"), forged("[1,2]"), forged('["2020-01-01T00:00:00","x"]'), forged('["2020-01-01T00:00:00Z",5]'),
                    forged('["2020-01-01T00:00:00Z","../x"]'), forged('{"a":1}'), "A" * 200, forged('["x","y"]')):  # fmt: skip
            r = self.api("get", CONVERSATIONS + f"?audience=shop&cursor={bad}", self.owner)
            self.assertEqual((r.status_code, self.field(r, "cursor")), (400, "invalid_cursor"), bad)
        for query in ("?audience=other", "?limit=0", "?limit=51", "?limit=a", "?x=1"):
            self.assertEqual(self.api("get", CONVERSATIONS + query, self.me).status_code, 400, query)

    def test_a_cursor_never_widens_the_viewers_scope(self):
        self.make_many(3)
        cursor = self.inbox("?audience=shop&limit=1", self.owner)["next"]
        other = self.customer()
        page = self.inbox(f"?cursor={cursor}", other)  # someone else's cursor: still only their own (none)
        self.assertEqual(page["results"], [])
        self.assertEqual(self.inbox("", other)["results"], [])

    def test_dual_role_audiences_are_separate(self):
        owner2, profile2 = self.other_shop()
        mine_as_customer = self.ok(self.api("post", CONVERSATIONS, self.owner, {"kind": "shop", "shop": profile2.slug, "body": "From the first shop's owner"}, key()), 201)["conversation"]["ref"]
        as_shop = self.talk()
        self.say(owner2, mine_as_customer, "Reply")
        self.assertEqual([r["ref"] for r in self.inbox("?audience=customer", self.owner)["results"]], [mine_as_customer])
        self.assertEqual([r["ref"] for r in self.inbox("?audience=shop", self.owner)["results"]], [as_shop])
        self.assertEqual(self.ok(self.api("get", API + "summary/", self.owner)), {"customer_unread_conversations": 1, "shop_unread_conversations": 1})
        self.assertEqual(self.ok(self.api("get", f"{CONVERSATIONS}{as_shop}/", self.owner))["side"], "shop")
        self.assertEqual(self.ok(self.api("get", f"{CONVERSATIONS}{mine_as_customer}/", self.owner))["side"], "customer")
        self.assertEqual(self.api("get", f"{CONVERSATIONS}{mine_as_customer}/", self.me).status_code, 404)

    def test_queries_do_not_grow_with_the_inbox(self):
        counts = {}
        for total in (2, 12):
            self.make_many(total - Conversation.objects.count())
            with CaptureQueriesContext(connection) as queries:
                page = self.inbox("?audience=shop&limit=50", self.owner)
            counts[total] = len(unthrottled(queries))
            self.assertEqual(len(page["results"]), total)
        self.assertEqual(counts[2], counts[12], counts)
        self.assertLessEqual(counts[2], 8)


class ReadTests(ApiCase):
    def read(self, ref, through, user=None):
        return self.api("post", f"{CONVERSATIONS}{ref}/read/", user or self.me, {"through": through})

    def test_acknowledging_moves_only_the_actors_marker(self):
        ref = self.talk()
        self.fill(ref, 5)
        data = self.ok(self.read(ref, 5, self.me))  # the shop wrote messages 3 and 5; the Customer has received both
        self.assertEqual((data["read_seq"], data["unread"], data["first_unread_seq"]), (5, False, None))
        c = Conversation.objects.get(ref=ref)
        self.assertEqual((c.customer_read_seq, c.shop_read_seq), (5, 0))
        shop = self.ok(self.read(ref, 3, self.owner))
        self.assertEqual((shop["read_seq"], shop["unread"], shop["first_unread_seq"]), (3, True, 4))

    def test_stale_and_invalid_values(self):
        ref = self.talk()
        self.fill(ref, 5)
        self.ok(self.read(ref, 5, self.owner))
        self.assertEqual(self.ok(self.read(ref, 2, self.owner))["read_seq"], 5)  # a stale one is a harmless no-op
        for bad in (0, -1, 7, 10**12, "3", 1.5, True, None, [1], {"a": 1}, ""):
            r = self.read(ref, bad, self.owner)
            self.assertEqual((r.status_code, self.field(r, "through")), (400, "invalid_cursor"), bad)
        self.assertEqual(Conversation.objects.get(ref=ref).shop_read_seq, 5)
        r = self.api("post", f"{CONVERSATIONS}{ref}/read/", self.owner, {})
        self.assertEqual(self.field(r, "through"), "required")
        r = self.api("post", f"{CONVERSATIONS}{ref}/read/", self.owner, {"through": 1, "side": "customer"})
        self.assertEqual(self.field(r, "side"), "unknown")
        for forged in ("customer_read_seq", "shop_read_seq", "read_seq"):
            self.assertEqual(self.api("post", f"{CONVERSATIONS}{ref}/read/", self.owner, {forged: 6}).status_code, 400)

    def test_the_grouped_notice_follows_the_marker(self):
        ref = self.talk()
        self.say(self.me, ref, "Second")
        c = Conversation.objects.get(ref=ref)
        notices = lambda user: list(Notification.objects.filter(user=user, kind__in=MESSAGE_KINDS).values_list("kind", "read_at"))  # noqa: E731
        self.assertEqual(notices(self.owner), [("shop_message_new", None)])  # one notice for two messages
        self.assertEqual(notices(self.me), [])
        self.ok(self.read(ref, 1, self.owner))
        self.assertIsNone(notices(self.owner)[0][1])  # only partly read
        self.ok(self.read(ref, 2, self.owner))
        self.assertIsNotNone(notices(self.owner)[0][1])
        self.assertEqual(c.last_seq, 2)
        self.say(self.owner, ref, "Reply")
        self.assertEqual([n[0] for n in notices(self.me)], ["message_new"])
        self.assertEqual(len(notices(self.owner)), 1)  # nothing for the sender

    def test_legacy_scopes_and_summary_do_not_mix(self):
        ref = self.talk()
        me = self.api("get", "/api/artisans/me/", self.owner).json()
        self.assertEqual(sum(v for k, v in me.items() if k.startswith("unread")), 0)
        self.assertEqual(self.ok(self.api("get", API + "summary/", self.owner))["shop_unread_conversations"], 1)
        self.api("post", "/api/artisans/notifications/read/", self.owner, {})
        self.assertEqual(self.ok(self.api("get", API + "summary/", self.owner))["shop_unread_conversations"], 1)  # the bulk mark-read ignores them
        self.assertEqual(Notification.objects.filter(kind__in=MESSAGE_KINDS, read_at__isnull=False).count(), 0)
        self.assertEqual(ref, Conversation.objects.get().ref)


class SummaryTests(ApiCase):
    def summary(self, user):
        return self.ok(self.api("get", API + "summary/", user))

    def test_it_counts_conversations_not_messages(self):
        a, b = self.talk(), self.shop_start(self.customer(), "x").conversation.ref
        self.say(self.me, a, "two")
        self.say(self.me, a, "three")
        self.assertEqual(self.summary(self.owner), {"customer_unread_conversations": 0, "shop_unread_conversations": 2})
        self.ok(self.api("post", f"{CONVERSATIONS}{a}/read/", self.owner, {"through": 3}))
        self.assertEqual(self.summary(self.owner)["shop_unread_conversations"], 1)
        self.say(self.owner, a, "Reply")
        self.assertEqual(self.summary(self.me), {"customer_unread_conversations": 1, "shop_unread_conversations": 0})
        self.assertEqual(b, Conversation.objects.exclude(ref=a).get().ref)

    def test_a_lost_role_hides_the_count_and_restoring_it_restores_the_marker(self):
        ref = self.talk()
        self.say(self.me, ref, "two")
        self.ok(self.api("post", f"{CONVERSATIONS}{ref}/read/", self.owner, {"through": 1}))
        self.assertEqual(self.summary(self.owner)["shop_unread_conversations"], 1)
        self.update_owner(is_artisan=False)
        self.assertEqual(self.summary(self.owner_now())["shop_unread_conversations"], 0)
        self.update_owner(is_artisan=True)
        self.assertEqual(self.summary(self.owner_now())["shop_unread_conversations"], 1)
        self.assertEqual(Conversation.objects.get(ref=ref).shop_read_seq, 1)  # the historical marker survived

    def test_a_suspended_counterpart_does_not_hide_incoming_messages(self):
        ref = self.talk()
        User.objects.filter(pk=self.me.pk).update(is_active=False)
        self.assertEqual(self.summary(self.owner)["shop_unread_conversations"], 1)
        self.assertEqual(self.ok(self.api("get", f"{CONVERSATIONS}{ref}/", self.owner))["read_only_reason"], "participant_unavailable")


class CloseTests(ApiCase):
    def test_either_side_closing_blocks_everyone_and_each_clears_its_own_flag(self):
        ref = self.talk()
        order = self.order(self.me)
        closed = self.ok(self.api("post", f"{CONVERSATIONS}{ref}/close/", self.me, {}))
        self.assertEqual((closed["closed_by_me"], closed["closed_by_other"], closed["writable"], closed["read_only_reason"]), (True, False, False, "conversation_closed"))
        self.assertEqual(self.ok(self.api("post", f"{CONVERSATIONS}{ref}/close/", self.me, {}))["closed_by_me"], True)  # repeating changes nothing
        for user, body in ((self.me, {}), (self.owner, {}), (self.owner, {"order": order.pk}), (self.me, {"order": order.pk})):
            r = self.post_send(ref, user, **body)
            self.assertEqual((r.status_code, self.code(r)["_"]), (409, "conversation_closed"))
        theirs = self.ok(self.api("get", f"{CONVERSATIONS}{ref}/", self.owner))
        self.assertEqual((theirs["closed_by_me"], theirs["closed_by_other"]), (False, True))
        self.ok(self.api("post", f"{CONVERSATIONS}{ref}/close/", self.owner, {}))
        self.ok(self.api("post", f"{CONVERSATIONS}{ref}/reopen/", self.me, {}))
        self.assertEqual(self.code(self.post_send(ref))["_"], "conversation_closed")  # the shop's flag is still set
        self.ok(self.api("post", f"{CONVERSATIONS}{ref}/reopen/", self.owner, {}))
        self.ok(self.post_send(ref), 201)
        self.assertEqual(self.ok(self.api("post", f"{CONVERSATIONS}{ref}/reopen/", self.owner, {}))["closed_by_me"], False)

    def test_closing_keeps_history_unread_state_and_orders(self):
        ref = self.talk()
        self.say(self.owner, ref, "Reply")
        order = self.order(self.me)
        before = self.markers(ref)
        self.ok(self.api("post", f"{CONVERSATIONS}{ref}/close/", self.me, {}))
        self.assertEqual(self.markers(ref), before)
        self.assertEqual(len(self.ok(self.api("get", f"{CONVERSATIONS}{ref}/messages/", self.me))["results"]), 2)
        fulfillment.act(self.owner, order.pk, "confirm", {})  # official order actions are untouched by a closed conversation
        self.assertEqual(type(order).objects.get(pk=order.pk).status, "confirmed")

    def test_no_body_and_lost_access(self):
        ref = self.talk()
        for what in ("close", "reopen"):
            r = self.api("post", f"{CONVERSATIONS}{ref}/{what}/", self.me, {"closed": False})
            self.assertEqual((r.status_code, self.field(r, "closed")), (400, "unknown"))
        self.update_owner(is_artisan=False)
        for what in ("close", "reopen"):
            self.assertEqual(self.api("post", f"{CONVERSATIONS}{ref}/{what}/", self.owner_now(), {}).status_code, 404)
        self.assertIsNone(Conversation.objects.get(ref=ref).shop_closed_at)


class SubmissionTests(ApiCase):
    def test_recovery_is_scoped_to_the_sender_and_changes_nothing(self):
        k = key()
        first = self.ok(self.post_start(idem=k), 201)
        found = self.ok(self.api("get", f"{API}submissions/{k}/", self.me))
        self.assertEqual((found["message"]["seq"], found["conversation"]["ref"], found["replayed"]), (1, first["conversation"]["ref"], True))
        with signed_in(self.me):
            self.assertEqual(self.writes(lambda: self.api("get", f"{API}submissions/{k}/", self.me)), [])
        for who in (self.owner, self.customer()):  # the recipient and a stranger cannot read a sender's key
            self.assertEqual(self.api("get", f"{API}submissions/{k}/", who).status_code, 404)
        self.assertEqual(self.api("get", f"{API}submissions/{key()}/", self.me).status_code, 404)
        for bad in ("short", "x" * 65, "has%20space1234567890", "bad.key.1234567890123"):
            self.assertEqual(self.api("get", f"{API}submissions/{bad}/", self.me).status_code, 400, bad)

    def test_recovery_survives_closure_and_ends_with_access(self):
        k = key()
        ref = self.ok(self.post_start(idem=k), 201)["conversation"]["ref"]
        self.ok(self.api("post", f"{CONVERSATIONS}{ref}/close/", self.me, {}))
        self.assertEqual(self.api("get", f"{API}submissions/{k}/", self.me).status_code, 200)
        User.objects.filter(pk=self.me.pk).update(is_active=False)
        self.assertEqual(self.api("get", f"{API}submissions/{k}/", self.me).status_code, 401)

    def test_a_dropped_answer_is_recovered_without_a_second_message(self):
        k = key()
        self.post_start(idem=k)  # the answer is lost
        found = self.api("get", f"{API}submissions/{k}/", self.me)
        self.assertEqual(found.status_code, 200)
        self.assertEqual(self.post_start(idem=k).status_code, 200)
        self.assertEqual((Message.objects.count(), Conversation.objects.count()), (1, 1))
        self.assertEqual(Notification.objects.filter(kind__in=MESSAGE_KINDS).count(), 1)


class ThrottleTests(ApiCase):
    def test_the_approved_rates(self):
        rates = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
        self.assertEqual((rates["messages_send"], rates["messages_create"], rates["messages_read"]), ("30/min", "10/hour", "120/min"))

    def throttled(self, response):
        self.assertEqual((response.status_code, self.code(response)["_"]), (429, "throttled"), response.content)
        self.assertGreater(int(response["Retry-After"]), 0)

    def test_sending_is_limited_per_account(self):
        ref = self.talk()
        k = key()
        self.ok(self.post_send(ref, idem=k), 201)
        for _ in range(29):  # replays count too: a replayed send is still a request
            self.assertEqual(self.post_send(ref, idem=k).status_code, 200)
        self.throttled(self.post_send(ref, idem=k))
        self.throttled(self.post_send(ref))  # a new message is refused the same way
        self.assertEqual(self.post_send(ref, self.owner).status_code, 201)  # another account has its own count

    def test_creating_is_limited_and_also_counts_as_sending(self):
        k = key()
        self.ok(self.post_start(idem=k), 201)
        for _ in range(9):
            self.assertEqual(self.post_start(idem=k).status_code, 200)
        self.throttled(self.post_start(idem=k))
        self.assertEqual((Conversation.objects.count(), Message.objects.count()), (1, 1))

    def test_a_first_message_cannot_get_around_the_sending_limit(self):
        ref = self.talk()
        self.ok(self.post_start(idem=key()), 201)  # the first HTTP send of 30
        k = key()
        self.ok(self.post_send(ref, idem=k), 201)
        for _ in range(28):  # the first conversation was made through the service, not HTTP
            self.assertEqual(self.post_send(ref, idem=k).status_code, 200)
        self.throttled(self.post_start())  # creation is refused because the account's send budget is spent

    def test_creations_spend_the_same_send_budget_as_ordinary_sends(self):
        k = key()
        ref = self.ok(self.post_start(idem=k), 201)["conversation"]["ref"]
        for _ in range(9):
            self.ok(self.post_start(idem=k), 200)  # 10 creations, 10 sends
        self.throttled(self.post_start(idem=k))  # refused by the creation limit, and still an 11th send
        sent = key()
        self.ok(self.post_send(ref, idem=sent), 201)
        for _ in range(18):
            self.ok(self.post_send(ref, idem=sent), 200)
        self.throttled(self.post_send(ref, idem=sent))  # 11 + 19 = 30 were spent

    def test_reads_and_polling_share_one_limit_with_acknowledgements_close_and_recovery(self):
        ref = self.talk()
        k = key()
        self.ok(self.post_send(ref, idem=k), 201)
        prune(everything=True)
        urls = [("get", API + "summary/", None), ("get", CONVERSATIONS, None), ("get", f"{CONVERSATIONS}{ref}/messages/?after=0", None),
                ("get", f"{API}submissions/{k}/", None), ("post", f"{CONVERSATIONS}{ref}/read/", {"through": 1}), ("post", f"{CONVERSATIONS}{ref}/reopen/", {})]  # fmt: skip
        for n in range(120):
            method, url, body = urls[n % len(urls)]
            r = self.api(method, url, self.me, body)
            self.assertIn(r.status_code, (200, 400), (url, r.content))  # 400: a read of 1 on a conversation with no incoming message
        self.throttled(self.api("get", API + "summary/", self.me))
        self.throttled(self.api("post", f"{CONVERSATIONS}{ref}/close/", self.me, {}))
        self.assertEqual(self.api("get", API + "summary/", self.owner).status_code, 200)

    def test_every_send_path_is_throttled_and_there_is_no_other(self):
        classes = {name: obj for name, obj in vars(views).items() if inspect.isclass(obj) and issubclass(obj, views.Mine) and obj is not views.Mine}
        sending = {name for name, cls in classes.items() if cls.post_cost in ("send", "create")}
        self.assertEqual(sending, {"ConversationsView", "MessagesView"})
        self.assertEqual({n for n, c in classes.items() if c.post_cost == "create"}, {"ConversationsView"})
        source = Path(views.__file__).read_text(encoding="utf-8")
        calls = {}
        for cls in ast.parse(source).body:
            if isinstance(cls, ast.ClassDef):
                for node in ast.walk(cls):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == "services":
                        calls.setdefault(node.func.attr, set()).add(cls.name)
        self.assertEqual(calls["start"], {"ConversationsView"})
        self.assertEqual(calls["send"], {"MessagesView"})
