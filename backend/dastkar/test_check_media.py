"""`check_media`: rows without files fail, files without rows are listed."""

import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from catalog.models import Category


class CheckMediaTests(TestCase):
    def run_check(self):
        out = StringIO()
        try:
            call_command("check_media", stdout=out)
        except CommandError as error:
            return out.getvalue(), str(error)
        return out.getvalue(), None

    def test_missing_and_unnamed_files(self):
        with tempfile.TemporaryDirectory() as public, tempfile.TemporaryDirectory() as private:
            with override_settings(MEDIA_ROOT=public, PRIVATE_MEDIA_ROOT=private):
                Category.objects.create(slug="a", name_en="A", image="catalog/category/a.png")
                Path(private, "artisans").mkdir()
                Path(private, "artisans", "stray.png").write_bytes(b"x")
                out, error = self.run_check()
                self.assertIn("1 missing", out)
                self.assertIn("missing: catalog.Category.image: catalog/category/a.png", out)
                self.assertIn(f"unnamed: {Path(private).name}/artisans/stray.png", out)
                self.assertTrue(error)
                Path(public, "catalog", "category").mkdir(parents=True)
                Path(public, "catalog", "category", "a.png").write_bytes(b"x")
                out, error = self.run_check()
                self.assertIn("0 missing", out)
                self.assertIsNone(error)
                self.assertNotIn(f"{Path(public).name}/catalog", out)  # a named file is not listed
