"""Role checks for DRF views, for example permission_classes = [IsApprovedArtisan].

They say who may use a view. A view must still limit records to their owner.
"""

from rest_framework.permissions import BasePermission


class _ActiveAccount(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(
            user and user.is_authenticated and user.is_active and self.allows(user)
        )


class IsCustomer(_ActiveAccount):
    """Marketplace accounts, including artisans and drivers. Staff are excluded."""

    def allows(self, user):
        return not user.is_staff


class IsApprovedArtisan(_ActiveAccount):
    """The Artisan role only (and not staff), whatever the name says: no profile, specialty or restriction is
    checked here. Publishing uses `artisans.eligibility.publishing_eligibility`."""

    def allows(self, user):
        return user.is_artisan and not user.is_staff


class IsDriver(_ActiveAccount):
    def allows(self, user):
        return user.is_driver and not user.is_staff


class IsAdmin(_ActiveAccount):
    """Admins and Super Admins."""

    def allows(self, user):
        return user.is_staff


class IsSuperAdmin(_ActiveAccount):
    def allows(self, user):
        return user.is_superuser
