import os
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import models


class Command(BaseCommand):
    help = (
        "Read only. Lists every picture the database names that is missing from its media folder (an error), and every "
        "file in either folder that no row names. Run after a restore, with the application closed."
    )

    def handle(self, *args, **options):
        named, missing = {}, []
        for model in apps.get_models():
            for field in model._meta.concrete_fields:
                if not isinstance(field, models.FileField):
                    continue
                root = os.path.abspath(field.storage.location)
                rows = model._default_manager.exclude(**{field.name: ""}).values_list(field.name, flat=True)
                for name in rows.iterator():
                    named.setdefault(root, set()).add(Path(name).as_posix())
                    if not os.path.isfile(os.path.join(root, name)):
                        missing.append(f"{model._meta.label}.{field.name}: {name}")
        unnamed = []
        for root in {os.path.abspath(settings.MEDIA_ROOT), os.path.abspath(settings.PRIVATE_MEDIA_ROOT)}:
            for folder, _, files in os.walk(root):
                for file in files:
                    relative = Path(folder, file).relative_to(root).as_posix()
                    if relative not in named.get(root, ()):
                        unnamed.append(f"{Path(root).name}/{relative}")
        self.stdout.write(f"{sum(map(len, named.values()))} named, {len(missing)} missing, {len(unnamed)} unnamed.")
        for line in missing:
            self.stdout.write(f"  missing: {line}")
        for line in sorted(unnamed):
            self.stdout.write(f"  unnamed: {line}")
        if missing:
            raise CommandError("Rows name files that are not there.")
