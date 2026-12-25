"""Products: who may publish what, the lifecycle, pictures, and what the public sees.

A product belongs to the shop (`BusinessProfile`) and to one subcategory. Every change that
creates or alters selling content needs `publishing_eligibility(user, subcategory)`; hiding and
archiving only need the Artisan's own profile. Public visibility is one predicate
(`public_products`) used by every public list, detail and picture.
"""

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import APIException, ErrorDetail, PermissionDenied

from accounts.models import AuditLog, User
from catalog import attributes as attrs
from catalog.models import Category, Subcategory

from .eligibility import publishing_eligibility, usable_subcategories
from .models import ApprovedSpecialty, Notification, Product, ProductAttributeValue, ProductImage
from .shop import my_profile, public_profiles, shop_state

P = Product.Status
EDITABLE = (P.DRAFT, P.PUBLISHED, P.HIDDEN)


def fail(field, code, message="Invalid."):
    raise serializers.ValidationError({field: [ErrorDetail(message, code=code)]})


# --- Visibility ------------------------------------------------------------------------------


def public_products():
    """The one rule for what guests see: published, the shop is public, the exact subcategory is
    an approved specialty, and subcategory and category are active and not archived. Hidden,
    archived, removed and draft products, restricted or suspended shops, and lost approvals
    all fall out of this single query, so nothing needs to be unpublished by hand."""
    approved = ApprovedSpecialty.objects.filter(profile=OuterRef("profile"), subcategory=OuterRef("subcategory"))
    return Product.objects.filter(
        status=P.PUBLISHED,
        profile_id__in=public_profiles().values("pk"),
        subcategory__is_active=True, subcategory__archived_at=None,
        subcategory__category__is_active=True, subcategory__category__archived_at=None,
    ).filter(Exists(approved))  # fmt: skip


def eligible_subcategories(user):
    """The approved, currently usable subcategories this Artisan may sell in now."""
    profile = my_profile(user)
    rows = usable_subcategories().filter(
        pk__in=ApprovedSpecialty.objects.filter(profile=profile).values("subcategory_id")
    )
    return [s for s in rows if publishing_eligibility(user, s).eligible]


def _require_eligible(user, subcategory):
    """Raises with the first reason when `user` may not sell in `subcategory` now."""
    fresh = User.objects.get(pk=user.pk)  # no cached profile from before the lock
    result = publishing_eligibility(fresh, subcategory)
    if not result.eligible:
        reason = result.reasons[0]
        if reason in ("inactive_account", "not_artisan", "no_business_profile"):
            raise PermissionDenied()
        fail("subcategory" if reason.startswith("specialty") else "non_field_errors", reason, "Not allowed to sell here.")


# --- Validation of a whole listing ---------------------------------------------------------------


def field_errors(product):
    """The plain fields a public listing needs, as {field: code}."""
    errors = {}
    if not product.title.strip():
        errors["title"] = "required"
    if not product.description.strip():
        errors["description"] = "required"
    if product.price_iqd is None:
        errors["price_iqd"] = "required"
    if product.production_mode == "ready_made" and product.stock_quantity is None:
        errors["stock_quantity"] = "required"
    if product.production_mode == "made_to_order" and not product.prep_time_value:
        errors["prep_time_value"] = "required"
    return errors


def listing_errors(product):
    """Everything that stops this listing from being public, as {field: code}."""
    errors = field_errors(product)
    images = list(product.images.all())
    if not images:
        errors["images"] = "required"
    elif not any(i.is_cover for i in images):
        errors["images"] = "no_cover"
    for key in attrs.missing_required(product):
        errors[f"attributes.{key}"] = "required"
    return errors


def _raise(errors):
    raise serializers.ValidationError({f: [ErrorDetail("Not valid for publication.", code=c)] for f, c in errors.items()})


# --- Input ----------------------------------------------------------------------------------------


