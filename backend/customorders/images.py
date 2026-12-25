"""Reference pictures of a custom request: private storage, no URL, API only.

Who sees a picture: the Customer who owns the request (a draft too) and the owner of the shop it is
addressed to (once submitted). Anyone else, a Super Admin included, gets a 404, the same as a picture
that does not exist. Every upload is re-encoded by `dastkar.images.clean_image` before anything is
stored. Files are removed after the commit that deleted their row, one named file at a time; the
folder is never emptied recursively, and `sweep_orphans` lists, and on request removes, only unreferenced files of its own
folder that are old enough not to belong to a request still being saved.
"""

import os
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import connection, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from artisans.models import private
from dastkar.images import clean_image
from orders.services import Conflict, _locked_cart, fail

from .models import MAX_IMAGES, CustomRequest, RequestImage

FOLDER = "customorders/requests"
ORPHAN_AGE = timedelta(hours=1)


def _remove_after_commit(file):
    if file:
        name, storage = file.name, file.storage
        transaction.on_commit(lambda: storage.delete(name))


def drop_all(request):
    """Inside a transaction, for a draft being deleted: the rows now, the files after the commit."""
    for item in request.images.select_for_update():
        _remove_after_commit(item.image)
        item.delete()


def _draft(user, pk, lock=True):
    rows = CustomRequest.objects.select_for_update() if lock else CustomRequest.objects
    request = get_object_or_404(rows, pk=pk, customer=user)
    if request.status != "draft":
        raise Conflict("The pictures of a submitted request are final.", code="not_a_draft")
    return request


def _free_position(request):
    used = set(request.images.values_list("position", flat=True))
    free = [n for n in range(MAX_IMAGES) if n not in used]
    if not free:
        fail("image", "too_many_images", "The request has the most pictures allowed.")
    return free[0]


def add_image(user, pk, upload):
    """Refuses what it can first, then validates and re-encodes the upload (before any lock), then stores it for a
    draft of this Customer. Returns the new `RequestImage`."""
    _free_position(_draft(user, pk, lock=False))  # a refused upload is never decoded
    content = clean_image(upload)
    with transaction.atomic():
        _locked_cart(user)
        request = _draft(user, pk)
        item = RequestImage(request=request, position=_free_position(request))
        item.image.save(content.name, content, save=False)
        try:
            item.save()
            request.save(update_fields=["updated_at"])  # a draft being worked on is not stale
        except Exception:
            item.image.storage.delete(item.image.name)  # no file without a row
            raise
        return item


def delete_image(user, pk, image_id):
    """Removes a picture from a draft; its file goes after the commit."""
    with transaction.atomic():
        _locked_cart(user)
        request = _draft(user, pk)
        item = get_object_or_404(request.images, pk=image_id)
        _remove_after_commit(item.image)
        item.delete()
        request.save(update_fields=["updated_at"])


def open_image(user, pk, image_id):
    """The stored picture for its owner or the shop's owner; 404 for everyone else."""
    request = get_object_or_404(CustomRequest.objects.select_related("shop"), pk=pk)
    if not user.is_active or user.is_staff:
        raise Http404
    owner = request.customer_id == user.pk
    # the shop side needs the Artisan role too, as every shop endpoint does: a removed role reads nothing
    shop = request.status != "draft" and request.shop.user_id == user.pk and user.is_artisan
    if not (owner or shop):
        raise Http404
    return get_object_or_404(request.images, pk=image_id).image


class Unpaired(Exception):
    """File removal was refused: this database and this picture folder are not known to belong together."""


MARKER = "customorders/.paired-database"


def _database():
    with connection.cursor() as cursor:
        cursor.execute("SELECT oid, current_database() FROM pg_database WHERE datname = current_database()")
        oid, name = cursor.fetchone()  # what the server says, not what an environment variable says
    return oid, name


def _default_folder():
    return Path(private.location).resolve() == (settings.BASE_DIR / "private_media").resolve()


def _refuse_disposable_on_real_folder(name):
    if name.startswith("dastkar_demo_") and _default_folder():
        raise Unpaired("A disposable database must never point at the real picture folder.")


def pair_media():
    """Records that this database owns this folder, once (never overwritten). Deleting files needs it,
    so a restored copy or a disposable database that is pointed at another folder can never delete there."""
    oid, name = _database()
    _refuse_disposable_on_real_folder(name)
    marker = Path(private.path(MARKER))
    if marker.exists():
        raise Unpaired("This folder is already paired.")
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(f"{oid}:{name}", encoding="utf-8")


def _require_paired():
    oid, name = _database()
    _refuse_disposable_on_real_folder(name)
    marker = Path(private.path(MARKER))
    if not marker.is_file() or marker.read_text(encoding="utf-8").strip() != f"{oid}:{name}":
        raise Unpaired("This folder is not paired with this database (see expire_custom_requests --pair-media).")


def sweep_orphans(now=None, older_than=ORPHAN_AGE, delete=False):
    """The files of the requests folder that no row references and that are older than `older_than` (a
    rolled-back upload leaves one), as names. Deleting (`delete=True`) also needs `_require_paired`: what a
    connected database does not know is not proof that a file is unwanted (a copy of the database beside
    the real folder would call every picture an orphan). A file being uploaded now is young and its row is
    not yet visible, so age protects it; each file is checked against the rows again just before its removal.
    Looks only at that folder, never into subfolders, and never at a file a row names."""
    if delete:
        _require_paired()
    folder = Path(private.path(FOLDER))
    if not folder.is_dir():
        return []
    cutoff = (now or timezone.now()).timestamp() - older_than.total_seconds()
    files = [f for f in os.scandir(folder) if f.is_file(follow_symlinks=False) and f.stat().st_mtime < cutoff]
    known = set(RequestImage.objects.values_list("image", flat=True))  # after listing, so a new row is seen
    stale = [f"{FOLDER}/{f.name}" for f in files if f"{FOLDER}/{f.name}" not in known]
    if not delete:
        return stale
    removed = []
    for name in stale:
        if not RequestImage.objects.filter(image=name).exists():  # a row committed since the listing
            private.delete(name)
            removed.append(name)
    return removed
