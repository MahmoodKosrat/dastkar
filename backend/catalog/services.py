"""The one path that changes the taxonomy: locks, saves and audits in one transaction."""

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.text import slugify
from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail, PermissionDenied

from accounts.models import AuditLog, User

from .models import LANGUAGES, Category, CategorySuggestion, Subcategory

A = AuditLog.Action
ACTIONS = {
    Category: dict(
        created=A.CATEGORY_CREATED,
        updated=A.CATEGORY_UPDATED,
        status=A.CATEGORY_STATUS_CHANGED,
        archived=A.CATEGORY_ARCHIVED,
        restored=A.CATEGORY_RESTORED,
        reordered=A.CATEGORIES_REORDERED,
    ),
    Subcategory: dict(
        created=A.SUBCATEGORY_CREATED,
        updated=A.SUBCATEGORY_UPDATED,
        status=A.SUBCATEGORY_STATUS_CHANGED,
        archived=A.SUBCATEGORY_ARCHIVED,
        restored=A.SUBCATEGORY_RESTORED,
        reordered=A.SUBCATEGORIES_REORDERED,
    ),
}
AUDITED = [
    *(f"name_{lang}" for lang in LANGUAGES),
    *(f"description_{lang}" for lang in LANGUAGES),
    "icon",
    "display_order",
    "is_active",
]


def _fail(field, code, message):
    raise serializers.ValidationError({field: [ErrorDetail(message, code=code)]})


def _state(obj):
    state = {name: getattr(obj, name) for name in AUDITED}
    state["image"] = obj.image.name
    state["archived"] = obj.is_archived
    return state


def _audit(actor, obj, kind, changes):
    AuditLog.objects.create(
        actor=actor,
        object_type=type(obj).__name__.lower(),
        object_id=obj.pk,
        action=ACTIONS[type(obj)][kind],
        changes={"slug": obj.slug, **changes},
    )


def _diff(before, after):
    return {k: [before[k], after[k]] for k in after if before[k] != after[k]}


def _save(obj, **kwargs):
    try:
        with transaction.atomic():
            obj.save(**kwargs)
    except IntegrityError:  # another request took the name or slug after the check
        _fail("non_field_errors", "conflict", "These details clash with another record.")


def _siblings(model, parent):
    return model.objects.filter(category=parent) if parent else model.objects.all()


def _unique_slug(model, parent, name):
    base = slugify(name)[:50]
    if not base:
        _fail("name_en", "invalid", "Give the English name some letters or digits.")
    taken = set(_siblings(model, parent).values_list("slug", flat=True))
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    return slug


@transaction.atomic
def create(actor, model, data, parent=None):
    if parent is not None:
        parent = get_object_or_404(Category.objects.select_for_update(), pk=parent.pk)
        if parent.is_archived:
            _fail("category", "parent_archived", "The parent category is archived.")
    data = dict(data)
    slug = data.pop("slug", None) or _unique_slug(model, parent, data["name_en"])
    if "display_order" not in data:
        last = _siblings(model, parent).order_by("-display_order").first()
        data["display_order"] = last.display_order + 1 if last else 0
    obj = model(slug=slug, **data)
    if parent is not None:
        obj.category = parent
    _save(obj, force_insert=True)
    _audit(actor, obj, "created", {k: [None, v] for k, v in _state(obj).items()})
    return obj


def _locked(model, pk):
    return get_object_or_404(model.objects.select_for_update(), pk=pk)


def check_image_target(obj):
    """Refuses a record that takes no picture; the upload view also asks before it decodes one."""
    if obj.is_archived:
        _fail("non_field_errors", "archived", "Restore this record before editing it.")
    return obj


@transaction.atomic
def update(actor, model, pk, data):
    obj = _locked(model, pk)
    if obj.is_archived:
        _fail("non_field_errors", "archived", "Restore this record before editing it.")
    before = _state(obj)
    for name, value in data.items():
        setattr(obj, name, value)
    _save(obj)
    changes = _diff(before, _state(obj))
    if changes:
        only_status = set(changes) == {"is_active"}
        _audit(actor, obj, "status" if only_status else "updated", changes)
    return obj


