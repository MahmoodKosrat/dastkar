from django.core.management.base import BaseCommand

from push import worker


class Command(BaseCommand):
    help = "Forgets every registered phone and unsent push: run after a restore or a new signing key (dastkar.sh does)."

    def handle(self, *args, **options):
        worker.purge()
        self.stdout.write("Every push registration and unsent push was removed.")
