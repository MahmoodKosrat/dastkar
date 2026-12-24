"""The lock-sequence audit: the row locks of real services, read from the SQL they actually send, compared with the
sequences `locking.py` declares, and the one precondition they rest on (every service that locks an existing order
takes the order before any account, shop, product, category, subcategory or request lock). A change to any lock
order in the project that breaks the approved design fails here."""

import re
from unittest import mock

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from customorders import services as custom
from customorders.test_concurrency import PICKUP
from orders import administration, checkout, fulfillment
from orders.models import Order

from . import locking, services
from .helpers import World, key
from .locking import CART, CONVERSATION, SEQUENCES

LOCK = re.compile(r'(?:FROM|INSERT INTO) "(\w+)"')


def row_locks(queries):
    """The ordered (table, mode) of every row lock in `queries`: S is FOR SHARE, X is FOR UPDATE (or an insert of a
    conversation, which locks the new row). Consecutive repeats are one step."""
    steps = []
    for sql in (q["sql"] for q in queries):
        if sql.startswith("INSERT INTO") and '"messaging_conversation"' in sql:
            step = CONVERSATION
        elif " FOR SHARE" in sql or " FOR UPDATE" in sql or " FOR NO KEY UPDATE" in sql:
            table = LOCK.search(sql)
            step = (table.group(1), "S" if " FOR SHARE" in sql else "N" if " FOR NO KEY UPDATE" in sql else "X")
            assert " JOIN " not in sql or " OF " in sql, f"a lock through a join: {sql[:200]}"
        else:
            continue
        if not steps or steps[-1] != step:
            steps.append(step)
    return steps


class AuditCase(TestCase, World):
    def setUp(self):
        self.build()
        self.me = self.customer()

    def locks(self, work):
        with CaptureQueriesContext(connection) as captured:
            work()
        return row_locks(captured.captured_queries)

    def say(self, user, ref, **data):
        return services.send(user, ref, {"body": "Text", **data}, key())


class MessagingSequences(AuditCase):
    def test_general(self):
        ref = services.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "Hi"}, key()).conversation.ref
        self.assertEqual(self.locks(lambda: self.say(self.me, ref)), SEQUENCES["G"])

    def test_creating_by_slug_takes_the_cart_first_and_nothing_else_does(self):
        steps = self.locks(lambda: services.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "Hi"}, key()))
        self.assertEqual(steps, [CART, *SEQUENCES["G"]])
        ref = services.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "Hi"}, key()).conversation.ref
        for work in (lambda: self.say(self.me, ref), lambda: services.acknowledge(self.me, ref, 1), lambda: services.close(self.me, ref)):
            self.assertNotIn(CART, self.locks(work))

    def test_product(self):
        ref = services.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "Hi"}, key()).conversation.ref
        self.assertEqual(self.locks(lambda: self.say(self.me, ref, product=self.product.pk)), SEQUENCES["P"])
        steps = self.locks(lambda: services.start(self.customer(), {"kind": "shop", "shop": self.shop.slug, "product": self.product.pk, "body": "Hi"}, key()))
        self.assertEqual(steps, [CART, *SEQUENCES["P"]])

    def test_order_first_for_an_active_order_and_for_a_finished_one(self):
        ref = services.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "Hi"}, key()).conversation.ref
        active, finished = self.order(self.me), self.order(self.me)
        checkout.cancel_pending(self.me, finished.pk)
        self.assertEqual(self.locks(lambda: self.say(self.me, ref, order=active.pk)), SEQUENCES["O"])
        self.assertEqual(self.locks(lambda: self.say(self.me, ref, order=finished.pk)), SEQUENCES["O+catalog"])
        order = self.order(self.me)
        steps = self.locks(lambda: services.start(self.owner, {"kind": "shop", "order": order.pk, "body": "Hi"}, key()))
        self.assertEqual(steps, SEQUENCES["O"])  # the conversation exists: no cart, nothing new

    def test_custom_open_converted_and_the_conversion_of_a_request_without_a_conversation(self):
        buyer = self.customer()
        request, quote = self.quoted(buyer)
        ref = services.start(buyer, {"kind": "custom", "request": request.pk, "body": "Hi"}, key()).conversation.ref
        self.assertEqual(self.locks(lambda: self.say(buyer, ref)), SEQUENCES["C"])
        order, _ = custom.accept_quote(buyer, request.pk, quote.pk, PICKUP)
        self.assertEqual(self.locks(lambda: self.say(buyer, ref)), SEQUENCES["O"])  # converted: the order, no request lock
        other = self.customer()
        request2, order2 = self.custom_order(other)
        steps = self.locks(lambda: services.start(other, {"kind": "shop", "order": order2.pk, "body": "Hi"}, key()))
        self.assertEqual(steps, SEQUENCES["O+request"])  # a conversation made after conversion: the request's key is shared

    def test_toggles(self):
        ref = services.start(self.me, {"kind": "shop", "shop": self.shop.slug, "body": "Hi"}, key()).conversation.ref
        for work in (lambda: services.close(self.me, ref), lambda: services.reopen(self.me, ref), lambda: services.acknowledge(self.me, ref, 1),
                     lambda: services.acknowledge(self.owner, ref, 1)):  # fmt: skip
            self.assertEqual(self.locks(work), SEQUENCES["toggle"])

    def test_a_replay_takes_no_lock_at_all(self):
        k = key()
        data = {"kind": "shop", "shop": self.shop.slug, "body": "Hi"}
        services.start(self.me, data, k)
        self.assertEqual(self.locks(lambda: services.start(self.me, data, k)), [])
        self.assertEqual(self.locks(lambda: services.lookup_submission(self.me, k)), [])

    def test_every_declared_sequence_is_ordered_by_the_project_wide_ranking(self):
        """The ranking every writer in the project follows: cart, order, accounts, shop, product, category,
        subcategory, request, conversation. Order first appears only in the order-first sequences."""
        rank = ["orders_cart", "orders_order", "accounts_user", "artisans_businessprofile", "artisans_product", "catalog_category",
                "catalog_subcategory", "customorders_customrequest", "messaging_conversation"]  # fmt: skip
        for name, steps in SEQUENCES.items():
            positions = [rank.index(table) for table, _ in steps]
            self.assertEqual(positions, sorted(positions), name)
        self.assertEqual(locking.SEQUENCES["toggle"][-1], CONVERSATION)
        self.assertTrue(all(steps[-1] == CONVERSATION for steps in SEQUENCES.values()))  # the conversation lock is last


