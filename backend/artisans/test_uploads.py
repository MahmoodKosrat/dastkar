"""Picture limits: what still publishes from before uploads shrank to 2048 px, how often one account may upload or
publish, and that a refused upload is never decoded."""

import io
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import connection, connections
from django.test import TransactionTestCase, override_settings
from PIL import Image
from rest_framework.exceptions import ValidationError
from rest_framework.throttling import SimpleRateThrottle

from accounts.test_rbac import account

from . import shop
from .models import Application, ProductImage, ShopImage
from .test_products import PRODUCTS, ProductCase
from .tests import API, picture, upload

SHOP = API + "shop/"
PUBLISH = SHOP + "publish-application-picture/"


def noisy(side):
    """A JPEG of noise: a real picture that is large on disk."""
    out = io.BytesIO()
    Image.merge("RGB", [Image.effect_noise((side, side), 90) for _ in range(3)]).save(out, "JPEG", quality=100)
    return out.getvalue()


def rates(**per_scope):
    return patch.dict(SimpleRateThrottle.THROTTLE_RATES, per_scope)


class UploadCase(ProductCase):
    def send(self, method, url, user, data=None):
        return self.call(method, url, user, {"image": upload(data or picture())}, format="multipart")

    def with_application_picture(self):
        """An approved Artisan and the application portfolio picture they may publish."""
        user = account("customer")
        self.draft(user, specialties=[self.pottery.pk])
        self.assertEqual(self.send("post", API + "application/portfolio/", user).status_code, 201)
        self.assertEqual(self.call("post", API + "application/submit/", user).status_code, 200)
        app = Application.objects.get(user=user)
        self.assertEqual(self.approve(app.pk, [self.pottery.pk]).status_code, 200)
        user.refresh_from_db()
        return user, app.portfolio.get()

    def publish(self, user, item):
        return self.call("post", PUBLISH, user, {"kind": "portfolio", "id": item.pk, "confirm": True})

    def refused(self, status, method, url, user, body=None):
        """The request answers `status` and no picture was opened, the sent one or a stored one."""
        data, extra = (body, {}) if body else ({"image": upload(picture())}, {"format": "multipart"})
        with patch("PIL.Image.open", wraps=Image.open) as opened:
            r = self.call(method, url, user, data, **extra)
        self.assertEqual(r.status_code, status, (url, r.content))
        self.assertFalse(opened.called, f"{method} {url} decoded a refused upload")
        return r


class StoredPictureTests(UploadCase):
    """Publishing re-encodes a picture the server stored earlier, so it is not held to the limits of a new upload."""

    def stored(self, data):
        user, item = self.with_application_picture()
        Path(item.image.path).write_bytes(data)  # as the earlier limits, or a re-encoding, left it
        return user, item

    def test_a_3000px_picture_stored_earlier_still_publishes(self):
        data = picture(size=(3000, 200))
        user, item = self.stored(data)
        r = self.publish(user, item)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Image.open(ShopImage.objects.get().image.path).size, (3000, 200))
        self.assertEqual(Path(item.image.path).read_bytes(), data)  # the original is not touched

    def test_a_stored_picture_larger_than_an_upload_may_be_still_publishes(self):
        data = noisy(1200)
        self.assertGreater(len(data), settings.IMAGE_MAX_BYTES)
        user, item = self.stored(data)
        r = self.publish(user, item)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Path(item.image.path).read_bytes(), data)

    def test_publishing_has_limits_of_its_own(self):
        user, item = self.stored(picture(size=(3000, 200)))
        for limit, code in ((("STORED_IMAGE_MAX_BYTES", 100), "image_too_large"), (("STORED_IMAGE_MAX_SIDE", 2048), "image_dimensions")):
            with self.subTest(code=code), override_settings(**dict([limit])):
                self.assertEqual(self.publish(user, item).json().get("error", {}).get("codes"), {"image": [code]})
        self.assertEqual(ShopImage.objects.count(), 0)


