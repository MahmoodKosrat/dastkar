"""Django's `changepassword`, ending every session and phone registration as a password reset does. Django's own
changes only the hash, which refresh and the push worker do not look at. This one wins because `accounts` is listed
before `django.contrib.auth` in INSTALLED_APPS.

The password is asked for with no transaction open, so nothing is locked while a person types. Then the account is
locked, read again and only its password saved: whatever changed meanwhile stands."""

import getpass

from django.contrib.auth.management.commands import changepassword
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import CommandError
from django.db import transaction
from django.db.models import F

from accounts.models import User
from accounts.services import revoke_refresh_tokens
from push import registration as push


class Command(changepassword.Command):  # its arguments and prompts
    def handle(self, *args, **options):
        username = options["username"] or getpass.getuser()
        try:
            user = User.objects.get(**{User.USERNAME_FIELD: username})
        except User.DoesNotExist:
            raise CommandError(f"user '{username}' does not exist")
        self.stdout.write(f"Changing password for user '{user}'")
        password = self._ask(user)
        with transaction.atomic():  # the new password and the end of the sessions stand or fall together
            user = User.objects.select_for_update(no_key=True).get(pk=user.pk)
            user.set_password(password)
            user.save(update_fields=["password"])
            User.objects.filter(pk=user.pk).update(auth_version=F("auth_version") + 1)
            revoke_refresh_tokens(user)
            push.ended(user)
        return f"Password changed successfully for user '{user}'"

    def _ask(self, user):
        for _ in range(3):
            password = self._get_pass()
            if password != self._get_pass("Password (again): "):
                self.stdout.write("Passwords do not match. Please try again.")
                continue
            try:
                validate_password(password, user)
                return password
            except ValidationError as error:
                self.stderr.write("\n".join(error.messages))
        raise CommandError(f"Aborting password change for user '{user}' after 3 attempts")
