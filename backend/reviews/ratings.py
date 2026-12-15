"""Product rating aggregates, computed by query from the public reviews: there is no stored counter. A review counts
only when it is neither withdrawn nor hidden (`models.PUBLIC`); the product's own visibility is `public_products()`,
which callers apply as they always did. The average is exact for ordering and filtering and shown to one decimal."""

from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Avg, Count, F, OuterRef, Subquery
from django.db.models.functions import Coalesce

from .models import PUBLIC, Review

ONE = Decimal("0.1")


def public_reviews():
    return Review.objects.filter(PUBLIC)


def annotate(products):
    """`rating_avg` (exact, null when unrated) and `rating_count` on a product queryset, in two subqueries
    over the public reviews of each product: no join, so no other count is distorted."""
    rows = public_reviews().filter(product=OuterRef("pk")).order_by().values("product")
    return products.annotate(
        rating_avg=Subquery(rows.annotate(a=Avg("rating")).values("a")),
        rating_count=Coalesce(Subquery(rows.annotate(c=Count("pk")).values("c")), 0),
    )


def order_by_rating():
    """Highest average first, then most reviews, then the newest product: unrated products last, no ties."""
    return (F("rating_avg").desc(nulls_last=True), F("rating_count").desc(), "-id")


def shown(average):
    """The average as displayed: one decimal, half up, from the exact value. None when there is none."""
    return None if average is None else float(Decimal(average).quantize(ONE, rounding=ROUND_HALF_UP))


def summary(product):
    """The rating of an annotated product, for lists."""
    return {"average": shown(product.rating_avg), "count": product.rating_count}


def distribution(product_id):
    """The detail's rating: average, count and the five counts, from one grouped query."""
    counts = {n: 0 for n in range(1, 6)}
    for row in public_reviews().filter(product_id=product_id).order_by().values("rating").annotate(n=Count("pk")):
        counts[row["rating"]] = row["n"]
    total = sum(counts.values())
    exact = Decimal(sum(n * c for n, c in counts.items())) / total if total else None
    return {"average": shown(exact), "count": total, "distribution": {str(n): c for n, c in counts.items()}}
