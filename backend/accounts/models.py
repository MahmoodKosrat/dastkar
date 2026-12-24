import uuid

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models, transaction
from django.db.models import Q
from django.db.models.functions import Lower, Now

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

    class EmailClaim(models.TextChoices):
        """Whether the mailbox of an account is its holder's to use (`accounts/email_flows.py`)."""

        PROVEN = "", "Set up by its holder"
        INVITED = "invited", "Made by staff: no password until the address is proven"
        RECOVERED = "recovered", "Recovered by the owner: no password until the address is proven"
        UNCHECKED = "unchecked", "Password issued by staff: the holder's identity is not checked"

    PENDING = (EmailClaim.INVITED, EmailClaim.RECOVERED)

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
    # Cleared by the database whenever the address changes (migration 0016).
    email_verified_at = models.DateTimeField(null=True, blank=True, editable=False)
    email_claim = models.CharField(
        max_length=9, blank=True, default="", db_default="", choices=EmailClaim.choices, editable=False
    )
    # Raised by the database on any change that must end emailed codes and interrupt a recovery; never lowered.
    recovery_version = models.PositiveIntegerField(default=0, db_default=0, editable=False)
    recovery_changed_at = models.DateTimeField(null=True, blank=True, editable=False)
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
            models.CheckConstraint(
                condition=~Q(email_claim__in=["invited", "recovered"]) | Q(password__startswith="!"),
                name="user_pending_has_no_password",
                violation_error_message="An account waiting for activation has no password.",
            ),
            models.CheckConstraint(
                condition=Q(is_staff=False) | ~Q(email_claim__in=["invited", "recovered"]),
                name="user_staff_is_not_pending",
                violation_error_message="The account must be activated before it can be an admin.",
            ),
            models.CheckConstraint(
                condition=Q(email_verified_at__isnull=True) | Q(email_claim=""),
                name="user_verified_is_proven",
                violation_error_message="This address cannot be marked as verified.",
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
    def email_status(self):
        """What a person is told about their own address. Never shown to Admins."""
        if self.email_verified_at:
            return "verified"
        return "unchecked" if self.email_claim == self.EmailClaim.UNCHECKED else "unverified"

    @property
    def recovery_open(self):
        """Told to the holder only, so that they can dispute it: an account that never verified an address is not emailed."""
        return AccountRecovery.objects.filter(user=self, status__in=AccountRecovery.OPEN).exists()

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
        CATEGORY_SUGGESTION_DECIDED = "category_suggestion_decided"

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


class EmailRequest(models.Model):
    """One email the server owes someone: the mail worker's queue and, for codes, all there is to check a code
    against. A code is never stored, only its keyed hash, and no message text is."""

    class Kind(models.TextChoices):
        PASSWORD = "password"  # "forgot password": a reset, or the activation of a pending account
        VERIFY = "verify"
        INVITE = "invite"
        EMAIL_CHANGED = "email_changed"
        PASSWORD_RESET = "password_reset"
        RECOVERY_STARTED = "recovery_started"

    class State(models.TextChoices):
        QUEUED = "queued"
        SENDING = "sending"  # its code is stored, so it already works if the email has arrived
        LIVE = "live"  # sent; the code can be used until it expires
        DONE = "done"
        DROPPED = "dropped"
        FAILED = "failed"

    kind = models.CharField(max_length=20, choices=Kind.choices)
    state = models.CharField(max_length=8, choices=State.choices, default=State.QUEUED, db_default=State.QUEUED)
    user = models.ForeignKey(User, models.CASCADE, null=True, blank=True, related_name="+")
    address = models.CharField(max_length=254, blank=True)  # as submitted, or the one to notify; cleared when done
    request_hash = models.CharField(max_length=64, blank=True)  # of the id given to whoever asked
    code_mac = models.CharField(max_length=64, blank=True)
    recovery_version = models.PositiveIntegerField(null=True, blank=True)  # the account's, when it was judged
    attempts = models.PositiveSmallIntegerField(default=0, db_default=0)  # wrong codes
    sends = models.PositiveSmallIntegerField(default=0, db_default=0)
    created_at = models.DateTimeField(db_default=Now())  # the database's clock, as `recovery_changed_at`
    due_at = models.DateTimeField(db_default=Now())  # when the worker may act on it
    expires_at = models.DateTimeField(null=True, blank=True)  # of the code
    # A recovery warning only: the recovery it warns of, and when the mail server took it, which is when the hold starts.
    recovery = models.ForeignKey("AccountRecovery", models.CASCADE, null=True, blank=True, related_name="+")
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["request_hash"], condition=~Q(request_hash=""), name="emailrequest_one_id")
        ]
        indexes = [models.Index(fields=["state", "due_at"]), models.Index(fields=["user", "kind"])]


class EmailBudget(models.Model):
    """How many emails of one budget, or notices to one account, were sent on one day."""

    day = models.DateField()
    key = models.CharField(max_length=40)
    used = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["day", "key"], name="emailbudget_day_key")]


class AccountRecovery(models.Model):
    """The owner's manual recovery of an account (`manage.py recover_account`). The evidence is only its kind, from a
    fixed list: no document, number or note is ever stored."""

    class Status(models.TextChoices):
        PENDING = "pending"
        DISPUTED = "disputed"
        DONE = "done"
        CANCELLED = "cancelled"

    OPEN = (Status.PENDING, Status.DISPUTED)

    user = models.ForeignKey(User, models.CASCADE, related_name="+")
    new_email = models.CharField(max_length=254, blank=True)  # cleared when closed
    evidence = models.CharField(max_length=40)  # "photo-id,phone-call", ...
    recovery_version = models.PositiveIntegerField()  # the account's, when it was asked for
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(db_default=Now())
    # The end of the hold. Set at the start only when there was no verified address to warn; otherwise it is 72 hours
    # after the warning's `sent_at`, and recorded here when the recovery is finished.
    ready_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user"], condition=Q(status__in=["pending", "disputed"]), name="recovery_one_open"
            ),
            models.CheckConstraint(
                condition=Q(evidence__regex=r"^photo-id(,phone-call|,order-facts|,phone-call,order-facts)$"),
                name="recovery_evidence_kinds",
            ),
        ]


class UserSession(models.Model):
    """One sign-in. A token is accepted only while its session has a row here, so ending a session deletes it: there
    is no history and nothing to revive (`sessions`). Nothing about the device but the platform it named."""

    class Platform(models.TextChoices):
        ANDROID = "android"
        IOS = "ios"
        WEB = "web"
        UNKNOWN = "unknown"

    sid = models.CharField(max_length=32, primary_key=True)  # the tokens' `sid`; never shown
    ref = models.UUIDField(default=uuid.uuid4, unique=True)  # names the session in the API
    user = models.ForeignKey(User, models.CASCADE, related_name="+")
    auth_version = models.PositiveIntegerField()  # a session from before the account's sessions were ended is none
    platform = models.CharField(max_length=7, choices=Platform, default=Platform.UNKNOWN)
    signed_in_at = models.DateTimeField()
    last_used_at = models.DateTimeField()  # written at sign-in and at each refresh only
    expires_at = models.DateTimeField()  # when its refresh token does

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(platform__in=["android", "ios", "web", "unknown"]), name="accounts_session_platform"
            )
        ]
