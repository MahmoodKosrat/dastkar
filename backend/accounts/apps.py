from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "accounts"

    def ready(self):
        from django.db.models.signals import post_save

        from . import journal

        post_save.connect(journal.record, sender="accounts.AuditLog")