class LargePublishTests(UploadCase):
    """A stored picture beyond the upload size decodes into hundreds of MB: one at a time, over every server process."""

    def test_a_large_publish_waits_its_turn_and_a_small_one_does_not(self):
        user, item = self.with_application_picture()
        large, small = picture(size=(3000, 200)), picture()
        other = connections["default"].copy()  # the database session of another server process
        self.addCleanup(other.close)
        with other.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_lock(hashtext(%s))", [shop.LARGE_PUBLISH_LOCK])
        Path(item.image.path).write_bytes(large)
        with patch("artisans.shop.clean_image") as decode:
            r = self.publish(user, item)
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (429, "throttled"), r.content)
        self.assertTrue(r.has_header("Retry-After"))
        decode.assert_not_called()
        self.assertEqual(ShopImage.objects.count(), 0)
        Path(item.image.path).write_bytes(small)
        self.assertEqual(self.publish(user, item).status_code, 200)  # within today's limits: no turn needed
        other.close()  # its session ends, and the lock with it
        Path(item.image.path).write_bytes(large)
        self.assertEqual(self.publish(user, item).status_code, 200)


class PublishLockReleaseTests(TransactionTestCase):
    """The large-publish lock is the database's: it must not outlive a publish that fails, or a process that dies.
    Real commits (no test transaction), and another database session stands for another server process."""

    def free_for_another_process(self):
        other = connections["default"].copy()
        try:
            with other.cursor() as cursor:
                cursor.execute("SELECT pg_try_advisory_lock(hashtext(%s))", [shop.LARGE_PUBLISH_LOCK])
                return cursor.fetchone()[0]
        finally:
            other.close()

    def publish(self, data):
        profile = SimpleNamespace(application=SimpleNamespace(logo=ContentFile(data, name="stored")))
        with patch.object(shop, "my_profile", return_value=profile), patch.object(shop, "set_picture", return_value="published"):
            return shop.publish_application_picture(None, "logo", None, True)

    def test_the_lock_is_free_after_a_success_and_after_each_failure(self):
        large = picture("PNG", size=(3000, 200))
        self.assertEqual(self.publish(large), "published")
        self.assertTrue(self.free_for_another_process(), "after a success")
        with self.assertRaises(ValidationError):
            self.publish(large[:-40])  # the header reads as large, the decode fails
        self.assertTrue(self.free_for_another_process(), "after a damaged picture")
        with patch.object(shop, "clean_image", side_effect=MemoryError), self.assertRaises(MemoryError):
            self.publish(large)
        self.assertTrue(self.free_for_another_process(), "after an unexpected error")

    def test_the_lock_is_free_after_the_process_holding_it_is_killed(self):
        holder = """
import sys, time, psycopg
with psycopg.connect(**eval(sys.stdin.readline())) as db:
    db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [sys.argv[1]])
    print("held", flush=True)
    time.sleep(60)
"""
        s = connection.settings_dict
        process = subprocess.Popen([sys.executable, "-c", holder, shop.LARGE_PUBLISH_LOCK], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.kill)
        process.stdin.write(repr({"dbname": s["NAME"], "user": s["USER"], "password": s["PASSWORD"], "host": s["HOST"], "port": s["PORT"]}) + "\n")
        process.stdin.close()
        self.assertEqual(process.stdout.readline().strip(), "held")
        self.assertFalse(self.free_for_another_process())
        process.kill()  # as a worker is, when it runs out of memory or time
        process.wait()
        deadline = time.monotonic() + 10
        while not self.free_for_another_process():
            self.assertLess(time.monotonic(), deadline, "the lock outlived its process")
            time.sleep(0.1)


