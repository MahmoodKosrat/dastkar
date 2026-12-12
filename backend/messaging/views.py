"""The messaging REST API (Stage 10.3), under `/api/messages/`. These views only translate: every change goes
through `services.py` (which judges every rule again under its locks) and every read through `reading.py` and
`serializers.py` (explicit allowlists). Nothing here decides a permission, a limit or a state.

Access: any active, non-staff account may call the endpoints (`IsCustomer`: staff, including the Super Admin, get
403 and no private messaging at all); a conversation or submission the account is not a participant of, or can no
longer use on that side, is a 404 that looks like a missing one.

Throttles (per account, per process until Phase 13; `Retry-After` on 429): reads, polling, acknowledgements, close,
reopen and submission recovery share `messages_read`; every send (also the first message of a new conversation)
counts in `messages_send`; creating a conversation also counts in `messages_create`. Replays count too."""

from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from accounts.permissions import IsCustomer
from customorders.models import Quote
from orders.models import Order
from orders.services import fail

from . import access, reading, serializers, services
from .access import CUSTOMER, SHOP
from .models import Conversation


class _Send(ScopedRateThrottle):
    scope_attr = "send_scope"


class _Create(ScopedRateThrottle):
    scope_attr = "create_scope"


class Mine(APIView):
    """Authenticated, active, non-staff. `post_cost` is what a POST counts against: `read`, `send` or `create`."""

    permission_classes = [IsCustomer]
    throttle_classes = [ScopedRateThrottle, _Send, _Create]
    post_cost = "read"

    def _posting(self):
        return self.request.method == "POST" and self.post_cost != "read"

    @property
    def throttle_scope(self):
        return None if self._posting() else "messages_read"

    @property
    def send_scope(self):
        return "messages_send" if self._posting() else None

    @property
    def create_scope(self):
        return "messages_create" if self._posting() and self.post_cost == "create" else None


def _no_body(data):
    if data:
        fail(sorted(data)[0] if isinstance(data, dict) else "non_field_errors", "unknown", "This field is not accepted.")


def _key(request):
    return request.headers.get("Idempotency-Key", "")


def _header(user, conversation, side):
    return serializers.detail(conversation, side, services.state(conversation, side))


def _fresh(user, ref):
    conversation, side = reading.find(user, ref)
    return _header(user, conversation, side)


class SummaryView(Mine):
    """Unread conversations (not messages) on each side, from the same predicate as the inbox."""

    def get(self, request):
        return Response({
            "customer_unread_conversations": access.unread_count(request.user, CUSTOMER),
            "shop_unread_conversations": access.unread_count(request.user, SHOP),
        })  # fmt: skip


class ConversationsView(Mine):
    def get(self, request):
        q = request.query_params
        reading.only_params(q, {"audience", "cursor", "limit"})
        audience = q.get("audience", "customer")
        if audience not in ("customer", "shop"):
            fail("audience", "invalid", "Use customer or shop.")
        side = CUSTOMER if audience == "customer" else SHOP
        if not access.may_use(request.user, side):
            raise PermissionDenied()
        page, more = reading.inbox(request.user, side, q.get("cursor"), reading.limit_of(q))
        judged = reading.judge(page, side)
        return Response({"results": [serializers.inbox_row(c, side, judged) for c in page], "next": more})

    post_cost = "create"

    def post(self, request):
        result = services.start(request.user, request.data, _key(request))
        data, conversation = serializers.sent(result, result.message.side)
        data["conversation"] = _header(request.user, conversation, result.message.side)
        return Response(data, status=200 if result.replayed else 201)


