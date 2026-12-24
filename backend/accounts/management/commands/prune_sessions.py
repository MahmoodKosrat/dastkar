"""Removes the sessions whose refresh token has expired. With --all every session: after a restore or a new signing
key no token from before is accepted, and their rows would only be listed."""

from django.core.management.base import BaseCommand
from django.db import connection
from django.utils import timezone

from accounts.models import UserSession


class Command(BaseCommand):
    help = "Remove expired sessions (--all: every session)."

    def add_arguments(self, parser):
        parser.add_argument("--all", action="store_true")

    def handle(self, *args, all=False, **options):
        if UserSession._meta.db_table not in connection.introspection.table_names():  # a restored older database
            self.stdout.write("No session table: nothing to remove.")
            return
        rows = UserSession.objects.all() if all else UserSession.objects.filter(expires_at__lte=timezone.now())
        self.stdout.write(f"Removed {rows.delete()[0]} sessions.")
