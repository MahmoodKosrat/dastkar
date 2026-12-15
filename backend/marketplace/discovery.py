"""Customer discovery: one filtered, sorted, paginated product query over `public_products()`.

Nothing here decides visibility. Attribute filters use exact definition and option ids taken
from the effective schema (`filter_definitions`), never the reusable keys.
"""

from decimal import Decimal, InvalidOperation

from django.db.models import Exists, F, OuterRef, Q
from django.db.models.functions import Coalesce
from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail

from artisans.models import Product, ProductAttributeValue
from artisans.products import public_list_item, public_products
from catalog.attributes import _num, effective_definitions
from catalog.models import AttributeDefinition as D, AttributeOption as O, Category, Subcategory
from dastkar.params import whole
from dastkar.search import search_q
from reviews import ratings

T = D.Type
FILTERABLE = {T.BOOLEAN, T.SINGLE, T.MULTIPLE, T.NUMBER, T.MEASUREMENT}
MAX_PRICE = 100_000_000
MAX_ATTRS = 8
SORTS = {"newest": ("-published_at", "-id"), "price_asc": ("effective", "id"), "price_desc": ("-effective", "-id"), "rating": None}
NAMES = [f"{r}__name_{l}" for r in ("subcategory", "subcategory__category") for l in ("en", "ckb", "ar")]
SEARCH_FIELDS = ["title", "description", "profile__business_name", *NAMES]


def bad(field, code, message="Invalid."):
    raise serializers.ValidationError({field: [ErrorDetail(message, code=code)]})


def _int(q, name, high=None):
    raw = q.get(name)
    if raw in (None, ""):
        return None
    if not raw.isascii() or not raw.isdigit() or (high is not None and whole(raw, name) > high):
        bad(name, "invalid", "A whole number.")
    return whole(raw, name)


def _flag(q, name):
    raw = q.get(name)
    if raw in (None, ""):
        return None
    if raw not in ("true", "false"):
        bad(name, "invalid", "Use true or false.")
    return raw == "true"


def _scope(q):
    """The category and subcategory named by the request, which must be public and related."""
    cid, sid = _int(q, "category"), _int(q, "subcategory")
    category = subcategory = None
    if sid is not None:
        subcategory = Subcategory.objects.select_related("category").filter(
            pk=sid, is_active=True, archived_at=None, category__is_active=True, category__archived_at=None
        ).first()  # fmt: skip
        if subcategory is None:
            bad("subcategory", "unknown_subcategory", "No such subcategory.")
        if cid is not None and cid != subcategory.category_id:
            bad("subcategory", "not_in_category", "The subcategory is not in that category.")
        category = subcategory.category
    elif cid is not None:
        category = Category.objects.filter(pk=cid, is_active=True, archived_at=None).first()
        if category is None:
            bad("category", "unknown_category", "No such category.")
    return category, subcategory


# --- Attribute filters --------------------------------------------------------------------------


def filter_definitions(category, subcategory):
    """The definitions a customer may filter by here: those of the category, plus the
    subcategory's own when one is chosen. Active and unarchived only; options likewise."""
    if subcategory is not None:
        rows = effective_definitions(subcategory)
    elif category is not None:
        rows = list(
            D.objects.filter(category=category, is_active=True, archived_at=None)
            .prefetch_related("options")
            .order_by("display_order", "id")
        )
        for d in rows:
            d.usable = [o for o in d.options.all() if o.is_active and o.archived_at is None]
        return [d for d in rows if d.type in FILTERABLE and (d.type not in (T.SINGLE, T.MULTIPLE) or d.usable)]
    else:
        return []
    return [d for d in rows if d.type in FILTERABLE and (d.type not in (T.SINGLE, T.MULTIPLE) or list(d.options.all()))]


def filter_schema(category, subcategory, lang):
    def pick(o, prefix):
        return getattr(o, f"{prefix}_{lang}") or getattr(o, f"{prefix}_en")

    out = []
    for d in filter_definitions(category, subcategory):
        options = getattr(d, "usable", None)
        options = list(d.options.all()) if options is None else options
        out.append({
            "id": d.pk, "type": d.type, "label": pick(d, "label"), "unit": d.unit,
            "min": _num(d.min_value), "max": _num(d.max_value),
            "options": [{"id": o.pk, "label": pick(o, "label")} for o in options] if d.type in (T.SINGLE, T.MULTIPLE) else [],
        })  # fmt: skip
    return out


def _decimal(text, field):
    try:
        number = Decimal(text)
    except InvalidOperation:
        bad(field, "invalid", "A number.")
    if not number.is_finite() or abs(number) > Decimal("1000000000"):
        bad(field, "invalid", "A number.")
    return number