class LookupView(Mine):
    """The conversation this account already has for a shop, an order or a request; never creates anything. A
    stranger, a missing target and 'no conversation yet' all answer `{"conversation": null}`."""

    def get(self, request):
        q = request.query_params
        reading.only_params(q, {"shop", "order", "request"})
        given = [name for name in ("shop", "order", "request") if name in q]
        if len(given) != 1:
            fail("lookup", "invalid", "Send exactly one of shop, order or request.")
        name, value = given[0], q[given[0]]
        c = None
        if name == "shop":
            if len(value) > 60 or not value.isprintable():
                fail("shop", "invalid", "That is not a shop.")
            c = reading.rows().filter(kind="shop", customer=request.user, shop__slug=value).first()
        else:
            if not value.isascii() or not value.isdigit() or not 1 <= int(value) <= reading.MAX_SEQ:
                fail(name, "invalid", "Send a number.")
            if name == "request":
                c = reading.rows().filter(kind="custom", request_id=int(value)).first()
            else:
                order = Order.objects.filter(pk=int(value)).values("customer_id", "shop_id").first()
                made_from = Quote.objects.filter(order_id=int(value)).values_list("request_id", flat=True).first()
                if made_from:  # a custom order is discussed only in its request's conversation
                    c = reading.rows().filter(kind="custom", request_id=made_from).first()
                elif order:
                    c = reading.rows().filter(kind="shop", customer_id=order["customer_id"], shop_id=order["shop_id"]).first()
        side = access.side_of(request.user, c) if c else None
        return Response({"conversation": _header(request.user, c, side) if side else None})


class ConversationView(Mine):
    def get(self, request, ref):
        return Response(_fresh(request.user, ref))


class MessagesView(Mine):
    def get(self, request, ref):
        q = request.query_params
        reading.only_params(q, {"before", "after", "limit"})
        if "before" in q and "after" in q:
            fail("after", "incompatible_cursor", "Use before or after, not both.")
        before = reading.number("before", q["before"], 1) if "before" in q else None
        after = reading.number("after", q["after"], 0) if "after" in q else None
        limit = reading.limit_of(q)
        conversation, side = reading.find(request.user, ref)
        page, older, newer = reading.history(conversation, before, after, limit)
        state = services.state(conversation, side)
        return Response({
            "results": serializers.messages(page, conversation, side), "has_older": older, "has_newer": newer,
            "before": page[0].seq if older and page else None, "after": page[-1].seq if page else after,
            "state": state,
        })  # fmt: skip

    post_cost = "send"

    def post(self, request, ref):
        result = services.send(request.user, ref, request.data, _key(request))
        data, conversation = serializers.sent(result, result.message.side)
        data["state"] = services.state(conversation, result.message.side)
        return Response(data, status=200 if result.replayed else 201)


class ReadView(Mine):
    """The actor acknowledges messages through a sequence. Only an acknowledgement moves a read marker."""

    def post(self, request, ref):
        data = request.data
        if not isinstance(data, dict):
            fail("non_field_errors", "invalid", "Send an object.")
        for name in data:
            if name != "through":
                fail(name, "unknown", "This field is not accepted.")
        if "through" not in data:
            fail("through", "required", "Send the sequence you have read.")
        services.acknowledge(request.user, ref, data["through"])
        return Response(_fresh(request.user, ref))


class _Toggle(Mine):
    change = None

    def post(self, request, ref):
        _no_body(request.data)
        self.change(request.user, ref)
        return Response(_fresh(request.user, ref))


class CloseView(_Toggle):
    change = staticmethod(services.close)


class ReopenView(_Toggle):
    change = staticmethod(services.reopen)


class SubmissionView(Mine):
    """Recovery after a lost answer: the message this account's key made, for the sender and only while the sender
    can still read the conversation. Reads only; a stranger's key and a missing one are both 404."""

    def get(self, request, key):
        if not services.KEY.match(key):
            fail("idempotency_key", "invalid", "A key has 16 to 64 letters, digits, - or _.")
        found = services.lookup_submission(request.user, key)
        if found is None:
            raise NotFound()
        data, conversation = serializers.sent(services.Sent(found.conversation, found, True, found.seq - 1), found.side)
        data["conversation"] = _header(request.user, conversation, found.side)
        return Response(data)
