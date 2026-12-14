from django.apps import AppConfig
from django.db.models.signals import post_save, pre_save


class DeliveriesConfig(AppConfig):
    name = "deliveries"

    def ready(self):
        from accounts.models import User

        from . import services  # so that `accounts` never imports this app

        pre_save.connect(services.before_account_save, sender=User)
        post_save.connect(services.after_account_save, sender=User)
