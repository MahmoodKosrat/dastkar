from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail

from accounts.serializers import StrictSerializer

from .models import ICONS, LANGUAGES, Category, CategorySuggestion, Subcategory, normalise


class Text(serializers.CharField):
    """Trims and collapses whitespace, as the model does when saving."""

    def to_internal_value(self, data):
        return normalise(super().to_internal_value(data))


# --- Administration: every translation, read and write ---------------------------


class NodeWriteSerializer(StrictSerializer):
    name_en = Text(max_length=100)
    name_ckb = Text(max_length=100, required=False, allow_blank=True)
    name_ar = Text(max_length=100, required=False, allow_blank=True)
    description_en = Text(max_length=500, required=False, allow_blank=True)
    description_ckb = Text(max_length=500, required=False, allow_blank=True)
    description_ar = Text(max_length=500, required=False, allow_blank=True)
    icon = serializers.ChoiceField(choices=ICONS, required=False, allow_blank=True)
    display_order = serializers.IntegerField(
        min_value=0, max_value=100000, required=False
    )
    is_active = serializers.BooleanField(required=False)

    def __init__(self, *args, model, parent=None, instance=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.model, self.owner, self.record = model, parent, instance
        if instance is not None:  # partial update; the slug is fixed at creation
            for field in self.fields.values():
                field.required = False

    def validate(self, attrs):
        if self.record is not None and not attrs:
            raise serializers.ValidationError("Send at least one field to change.")
        old = self.record
        names = {
            lang: attrs.get(f"name_{lang}", getattr(old, f"name_{lang}", ""))
            for lang in LANGUAGES
        }
        errors = {}
        if attrs.get("is_active", getattr(old, "is_active", False)):
            for lang in ("ckb", "ar"):
                if not names[lang]:
                    errors[f"name_{lang}"] = [
                        ErrorDetail("Required before activating.", "required_to_activate")
                    ]
        scope = (
            self.model.objects.filter(category=self.owner)
            if self.owner
            else self.model.objects.all()
        )
        if old is not None:
            scope = scope.exclude(pk=old.pk)
        for lang, name in names.items():
            field = f"name_{lang}"
            if name and field not in errors and scope.filter(
                **{f"{field}__iexact": name}
            ).exists():
                errors[field] = [ErrorDetail("This name is already used.", "duplicate")]
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class NodeCreateSerializer(NodeWriteSerializer):
    slug = serializers.RegexField(
        r"^[a-z0-9]+(?:-[a-z0-9]+)*\Z", max_length=60, required=False
    )

    def validate_slug(self, value):
        scope = (
            self.model.objects.filter(category=self.owner)
            if self.owner
            else self.model.objects.all()
        )
        if scope.filter(slug=value).exists():
            raise serializers.ValidationError("This slug is already used.", "duplicate")
        return value


class _AdminBase(serializers.ModelSerializer):
    image = serializers.ImageField(read_only=True)
    status = serializers.SerializerMethodField()

    def get_status(self, obj):
        return "archived" if obj.is_archived else "active" if obj.is_active else "inactive"

    fields_ = [
        "id", "slug", "status", "is_active", "archived_at", "display_order",
        "name_en", "name_ckb", "name_ar",
        "description_en", "description_ckb", "description_ar",
        "icon", "image", "created_at", "updated_at",
    ]  # fmt: skip


class AdminSubcategorySerializer(_AdminBase):
    # Whether guests can see it: it and its parent are active and not archived.
    is_public = serializers.SerializerMethodField()

    def get_is_public(self, obj):
        c = obj.category
        return obj.is_active and not obj.is_archived and c.is_active and not c.is_archived

    class Meta:
        model = Subcategory
        fields = [*_AdminBase.fields_, "category", "is_public"]
        read_only_fields = fields


class AdminCategorySerializer(_AdminBase):
    subcategory_count = serializers.IntegerField(read_only=True)
    is_public = serializers.SerializerMethodField()

    def get_is_public(self, obj):
        return obj.is_active and not obj.is_archived

    class Meta:
        model = Category
        fields = [*_AdminBase.fields_, "subcategory_count", "is_public"]
        read_only_fields = fields


class AdminCategoryDetailSerializer(AdminCategorySerializer):
    subcategories = AdminSubcategorySerializer(many=True, read_only=True)

    class Meta(AdminCategorySerializer.Meta):
        fields = [*AdminCategorySerializer.Meta.fields, "subcategories"]
        read_only_fields = fields


class ReorderSerializer(StrictSerializer):
    ids = serializers.ListField(child=serializers.IntegerField(), max_length=500)


class StatusFilterSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=["active", "inactive", "archived"], required=False
    )


# --- Public: one language, nothing private -----------------------------------


def _localized(obj, field, lang):
    return getattr(obj, f"{field}_{lang}") or getattr(obj, f"{field}_en")


class _PublicBase(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()
    description = serializers.SerializerMethodField()
    image = serializers.ImageField(read_only=True)

    def get_name(self, obj):
        return _localized(obj, "name", self.context["lang"])

    def get_description(self, obj):
        return _localized(obj, "description", self.context["lang"])

    fields_ = ["id", "slug", "name", "description", "icon", "image", "display_order"]


class PublicSubcategorySerializer(_PublicBase):
    class Meta:
        model = Subcategory
        fields = [*_PublicBase.fields_, "category"]
        read_only_fields = fields


class PublicCategorySerializer(_PublicBase):
    class Meta:
        model = Category
        fields = _PublicBase.fields_
        read_only_fields = fields


class PublicCategoryDetailSerializer(PublicCategorySerializer):
    subcategories = serializers.SerializerMethodField()

    def get_subcategories(self, obj):
        rows = [
            s for s in obj.subcategories.all() if s.is_active and not s.is_archived
        ]
        return PublicSubcategorySerializer(rows, many=True, context=self.context).data

    class Meta(PublicCategorySerializer.Meta):
        fields = [*_PublicBase.fields_, "subcategories"]
        read_only_fields = fields


class SuggestionWriteSerializer(StrictSerializer):
    name = serializers.CharField(max_length=100)
    reason = serializers.CharField(max_length=500)

    def validate_name(self, value):
        value = normalise(value)
        if not value:
            raise serializers.ValidationError("This field may not be blank.", code="blank")
        return value


class SuggestionDecisionSerializer(StrictSerializer):
    decision = serializers.ChoiceField(["approved", "rejected"])
    note = serializers.CharField(max_length=500, allow_blank=True, default="")  # trimmed

    def validate(self, data):
        if data["decision"] == "rejected" and not data["note"]:
            raise serializers.ValidationError({"note": [ErrorDetail("A rejection needs a reason.", code="blank")]})
        return data


class SuggestionSerializer(serializers.ModelSerializer):
    class Meta:
        model = CategorySuggestion
        fields = ["id", "name", "reason", "status", "note", "created_at", "decided_at"]


class AdminSuggestionSerializer(SuggestionSerializer):
    artisan_name = serializers.CharField(source="artisan.full_name")

    class Meta(SuggestionSerializer.Meta):
        fields = [*SuggestionSerializer.Meta.fields, "artisan_name"]
