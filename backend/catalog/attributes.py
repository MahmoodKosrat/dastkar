"""Product attribute definitions: the effective schema of a subcategory, validation of
product values against it, and the Super Admin's changes to definitions and options.

Rules (docs/catalog.md): the key and the scope of a definition never change once values
exist, the type and unit neither; nothing is deleted, only archived; stored values of
archived definitions and options are kept but not shown and cannot be chosen again.
"""

import re
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail

from accounts.models import AuditLog

from .models import (
    LANGUAGES, AttributeDefinition as D, AttributeOption as O, Category, Subcategory, normalise,
)

T = D.Type
TEXT, CHOICE = {T.SHORT_TEXT, T.LONG_TEXT}, {T.SINGLE, T.MULTIPLE}
NUMERIC = {T.NUMBER, T.MEASUREMENT}
DEFAULT_MAX = {T.SHORT_TEXT: 200, T.LONG_TEXT: 2000}
DEFAULT_RANGE = (Decimal("0"), Decimal("1000000000"))
KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}\Z")


def fail(field, code, message="Invalid."):
    raise serializers.ValidationError({field: [ErrorDetail(message, code=code)]})


# --- The effective schema ------------------------------------------------------------------


def effective_definitions(subcategory):
    """Active, unarchived definitions of the category, then of the subcategory, each in
    display order. Options are only the ones that can be chosen now."""
    usable = O.objects.filter(is_active=True, archived_at=None)
    rows = (
        D.objects.filter(is_active=True, archived_at=None)
        .filter(Q(category_id=subcategory.category_id) | Q(subcategory_id=subcategory.pk))
        .prefetch_related(Prefetch("options", queryset=usable))
    )
    return sorted(rows, key=lambda d: (d.subcategory_id is not None, d.display_order, d.id))


def _labels(obj, prefix):
    return {lang: getattr(obj, f"{prefix}_{lang}") for lang in LANGUAGES}


def schema_data(definitions):
    """What the product editor renders. Nothing here is specific to any category."""
    return [
        {
            "key": d.key, "type": d.type, "required": d.is_required, "unit": d.unit,
            "min": _num(d.min_value), "max": _num(d.max_value), "max_length": d.max_length,
            "scope": "subcategory" if d.subcategory_id else "category",
            "labels": _labels(d, "label"), "help": _labels(d, "help"),
            "options": [{"key": o.key, "labels": _labels(o, "label")} for o in d.options.all()],
        }
        for d in definitions
    ]  # fmt: skip


def _num(value):
    if value is None:
        return None
    return int(value) if value == value.to_integral_value() else float(value)


# --- Values --------------------------------------------------------------------------------


def _clean(d, value, kept):
    """One supplied value, checked against its definition. None means 'clear it'.
    `kept` are option keys the product already holds (they may be resent even if archived)."""
    if value is None or value == "" or value == []:
        return None
    if d.type in TEXT:
        if not isinstance(value, str):
            raise ValueError("invalid_type")
        text = normalise(value) if d.type == T.SHORT_TEXT else value.strip()
        if len(text) > (d.max_length or DEFAULT_MAX[d.type]):
            raise ValueError("max_length")
        return text or None
    if d.type in NUMERIC:
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise ValueError("invalid_type")
        try:
            number = Decimal(str(value))
        except InvalidOperation:
            raise ValueError("invalid_type") from None
        low, high = (d.min_value if d.min_value is not None else DEFAULT_RANGE[0]), (
            d.max_value if d.max_value is not None else DEFAULT_RANGE[1]
        )
        if not number.is_finite() or number != number.quantize(Decimal("0.001")):
            raise ValueError("invalid_type")
        if not low <= number <= high:
            raise ValueError("out_of_range")
        return number
    if d.type == T.BOOLEAN:
        if not isinstance(value, bool):
            raise ValueError("invalid_type")
        return value
    keys = value if d.type == T.MULTIPLE else [value]
    if not isinstance(keys, list) or any(not isinstance(k, str) for k in keys):
        raise ValueError("invalid_type")
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate")
    allowed = {o.key for o in d.options.all()} | set(kept)
    if any(k not in allowed for k in keys):
        raise ValueError("invalid_option")
    return keys


