from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models, transaction
from django.db.models import Q
from django.db.models.functions import Lower

# What a Super Admin can allow an Admin to change on ordinary accounts.
ADMIN_PERMISSIONS = {
    "manage_users": "Can create, edit, suspend and delete ordinary accounts",
    "manage_artisans": "Can approve and remove artisans",
    "manage_drivers": "Can assign and remove drivers",
    "manage_categories": "Can manage categories and subcategories",
}

SUPER_ADMIN_EXISTS = (
    "A Super Admin already exists; only one is allowed. "
    "To reset its password, run: manage.py recover_superadmin"
)

# E.164: "+", country code, number; no spaces. One spelling per number keeps
# the unique constraint meaningful.
PHONE_PATTERN = r"^\+[1-9][0-9]{7,14}$"


class UserManager(BaseUserManager):
    use_in_migrations = True

    def get_by_natural_key(self, email):
        return super().get_by_natural_key(email.strip().lower())

    def _build(self, email, full_name, phone_number, extra_fields):
        return self.model(
            email=email,
            full_name=full_name,
            phone_number=phone_number,
            **extra_fields,
        )

    def _validate_and_save(self, user, password):
        user.set_password(password)  # None gives an unusable password
        user.full_clean()
        user.save(using=self._db)
        return user

    def create_user(
        self, email, full_name, phone_number, password=None, **extra_fields
    ):
        # shortcut: password strength is not checked here; the registration API
        # must call validate_password() when it is built.
        user = self._build(email, full_name, phone_number, extra_fields)
        return self._validate_and_save(user, password)

    def create_superuser(
        self, email, full_name, phone_number, password=None, **extra_fields
    ):
        for flag in ("is_staff", "is_superuser", "is_active"):
            if extra_fields.setdefault(flag, True) is not True:
                raise ValueError(f"A Super Admin must have {flag}=True.")
        if not password:
            raise ValidationError("A Super Admin must have a password.")
        if self.filter(is_superuser=True).exists():
            raise ValidationError(SUPER_ADMIN_EXISTS)
        user = self._build(email, full_name, phone_number, extra_fields)
        validate_password(password, user)
        with transaction.atomic(using=self._db):
            self._validate_and_save(user, password)
            AuditLog.objects.create(
                target=user,  # no actor: created on the server
                action=AuditLog.Action.SUPER_ADMIN_CREATED,
                changes={"is_superuser": [False, True]},
            )
        return user


class User(AbstractBaseUser, PermissionsMixin):
    """One account per person. Guests are anonymous visitors and are not stored."""

    class Language(models.TextChoices):
        KURDISH_SORANI = "ckb", "کوردی"
        ARABIC = "ar", "العربية"
        ENGLISH = "en", "English"

    full_name = models.CharField(max_length=150)
    email = models.EmailField(unique=True)
    # Private account contact. A shop's public phone number is a separate value.
    phone_number = models.CharField(
        max_length=16,
        unique=True,
        validators=[
            RegexValidator(
                PHONE_PATTERN.replace("$", r"\Z"),
                "Use the international format, for example +9647501234567.",
            )
        ],
        help_text="International format, for example +9647501234567",
    )
    preferred_language = models.CharField(
        max_length=3, choices=Language.choices, default=Language.ENGLISH
    )
    is_active = models.BooleanField(
        default=True, help_text="Inactive accounts cannot log in."
    )
    is_artisan = models.BooleanField(
        default=False, help_text="Approved to sell. Keeps all customer abilities."
    )
    is_driver = models.BooleanField(default=False, help_text="Assigned to deliver.")
    is_staff = models.BooleanField(default=False, help_text="Admin role.")
    # Raised by the database when the account stops being active (migration 0013); session tokens carry it. Never
    # unique: updating it would then lock the row fully (see `services.change_account`).
    auth_version = models.PositiveIntegerField(default=0, db_default=0, editable=False)
    # Either one also requires is_active=False, which is what blocks logging in.
    suspended_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["full_name", "phone_number"]

    class Meta:
        permissions = list(ADMIN_PERMISSIONS.items())
        constraints = [
            models.CheckConstraint(
                condition=Q(email=Lower("email")) & Q(email__contains="@"),
                name="user_email_lowercase",
                violation_error_message="Enter a lowercase email address.",
            ),
            models.CheckConstraint(
                condition=Q(full_name__regex=r"\S"),
                name="user_full_name_not_blank",
                violation_error_message="Full name cannot be blank.",
            ),
            models.CheckConstraint(
                condition=Q(phone_number__regex=PHONE_PATTERN),
                name="user_phone_number_e164",
                violation_error_message="Phone number is not in international format.",
            ),
            models.CheckConstraint(
                # Class bodies don't nest scopes, so the codes are repeated here.
                condition=Q(preferred_language__in=["ckb", "ar", "en"]),
                name="user_preferred_language_supported",
                violation_error_message="Unsupported language.",
            ),
            models.CheckConstraint(
                condition=Q(is_superuser=False) | Q(is_staff=True),
                name="user_superuser_is_staff",
                violation_error_message="A Super Admin must also be staff.",
            ),
            models.CheckConstraint(
                condition=Q(is_staff=False) | Q(is_artisan=False),
                name="user_staff_is_not_artisan",
                violation_error_message="Staff accounts cannot be artisans.",
            ),
            models.CheckConstraint(
                condition=Q(is_staff=False) | Q(is_driver=False),
                name="user_staff_is_not_driver",
                violation_error_message="Staff accounts cannot be drivers.",
            ),
            models.CheckConstraint(
                condition=Q(suspended_at__isnull=True) | Q(is_active=False),
                name="user_suspended_is_inactive",
                violation_error_message="A suspended account cannot be active.",
            ),
            models.CheckConstraint(
                condition=Q(deleted_at__isnull=True) | Q(is_active=False),
                name="user_deleted_is_inactive",
                violation_error_message="A deleted account cannot be active.",
            ),
            models.CheckConstraint(
                condition=Q(is_superuser=False) | Q(is_active=True),
                name="user_super_admin_is_active",
                violation_error_message="The Super Admin cannot be deactivated.",
            ),
            # At most one row may have is_superuser=True.
            models.UniqueConstraint(
                fields=["is_superuser"],
                condition=Q(is_superuser=True),
                name="user_single_super_admin",
                violation_error_message=SUPER_ADMIN_EXISTS,
            ),
        ]

    def __str__(self):
        return self.email

    @property
    def status(self):
        if self.deleted_at:
            return "deleted"
        if self.suspended_at:
            return "suspended"
        return "active" if self.is_active else "inactive"

    @property
    def roles(self):
        """Role codes, derived from the flags so they can never disagree."""
        if self.is_superuser:
            return ["super_admin"]
        if self.is_staff:
            return ["admin"]
        roles = ["customer"]
        if self.is_artisan:
            roles.append("artisan")
        if self.is_driver:
            roles.append("driver")
        return roles

    def _normalise(self):
        self.email = (self.email or "").strip().lower()
        self.full_name = (self.full_name or "").strip()

    def clean_fields(self, exclude=None):
        self._normalise()
        super().clean_fields(exclude=exclude)

    def clean(self):
        # Replaces AbstractBaseUser.clean(), which would only Unicode-normalise.
        self._normalise()

    def save(self, *args, update_fields=None, **kwargs):
        self._normalise()
        # auto_now is skipped unless the field is listed. Logins do not count.
        if update_fields is not None and set(update_fields) - {"last_login"}:
            update_fields = {*update_fields, "updated_at"}
        super().save(*args, update_fields=update_fields, **kwargs)


