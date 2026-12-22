import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from push import worker
from push.fcm import Sender

IDLE, FAULT, REFUSED = 5, 10, 300  # seconds to wait: nothing to do, something broke, Firebase refuses this server


class Command(BaseCommand):
    help = "Sends queued push notifications until stopped. Only this process holds the Firebase credential."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="one round, then stop; a fault is not caught")

    def handle(self, *args, once=False, **options):
        if settings.PUSH_PROVIDER != "fcm":
            raise CommandError("DJANGO_PUSH_PROVIDER is not fcm: there is nothing to send with.")
        if not settings.FCM_PROJECT_ID or not settings.FCM_CREDENTIALS_FILE:
            raise CommandError("Set FCM_PROJECT_ID and FCM_CREDENTIALS_FILE.")
        disposable = settings.DEBUG or str(settings.DATABASES["default"]["NAME"]).startswith("dastkar_demo_")
        if settings.FCM_BASE_URL != settings.FCM_GOOGLE and not disposable:
            raise CommandError("FCM_BASE_URL may name a stand-in only on a disposable database.")
        sender = Sender(settings.FCM_PROJECT_ID, settings.FCM_CREDENTIALS_FILE, settings.FCM_BASE_URL)
        while True:
            close_old_connections()
            try:
                wait = 0 if worker.run_once(sender) else IDLE
            except worker.Paused as error:
                if once:
                    raise CommandError(f"Firebase refuses this server ({error}).")
                self.stderr.write(f"push: Firebase refuses this server ({error}); sending is paused")
                wait = REFUSED
            except Exception as error:
                if once:
                    raise
                self.stderr.write(f"push: {type(error).__name__}; trying again")  # a database message can quote a row
                wait = FAULT
            if once:
                return
            time.sleep(wait)