def validate_values(subcategory, supplied, held=None):
    """Cleans a dict {key: value} for `subcategory`. Unknown keys, wrong types, unusable
    options and out-of-range numbers are refused, drafts included. `held` maps a definition
    **id** to the option keys the product holds for exactly that definition (see
    `held_options`): a selection held under another or an archived definition authorises
    nothing here. Returns {definition: cleaned or None}."""
    definitions = {d.key: d for d in effective_definitions(subcategory)}
    cleaned, errors = {}, {}
    for key, value in supplied.items():
        d = definitions.get(key)
        if d is None:
            errors[f"attributes.{key}"] = [ErrorDetail("Not an attribute of this subcategory.", "unknown_attribute")]
            continue
        try:
            cleaned[d] = _clean(d, value, (held or {}).get(d.pk, ()))
        except ValueError as e:
            errors[f"attributes.{key}"] = [ErrorDetail("Invalid value.", str(e))]
    if errors:
        raise serializers.ValidationError(errors)
    return cleaned


def stored(product):
    """{key: python value} of the values of the product's current effective definitions."""
    definitions = {d.pk: d for d in effective_definitions(product.subcategory)}
    out = {}
    for v in product.values.all():
        d = definitions.get(v.definition_id)
        if d is None:
            continue  # kept in the database, not shown: another subcategory or archived
        out[d.key] = _read(d, v)
    return out


def _read(d, v):
    if d.type in TEXT:
        return v.text_value
    if d.type in NUMERIC:
        return _num(v.number_value)
    if d.type == T.BOOLEAN:
        return v.bool_value
    keys = [o.key for o in v.options.all()]
    return keys if d.type == T.MULTIPLE else (keys[0] if keys else None)


def held_options(product):
    """{definition id: option keys} the product holds, archived ones included. Keyed by the
    definition's id, not its reusable key: a key can be reused after archiving, and
    historical eligibility must not move to the new definition."""
    out = {}
    for v in product.values.prefetch_related("options"):
        out[v.definition_id] = [o.key for o in v.options.all()]
    return out


def missing_required(product):
    """Keys of required current definitions the product has no value for."""
    have = set(stored(product))
    return [d.key for d in effective_definitions(product.subcategory) if d.is_required and d.key not in have]


def apply_values(product, cleaned):
    """Writes cleaned values (None deletes). Call inside the product's transaction."""
    from artisans.models import ProductAttributeValue  # late: artisans imports this app

    for d, value in cleaned.items():
        row = ProductAttributeValue.objects.filter(product=product, definition=d).first()
        if value is None:
            if row:
                row.delete()
            continue
        row = row or ProductAttributeValue.objects.create(product=product, definition=d)
        row.text_value = value if d.type in TEXT else ""
        row.number_value = value if d.type in NUMERIC else None
        row.bool_value = value if d.type == T.BOOLEAN else None
        row.save()
        if d.type in CHOICE:
            # Only options of this exact definition, and only usable ones, or ones this row already
            # holds (a historical selection may stay; once removed it cannot come back).
            held = row.options.values_list("pk", flat=True)
            chosen = O.objects.filter(definition=d, key__in=value).filter(
                Q(is_active=True, archived_at=None) | Q(pk__in=list(held))
            )
            if chosen.count() != len(value):
                fail(f"attributes.{d.key}", "invalid_option", "An option is not available.")
            row.options.set(chosen)


def public_attributes(product, lang):
    """The values to show a customer, in schema order, labelled in `lang` (English when blank)."""
    have = {v.definition_id: v for v in product.values.prefetch_related("options")}
    out = []
    for d in effective_definitions(product.subcategory):
        v = have.get(d.pk)
        if v is None:
            continue
        value = _read(d, v)
        if value in (None, "", []):
            continue
        shown = value
        if d.type in CHOICE:
            names = {o.key: _pick(o, "label", lang) for o in v.options.all()}
            shown = [names.get(k, k) for k in value] if d.type == T.MULTIPLE else names.get(value, value)
        out.append({"key": d.key, "label": _pick(d, "label", lang), "type": d.type, "unit": d.unit, "value": shown})
    return out


def _pick(obj, prefix, lang):
    return getattr(obj, f"{prefix}_{lang}") or getattr(obj, f"{prefix}_en")


# --- Super Admin: definitions and options -----------------------------------------------------

