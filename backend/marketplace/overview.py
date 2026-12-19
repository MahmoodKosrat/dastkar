"""The Super Admin overview: real counts only, each one a single database aggregate.

Role counts overlap by design (one account can be an Artisan and a Driver), so they are
reported as subsets of `marketplace_accounts` and never summed. Nothing here is a trend, a
revenue figure or an estimate.
"""

from django.db.models import Count, Min, Q
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import AuditLog, User
from accounts.permissions import IsSuperAdmin
from accounts.serializers import AuditLogSerializer
from artisans.models import Application, BusinessProfile, Product, SpecialtyRequest
from artisans.products import public_products
from artisans.shop import public_profiles
from catalog.models import AttributeDefinition, Category, Subcategory
from moderation.models import Report
from reviews.models import Review
from customorders import admin_views as custom_admin
from customorders import services as custom
from orders import administration, checkout

from .models import FavoriteProduct, FavoriteShop


def _node_counts(model):
    """active: live and usable; inactive: switched off, not archived; archived."""
    return model.objects.aggregate(
        total=Count("id"),
        active=Count("id", filter=Q(is_active=True, archived_at=None)),
        inactive=Count("id", filter=Q(is_active=False, archived_at=None)),
        archived=Count("id", filter=~Q(archived_at=None)),
    )


def accounts():
    c = User.objects.aggregate(
        total=Count("id"),
        deleted=Count("id", filter=Q(deleted_at__isnull=False)),
        suspended=Count("id", filter=Q(deleted_at=None, suspended_at__isnull=False)),
        inactive=Count("id", filter=Q(deleted_at=None, suspended_at=None, is_active=False)),
        active=Count("id", filter=Q(deleted_at=None, suspended_at=None, is_active=True)),
        super_admins=Count("id", filter=Q(is_superuser=True)),
        admins=Count("id", filter=Q(is_staff=True, is_superuser=False)),
        marketplace_accounts=Count("id", filter=Q(is_staff=False)),
        artisans=Count("id", filter=Q(is_staff=False, is_artisan=True)),
        drivers=Count("id", filter=Q(is_staff=False, is_driver=True)),
        artisans_and_drivers=Count("id", filter=Q(is_staff=False, is_artisan=True, is_driver=True)),
    )
    # Customers who are neither Artisan nor Driver; every marketplace account is counted once here.
    c["customers_only"] = c["marketplace_accounts"] - (c["artisans"] + c["drivers"] - c["artisans_and_drivers"])
    return c


def products():
    by_status = dict(Product.objects.values_list("status").annotate(n=Count("id")))
    visible = public_products().count()
    published = by_status.get("published", 0)
    return {
        "total": sum(by_status.values()),
        "by_status": {s: by_status.get(s, 0) for s in Product.Status.values},
        "publicly_visible": visible,
        "published_not_visible": published - visible,
    }


def moderation():
    """Reports and review moderation, from two aggregates. Deliberately not in `attention` in Stage 12.4: the shipping app
    labels every key it does not know as "approved shops not public" and opens that list; Stage 12.5 teaches it."""
    reports = Report.objects.aggregate(
        open=Count("id", filter=Q(status="open")),
        oldest_open_at=Min("created_at", filter=Q(status="open")),
        closed=Count("id", filter=Q(status__in=["dismissed", "action_taken"])),
        withdrawn=Count("id", filter=Q(status="withdrawn")),
    )
    reviews = Review.objects.aggregate(
        total=Count("id"),
        hidden=Count("id", filter=Q(hidden_at__isnull=False)),
        withdrawn=Count("id", filter=Q(withdrawn_at__isnull=False, hidden_at__isnull=True)),
    )
    return {"reports": reports, "reviews": reviews}


def overview():
    shops = BusinessProfile.objects.aggregate(approved=Count("id"), restricted=Count("id", filter=Q(restricted_at__isnull=False)))
    shops["public"] = public_profiles().count()
    apps = Application.objects.aggregate(
        pending=Count("id", filter=Q(status="pending")),
        changes_requested=Count("id", filter=Q(status="changes_requested")),
    )
    requests = SpecialtyRequest.objects.filter(status="pending").count()
    acc, prod, orders = accounts(), products(), administration.statistics()
    attention = [
        {"key": "pending_applications", "count": apps["pending"]},
        {"key": "pending_specialty_requests", "count": requests},
        {"key": "restricted_artisans", "count": shops["restricted"]},
        {"key": "suspended_accounts", "count": acc["suspended"]},
        {"key": "published_not_visible", "count": prod["published_not_visible"]},
        {"key": "approved_shops_not_public", "count": shops["approved"] - shops["public"]},
        {"key": "stuck_orders", "count": orders["needs_attention"]},
    ]
    return {
        "accounts": acc,
        "applications": {**apps, "pending_specialty_requests": requests},
        "shops": shops,
        "products": prod,
        "categories": _node_counts(Category),
        "subcategories": _node_counts(Subcategory),
        "attributes": AttributeDefinition.objects.aggregate(
            total=Count("id"),
            active=Count("id", filter=Q(is_active=True, archived_at=None)),
            inactive=Count("id", filter=Q(is_active=False, archived_at=None)),
            archived=Count("id", filter=~Q(archived_at=None)),
        ),
        "orders": orders,  # custom orders included: their value is counted once, here
        "custom_requests": custom_admin.statistics(),
        "favorites": {"products": FavoriteProduct.objects.count(), "shops": FavoriteShop.objects.count()},
        **moderation(),
        "attention": [a for a in attention if a["count"] > 0],
    }


class OverviewView(APIView):
    permission_classes = [IsSuperAdmin]

    def get(self, request):
        checkout.expire_overdue(limit=administration.EXPIRE_AT_MOST)  # the statistics must not count holds that already lapsed
        custom.expire_overdue(limit=administration.EXPIRE_AT_MOST)  # nor requests whose deadline passed
        recent = AuditLog.objects.select_related("actor", "target")[:5]
        return Response({**overview(), "recent": AuditLogSerializer(recent, many=True).data})
