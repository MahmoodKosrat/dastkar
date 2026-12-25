import io
import struct
import time
import zlib

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from PIL import Image, ImageChops, ImageStat
from rest_framework.exceptions import ValidationError

from .images import clean_image

GPS = 0x8825
MAKE, OWNER = 0x010F, 0xA430


def encode(image, kind, **options):
    out = io.BytesIO()
    image.save(out, kind, **options)
    return out.getvalue()


def gradient(size=(120, 80)):
    image = Image.new("RGB", size)
    image.putdata([(x * 2 % 256, y * 3 % 256, 90) for y in range(size[1]) for x in range(size[0])])
    return image


def upload(data, name="photo.jpg"):
    return SimpleUploadedFile(name, data, "image/jpeg")


def code_of(data):
    with SimpleTestCase().assertRaises(ValidationError) as caught:
        clean_image(upload(data))
    return caught.exception.get_codes()["image"][0]


def personal_exif(orientation=None):
    exif = Image.Exif()
    exif[MAKE] = "SecretPhone 9"
    exif[OWNER] = "Sara Ahmed"
    exif.get_ifd(GPS)[2] = (36.19, 0, 0)  # latitude of Erbil
    if orientation:
        exif[0x0112] = orientation
    return exif


def reopen(content):
    return Image.open(io.BytesIO(content.read()))


class MetadataTests(SimpleTestCase):
    def test_jpeg_loses_gps_device_owner_and_icc(self):
        data = encode(gradient(), "JPEG", exif=personal_exif(), icc_profile=b"x" * 40)
        self.assertIn(b"SecretPhone", data)  # the sample really carries it
        result = clean_image(upload(data))
        raw = result.read()
        result.seek(0)
        self.assertNotIn(b"SecretPhone", raw)
        self.assertNotIn(b"Sara Ahmed", raw)
        picture = reopen(result)
        self.assertEqual(dict(picture.getexif()), {})
        self.assertNotIn("icc_profile", picture.info)

    def test_orientation_is_applied_then_removed(self):
        data = encode(gradient((120, 80)), "JPEG", exif=personal_exif(orientation=6))
        picture = reopen(clean_image(upload(data)))
        self.assertEqual(picture.size, (80, 120))  # turned upright
        self.assertNotIn(0x0112, picture.getexif())

    def test_png_text_chunks_and_trailing_bytes_are_gone(self):
        from PIL.PngImagePlugin import PngInfo

        info = PngInfo()
        info.add_text("Author", "Sara Ahmed")
        data = encode(gradient(), "PNG", pnginfo=info) + b"TRAILING-SECRET"
        raw = clean_image(upload(data, "a.png")).read()
        self.assertNotIn(b"Sara Ahmed", raw)
        self.assertNotIn(b"TRAILING-SECRET", raw)

    def test_webp_exif_is_removed(self):
        data = encode(gradient(), "WEBP", exif=personal_exif())
        result = clean_image(upload(data, "a.webp"))
        self.assertEqual(dict(reopen(result).getexif()), {})

    def test_animation_keeps_only_the_first_frame(self):
        frames = [Image.new("RGB", (80, 80), c) for c in ("red", "blue")]
        data = encode(frames[0], "WEBP", save_all=True, append_images=frames[1:])
        picture = reopen(clean_image(upload(data, "a.webp")))
        self.assertEqual(getattr(picture, "n_frames", 1), 1)


class InheritedMetadataTests(SimpleTestCase):
    def test_png_icc_profile_is_dropped(self):
        from PIL import ImageCms

        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        data = encode(gradient(), "PNG", icc_profile=profile)
        self.assertIn("icc_profile", Image.open(io.BytesIO(data)).info)
        picture = reopen(clean_image(upload(data, "a.png")))
        self.assertNotIn("icc_profile", picture.info)

    def test_jpeg_comment_is_dropped(self):
        data = encode(gradient(), "JPEG", comment=b"owner: Sara Ahmed")
        self.assertIn(b"Sara Ahmed", data)
        raw = clean_image(upload(data)).read()
        self.assertNotIn(b"Sara Ahmed", raw)


