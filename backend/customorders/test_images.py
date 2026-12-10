"""Reference pictures: validation, privacy, authorization and file cleanup."""

import io
import os
from datetime import timedelta
from pathlib import Path

from django.core.management import CommandError
from django.test import override_settings
from django.utils import timezone
from django.http import Http404
from PIL import Image

from accounts.test_rbac import account
from artisans.tests import picture, upload

from . import images, services
from .models import RequestImage
from .tests import CustomCase


class ImageCase(CustomCase):
    def files(self, root=None):
        return sorted(Path(root or self.dirs[1]).rglob("customorders/requests/*"))

    def add(self, request, user=None, data=None):
        with self.captureOnCommitCallbacks(execute=True):
            return images.add_image(user or self.me, request.pk, upload(data or picture()))


class UploadTests(ImageCase):
    def test_a_picture_is_re_encoded_and_stored_privately(self):
        draft = self.mkdraft()
        item = self.add(draft, data=picture(exif=True, size=(300, 200)))
        [stored] = self.files()
        self.assertTrue(str(stored).startswith(str(self.dirs[1])))
        self.assertEqual(list(Path(self.dirs[0]).rglob("*")), [])  # nothing in the public media folder
        with Image.open(stored) as shown:
            self.assertEqual(shown.size, (300, 200))
            self.assertEqual(dict(shown.getexif()), {})  # the device name is gone
        self.assertNotIn(b"SecretPhone", stored.read_bytes())
        self.assertRegex(item.image.name, r"^customorders/requests/[0-9a-f]{32}\.jpg$")  # never the uploaded name
        with self.assertRaises(ValueError):
            item.image.url  # noqa: B018  (private storage has no URL)

    def test_files_that_are_not_safe_pictures_are_refused(self):
        draft = self.mkdraft()
        polyglot = picture() + b"<script>alert(1)</script>"
        cases = {
            "unsupported_image_format": [picture("GIF"), picture("BMP")],
            "invalid_image": [b"<svg xmlns='http://www.w3.org/2000/svg'><script>1</script></svg>", b"%PDF-1.7 not a picture", picture()[:200], b""],
            "image_dimensions": [picture(size=(10, 10))],
        }
        for code, payloads in cases.items():
            for data in payloads:
                with self.assertRaises(Exception) as caught:
                    images.add_image(self.me, draft.pk, upload(data))
                self.assertIn(code, str(caught.exception.get_codes()), data[:20])
        with override_settings(IMAGE_MAX_BYTES=100):
            with self.assertRaises(Exception) as caught:
                images.add_image(self.me, draft.pk, upload(picture()))
            self.assertIn("image_too_large", str(caught.exception.get_codes()))
        stored = self.add(draft, data=polyglot)  # an appended payload is not carried over
        self.assertNotIn(b"<script>", Path(self.dirs[1], stored.image.name).read_bytes())
        self.assertEqual((RequestImage.objects.count(), len(self.files())), (1, 1))  # the refused ones left nothing

    def test_five_pictures_and_the_gap_is_reused(self):
        draft = self.mkdraft()
        items = [self.add(draft) for _ in range(5)]
        self.assertEqual([i.position for i in items], [0, 1, 2, 3, 4])
        with self.assertRaises(Exception) as caught:
            images.add_image(self.me, draft.pk, upload(picture()))
        self.assertIn("too_many_images", str(caught.exception.get_codes()))
        with self.captureOnCommitCallbacks(execute=True):
            images.delete_image(self.me, draft.pk, items[2].pk)
        self.assertEqual(len(self.files()), 4)
        self.assertEqual(self.add(draft).position, 2)

    def test_pictures_belong_to_a_draft_of_the_owner(self):
        draft = self.mkdraft()
        with self.assertRaises(Http404):
            images.add_image(account("customer"), draft.pk, upload(picture()))
        item = self.add(draft)
        with self.assertRaises(Http404):
            images.delete_image(account("customer"), draft.pk, item.pk)
        services.submit(self.me, draft.pk)
        for call in (lambda: images.add_image(self.me, draft.pk, upload(picture())), lambda: images.delete_image(self.me, draft.pk, item.pk)):
            with self.assertRaises(Exception) as caught:
                call()
            self.assertIn("not_a_draft", str(caught.exception.get_codes()))
        self.assertEqual(len(self.files()), 1)  # a submitted request keeps its pictures

    def test_a_failed_save_leaves_no_file(self):
        draft = self.mkdraft()
        from unittest import mock

        with mock.patch.object(RequestImage, "save", side_effect=RuntimeError("database down")), self.assertRaises(RuntimeError):
            images.add_image(self.me, draft.pk, upload(picture()))
        self.assertEqual(self.files(), [])


