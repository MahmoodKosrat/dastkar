"""Lock sequences for messaging (Stage 10.1, approved). Each kind of send has its own sequence, chosen from an
unlocked look at the state and checked again after the locks are held (`Stale` rolls back and retries once).

    cart X   only when a Customer creates a conversation by shop slug (the Customer serialisation point that
             counts the 20-a-day cap exactly; every other path in the project takes the cart first)
    S-G      users S, shop S, the shop's approved-specialty categories S then subcategories S (ascending),
             conversation X             a general message with no reference
    S-P      users S, shop S, product S, categories S, subcategories S (ascending, the product's included),
             conversation X             a message that references a product
    S-O      order S, users S, shop S, [categories S, subcategories S when the order is over and the shop
             must be public], [request S when a custom conversation is created], conversation X
                                        a message that references an ordinary order, or any message in a
                                        converted custom conversation (order first, as fulfilment, payment,
                                        cancellation and expiry take it)
    S-C      users S, shop S, category S, subcategory S, request S, conversation X     an unconverted request
    toggles  users S, shop S, conversation X     close, reopen and read acknowledgements (access is judged
                                        again after the locks, so a participant who just lost access cannot
                                        make one last change)

Shares are `FOR SHARE ... ORDER BY id`, as in `orders.checkout._share`. Row locks are never taken through a join.
Holding the explicit share first means Django's deferred foreign-key check at commit asks for a lock already
held. Nothing else locks a conversation, and a conversation lock is the last one taken, so no other writer can
wait for something a messaging transaction holds exclusively. That is an argument from the code, not a proof:
`test_concurrency.py` and `test_lock_audit.py` are the evidence. A deadlock PostgreSQL still finds is retried
once, then answered as `409 try_again`."""

from dataclasses import dataclass

from django.db import OperationalError, connection, transaction

from accounts.models import User
from artisans.models import ApprovedSpecialty, BusinessProfile, Product
from catalog.models import Category, Subcategory
from customorders.models import CustomRequest
from orders.models import Cart, Order
from orders.services import Conflict

from .models import Conversation

DEADLOCK = "40P01"

# The declared sequences, as (table, mode). The audit test compares the SQL of real sends against these;
# a bracketed step is optional.
CART, USER, SHOP = ("orders_cart", "X"), ("accounts_user", "S"), ("artisans_businessprofile", "S")
CAT, SUB = ("catalog_category", "S"), ("catalog_subcategory", "S")
PRODUCT, ORDER, REQUEST = ("artisans_product", "S"), ("orders_order", "S"), ("customorders_customrequest", "S")
CONVERSATION = ("messaging_conversation", "X")
SEQUENCES = {
    "G": [USER, SHOP, CAT, SUB, CONVERSATION],
    "P": [USER, SHOP, PRODUCT, CAT, SUB, CONVERSATION],
    "O": [ORDER, USER, SHOP, CONVERSATION],
    "O+catalog": [ORDER, USER, SHOP, CAT, SUB, CONVERSATION],
    "O+request": [ORDER, USER, SHOP, REQUEST, CONVERSATION],
    "C": [USER, SHOP, CAT, SUB, REQUEST, CONVERSATION],
    "toggle": [USER, SHOP, CONVERSATION],
}  # fmt: skip


class Stale(Exception):
    """The state looked at before the locks is not the state under them (a request became an order, or another
    transaction created the conversation first): roll back and plan again."""


@dataclass
class Plan:
    """What an unlocked look decided. Nothing in it is trusted after the locks: every rule is read again."""

    sequence: str  # G, P, O, C or toggle
    kind: str = "shop"
    origin: str = "slug"
    side: str = "customer"
    customer_id: int = 0
    shop_id: int = 0
    owner_id: int = 0
    request_id: int | None = None
    subcategory_id: int | None = None  # of the request, for S-C
    order_id: int | None = None  # the order a message references (or the order a conversation starts from)
    product_id: int | None = None
    existing_pk: int | None = None
    by_slug: bool = False  # a Customer creating a conversation by shop slug: the cart lock and the daily cap


