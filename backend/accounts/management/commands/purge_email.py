from django.core.management.base import BaseCommand

from accounts import mail_worker


class Command(BaseCommand):
    help = (
        "Forgets every emailed code and queued email, marks no address verified and cancels open recoveries. "
        "`dastkar.sh rotate-key` runs it; run it after any database restored by hand."
    )

    def handle(self, *args, **options):
        mail_worker.purge()
        self.stdout.write("Email codes, queued email and address verifications were forgotten.")