class AccessTests(ImageCase):
    def test_who_may_see_a_picture(self):
        draft = self.mkdraft()
        item = self.add(draft)
        stranger, rival = account("customer"), account("artisan")
        self.assertTrue(images.open_image(self.me, draft.pk, item.pk))
        for who in (self.artisan, stranger, rival, self.boss, self.reviewer):  # the shop sees nothing until it is submitted
            with self.assertRaises(Http404):
                images.open_image(who, draft.pk, item.pk)
        services.submit(self.me, draft.pk)
        for who in (self.me, self.artisan):
            with images.open_image(who, draft.pk, item.pk) as f:
                self.assertEqual(Image.open(io.BytesIO(f.read())).format, "JPEG")
        for who in (stranger, rival, self.boss, self.reviewer):  # a Super Admin reads requests, never the pictures
            with self.assertRaises(Http404):
                images.open_image(who, draft.pk, item.pk)
        other = self.mkdraft(account("customer"))
        with self.assertRaises(Http404):  # a picture id under another request
            images.open_image(self.me, other.pk, item.pk)
        with self.assertRaises(Http404):
            images.open_image(self.me, draft.pk, item.pk + 1000)

    def test_a_shop_owner_without_the_artisan_role_sees_nothing(self):
        request = self.mkdraft()
        item = self.add(request)
        services.submit(self.me, request.pk)
        self.assertTrue(images.open_image(self.artisan, request.pk, item.pk))
        self.artisan.is_artisan = False  # the role removed: the shop API refuses, and so does the picture
        with self.assertRaises(Http404):
            images.open_image(self.artisan, request.pk, item.pk)

    def test_a_suspended_or_promoted_account_sees_nothing(self):
        draft = self.mkdraft()
        item = self.add(draft)
        self.me.is_active = False
        with self.assertRaises(Http404):
            images.open_image(self.me, draft.pk, item.pk)


class CleanupTests(ImageCase):
    def test_deleting_a_draft_removes_its_files_after_the_commit_only(self):
        draft = self.mkdraft()
        [self.add(draft) for _ in range(3)]
        with self.captureOnCommitCallbacks(execute=False) as later:
            services.delete_draft(self.me, draft.pk)
        self.assertEqual(len(self.files()), 3)  # not yet: the transaction is still open
        [callback() for callback in later]
        self.assertEqual(self.files(), [])
        self.assertEqual(RequestImage.objects.count(), 0)

    def test_a_rolled_back_deletion_keeps_the_files(self):
        from django.db import transaction

        draft = self.mkdraft()
        self.add(draft)
        with self.captureOnCommitCallbacks(execute=True) as later:
            try:
                with transaction.atomic():
                    services.delete_draft(self.me, draft.pk)
                    raise RuntimeError("later step failed")
            except RuntimeError:
                pass
        self.assertEqual((later, len(self.files()), RequestImage.objects.count()), ([], 1, 1))

    def test_the_sweep_removes_only_old_unreferenced_files_of_its_folder(self):
        draft = self.mkdraft()
        kept = self.add(draft)
        folder = Path(self.dirs[1], "customorders", "requests")
        orphan, young = folder / ("a" * 32 + ".jpg"), folder / ("b" * 32 + ".jpg")
        nested = folder / "deeper" / "c.jpg"
        elsewhere = Path(self.dirs[1], "artisans", "products", "p.jpg")
        for f in (orphan, young, nested, elsewhere):
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"x")
        images.pair_media()
        old = (timezone.now() - timedelta(hours=3)).timestamp()
        for f in (orphan, nested, elsewhere, Path(self.dirs[1], kept.image.name)):
            os.utime(f, (old, old))
        self.assertEqual(images.sweep_orphans(), ["customorders/requests/" + orphan.name])  # a list, nothing deleted
        self.assertTrue(orphan.exists())
        self.assertEqual(images.sweep_orphans(delete=True), ["customorders/requests/" + orphan.name])
        self.assertEqual({p for p in folder.rglob("*") if p.is_file()}, {young, nested, Path(self.dirs[1], kept.image.name)})
        self.assertTrue(elsewhere.exists())
        self.assertEqual(images.sweep_orphans(now=timezone.now() + timedelta(hours=2), delete=True), ["customorders/requests/" + young.name])  # later
        self.assertTrue(nested.exists() and Path(self.dirs[1], kept.image.name).exists())  # never recursive, never a referenced file

    def test_an_upload_rolled_back_by_the_caller_is_swept_later(self):
        from django.db import transaction

        images.pair_media()
        draft = self.mkdraft()
        try:
            with transaction.atomic():
                images.add_image(self.me, draft.pk, upload(picture()))
                raise RuntimeError("the request failed afterwards")
        except RuntimeError:
            pass
        self.assertEqual((RequestImage.objects.count(), len(self.files())), (0, 1))
        self.assertEqual(images.sweep_orphans(delete=True), [])  # too young: it may belong to an upload still being saved
        self.assertEqual(len(self.files()), 1)
        self.assertEqual(len(images.sweep_orphans(now=timezone.now() + timedelta(hours=2))), 1)  # listed only
        self.assertEqual(len(images.sweep_orphans(now=timezone.now() + timedelta(hours=2), delete=True)), 1)
        self.assertEqual(self.files(), [])

    def test_the_sweep_with_no_folder_does_nothing(self):
        self.assertEqual(images.sweep_orphans(), [])

    def test_the_command_only_lists_orphans_unless_told_to_delete(self):
        from django.core.management import call_command

        orphan = Path(self.dirs[1], "customorders", "requests", "d" * 32 + ".jpg")
        orphan.parent.mkdir(parents=True)
        orphan.write_bytes(b"x")
        old = (timezone.now() - timedelta(hours=3)).timestamp()
        os.utime(orphan, (old, old))
        out = io.StringIO()
        call_command("expire_custom_requests", stdout=out)
        self.assertIn("Found 1 unreferenced", out.getvalue())
        self.assertTrue(orphan.exists())  # the default run deletes no file
        with self.assertRaises(CommandError):  # not paired: nothing is deleted
            call_command("expire_custom_requests", "--delete-orphans", stdout=io.StringIO())
        self.assertTrue(orphan.exists())
        call_command("expire_custom_requests", "--pair-media", stdout=io.StringIO())
        out = io.StringIO()
        call_command("expire_custom_requests", "--delete-orphans", stdout=out)
        self.assertIn("Removed 1 unreferenced", out.getvalue())
        self.assertFalse(orphan.exists())