class QualityTests(SimpleTestCase):
    def test_format_is_kept_and_pixels_stay_close(self):
        source = gradient()
        for kind, ext in (("JPEG", "jpg"), ("PNG", "png"), ("WEBP", "webp")):
            result = clean_image(upload(encode(source, kind), f"a.{ext}"))
            self.assertEqual(result.name, f"image.{ext}")
            picture = reopen(result).convert("RGB")
            self.assertEqual(picture.size, source.size)
            diff = ImageStat.Stat(ImageChops.difference(picture, source)).mean
            self.assertLess(max(diff), 6, kind)

    def test_png_transparency_and_palette_survive(self):
        rgba = Image.new("RGBA", (80, 80), (0, 128, 0, 100))
        self.assertEqual(reopen(clean_image(upload(encode(rgba, "PNG")))).mode, "RGBA")
        palette = gradient().convert("P")
        self.assertEqual(reopen(clean_image(upload(encode(palette, "PNG")))).mode, "P")

    def test_cmyk_jpeg_becomes_rgb(self):
        data = encode(Image.new("CMYK", (80, 80), (0, 0, 0, 0)), "JPEG")
        self.assertEqual(reopen(clean_image(upload(data))).mode, "RGB")


class RejectionTests(SimpleTestCase):
    def test_not_images(self):
        for data in (b"MZ\x90\x00 program", b"<svg xmlns='http://www.w3.org/2000/svg'/>",
                     b"%PDF-1.4", b"", b"GIF89a" + b"\0" * 30):
            self.assertIn(code_of(data), {"invalid_image", "unsupported_image_format"})

    def test_gif_is_not_supported(self):
        self.assertEqual(code_of(encode(gradient(), "GIF")), "unsupported_image_format")

    def test_damaged_files(self):
        data = encode(gradient(), "PNG")
        self.assertEqual(code_of(data[:-30]), "invalid_image")
        jpeg = encode(gradient(), "JPEG")
        self.assertEqual(code_of(jpeg[: len(jpeg) // 2]), "invalid_image")

    def test_sizes(self):
        self.assertEqual(code_of(encode(Image.new("RGB", (10, 10)), "PNG")), "image_dimensions")
        self.assertEqual(code_of(encode(Image.new("1", (5000, 100)), "PNG")), "image_dimensions")

    def test_new_uploads_are_at_most_2048_pixels_a_side(self):
        clean_image(upload(encode(Image.new("1", (2048, 64)), "PNG")))
        self.assertEqual(code_of(encode(Image.new("1", (2049, 64)), "PNG")), "image_dimensions")

    def test_a_stored_picture_may_be_checked_against_wider_limits(self):
        data = encode(Image.new("1", (3000, 64)), "PNG")
        self.assertEqual(clean_image(upload(data), max_side=4096).name, "image.png")
        with self.assertRaises(ValidationError):
            clean_image(upload(data), max_side=4096, max_bytes=10)

    @override_settings(IMAGE_MAX_BYTES=100)
    def test_file_size(self):
        self.assertEqual(code_of(encode(gradient(), "PNG")), "image_too_large")

    def test_decompression_bombs_are_refused_fast(self):
        # Valid 100-byte PNGs whose headers claim far more pixels than allowed. Pillow
        # itself refuses the huge one while opening; the other is refused by the size check.
        for side, expected in ((30000, {"invalid_image", "image_dimensions"}), (9000, {"image_dimensions"})):
            data = bytearray(encode(Image.new("1", (100, 100)), "PNG"))
            data[16:24] = struct.pack(">II", side, side)
            data[29:33] = struct.pack(">I", zlib.crc32(bytes(data[12:29])))
            started = time.monotonic()
            self.assertIn(code_of(bytes(data)), expected)
            self.assertLess(time.monotonic() - started, 1)
