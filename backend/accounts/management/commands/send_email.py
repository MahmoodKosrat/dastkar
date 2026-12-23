import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections, connection

from accounts import mail_queue, mail_worker

IDLE, FAULT = 3, 10  # seconds to wait: nothing to do, something broke


class Command(BaseCommand):
    help = "Sends the queued email until stopped. Only this process holds the mail server's password."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="what is due now, then stop; a fault is not caught")

    def handle(self, *args, once=False, **options):
        if not mail_queue.available():
            raise CommandError("DJANGO_EMAIL_DELIVERY is not smtp, or DJANGO_EMAIL_CODE_KEY is missing.")
        if not settings.EMAIL_HOST or not settings.DEFAULT_FROM_EMAIL:
            raise CommandError("Set DJANGO_EMAIL_HOST and DJANGO_EMAIL_FROM.")
        disposable = settings.DEBUG or str(connection.settings_dict["NAME"]).startswith("dastkar_demo_")
        if not settings.EMAIL_USE_TLS and not disposable:
            raise CommandError("Email goes out only over TLS: set DJANGO_EMAIL_TLS=true.")
        while True:
            close_old_connections()
            try:
                taken = mail_worker.run_once()
            except Exception as error:
                if once:
                    raise
                self.stderr.write(f"email: {type(error).__name__}; trying again")  # a database message can quote a row
                time.sleep(FAULT)
                continue
            if not taken:
                if once:
                    return
                time.sleep(IDLE)