class OrderFirstPrecondition(AuditCase):
    """S-O is cycle-free only if nothing locks an existing order after an account, shop, product, category,
    subcategory or request. Every service that locks an order, measured."""

    ORDER_X = ("orders_order", "X")
    BEFORE = {"accounts_user", "artisans_businessprofile", "artisans_product", "catalog_category", "catalog_subcategory", "customorders_customrequest", "orders_cart"}

    def assertOrderFirst(self, steps, name):
        self.assertIn(self.ORDER_X, steps, name)
        before = [table for table, _ in steps[: steps.index(self.ORDER_X)]]
        self.assertEqual(before, [], f"{name} locked {before} before the order: {steps}")

    def test_customer_cancellation_and_payment(self):
        order = self.order(self.me)
        self.assertOrderFirst(self.locks(lambda: checkout.cancel_pending(self.me, order.pk)), "cancel_pending")
        self.assertOrderFirst(self.locks(lambda: checkout.cancel_pending(self.me, order.pk)), "cancel_pending (repeat)")

    def test_shop_steps(self):
        order = self.order(self.me)
        for action in ("confirm", "prepare", "ready", "complete"):
            self.assertOrderFirst(self.locks(lambda a=action: fulfillment.act(self.owner, order.pk, a)), f"act {action}")
        other = self.order(self.me)
        self.assertOrderFirst(self.locks(lambda: fulfillment.act(self.owner, other.pk, "reject", "x")), "act reject")

    def test_expiry_and_the_administrators_cancellation(self):
        order = self.order(self.me)
        later = timezone.now() + checkout.CONFIRM_WITHIN + timezone.timedelta(minutes=1)
        with mock.patch("django.utils.timezone.now", return_value=later):
            steps = self.locks(lambda: checkout.expire_overdue(customer=self.me))
        self.assertOrderFirst(steps, "expire_overdue")
        fresh = self.order(self.me)
        self.assertOrderFirst(self.locks(lambda: administration.cancel(self.boss, fresh.pk, "x")), "administration.cancel")

    def test_payment_of_a_custom_order_and_the_acceptance_that_creates_one(self):
        buyer = self.customer()
        request, quote = self.quoted(buyer)
        body = {**PICKUP, "payment_method": "simulated"}
        steps = self.locks(lambda: custom.accept_quote(buyer, request.pk, quote.pk, body))
        self.assertNotIn(self.ORDER_X, steps)  # it creates the order: it never locks an existing one
        order = Order.objects.get(customer=buyer)
        pay = self.locks(lambda: checkout.pay(buyer, order.pk, "success"))
        self.assertOrderFirst(pay, "pay (custom)")
        self.assertEqual([t for t, _ in pay[1:5]], ["accounts_user", "artisans_businessprofile", "catalog_category", "catalog_subcategory"])


