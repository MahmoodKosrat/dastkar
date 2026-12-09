from django.core.management.base import BaseCommand, CommandError

from customorders import images, services


class Command(BaseCommand):
    help = (
        "Applies every due custom-request deadline and deletes drafts untouched for 30 days. Lists "
        "unreferenced reference-picture files; with --delete-orphans it removes them too. Safe to run "
        "repeatedly; schedule it with expire_orders."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--delete-orphans", action="store_true",
            help="Delete the listed files. Only where this database and the private media folder belong together.",
        )  # fmt: skip
        parser.add_argument(
            "--pair-media", action="store_true",
            help="Once: record that this database owns its private media folder, which --delete-orphans requires.",
        )  # fmt: skip

    def handle(self, *args, **options):
        if options["pair_media"]:
            try:
                images.pair_media()
            except images.Unpaired as e:
                raise CommandError(str(e))
            self.stdout.write("Paired this database with its private media folder.")
            return
        self.stdout.write(f"Expired {services.expire_overdue()} custom request deadline(s).")
        self.stdout.write(f"Deleted {services.purge_stale_drafts()} stale draft(s).")
        try:
            orphans = images.sweep_orphans(delete=options["delete_orphans"])
        except images.Unpaired as e:
            raise CommandError(f"Nothing was deleted: {e}")
        self.stdout.write(f"{'Removed' if options['delete_orphans'] else 'Found'} {len(orphans)} unreferenced file(s).")
        for name in orphans:
            self.stdout.write(f"  {name}")
