"""Rate limits shared by every server process. The limits and the sliding window are DRF's own; only the storage and
the client's address differ. One row per key, locked from the read until the write is committed, so simultaneous
requests take turns, including the first ones for a new key. Keys are hashed: no address reaches the table."""

import hashlib
import ipaddress
import json
import time

from django.conf import settings
from django.db import connection, transaction
from rest_framework.settings import api_settings
from rest_framework.throttling import ScopedRateThrottle as DRFScopedRateThrottle
from rest_framework.throttling import SimpleRateThrottle

TABLE = "dastkar_throttlebucket"


def _digest(key):
    return hashlib.sha256(key.encode(errors="replace")).hexdigest()


class _Buckets:
    """The `get` and `set` DRF asks of its cache."""

    def get(self, key, default=None):
        with connection.cursor() as cursor:
            # One statement creates or finds the row and locks it: nothing can delete it in between.
            cursor.execute(
                f"INSERT INTO {TABLE} (key, hits, expires) VALUES (%s, '[]', 0) "
                "ON CONFLICT (key) DO UPDATE SET key = EXCLUDED.key RETURNING hits",
                [_digest(key)],
            )
            hits = cursor.fetchone()[0]
        return json.loads(hits) if isinstance(hits, str) else hits

    def set(self, key, hits, duration):
        with connection.cursor() as cursor:
            cursor.execute(
                f"UPDATE {TABLE} SET hits = %s, expires = %s WHERE key = %s",
                [json.dumps(hits), hits[0] + duration, _digest(key)],  # hits are newest first
            )


def forget(key):
    """Forgets one counter, given as the throttle names it."""
    with connection.cursor() as cursor:
        cursor.execute(f"DELETE FROM {TABLE} WHERE key = %s", [_digest(key)])


def prune(everything=False):
    """Deletes counters nothing can count any more; `everything` forgets all limits."""
    with connection.cursor() as cursor:
        cursor.execute(f"DELETE FROM {TABLE} WHERE expires <= %s", [float("inf") if everything else time.time()])
        return cursor.rowcount


def _address(text):
    """One identity per client: IPv4 as it is, IPv6 by its /64, or None if this is not an address."""
    try:
        address = ipaddress.ip_address(text.strip())
    except ValueError:
        return None
    if address.version == 4:
        return str(address)
    if address.ipv4_mapped:
        return str(address.ipv4_mapped)
    return str(ipaddress.ip_network((address, 64), strict=False))


class DatabaseThrottle(SimpleRateThrottle):
    cache = _Buckets()

    def allow_request(self, request, view):
        with transaction.atomic():  # commits before the view runs: no view lock order sees this row
            return super().allow_request(request, view)

    def get_ident(self, request):
        """The peer, or what a trusted proxy says about it. `X-Forwarded-For` from anyone else is ignored."""
        peer = request.META.get("REMOTE_ADDR") or ""
        proxies = api_settings.NUM_PROXIES
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
        if proxies and forwarded and _is_trusted(peer):
            chain = forwarded.split(",")
            if client := _address(chain[-min(proxies, len(chain))]):
                return client
        return _address(peer) or peer


def _is_trusted(peer):
    try:
        address = ipaddress.ip_address(peer)
    except ValueError:
        return False
    return any(address in ipaddress.ip_network(network) for network in settings.TRUSTED_PROXIES)


class ScopedRateThrottle(DRFScopedRateThrottle, DatabaseThrottle):
    """DRF's per-view scopes, stored and identified as above."""


class PictureMinuteThrottle(DatabaseThrottle):
    """Pictures one account sends or publishes: every one is decoded in memory."""

    scope = "picture_minute"

    def get_cache_key(self, request, view):
        if request.method not in ("POST", "PUT"):  # removing a picture decodes nothing
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


class PictureHourThrottle(PictureMinuteThrottle):
    scope = "picture_hour"


class PictureUploads:
    """For a view that takes or publishes a picture. Stops at the first refusal: DRF asks every limit, so a try the
    minute refuses would still be counted against the hour. List the minute first.

    The body is read before the view runs, so what the view refuses (not yours, full) is answered after the upload has
    arrived, as before those checks. Sign-in, permission and limit refusals still answer before it is read: behind a
    proxy a slow sender can lose that answer (ROADMAP.md, remediation stage 2)."""

    throttle_classes = [PictureMinuteThrottle, PictureHourThrottle]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)  # sign-in, permission and limits, before anything is read
        if request.method in ("POST", "PUT"):
            request.FILES  # reads and bounds the body; nothing is decoded

    def check_throttles(self, request):
        for throttle in self.get_throttles():
            if not throttle.allow_request(request, self):
                self.throttled(request, throttle.wait())