class StaticInventory(TestCase):
    """What the project's source says, read as syntax, so a new writer that locks an order, or a call that expires
    orders inside a transaction, fails here until someone has audited it against the messaging sequences."""

    ROOT = None

    @classmethod
    def sources(cls):
        import ast
        from pathlib import Path

        from django.conf import settings

        root = Path(settings.BASE_DIR)
        for path in sorted(root.rglob("*.py")):
            relative = path.relative_to(root).as_posix()
            if relative.startswith((".venv/", "e2e/")) or "/migrations/" in relative or relative.rsplit("/", 1)[-1].startswith("test") or relative == "manage.py":
                continue
            yield relative, ast.parse(path.read_text(encoding="utf-8"))

    @staticmethod
    def parents(tree):
        import ast

        return {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}

    @staticmethod
    def function_of(node, parents):
        import ast

        while node in parents:
            node = parents[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return node.name
        return "<module>"

    def test_only_the_audited_services_lock_an_order_row(self):
        import ast

        found = set()
        for relative, tree in self.sources():
            parents = self.parents(tree)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "select_for_update":
                    chain, base = [], node.func.value
                    while isinstance(base, (ast.Attribute, ast.Call)):
                        base = base.value if isinstance(base, ast.Attribute) else base.func
                    if isinstance(base, ast.Name) and base.id == "Order":
                        found.add((relative, self.function_of(node, parents)))
        self.assertEqual(
            found,
            {("orders/checkout.py", "_settle"), ("orders/checkout.py", "expire_overdue"), ("orders/checkout.py", "_mine"),
             ("orders/fulfillment.py", "act"), ("orders/administration.py", "cancel"),
             # Delivery (Phase 11): each takes the order before any account, shop or profile.
             ("deliveries/assignment.py", "offer"), ("deliveries/assignment.py", "withdraw"), ("deliveries/driver.py", "act"),
             ("deliveries/custody.py", "_locked")},
        )  # fmt: skip

    def test_expire_overdue_is_never_called_inside_a_transaction(self):
        import ast

        from django.conf import settings

        self.assertFalse(settings.DATABASES["default"].get("ATOMIC_REQUESTS", False))
        calls = []
        for relative, tree in self.sources():
            parents = self.parents(tree)
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) == "expire_overdue"):
                    continue
                calls.append((relative, node.lineno))
                ancestor = node
                while ancestor in parents:
                    ancestor = parents[ancestor]
                    atomic_with = isinstance(ancestor, ast.With) and any("atomic" in ast.unparse(item.context_expr) for item in ancestor.items)
                    atomic_function = isinstance(ancestor, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                        "atomic" in ast.unparse(d) for d in ancestor.decorator_list
                    )
                    self.assertFalse(atomic_with or atomic_function, f"{relative}:{node.lineno} calls expire_overdue inside a transaction")
        files = {relative for relative, _ in calls}
        self.assertTrue({"orders/views.py", "orders/administration.py", "customorders/services.py", "customorders/shop_views.py",
                         "customorders/views.py", "marketplace/overview.py", "artisans/product_views.py"} <= files, files)  # fmt: skip
        self.assertEqual(len(calls), 19, "a call site of expire_overdue was added or removed: audit it, then update this count")

    def test_the_row_locks_of_catalog_writers_are_the_audited_ones(self):
        import ast

        found = set()
        for relative, tree in self.sources():
            if not relative.startswith("catalog/"):
                continue
            parents = self.parents(tree)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "select_for_update":
                    found.add((relative, self.function_of(node, parents)))
        self.assertEqual(
            found,
            {("catalog/services.py", "create"), ("catalog/services.py", "_locked"), ("catalog/services.py", "reorder"),
             ("catalog/attributes.py", "_lock_scope"), ("catalog/attributes.py", "update_definition"), ("catalog/attributes.py", "set_archived"),
             ("catalog/attributes.py", "create_option"), ("catalog/attributes.py", "update_option"),
             # Category suggestions. `suggest` locks only the suggester's account and takes nothing after it.
             # `decide_suggestion` locks only the suggestion row, which nothing else locks; at commit its foreign keys
             # (`decided_by`, the audit entry's actor) share the key of the administrator's own account.
             # catalog/test_concurrency.py reads these locks from PostgreSQL.
             ("catalog/services.py", "suggest"), ("catalog/services.py", "decide_suggestion")},
        )  # fmt: skip

    def test_the_messaging_triggers_take_no_row_locks_and_the_others_are_declared(self):
        import re
        from pathlib import Path

        from django.conf import settings

        root = Path(settings.BASE_DIR)
        locking_sql = re.compile(r"FOR (UPDATE|SHARE|KEY SHARE|NO KEY UPDATE)\b")
        self.assertIsNone(locking_sql.search((root / "messaging/migrations/0001_initial.py").read_text(encoding="utf-8")))
        others = {}
        for path in root.glob("*/migrations/*.py"):
            if not path.as_posix().startswith((root / "messaging").as_posix()):
                hits = locking_sql.findall(path.read_text(encoding="utf-8"))
                if hits:
                    others[path.relative_to(root).as_posix()] = len(hits)
        self.assertEqual(others, {
            "customorders/migrations/0001_custom_requests.py": 2,  # the image and quotation guards
            "deliveries/migrations/0001_initial.py": 2,  # the delivery offer guard: the order, then the Driver's account
        })  # fmt: skip
        guard = (root / "deliveries/migrations/0001_initial.py").read_text(encoding="utf-8")
        order, account = guard.index("WHERE id = NEW.order_id FOR SHARE"), guard.index("WHERE id = NEW.driver_id FOR SHARE")
        self.assertLess(order, account)  # an existing order before any account, like every service