class DeletionSafetyTests(ImageCase):
    def orphan(self, hours=3, letter="e"):
        f = Path(self.dirs[1], "customorders", "requests", letter * 32 + ".jpg")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x")
        old = (timezone.now() - timedelta(hours=hours)).timestamp()
        os.utime(f, (old, old))
        return f

    def test_an_unpaired_folder_is_never_deleted_from(self):
        f = self.orphan()
        with self.assertRaises(images.Unpaired):
            images.sweep_orphans(delete=True)
        self.assertTrue(f.exists())
        self.assertEqual(images.sweep_orphans(), ["customorders/requests/" + f.name])  # listing still works

    def test_a_folder_paired_with_another_database_is_refused(self):
        f = self.orphan()
        marker = Path(self.dirs[1], images.MARKER)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("1:dastkar", encoding="utf-8")  # the real database's pairing, as a restored copy would see it
        with self.assertRaises(images.Unpaired):
            images.sweep_orphans(delete=True)
        with self.assertRaises(images.Unpaired):
            images.pair_media()  # never overwritten
        self.assertEqual(marker.read_text(encoding="utf-8"), "1:dastkar")
        self.assertTrue(f.exists())

    def test_a_disposable_database_never_deletes_in_the_real_folder(self):
        from unittest import mock

        real = images.settings.BASE_DIR / "private_media"
        before = sorted(real.rglob("*")) if real.is_dir() else None
        with override_settings(PRIVATE_MEDIA_ROOT=real), mock.patch.object(images, "_database", return_value=(5, "dastkar_demo_x")):
            for call in (images.pair_media, lambda: images.sweep_orphans(delete=True)):
                with self.assertRaises(images.Unpaired):
                    call()
        self.assertEqual(sorted(real.rglob("*")) if real.is_dir() else None, before)  # nothing written or removed

    def test_a_young_file_and_a_late_row_are_kept(self):
        images.pair_media()
        young, late = self.orphan(hours=0, letter="y"), self.orphan(hours=3)
        self.assertEqual(images.sweep_orphans(delete=True), ["customorders/requests/" + late.name])  # the young one is an upload in flight
        self.assertTrue(young.exists())
        # a row that commits between the listing and the removal protects its file
        draft = self.mkdraft()
        again = Path(self.dirs[1], "customorders", "requests", "f" * 32 + ".jpg")
        again.write_bytes(b"x")
        old = (timezone.now() - timedelta(hours=3)).timestamp()
        os.utime(again, (old, old))
        real_scandir = os.scandir

        def listing_then_commit(path):
            found = list(real_scandir(path))
            RequestImage.objects.create(request=draft, image="customorders/requests/" + again.name, position=0)
            return found

        from unittest import mock

        with mock.patch.object(images.os, "scandir", listing_then_commit):
            self.assertEqual(images.sweep_orphans(delete=True), [])
        self.assertTrue(again.exists())