class RefusedUploadTests(UploadCase):
    def test_without_a_shop_or_an_open_application(self):
        pid = self.live()
        image = ProductImage.objects.get(product_id=pid).pk
        nobody = account("customer")
        for status, method, url in (
            (403, "put", SHOP + "logo/"), (403, "post", SHOP + "portfolio/"), (403, "post", f"{PRODUCTS}{pid}/images/"),
            (403, "put", f"{PRODUCTS}{pid}/images/{image}/"), (404, "put", API + "application/logo/"),
            (404, "post", API + "application/portfolio/"),
        ):  # fmt: skip
            self.refused(status, method, url, nobody)

    def test_someone_elses_product(self):
        pid = self.live()
        image = ProductImage.objects.get(product_id=pid).pk
        other = self.approved_artisan()
        self.refused(404, "post", f"{PRODUCTS}{pid}/images/", other)
        self.refused(404, "put", f"{PRODUCTS}{pid}/images/{image}/", other)

    def test_a_product_that_cannot_take_the_picture(self):
        pid = self.live()
        self.refused(404, "put", f"{PRODUCTS}{pid}/images/999999/", self.artisan)
        with override_settings(PRODUCT_MAX_IMAGES=1):
            self.refused(400, "post", f"{PRODUCTS}{pid}/images/", self.artisan)
        self.assertEqual(self.act(pid, "archive").status_code, 200)
        self.refused(400, "post", f"{PRODUCTS}{pid}/images/", self.artisan)

    def test_a_full_portfolio_or_a_submitted_application(self):
        user, item = self.with_application_picture()
        with override_settings(SHOP_PORTFOLIO_MAX_IMAGES=0):
            self.refused(400, "post", SHOP + "portfolio/", user)
            self.refused(400, "post", PUBLISH, user, {"kind": "portfolio", "id": item.pk, "confirm": True})
        applicant = account("customer")
        self.draft(applicant)
        with override_settings(ARTISAN_PORTFOLIO_MAX_IMAGES=0):
            self.refused(400, "post", API + "application/portfolio/", applicant)
        submitted, _ = self.submitted()
        self.refused(400, "put", API + "application/logo/", submitted)
        self.refused(400, "post", API + "application/portfolio/", submitted)


class UploadRateTests(UploadCase):
    def test_the_21st_upload_in_a_minute_is_refused_and_not_decoded(self):
        self.live()  # the first: a product picture
        for _ in range(19):
            self.assertEqual(self.send("put", SHOP + "logo/", self.artisan).status_code, 200)
        r = self.refused(429, "put", SHOP + "logo/", self.artisan)
        self.assertEqual(r.json()["error"]["code"], "throttled")
        self.assertTrue(r.has_header("Retry-After"))
        self.assertEqual(self.call("delete", SHOP + "logo/", self.artisan).status_code, 200)  # removing decodes nothing
        self.assertEqual(self.send("put", SHOP + "logo/", self.approved_artisan()).status_code, 200)  # per account

    def test_every_picture_endpoint_draws_on_the_same_minute(self):
        user, item = self.with_application_picture()  # one upload
        pid = self.live(user)  # two
        image = ProductImage.objects.get(product_id=pid).pk
        with rates(picture_minute="2/min"):
            for method, url in (
                ("put", API + "application/logo/"), ("post", API + "application/portfolio/"), ("put", SHOP + "logo/"),
                ("put", SHOP + "cover/"), ("post", SHOP + "portfolio/"), ("post", f"{PRODUCTS}{pid}/images/"),
                ("put", f"{PRODUCTS}{pid}/images/{image}/"), ("post", "/api/custom/requests/1/images/"),
            ):  # fmt: skip
                self.refused(429, method, url, user)
            self.refused(429, "post", PUBLISH, user, {"kind": "portfolio", "id": item.pk, "confirm": True})

    def test_a_try_the_minute_refuses_does_not_use_up_the_hour(self):
        clock = [1000.0]
        with rates(picture_minute="2/min", picture_hour="4/hour"), patch.object(SimpleRateThrottle, "timer", staticmethod(lambda: clock[0])):
            def tries(n):
                return [self.send("put", SHOP + "logo/", self.artisan).status_code for _ in range(n)]

            self.assertEqual(tries(5), [200, 200, 429, 429, 429])
            clock[0] += 61
            self.assertEqual(tries(2), [200, 200])  # the three refused above never reached the hour
            clock[0] += 61
            r = self.send("put", SHOP + "logo/", self.artisan)
            self.assertEqual(r.status_code, 429)
            self.assertGreater(int(r["Retry-After"]), 60)  # the hour's wait, not the minute's