class AuditLog(models.Model):
    """History of role, status and permission changes. The API only reads it."""

    class Action(models.TextChoices):
        SUPER_ADMIN_CREATED = "super_admin_created"
        ADMIN_CREATED = "admin_created"
        ADMIN_ROLE_SET = "admin_role_set"
        ADMIN_ROLE_REVOKED = "admin_role_revoked"
        ACCOUNT_UPDATED = "account_updated"
        ACCOUNT_CREATED = "account_created"
        ACCOUNT_DELETED = "account_deleted"
        SUPER_ADMIN_PASSWORD_RECOVERED = "super_admin_password_recovered"
        CATEGORY_CREATED = "category_created"
        CATEGORY_UPDATED = "category_updated"
        CATEGORY_STATUS_CHANGED = "category_status_changed"
        CATEGORY_ARCHIVED = "category_archived"
        CATEGORY_RESTORED = "category_restored"
        CATEGORIES_REORDERED = "categories_reordered"
        SUBCATEGORY_CREATED = "subcategory_created"
        SUBCATEGORY_UPDATED = "subcategory_updated"
        SUBCATEGORY_STATUS_CHANGED = "subcategory_status_changed"
        SUBCATEGORY_ARCHIVED = "subcategory_archived"
        SUBCATEGORY_RESTORED = "subcategory_restored"
        SUBCATEGORIES_REORDERED = "subcategories_reordered"
        APPLICATION_APPROVED = "application_approved"
        APPLICATION_REJECTED = "application_rejected"
        APPLICATION_CHANGES_REQUESTED = "application_changes_requested"
        SPECIALTY_REQUEST_APPROVED = "specialty_request_approved"
        SPECIALTY_REQUEST_REJECTED = "specialty_request_rejected"
        SELLING_RESTRICTED = "selling_restricted"
        SELLING_RESTORED = "selling_restored"
        ATTRIBUTE_CREATED = "attribute_created"
        ATTRIBUTE_UPDATED = "attribute_updated"
        ATTRIBUTE_ARCHIVED = "attribute_archived"
        ATTRIBUTE_RESTORED = "attribute_restored"
        PRODUCT_REMOVED = "product_removed"
        PRODUCT_RESTORED = "product_restored"
        ORDER_CANCELLED = "order_cancelled"  # by the Super Admin, exceptionally
        DELIVERY_OFFERED = "delivery_offered"  # these two: by the Super Admin, on a shop's order
        DELIVERY_WITHDRAWN = "delivery_withdrawn"
        DELIVERY_RETURNED = "delivery_returned"  # and these three, the exceptional ones
        DELIVERY_RECORDED = "delivery_recorded"
        DELIVERY_WRITTEN_OFF = "delivery_written_off"
        REVIEW_HIDDEN = "review_hidden"  # Phase 12.4: by the Super Admin; object_type "review"
        REVIEW_RESTORED = "review_restored"
        REPORT_RESOLVED = "report_resolved"  # object_type "report"

    # PROTECT: an account with history is deactivated, not deleted.
    actor = models.ForeignKey(
        User, models.PROTECT, null=True, blank=True, related_name="actions_taken"
    )
    # An account change names its target; a catalog change names object_type and
    # object_id instead (no foreign key, so accounts never depends on catalog).
    target = models.ForeignKey(
        User, models.PROTECT, null=True, blank=True, related_name="audit_entries"
    )
    object_type = models.CharField(max_length=20, blank=True)
    object_id = models.BigIntegerField(null=True, blank=True)
    action = models.CharField(max_length=32, choices=Action.choices)
    changes = models.JSONField()  # {"field": [old, new]}
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(target__isnull=False) | ~Q(object_type=""),
                name="auditlog_has_subject",
            )
        ]

    def __str__(self):
        if self.target_id:
            return f"{self.action} on user {self.target_id}"
        return f"{self.action} on {self.object_type} {self.object_id}"