def share(model, ids):
    """FOR SHARE, which Django cannot express: writers wait, other readers of the same row do not."""
    ids = sorted({i for i in ids if i is not None})
    if ids:
        with connection.cursor() as cursor:
            table = connection.ops.quote_name(model._meta.db_table)
            cursor.execute(f"SELECT id FROM {table} WHERE id = ANY(%s) ORDER BY id FOR SHARE", [ids])


def lock_cart(user_id):
    Cart.objects.get_or_create(user_id=user_id)
    Cart.objects.select_for_update().get(user_id=user_id)


def lock_catalog(shop_id, subcategory_ids=()):
    """Every category, then every subcategory, of the shop's approved specialties (and `subcategory_ids`), each
    ascending: availability of a shop is derived from them, and a catalog change takes one of these rows
    exclusively. Never one pair at a time: that would cross a category reorder, which locks siblings ascending.
    Specialties are only ever added (never deleted), so one added after this read can only make a message that
    is refused now succeed a moment later."""
    rows = list(ApprovedSpecialty.objects.filter(profile_id=shop_id).values_list("subcategory_id", "subcategory__category_id"))
    extra = list(Subcategory.objects.filter(pk__in=[s for s in subcategory_ids if s]).values_list("pk", "category_id"))
    rows += extra
    share(Category, [c for _, c in rows])
    share(Subcategory, [s for s, _ in rows])


def acquire(plan):
    """Takes the locks of the plan's sequence and returns the locked `Conversation`, or None when the
    conversation does not exist yet (the caller then creates it, which locks it by insertion)."""
    if plan.by_slug:
        lock_cart(plan.customer_id)
    if plan.sequence == "O":
        share(Order, [plan.order_id])
    share(User, [plan.customer_id, plan.owner_id])
    share(BusinessProfile, [plan.shop_id])
    if plan.sequence == "G":
        lock_catalog(plan.shop_id)
    elif plan.sequence == "P":
        share(Product, [plan.product_id])
        lock_catalog(plan.shop_id, Product.objects.filter(pk=plan.product_id).values_list("subcategory_id", flat=True))
    elif plan.sequence == "C":
        lock_catalog_of(plan.subcategory_id)
        share(CustomRequest, [plan.request_id])
    elif plan.sequence == "O":
        if plan.kind == "shop":
            if Order.objects.filter(pk=plan.order_id, status__in=Order.TERMINAL).exists():  # the order is now fixed
                lock_catalog(plan.shop_id)  # a general rule applies, so the shop's availability matters
        elif plan.existing_pk is None:
            share(CustomRequest, [plan.request_id])  # the new conversation's foreign key to the request
    return lock_existing(plan)


def lock_catalog_of(subcategory_id):
    rows = list(Subcategory.objects.filter(pk=subcategory_id).values_list("pk", "category_id"))
    share(Category, [c for _, c in rows])
    share(Subcategory, [s for s, _ in rows])


def acquire_toggle(plan):
    share(User, [plan.customer_id, plan.owner_id])
    share(BusinessProfile, [plan.shop_id])
    return lock_existing(plan)


def lock_existing(plan):
    rows = Conversation.objects.select_for_update(of=("self",))
    if plan.existing_pk is not None:
        return rows.filter(pk=plan.existing_pk).first()
    if plan.kind == "custom":
        return rows.filter(kind="custom", request_id=plan.request_id).first()
    return rows.filter(kind="shop", customer_id=plan.customer_id, shop_id=plan.shop_id).first()


def is_deadlock(error):
    return getattr(error.__cause__, "sqlstate", None) == DEADLOCK


def run(plan, work):
    """`plan()` looks without locks; `work(plan)` runs in a transaction and takes the locks. One retry after a
    `Stale` plan and one after a deadlock PostgreSQL detected; then `409 try_again`. The retry is a backstop,
    not a substitute for the lock order."""
    stale = deadlocks = 0
    while True:
        chosen = plan()
        try:
            with transaction.atomic():
                return work(chosen)
        except Stale:
            stale += 1
            if stale > 1:
                raise Conflict("Try again.", code="try_again")
        except OperationalError as error:
            if not is_deadlock(error):
                raise
            deadlocks += 1
            if deadlocks > 1:
                raise Conflict("Try again.", code="try_again")
