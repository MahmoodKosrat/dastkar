import getpass
import sys

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import F

from accounts.models import AuditLog, User
from accounts.services import revoke_refresh_tokens


class Command(BaseCommand):
    help = "Sets a new password for the Super Admin and ends their sessions."

    def handle(self, *args, **options):
        # The password is only ever typed: no argument or environment variable.
        if not sys.stdin.isatty():
            raise CommandError("Run this in an interactive terminal on the server.")
        user = User.objects.filter(is_superuser=True).first()
        if user is None:
            raise CommandError("No Super Admin exists. Run createsuperuser instead.")

        self.stdout.write(f"Resetting the password of the Super Admin: {user.email}")
        password = getpass.getpass("New password: ")
        if password != getpass.getpass("New password (again): "):
            raise CommandError("The passwords do not match. Nothing was changed.")
        try:
            validate_password(password, user)
        except ValidationError as error:
            raise CommandError(" ".join(error.messages))

        with transaction.atomic():
            user.set_password(password)
            user.save(update_fields=["password"])
            revoke_refresh_tokens(user)
            User.objects.filter(pk=user.pk).update(auth_version=F("auth_version") + 1)  # access tokens too
            AuditLog.objects.create(
                target=user,  # no actor: done on the server
                action=AuditLog.Action.SUPER_ADMIN_PASSWORD_RECOVERED,
                changes={"credentials_reset": [False, True]},
            )
        self.stdout.write(self.style.SUCCESS("Password changed. Sessions ended."))
