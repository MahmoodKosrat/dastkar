from django.core.management.base import BaseCommand

from accounts import mail_worker


class Command(BaseCommand):
    help = "Removes email requests that are over. Scheduled with the other expiry jobs."

    def handle(self, *args, **options):
        self.stdout.write(f"Pruned {mail_worker.prune()} email request(s).")
