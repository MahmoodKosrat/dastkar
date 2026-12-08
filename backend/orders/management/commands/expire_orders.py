from django.core.management.base import BaseCommand

from orders.checkout import expire_overdue


class Command(BaseCommand):
    help = "Cancels every overdue pending order and releases its stock. Safe to run repeatedly."

    def handle(self, *args, **options):
        self.stdout.write(f"Expired {expire_overdue()} order(s).")