@transaction.atomic
def set_image(actor, model, pk, upload):
    """`upload` is None to remove the picture."""
    obj = check_image_target(_locked(model, pk))
    old = obj.image.name
    if upload is None:
        obj.image = ""
    else:
        obj.image.save(upload.name, upload, save=False)
    _save(obj, update_fields=["image"])
    if old and old != obj.image.name:
        transaction.on_commit(lambda: obj.image.storage.delete(old))
    _audit(actor, obj, "updated", {"image": [old, obj.image.name]})
    return obj


@transaction.atomic
def set_archived(actor, model, pk, archived):
    obj = _locked(model, pk)
    if obj.is_archived == archived:
        code = "already_archived" if archived else "not_archived"
        _fail("non_field_errors", code, "Nothing to change.")
    if not archived and model is Subcategory and obj.category.is_archived:
        _fail("non_field_errors", "parent_archived", "Restore the parent category first.")
    obj.archived_at = timezone.now() if archived else None
    _save(obj, update_fields=["archived_at"])
    _audit(
        actor,
        obj,
        "archived" if archived else "restored",
        {"archived": [not archived, archived]},
    )
    return obj


@transaction.atomic
def reorder(actor, model, ids, parent=None):
    """`ids` must list every record of the scope (archived ones too), in the new order."""
    # Locked in id order, like checkout, so the two cannot deadlock; then back in their old order.
    rows = list(_siblings(model, parent).order_by("pk").select_for_update())
    rows.sort(key=lambda r: (r.display_order, r.pk))
    if sorted(ids) != sorted(r.pk for r in rows) or len(set(ids)) != len(ids):
        _fail("ids", "order_mismatch", "List every record exactly once.")
    old = [r.pk for r in rows]
    by_id = {r.pk: r for r in rows}
    for position, pk in enumerate(ids):
        if by_id[pk].display_order != position:
            by_id[pk].display_order = position
            _save(by_id[pk], update_fields=["display_order"])
    if old != ids:
        entry = AuditLog.objects.create(
            actor=actor,
            object_type=model.__name__.lower(),
            object_id=parent.pk if parent else None,  # the parent whose children moved
            action=ACTIONS[model]["reordered"],
            changes={"order": [old, ids]},
        )
        return entry


MAX_PENDING_SUGGESTIONS = 5


def suggest(user, name, reason):
    with transaction.atomic():
        # The lock holds the limit for two requests at once; read again under it, a suspension may have landed.
        now = User.objects.select_for_update(no_key=True).get(pk=user.pk)
        if not (now.is_active and now.is_artisan and not now.is_staff):
            raise PermissionDenied()
        pending = CategorySuggestion.objects.filter(artisan=user, status="pending")
        if pending.filter(name__iexact=name).exists():
            _fail("name", "already_suggested", "You already suggested this name.")
        if pending.count() >= MAX_PENDING_SUGGESTIONS:
            _fail("name", "suggestion_limit", "Wait for an answer to your earlier suggestions.")
        return CategorySuggestion.objects.create(artisan=user, name=name, reason=reason)


def decide_suggestion(admin, pk, decision, note):
    with transaction.atomic():
        row = get_object_or_404(CategorySuggestion.objects.select_for_update(), pk=pk)
        if (row.status, row.note, row.decided_by_id) == (decision, note, admin.pk):  # a lost answer sent again
            return row
        if row.status != "pending":
            _fail("decision", "already_decided", "This suggestion has already been answered.")
        row.status, row.note, row.decided_at, row.decided_by = decision, note, timezone.now(), admin
        row.save(update_fields=["status", "note", "decided_at", "decided_by"])
        AuditLog.objects.create(
            actor=admin, object_type="categorysuggestion", object_id=row.pk, action=A.CATEGORY_SUGGESTION_DECIDED,
            changes={"suggestion": row.name, "status": ["pending", decision], "reason": note},
        )
    return row
