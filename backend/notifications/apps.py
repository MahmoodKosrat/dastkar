from django.apps import AppConfig


class NotificationsConfig(AppConfig):
    """The notification centre. No models: the rows are `artisans.Notification`, written by the domains."""

    name = "notifications"
