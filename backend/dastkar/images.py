"""Safe handling of uploaded pictures, shared by every feature that accepts one
(categories now; artisan profiles and products later).

`clean_image` never keeps the uploaded bytes. It checks the real content, decodes it,
turns it upright, and writes a fresh file, so EXIF (GPS position, device, owner),
ICC profiles, comments, thumbnails and anything appended to the file are gone.
"""

import io

from django.conf import settings
from django.core.files.base import ContentFile
from PIL import Image, ImageOps
from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail

# Format -> (extension, saving options). No SVG, GIF or documents.
FORMATS = {
    "JPEG": ("jpg", {"quality": 88, "optimize": True}),
    "PNG": ("png", {"optimize": True}),
    "WEBP": ("webp", {"quality": 88, "method": 4}),
}
_MODES = {  # what each output format can store; anything else is converted
    "JPEG": {"RGB", "L"},
    "PNG": {"1", "L", "LA", "P", "RGB", "RGBA"},
    "WEBP": {"RGB", "RGBA"},
}


def reject(code, message, field="image"):
    raise serializers.ValidationError({field: [ErrorDetail(message, code=code)]})


def clean_image(upload, field="image", max_bytes=None, max_side=None):
    """Returns a new, metadata-free `ContentFile` named after its real format.

    Limits come from the settings IMAGE_MAX_BYTES, IMAGE_MIN_SIDE and IMAGE_MAX_SIDE; `max_bytes` and `max_side`
    replace the upper ones for a picture that is already stored. Animated images keep only their first frame.
    """
    if upload.size > (max_bytes or settings.IMAGE_MAX_BYTES):  # before decoding anything
        reject("image_too_large", "The image is too large.", field)
    try:
        with Image.open(upload) as picture:
            kind, (width, height) = picture.format, picture.size  # header only
            if kind not in FORMATS:
                reject("unsupported_image_format", "Use a JPEG, PNG or WebP image.", field)
            low, high = settings.IMAGE_MIN_SIDE, max_side or settings.IMAGE_MAX_SIDE
            if not (low <= width <= high and low <= height <= high):
                reject("image_dimensions", "The image dimensions are not allowed.", field)
            picture.verify()  # chunk structure and checksums
            upload.seek(0)
            source = Image.open(upload)  # verify() spoils the first handle
            source.load()  # decodes everything: truncated files fail here
            upright = ImageOps.exif_transpose(source)  # noqa  # also drops the orientation tag
            del source  # a WebP decoder keeps two more copies of the pixels: freed before encoding
            if upright.mode not in _MODES[kind]:
                upright = upright.convert("RGBA" if "A" in upright.mode else "RGB")
            if kind == "JPEG" and upright.mode == "RGBA":
                upright = upright.convert("RGB")
            out = io.BytesIO()
            extension, options = FORMATS[kind]
            # Pillow falls back to the image's own info (ICC profile, JPEG comment, ...)
            # for anything not passed to save(), so clear it, keeping only transparency.
            transparency = upright.info.get("transparency")
            upright.info = {} if transparency is None else {"transparency": transparency}
            upright.save(out, kind, **options)
    except serializers.ValidationError:
        raise
    except Exception:  # unreadable, truncated, a decompression bomb, ...
        reject("invalid_image", "This file is not a readable image.", field)
    return ContentFile(out.getvalue(), name=f"image.{extension}")
