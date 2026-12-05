"""Fail-closed guard for every disposable-environment step. Exit 0 only when Django is really
connected to a database named dastkar_demo_* and both media folders are throwaway folders.
Run from backend/ with the same environment as the step it protects."""

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "dastkar.settings")
import django  # noqa: E402

django.setup()
from django.conf import settings  # noqa: E402
from django.db import connection  # noqa: E402


def refuse(why):
    print(f"REFUSED: {why}", file=sys.stderr)
    sys.exit(1)


with connection.cursor() as cursor:
    cursor.execute("SELECT current_database()")
    actual = cursor.fetchone()[0]  # what the server says, not what an environment variable says
if not re.fullmatch(r"dastkar_demo_[a-z0-9_]+", actual):
    refuse(f"connected to database {actual!r}, not a dastkar_demo_* database")
for name in ("MEDIA_ROOT", "PRIVATE_MEDIA_ROOT"):
    folder = Path(getattr(settings, name)).resolve()
    if folder in {(settings.BASE_DIR / "media").resolve(), (settings.BASE_DIR / "private_media").resolve()} or not folder.is_dir():
        refuse(f"{name} {folder} is not an existing throwaway folder")
print(f"OK: {actual}")
