"""Lock sequences for reports and review moderation (Stage 12.4). One global order, the one checkout, messaging and
reviews already follow, extended by the two new resources at the end:

    cart X  ->  accounts S (one statement, ascending)  ->  shop S  ->  product S  ->  categories S, subcategories S
            ->  review (S to file a report, X to hide, restore or republish)  ->  report X

A flow takes the prefix of that list it needs and never goes back. `SEQUENCES` is what `test_lock_audit.py` compares
with the SQL of the real services:

    file         cart X (the reporter's: it serialises that reporter's filings, so the daily quota and the cooldown are
                 counted exactly), the reporter's account and the target owner's S, shop S, [product S], the shop's
                 approved categories and subcategories S, [review S]. Nothing is locked for a replay beyond cart and
                 account. The visibility of the target is judged again after these locks.
    withdraw     cart X, the reporter S, report X (the same serialisation point as filing, so a withdrawal and a new
                 filing by the reporter are ordered)
    hide/restore the Super Admin and the review's author S, review X (the same two locks, in the same order, as the
                 author's own edit, withdrawal and republication in `reviews.services`)
    resolve      the Super Admin, the reporter and the target's owner or author S, [shop S], [product S], the review (S,
                 or X when the resolution hides it), then report X last. The report is looked at without a lock first
                 only to learn its target; the target of a report never changes, so nothing found there can go stale.

Shares are `FOR SHARE ... ORDER BY id`. A republication takes the author's account and the review `X` as it always
did (`reviews.services.LOCKS` is unchanged) and then only *reads* the open reports of the review: a report is filed
only while it holds the review's `S`, so the two cannot both succeed (the database trigger is the backstop).

What is serialised and what is not. A filing is ordered against the target's visibility changes that take one of
these rows exclusively: a product edit, removal or restoration, a shop restriction or an owner suspension, a review
hide, restore or withdrawal. A specialty approved after the catalog read is not waited for (specialties are only ever
added, so the effect is that a filing refused a moment ago would be accepted a moment later), and nothing is claimed
about what no flow here locks. These sequences are tested, not proven free of deadlocks."""

from django.db import connection

from accounts.models import User
from artisans.models import ApprovedSpecialty
from catalog.models import Category, Subcategory
from orders.models import Cart
from reviews.models import Review

CART, USER, SHOP = ("orders_cart", "X"), ("accounts_user", "S"), ("artisans_businessprofile", "S")
PRODUCT, CAT, SUB = ("artisans_product", "S"), ("catalog_category", "S"), ("catalog_subcategory", "S")
REVIEW_S, REVIEW_X, REPORT = ("reviews_review", "S"), ("reviews_review", "X"), ("moderation_report", "X")
SEQUENCES = {
    "replay": [CART, USER],
    "file:product": [CART, USER, SHOP, PRODUCT, CAT, SUB],
    "file:shop": [CART, USER, SHOP, CAT, SUB],
    "file:review": [CART, USER, SHOP, PRODUCT, CAT, SUB, REVIEW_S],
    "withdraw": [CART, USER, REPORT],
    "review": [USER, REVIEW_X],  # hide and restore
    "resolve:review": [USER, REVIEW_S, REPORT],  # dismissed, or closed on the evidence of an existing hide
    "resolve:review-hide": [USER, REVIEW_X, REPORT],  # the same transaction hides the review
    "resolve:product": [USER, SHOP, PRODUCT, REPORT],
    "resolve:shop": [USER, SHOP, REPORT],
}  # fmt: skip
ORDER = ["orders_cart", "accounts_user", "artisans_businessprofile", "artisans_product", "catalog_category", "catalog_subcategory", "reviews_review", "moderation_report"]


def share(model, ids):
    """FOR SHARE, which Django cannot express: writers wait, other readers of the same row do not."""
    ids = sorted({i for i in ids if i is not None})
    if ids:
        with connection.cursor() as cursor:
            table = connection.ops.quote_name(model._meta.db_table)
            cursor.execute(f"SELECT id FROM {table} WHERE id = ANY(%s) ORDER BY id FOR SHARE", [ids])


def lock_cart(user_id):
    """The Customer's serialisation point. Created if missing, so Artisans and Drivers, who are Customers too, work."""
    Cart.objects.get_or_create(user_id=user_id)
    Cart.objects.select_for_update().get(user_id=user_id)


def lock_catalog(shop_id, subcategory_ids=()):
    """Every category, then every subcategory, of the shop's approved specialties and of `subcategory_ids`, each
    ascending: the visibility of a shop and of its products is derived from them, and a catalog change takes one of
    these rows exclusively. Never one pair at a time: that would cross a category reorder, which locks siblings
    ascending."""
    rows = list(ApprovedSpecialty.objects.filter(profile_id=shop_id).values_list("subcategory_id", "subcategory__category_id"))
    rows += list(Subcategory.objects.filter(pk__in=[s for s in subcategory_ids if s]).values_list("pk", "category_id"))
    share(Category, [c for _, c in rows])
    share(Subcategory, [s for s, _ in rows])


def lock_users(ids):
    share(User, ids)


def lock_review(review_id, exclusive):
    """The review row, locked and returned (None when there is none)."""
    if exclusive:
        return Review.objects.select_for_update().filter(pk=review_id).first()
    share(Review, [review_id])
    return Review.objects.filter(pk=review_id).first()
