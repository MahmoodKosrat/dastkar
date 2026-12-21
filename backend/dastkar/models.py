from django.db import models


class ThrottleBucket(models.Model):
    """One rate limit of one client or account; written only by `dastkar/throttling.py`."""

    key = models.CharField(max_length=64, primary_key=True)  # SHA-256 of DRF's cache key
    hits = models.JSONField(default=list)  # request times, newest first
    expires = models.FloatField()  # when the newest hit leaves the window (Unix time)