def _attribute_filters(q, category, subcategory):
    """`attr=<definition id>:<value>`, repeated, combined with AND. Choice: option ids joined by
    commas (any of them); boolean: true or false; number and measurement: `min~max`, either optional."""
    raws = q.getlist("attr")
    if not raws:
        return []
    if len(raws) > MAX_ATTRS:
        bad("attr", "too_many", "Too many attribute filters.")
    allowed = {d.pk: d for d in filter_definitions(category, subcategory)}
    seen, out = set(), []
    for raw in raws:
        head, _, spec = raw.partition(":")
        if not (head.isascii() and head.isdigit()) or not spec:
            bad("attr", "invalid", "Use <definition>:<value>.")
        d = allowed.get(whole(head, "attr"))
        if d is None:
            bad("attr", "unknown_attribute", "Not a filter of this category.")
        if d.pk in seen:
            bad("attr", "duplicate", "One filter per attribute.")
        seen.add(d.pk)
        if d.type == T.BOOLEAN:
            if spec not in ("true", "false"):
                bad("attr", "invalid", "Use true or false.")
            cond = {"bool_value": spec == "true"}
        elif d.type in (T.SINGLE, T.MULTIPLE):
            ids = spec.split(",")
            if any(not (i.isascii() and i.isdigit()) for i in ids) or len(set(ids)) != len(ids):
                bad("attr", "invalid_option", "Choose options by id.")
            usable = {o.pk for o in (getattr(d, "usable", None) or d.options.all()) if o.is_active and o.archived_at is None}
            chosen = [whole(i, "attr") for i in ids]
            if any(i not in usable for i in chosen):
                bad("attr", "invalid_option", "An option is not available.")
            cond = {"options__in": chosen}
        else:
            low, sep, high = spec.partition("~")
            if not sep or not (low or high):
                bad("attr", "invalid", "Use min~max.")
            cond = {}
            if low:
                cond["number_value__gte"] = _decimal(low, "attr")
            if high:
                cond["number_value__lte"] = _decimal(high, "attr")
            if low and high and cond["number_value__gte"] > cond["number_value__lte"]:
                bad("attr", "invalid_range", "The minimum is above the maximum.")
        out.append((d, cond))
    return out


# --- The query -------------------------------------------------------------------------------------


def discover(q):
    """The filtered, ordered queryset for `GET /api/products/` (query parameters `q`)."""
    category, subcategory = _scope(q)
    low, high = _int(q, "min_price", MAX_PRICE), _int(q, "max_price", MAX_PRICE)
    if low is not None and high is not None and low > high:
        bad("min_price", "invalid_range", "The minimum is above the maximum.")
    sort = q.get("sort", "newest")
    if sort not in SORTS:
        bad("sort", "invalid", "Use newest, price_asc, price_desc or rating.")
    mode = q.get("mode")
    if mode not in (None, "", "ready_made", "made_to_order"):
        bad("mode", "invalid", "Use ready_made or made_to_order.")
    customizable, available = _flag(q, "customizable"), _flag(q, "available")
    minimum = _int(q, "min_rating", 5)
    if minimum is not None and minimum < 1:
        bad("min_rating", "invalid", "From 1 to 5.")
    attributes = _attribute_filters(q, category, subcategory)
    text = search_q(q.get("search"), SEARCH_FIELDS)

    rows = ratings.annotate(public_products().annotate(effective=Coalesce("discount_price_iqd", "price_iqd")))
    if minimum is not None:
        rows = rows.filter(rating_avg__gte=minimum)  # the exact average; an unrated product never qualifies
    if subcategory is not None:
        rows = rows.filter(subcategory=subcategory)
    elif category is not None:
        rows = rows.filter(subcategory__category=category)
    if low is not None:
        rows = rows.filter(effective__gte=low)
    if high is not None:
        rows = rows.filter(effective__lte=high)
    for param, lookup in (("city", "profile__city__icontains"), ("district", "profile__district__icontains")):
        if q.get(param, "").strip():
            rows = rows.filter(**{lookup: q[param].strip()})
    if mode:
        rows = rows.filter(production_mode=mode)
    if customizable is not None:
        rows = rows.filter(is_customizable=customizable)
    if available is True:
        rows = rows.filter(is_available=True).filter(Q(production_mode="made_to_order") | Q(stock_quantity__gt=F("reserved_quantity")))
    elif available is False:
        rows = rows.exclude(is_available=True, production_mode="made_to_order").exclude(is_available=True, stock_quantity__gt=F("reserved_quantity"))
    for d, cond in attributes:
        rows = rows.filter(Exists(ProductAttributeValue.objects.filter(product=OuterRef("pk"), definition=d, **cond)))
    if text is not None:
        rows = rows.filter(text)
    order = ratings.order_by_rating() if sort == "rating" else SORTS[sort]
    return rows.select_related("subcategory__category", "profile").prefetch_related("images").order_by(*order)


def discovery_item(p, request, lang):
    from artisans.shop import shop_state

    item = public_list_item(p, request, lang)
    item["rating"] = ratings.summary(p)  # `p` was annotated by `discover` or `ratings.annotate`
    item["shop"] = {
        "slug": p.profile.slug, "business_name": p.profile.business_name,
        "city": p.profile.city, "district": p.profile.district, "state": shop_state(p.profile)["state"],
    }  # fmt: skip
    return item