A = AuditLog.Action
EDITABLE = [
    *(f"label_{lang}" for lang in LANGUAGES), *(f"help_{lang}" for lang in LANGUAGES),
    "is_required", "unit", "min_value", "max_value", "max_length", "display_order", "is_active",
]  # fmt: skip


def _scope_category_id(d):
    return d.category_id or d.subcategory.category_id


def _lock_scope(category_id):
    """Serialises schema changes with publishing in the same category (products lock first)."""
    Category.objects.select_for_update().filter(pk=category_id).first()


def _audit(actor, d, action, changes):
    AuditLog.objects.create(
        actor=actor, object_type="attributedefinition", object_id=d.pk, action=action,
        changes={"key": d.key, **changes},
    )  # fmt: skip


def _state(d):
    s = {f: getattr(d, f) for f in EDITABLE}
    s["min_value"], s["max_value"] = _num(d.min_value), _num(d.max_value)
    s["archived"] = d.is_archived
    return s


def _key_conflict(key, category_id=None, subcategory=None, exclude=None):
    """A key must be unique among the definitions that can apply to one product."""
    if category_id is not None:  # a category-wide key must not clash below it either
        scope = Q(category_id=category_id) | Q(subcategory__category_id=category_id)
    else:
        scope = Q(subcategory=subcategory) | Q(category_id=subcategory.category_id)
    rows = D.objects.filter(scope, key=key, archived_at=None)
    return (rows.exclude(pk=exclude.pk) if exclude else rows).exists()


def _check_shape(d, options_active=0):
    """The settings that only make sense together."""
    if d.type == T.MEASUREMENT and not d.unit.strip():
        fail("unit", "required", "A measurement needs a unit.")
    if d.type != T.MEASUREMENT and d.unit:
        fail("unit", "not_applicable", "Only a measurement has a unit.")
    if d.type not in NUMERIC and (d.min_value is not None or d.max_value is not None):
        fail("min_value", "not_applicable", "Only numbers have limits.")
    if d.type not in TEXT and d.max_length is not None:
        fail("max_length", "not_applicable", "Only text has a length limit.")
    if d.min_value is not None and d.max_value is not None and d.min_value > d.max_value:
        fail("max_value", "range", "The maximum is below the minimum.")
    if d.is_active:
        for lang in ("ckb", "ar"):
            if not getattr(d, f"label_{lang}"):
                fail(f"label_{lang}", "required_to_activate", "Required before activating.")
        if d.type in CHOICE and not options_active:
            fail("is_active", "needs_options", "Add at least one option before activating.")


def _save(d, **kw):
    try:
        with transaction.atomic():
            d.save(**kw)
    except IntegrityError:
        fail("non_field_errors", "conflict", "These details clash with another record.")


def _normalise(d):
    for lang in LANGUAGES:
        setattr(d, f"label_{lang}", normalise(getattr(d, f"label_{lang}")))
        setattr(d, f"help_{lang}", normalise(getattr(d, f"help_{lang}")))
    d.unit = normalise(d.unit)


@transaction.atomic
def create_definition(actor, data):
    data = dict(data)
    category, subcategory = data.pop("category", None), data.pop("subcategory", None)
    key = data.pop("key")
    if (category is None) == (subcategory is None):
        fail("category", "one_scope", "Give a category or a subcategory, not both.")
    parent = get_object_or_404(Category, pk=category) if category else get_object_or_404(Subcategory, pk=subcategory)
    category_id = parent.pk if category else parent.category_id
    _lock_scope(category_id)
    if parent.archived_at:
        fail("category", "archived", "The scope is archived.")
    if _key_conflict(key, category_id=category, subcategory=None if category else parent):
        fail("key", "duplicate_key", "This key is already used here.")
    d = D(key=key, **({"category": parent} if category else {"subcategory": parent}), **data)
    if d.type in CHOICE and d.is_active:
        fail("is_active", "needs_options", "Add options first, then activate.")
    _normalise(d)
    _check_shape(d)
    _save(d)
    _audit(actor, d, A.ATTRIBUTE_CREATED, {"scope": ["category", parent.pk] if category else ["subcategory", parent.pk], "type": d.type})
    return d