class ProductSerializer(serializers.Serializer):
    """What an Artisan may send. Owner, shop, status, publication time and the effective price
    are not here: sending them is refused by the strict base in the view."""

    subcategory = serializers.IntegerField(required=False)
    title = serializers.CharField(max_length=150, required=False, allow_blank=True)
    description = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    price_iqd = serializers.IntegerField(min_value=1, max_value=100_000_000, required=False, allow_null=True)
    discount_price_iqd = serializers.IntegerField(min_value=1, max_value=100_000_000, required=False, allow_null=True)
    production_mode = serializers.ChoiceField(choices=Product.Mode.choices, required=False)
    stock_quantity = serializers.IntegerField(min_value=0, max_value=1_000_000, required=False, allow_null=True)
    prep_time_value = serializers.IntegerField(min_value=1, max_value=365, required=False, allow_null=True)
    prep_time_unit = serializers.ChoiceField(choices=Product.Unit.choices, required=False, allow_blank=True)
    is_customizable = serializers.BooleanField(required=False)
    is_available = serializers.BooleanField(required=False)
    attributes = serializers.DictField(required=False)

    def to_internal_value(self, data):
        unknown = set(data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError({k: [ErrorDetail("Unknown field.", code="unknown_field")] for k in unknown})
        for name in ("price_iqd", "discount_price_iqd", "stock_quantity", "expected_stock_quantity", "prep_time_value"):
            if isinstance(data.get(name), (bool, float)):  # no booleans or fractions as money or counts
                raise serializers.ValidationError({name: [ErrorDetail("A whole number.", code="invalid")]})
        return super().to_internal_value(data)


class ProductChangeSerializer(ProductSerializer):
    """An edit of an existing product: also the stock figure it was made from."""

    expected_stock_quantity = serializers.IntegerField(min_value=0, max_value=1_000_000, required=False, allow_null=True)


class StockChanged(APIException):
    status_code = 409
    default_code = "stock_changed"
    default_detail = "The stock changed since you saw it. Nothing was saved."


def _check_stock_seen(product, data):
    """An edit that writes the stock says which figure it was made from: deliveries since then have used some of it,
    and writing the old number back would offer sold goods again. Reservations are not part of the figure, so a new
    order is no conflict. Call with the product locked, so nothing changes it before the write."""
    clears = data.get("production_mode") == "made_to_order" and product.stock_quantity is not None
    if "stock_quantity" not in data and not clears:
        if "expected_stock_quantity" in data:
            fail("expected_stock_quantity", "not_applicable", "Send it only with a change of stock.")
        return
    if "expected_stock_quantity" not in data:
        fail("expected_stock_quantity", "required", "Say which stock figure you saw.")
    if data.pop("expected_stock_quantity") != product.stock_quantity:
        raise StockChanged()


def _apply_fields(product, data):
    if product.reserved_quantity:  # units held for orders: the stock cannot drop below them
        if data.get("production_mode") == "made_to_order":
            fail("production_mode", "has_reservations", "Some units are reserved for orders.")
        if "stock_quantity" in data and (data["stock_quantity"] or 0) < product.reserved_quantity:
            fail("stock_quantity", "below_reserved", "Less than the units reserved for orders.")
    for name, value in data.items():
        setattr(product, name, value.strip() if name in ("title", "description") else value)
    if product.production_mode == "made_to_order":
        if "stock_quantity" in data and data["stock_quantity"] is not None:
            fail("stock_quantity", "not_applicable", "Stock is for ready-made products.")
        product.stock_quantity = None
        if product.prep_time_value and not product.prep_time_unit:
            fail("prep_time_unit", "required", "Choose hours or days.")
    else:
        if data.get("prep_time_value") is not None:
            fail("prep_time_value", "not_applicable", "Preparation time is for made-to-order products.")
        product.prep_time_value, product.prep_time_unit = None, ""
    if product.discount_price_iqd is not None and (
        product.price_iqd is None or product.discount_price_iqd >= product.price_iqd
    ):
        fail("discount_price_iqd", "discount_not_lower", "The discount must be lower than the price.")


def _locked(user, pk):
    """Lock order for every Artisan change: the shop (so a restriction cannot slip in between the
    check and the write), then the product, then (`_lock_schema`) the category. Each lock names
    its own row only (`of=("self",)`), so a join never takes a lock out of order."""
    profile = my_profile(user, lock=True)
    return get_object_or_404(
        Product.objects.select_for_update(of=("self",)).select_related("subcategory__category"), pk=pk, profile=profile
    )


def _lock_schema(product):
    """Last: the category row. Schema changes (catalog/attributes.py) take only this lock, so a
    publish and a schema change are serialised: the publish sees the schema either wholly before
    or wholly after the change."""
    Category.objects.select_for_update().filter(pk=product.subcategory.category_id).first()


# --- Lifecycle ------------------------------------------------------------------------------------


@transaction.atomic
def create_product(user, data):
    data = dict(data)
    profile = my_profile(user, lock=True)
    sub = get_object_or_404(Subcategory.objects.select_related("category"), pk=data.pop("subcategory", None) or 0)
    _require_eligible(user, sub)
    values = data.pop("attributes", {})
    product = Product(profile=profile, subcategory=sub)
    _apply_fields(product, data)
    cleaned = attrs.validate_values(sub, values)
    product.save()
    attrs.apply_values(product, cleaned)
    return product


@transaction.atomic
def update_product(user, pk, data):
    product = _locked(user, pk)
    if product.status not in EDITABLE:
        fail("non_field_errors", "not_editable", "This product can no longer be edited.")
    data = dict(data)
    _check_stock_seen(product, data)  # first: a refused figure changes nothing
    sub_id = data.pop("subcategory", None)
    values = data.pop("attributes", None)
    if sub_id is not None and sub_id != product.subcategory_id:
        product.subcategory = get_object_or_404(Subcategory.objects.select_related("category"), pk=sub_id)
    _lock_schema(product)  # before the check, so the category cannot change between check and write
    _require_eligible(user, product.subcategory)  # also when only the content changes
    held = attrs.held_options(product)
    _apply_fields(product, data)
    cleaned = attrs.validate_values(product.subcategory, values or {}, held)
    if product.status == P.PUBLISHED and field_errors(product):
        _raise(field_errors(product))  # before saving: the database would refuse an incomplete live row
    product.save()
    attrs.apply_values(product, cleaned)
    if product.status == P.PUBLISHED:  # a live listing may not be edited into an invalid one
        errors = listing_errors(Product.objects.prefetch_related("images", "values").get(pk=product.pk))
        if errors:
            _raise(errors)
    return product


def _transition(product, to):
    if to not in Product.TRANSITIONS[product.status]:
        fail("non_field_errors", "invalid_transition", "This change is not allowed now.")
    product.status = to


@transaction.atomic
def publish(user, pk):
    product = _locked(user, pk)
    _transition(product, P.PUBLISHED)  # draft or hidden only: archived and removed never come back this way
    _lock_schema(product)
    _require_eligible(user, product.subcategory)
    errors = listing_errors(product)
    if errors:
        _raise(errors)
    product.published_at = timezone.now()
    product.save(update_fields=["status", "published_at", "updated_at"])
    return product


@transaction.atomic
def hide(user, pk):
    product = _locked(user, pk)  # needs the profile, not current eligibility
    _transition(product, P.HIDDEN)
    product.save(update_fields=["status", "updated_at"])
    return product


@transaction.atomic
def archive(user, pk):
    product = _locked(user, pk)
    _transition(product, P.ARCHIVED)
    product.save(update_fields=["status", "updated_at"])
    return product


@transaction.atomic
def duplicate(user, pk):
    """A new draft with the same content and attribute values. Pictures are NOT copied: the
    Artisan adds them again, so two products never share a file. A removed product cannot be
    duplicated, so moderation cannot be bypassed."""
    source = _locked(user, pk)
    if source.status == P.REMOVED:
        fail("non_field_errors", "not_editable", "This product cannot be duplicated.")
    _require_eligible(user, source.subcategory)
    copy = Product.objects.create(
        profile=source.profile, subcategory=source.subcategory, title=source.title, description=source.description,
        price_iqd=source.price_iqd, discount_price_iqd=source.discount_price_iqd, production_mode=source.production_mode,
        stock_quantity=source.stock_quantity, prep_time_value=source.prep_time_value, prep_time_unit=source.prep_time_unit,
        is_customizable=source.is_customizable, is_available=source.is_available,
    )  # fmt: skip
    for v in list(source.values.prefetch_related("options")):
        new = ProductAttributeValue.objects.create(
            product=copy, definition=v.definition, text_value=v.text_value, number_value=v.number_value, bool_value=v.bool_value
        )  # fmt: skip
        new.options.set(list(v.options.all()))
    return copy


# --- Pictures --------------------------------------------------------------------------------------


def _drop_later(file):
    if file:
        name, storage = file.name, file.storage
        transaction.on_commit(lambda: storage.delete(name))


def _editable_for_media(user, pk):
    product = _locked(user, pk)
    if product.status not in EDITABLE:
        fail("non_field_errors", "not_editable", "This product can no longer be edited.")
    _require_eligible(user, product.subcategory)
    return product


def _room(product):
    """How many pictures the product has; refuses when it can take no more."""
    count = product.images.count()
    if count >= settings.PRODUCT_MAX_IMAGES:
        fail("image", "too_many_images", "The product has the most pictures allowed.")
    return count


@transaction.atomic
def check_picture_upload(user, pk, image_id=None):
    """Refuses before the upload is decoded; `add_image` and `replace_image` check again under the same locks."""
    product = _editable_for_media(user, pk)
    if image_id is None:
        _room(product)
    else:
        get_object_or_404(product.images, pk=image_id)


@transaction.atomic
def add_image(user, pk, content):
    """`content` is already cleaned by dastkar.images.clean_image, so a bad file never gets here."""
    product = _editable_for_media(user, pk)
    count = _room(product)
    last = product.images.order_by("-position").values_list("position", flat=True).first()
    item = ProductImage(product=product, position=0 if last is None else last + 1, is_cover=count == 0)
    item.image.save(content.name, content, save=False)
    try:
        item.save()
    except Exception:
        item.image.storage.delete(item.image.name)  # no file without a row
        raise
    return product


@transaction.atomic
def replace_image(user, pk, image_id, content):
    product = _editable_for_media(user, pk)
    item = get_object_or_404(product.images, pk=image_id)
    _drop_later(item.image)
    item.image.save(content.name, content, save=False)
    item.save(update_fields=["image"])
    return product


@transaction.atomic
def delete_image(user, pk, image_id):
    product = _editable_for_media(user, pk)
    item = get_object_or_404(product.images, pk=image_id)
    if product.status == P.PUBLISHED and product.images.count() == 1:
        fail("image", "last_image", "Hide the product before removing its last picture.")
    was_cover = item.is_cover
    _drop_later(item.image)
    item.delete()
    if was_cover:
        first = product.images.order_by("position", "id").first()
        if first:
            first.is_cover = True
            first.save(update_fields=["is_cover"])
    return product


@transaction.atomic
def set_cover(user, pk, image_id):
    product = _editable_for_media(user, pk)
    item = get_object_or_404(product.images, pk=image_id)  # another product's picture is a 404
    product.images.exclude(pk=item.pk).filter(is_cover=True).update(is_cover=False)
    item.is_cover = True
    item.save(update_fields=["is_cover"])
    return product


@transaction.atomic
def reorder_images(user, pk, ids):
    product = _editable_for_media(user, pk)
    have = set(product.images.values_list("pk", flat=True))
    if len(ids) != len(set(ids)) or set(ids) != have:
        fail("ids", "invalid_order", "List every picture exactly once.")
    for position, image_id in enumerate(ids):
        ProductImage.objects.filter(pk=image_id, product=product).update(position=position)
    return product


# --- Moderation (Super Admin) -----------------------------------------------------------------------


@transaction.atomic
def remove_product(actor, pk, reason):
    reason = reason.strip()
    if not reason:
        fail("reason", "required", "Give a reason.")
    product = get_object_or_404(Product.objects.select_for_update(of=("self",)).select_related("profile__user"), pk=pk)
    if product.status == P.REMOVED:
        fail("non_field_errors", "invalid_transition", "Already removed.")
    before = product.status
    product.status, product.removed_reason, product.removed_at, product.removed_by = P.REMOVED, reason, timezone.now(), actor
    product.save(update_fields=["status", "removed_reason", "removed_at", "removed_by", "updated_at"])
    AuditLog.objects.create(
        actor=actor, target=product.profile.user, object_type="product", object_id=product.pk,
        action=AuditLog.Action.PRODUCT_REMOVED, changes={"status": [before, P.REMOVED], "reason": reason},
    )  # fmt: skip
    Notification.objects.create(
        user=product.profile.user, kind="product_removed", message=f"{product.title}: {reason}"[:500],
        target_type="product", target_id=product.pk,
    )  # fmt: skip
    return product


@transaction.atomic
def restore_product(actor, pk):
    """Back to hidden, never to published: the Artisan must publish again and pass validation."""
    product = get_object_or_404(Product.objects.select_for_update(of=("self",)).select_related("profile__user"), pk=pk)
    if product.status != P.REMOVED:
        fail("non_field_errors", "invalid_transition", "This product is not removed.")
    product.status, product.removed_reason, product.removed_at, product.removed_by = P.HIDDEN, "", None, None
    product.save(update_fields=["status", "removed_reason", "removed_at", "removed_by", "updated_at"])
    AuditLog.objects.create(
        actor=actor, target=product.profile.user, object_type="product", object_id=product.pk,
        action=AuditLog.Action.PRODUCT_RESTORED, changes={"status": [P.REMOVED, P.HIDDEN]},
    )  # fmt: skip
    Notification.objects.create(
        user=product.profile.user, kind="product_restored", message=product.title[:500], target_type="product", target_id=product.pk
    )  # fmt: skip
    return product


# --- Output ----------------------------------------------------------------------------------------------


def _names(obj):
    return {"en": obj.name_en, "ckb": obj.name_ckb, "ar": obj.name_ar}


def _sub(sub):
    return {"id": sub.pk, "category": sub.category_id, "names": _names(sub), "category_names": _names(sub.category)}


def _prices(p):
    return {"price_iqd": p.price_iqd, "discount_price_iqd": p.discount_price_iqd, "effective_price_iqd": p.effective_price_iqd}


def _stock(p, owner=False):
    """Everyone sees the units still available; only the owner (and administrators) see the
    physical stock and how much of it is reserved."""
    numbers = (
        {"stock_quantity": p.stock_quantity, "reserved_quantity": p.reserved_quantity, "available_quantity": p.available_stock}
        if owner
        else {"stock_quantity": p.available_stock}
    )
    return {
        "production_mode": p.production_mode, **numbers,
        "in_stock": p.in_stock,
        "prep_time": {"value": p.prep_time_value, "unit": p.prep_time_unit} if p.prep_time_value else None,
        "is_customizable": p.is_customizable, "is_available": p.is_available,
    }  # fmt: skip


def owner_image_url(request, p, image):
    return request.build_absolute_uri(f"/api/artisans/products/{p.pk}/images/{image.pk}/file/")


def public_image_url(request, p, image):
    return request.build_absolute_uri(f"/api/products/{p.pk}/images/{image.pk}/")


def _cover(p):
    images = list(p.images.all())
    return next((i for i in images if i.is_cover), images[0] if images else None)


def owner_list_item(p, request, visible_ids, errors):
    cover = _cover(p)
    return {
        "id": p.pk, "status": p.status, "title": p.title, "subcategory": _sub(p.subcategory), **_prices(p), **_stock(p, owner=True),
        "cover": owner_image_url(request, p, cover) if cover else None,
        "publicly_visible": p.pk in visible_ids, "issues": errors, "updated_at": p.updated_at,
        "removed_reason": p.removed_reason,
    }  # fmt: skip


def owner_product(p, request):
    """The full owner view, including the preview exactly as customers would see it."""
    visible = public_products().filter(pk=p.pk).exists()
    return {
        **owner_list_item(p, request, {p.pk} if visible else set(), listing_errors(p)),
        "description": p.description, "published_at": p.published_at,
        "images": [{"id": i.pk, "url": owner_image_url(request, p, i), "is_cover": i.is_cover, "position": i.position} for i in p.images.all()],
        "attributes": attrs.stored(p), "schema": attrs.schema_data(attrs.effective_definitions(p.subcategory)),
        "preview": public_product(p, request, "en", preview=True),
    }  # fmt: skip


def public_product(p, request, lang="en", preview=False):
    """Allowlisted fields only: no owner, notes, restriction or private address."""
    profile = p.profile
    state = shop_state(profile)

    def pick(o):
        return {"en": o.name_en, "ckb": o.name_ckb, "ar": o.name_ar}.get(lang) or o.name_en

    return {
        "id": p.pk, "title": p.title, "description": p.description,
        "subcategory": {"id": p.subcategory_id, "name": pick(p.subcategory), "category": pick(p.subcategory.category)},
        **_prices(p), **_stock(p),
        "images": [
            {"id": i.pk, "url": (owner_image_url if preview else public_image_url)(request, p, i), "is_cover": i.is_cover}
            for i in p.images.all()
        ],
        "attributes": attrs.public_attributes(p, lang),
        "shop": {
            "slug": profile.slug, "business_name": profile.business_name, "city": profile.city, "district": profile.district,
            "offers_delivery": profile.offers_delivery, "offers_pickup": profile.offers_pickup,
            "availability": {"state": state["state"], "message": state["message"]},
        },
    }  # fmt: skip


def public_list_item(p, request, lang="en"):
    cover = _cover(p)

    def pick(o):
        return {"en": o.name_en, "ckb": o.name_ckb, "ar": o.name_ar}.get(lang) or o.name_en

    return {
        "id": p.pk, "title": p.title, "subcategory": pick(p.subcategory), **_prices(p),
        "production_mode": p.production_mode, "in_stock": p.in_stock,
        "is_available": p.is_available, "cover": public_image_url(request, p, cover) if cover else None,
    }  # fmt: skip
