"""Super Admin API for product attribute definitions and their options."""

from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsSuperAdmin
from accounts.serializers import StrictSerializer
from accounts.views import Pagination
from dastkar.params import whole

from . import attributes as svc
from .models import AttributeDefinition as D, AttributeOption as O, Subcategory


def _text(n, required=False):
    return serializers.CharField(max_length=n, required=required, allow_blank=not required)


def _num(**kw):
    return serializers.DecimalField(max_digits=12, decimal_places=3, required=False, allow_null=True, **kw)


class DefinitionFields(StrictSerializer):
    type = serializers.ChoiceField(choices=D.Type.choices, required=False)
    label_en = _text(100)
    label_ckb = _text(100)
    label_ar = _text(100)
    help_en = _text(300)
    help_ckb = _text(300)
    help_ar = _text(300)
    is_required = serializers.BooleanField(required=False)
    unit = _text(20)
    min_value = _num()
    max_value = _num()
    max_length = serializers.IntegerField(min_value=1, max_value=2000, required=False, allow_null=True)
    display_order = serializers.IntegerField(min_value=0, max_value=100000, required=False)
    is_active = serializers.BooleanField(required=False)

    def validate(self, attrs):
        if self.instance is not None and not attrs:
            raise serializers.ValidationError("Send at least one field to change.")
        return attrs


class DefinitionCreate(DefinitionFields):
    key = serializers.RegexField(r"^[a-z][a-z0-9_]{0,39}\Z", max_length=40)
    category = serializers.IntegerField(required=False)
    subcategory = serializers.IntegerField(required=False)
    type = serializers.ChoiceField(choices=D.Type.choices)
    label_en = _text(100, required=True)


class OptionFields(StrictSerializer):
    label_en = _text(100)
    label_ckb = _text(100)
    label_ar = _text(100)
    display_order = serializers.IntegerField(min_value=0, max_value=100000, required=False)
    is_active = serializers.BooleanField(required=False)


class OptionCreate(OptionFields):
    key = serializers.RegexField(r"^[a-z][a-z0-9_]{0,39}\Z", max_length=40)
    label_en = _text(100, required=True)


def option_data(o):
    return {
        "id": o.pk, "key": o.key, "label_en": o.label_en, "label_ckb": o.label_ckb, "label_ar": o.label_ar,
        "display_order": o.display_order, "is_active": o.is_active, "archived": o.archived_at is not None,
    }  # fmt: skip


def definition_data(d):
    return {
        "id": d.pk, "key": d.key, "type": d.type,
        "category": d.category_id, "subcategory": d.subcategory_id,
        **{f"{p}_{lang}": getattr(d, f"{p}_{lang}") for p in ("label", "help") for lang in ("en", "ckb", "ar")},
        "is_required": d.is_required, "unit": d.unit,
        "min_value": svc._num(d.min_value), "max_value": svc._num(d.max_value), "max_length": d.max_length,
        "display_order": d.display_order, "is_active": d.is_active, "archived": d.is_archived,
        "in_use": d.product_values.exists(),
        "options": [option_data(o) for o in d.options.all()],
    }  # fmt: skip


class Admin:
    permission_classes = [IsSuperAdmin]


class DefinitionListView(Admin, APIView):
    def get(self, request):
        q = request.query_params
        rows = D.objects.prefetch_related("options")
        if q.get("category", "").isdecimal():
            cid = whole(q["category"], "category")
            rows = rows.filter(Q(category_id=cid) | Q(subcategory__category_id=cid))
        if q.get("subcategory", "").isdecimal():  # what a product of that subcategory would get
            sub = get_object_or_404(Subcategory, pk=whole(q["subcategory"], "subcategory"))
            rows = rows.filter(Q(subcategory=sub) | Q(category_id=sub.category_id))
        status = q.get("status")
        if status == "archived":
            rows = rows.exclude(archived_at=None)
        elif status in ("active", "inactive"):
            rows = rows.filter(archived_at=None, is_active=status == "active")
        if q.get("search", "").strip():
            term = q["search"].strip()
            rows = rows.filter(Q(key__icontains=term) | Q(label_en__icontains=term))
        paginator = Pagination()
        page = paginator.paginate_queryset(rows.order_by("category_id", "subcategory_id", "display_order", "id"), request, view=self)
        return paginator.get_paginated_response([definition_data(d) for d in page])

    def post(self, request):
        data = DefinitionCreate(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(definition_data(svc.create_definition(request.user, data.validated_data)), status=201)


class DefinitionView(Admin, APIView):
    def get(self, request, pk):
        return Response(definition_data(get_object_or_404(D.objects.prefetch_related("options"), pk=pk)))

    def patch(self, request, pk):
        data = DefinitionFields(data=request.data, instance=get_object_or_404(D, pk=pk))
        data.is_valid(raise_exception=True)
        d = svc.update_definition(request.user, pk, data.validated_data)
        return Response(definition_data(d))


class DefinitionArchiveView(Admin, APIView):
    archived = True

    def post(self, request, pk):
        svc.set_archived(request.user, pk, self.archived)
        return Response(definition_data(get_object_or_404(D.objects.prefetch_related("options"), pk=pk)))


class OptionListView(Admin, APIView):
    def post(self, request, pk):
        data = OptionCreate(data=request.data)
        data.is_valid(raise_exception=True)
        svc.create_option(request.user, pk, data.validated_data)
        return Response(definition_data(get_object_or_404(D.objects.prefetch_related("options"), pk=pk)), status=201)


class OptionView(Admin, APIView):
    archived = None

    def patch(self, request, pk):
        data = OptionFields(data=request.data)
        data.is_valid(raise_exception=True)
        o = svc.update_option(request.user, pk, data.validated_data)
        return Response(definition_data(D.objects.prefetch_related("options").get(pk=o.definition_id)))


class OptionArchiveView(Admin, APIView):
    archived = True

    def post(self, request, pk):
        o = svc.update_option(request.user, pk, {}, archived=self.archived)
        return Response(definition_data(D.objects.prefetch_related("options").get(pk=o.definition_id)))