@transaction.atomic
def update_definition(actor, pk, data):
    d = get_object_or_404(D.objects.select_related("subcategory"), pk=pk)
    _lock_scope(_scope_category_id(d))
    d = D.objects.select_for_update().get(pk=pk)
    if d.is_archived:
        fail("non_field_errors", "archived", "Restore it before editing.")
    before = _state(d)
    used = d.product_values.exists()
    for name in ("type", "unit"):  # these change the meaning of stored values
        if name in data and data[name] != getattr(d, name) and used:
            fail(name, "in_use", "Values exist: archive this definition and create a new one.")
    if "type" in data and d.options.exists() and data["type"] not in CHOICE:
        fail("type", "in_use", "Remove its options first: archive it and create a new one.")
    for name, value in data.items():
        setattr(d, name, value)
    _normalise(d)
    _check_shape(d, d.options.filter(is_active=True, archived_at=None).count())
    _save(d)
    changes = {k: [before[k], v] for k, v in _state(d).items() if before[k] != v}
    if changes:
        _audit(actor, d, A.ATTRIBUTE_UPDATED, changes)
    return d


@transaction.atomic
def set_archived(actor, pk, archived):
    d = get_object_or_404(D.objects.select_related("subcategory"), pk=pk)
    _lock_scope(_scope_category_id(d))
    d = D.objects.select_for_update().get(pk=pk)
    if archived == d.is_archived:
        fail("non_field_errors", "already_archived" if archived else "not_archived", "Nothing to change.")
    if not archived and _key_conflict(d.key, d.category_id, d.subcategory, exclude=d):
        fail("key", "duplicate_key", "Another definition now uses this key.")
    d.archived_at = timezone.now() if archived else None
    _save(d, update_fields=["archived_at"])
    _audit(actor, d, A.ATTRIBUTE_ARCHIVED if archived else A.ATTRIBUTE_RESTORED, {})
    return d


def _option_audit(actor, d, what, option, changes):
    _audit(actor, d, A.ATTRIBUTE_UPDATED, {"option": [what, option.key], **changes})


@transaction.atomic
def create_option(actor, definition_pk, data):
    d = get_object_or_404(D.objects.select_related("subcategory"), pk=definition_pk)
    _lock_scope(_scope_category_id(d))
    d = D.objects.select_for_update().get(pk=definition_pk)
    if d.type not in CHOICE:
        fail("non_field_errors", "not_a_choice", "Only selections have options.")
    if d.is_archived:
        fail("non_field_errors", "archived", "Restore it before editing.")
    data = dict(data)
    key = data.pop("key")
    if d.options.filter(key=key).exists():
        fail("key", "duplicate_key", "This option key is already used.")
    o = O(definition=d, key=key, **data)
    o.label_en, o.label_ckb, o.label_ar = (normalise(x) for x in (o.label_en, o.label_ckb, o.label_ar))
    try:
        with transaction.atomic():
            o.save()
    except IntegrityError:
        fail("non_field_errors", "conflict", "These details clash with another record.")
    _option_audit(actor, d, "added", o, {})
    return o


@transaction.atomic
def update_option(actor, pk, data, archived=None):
    o = get_object_or_404(O.objects.select_related("definition__subcategory"), pk=pk)
    _lock_scope(_scope_category_id(o.definition))
    o = O.objects.select_for_update().select_related("definition").get(pk=pk)
    before = {f: getattr(o, f) for f in ("label_en", "label_ckb", "label_ar", "display_order", "is_active")}
    before["archived"] = o.archived_at is not None
    for name, value in data.items():
        setattr(o, name, normalise(value) if name.startswith("label_") else value)
    if archived is not None:
        o.archived_at = timezone.now() if archived else None
    if o.definition.is_active and not o.definition.options.exclude(pk=o.pk).filter(is_active=True, archived_at=None).exists() \
            and (o.archived_at or not o.is_active):
        fail("non_field_errors", "needs_options", "An active selection needs at least one option.")
    try:
        with transaction.atomic():
            o.save()
    except IntegrityError:
        fail("non_field_errors", "conflict", "These details clash with another record.")
    after = {f: getattr(o, f) for f in ("label_en", "label_ckb", "label_ar", "display_order", "is_active")}
    after["archived"] = o.archived_at is not None
    changes = {k: [before[k], v] for k, v in after.items() if before[k] != v}
    if changes:
        _option_audit(actor, o.definition, "changed", o, changes)
    return o
