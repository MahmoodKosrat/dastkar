from django.core.management.base import BaseCommand

from dastkar.throttling import prune


class Command(BaseCommand):
    help = "Deletes expired rate-limit counters. Schedule with the other expiry commands."

    def add_arguments(self, parser):
        parser.add_argument("--all", action="store_true", help="forget every limit, expired or not")

    def handle(self, *args, **options):
        self.stdout.write(f"Pruned {prune(everything=options['all'])} rate-limit counters.")
