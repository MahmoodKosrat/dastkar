from django.core.management.base import BaseCommand

from push import worker


class Command(BaseCommand):
    help = "Removes finished push work and long-ended registrations."

    def handle(self, *args, **options):
        queued, phones = worker.cleanup()
        self.stdout.write(f"Removed {queued} old push row(s) and {phones} ended registration(s).")
