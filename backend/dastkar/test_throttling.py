"""The shared rate limiter: DRF's sliding window in PostgreSQL, one row per key behind a row lock."""

import time
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.db import connection, connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import URLResolver, get_resolver
from rest_framework.test import APIRequestFactory
from rest_framework.throttling import SimpleRateThrottle

from artisans.shop_views import PublishApplicationPictureView
from dastkar.parsers import BoundedMultiPartParser
from dastkar.throttling import DatabaseThrottle, PictureMinuteThrottle, PictureUploads, ScopedRateThrottle

factory = APIRequestFactory()


class View:
    throttle_scope = "probe"


def admit(address="192.0.2.1", rate="3/min", **meta):
    with patch.dict(SimpleRateThrottle.THROTTLE_RATES, {"probe": rate}):
        throttle = ScopedRateThrottle()
        request = factory.post("/x", REMOTE_ADDR=address, **meta)
        request.user = None
        return throttle.allow_request(request, View()), throttle


def rows():
    with connection.cursor() as cursor:
        cursor.execute("SELECT key, hits FROM dastkar_throttlebucket")
        return cursor.fetchall()


class ConcurrencyTests(TransactionTestCase):
    def burst(self, n=8):
        """`n` requests at once, each on its own connection, with a pause between reading and recording."""
        record = SimpleRateThrottle.throttle_success

        def slow(throttle):
            time.sleep(0.05)
            return record(throttle)

        def one(_):
            try:
                return admit()[0]
            finally:
                connections.close_all()

        with patch.object(SimpleRateThrottle, "throttle_success", slow), ThreadPoolExecutor(n) as pool:
            return sum(pool.map(one, range(n)))

    def test_a_new_counter_created_by_many_requests_at_once_admits_exactly_the_limit(self):
        self.assertEqual(self.burst(), 3)

    def test_an_existing_counter_admits_exactly_what_is_left(self):
        admit()
        self.assertEqual(self.burst(), 2)


class WindowTests(TestCase):
    def at(self, seconds):
        with patch.object(SimpleRateThrottle, "timer", staticmethod(lambda: 1000.0 + seconds)):
            return admit(rate="2/min")

    def test_the_window_slides_a_refusal_is_not_counted_and_the_wait_is_exact(self):
        self.assertTrue(self.at(0)[0])
        self.assertTrue(self.at(10)[0])
        allowed, throttle = self.at(20)
        self.assertFalse(allowed)
        self.assertEqual(throttle.wait(), 40)
        self.assertTrue(self.at(60)[0])  # the first has left the window; the refusal at 20 never entered it
        self.assertFalse(self.at(61)[0])

    def test_the_stored_key_does_not_hold_the_address(self):
        admit(address="203.0.113.77")
        ((key, _),) = rows()
        self.assertNotIn("203.0.113.77", key)

    def test_only_expired_counters_are_pruned(self):
        with patch.object(SimpleRateThrottle, "timer", staticmethod(lambda: 1000.0)):
            admit(address="192.0.2.1")  # expired long ago by the real clock
        admit(address="192.0.2.2")
        call_command("prune_throttles", stdout=StringIO())
        self.assertEqual(len(rows()), 1)
        call_command("prune_throttles", "--all", stdout=StringIO())
        self.assertEqual(rows(), [])


class ClientAddressTests(TestCase):
    def ident(self, remote, forwarded=None, proxies=0, trusted=()):
        meta = {"REMOTE_ADDR": remote}
        if forwarded is not None:
            meta["HTTP_X_FORWARDED_FOR"] = forwarded
        with override_settings(TRUSTED_PROXIES=trusted, REST_FRAMEWORK={"NUM_PROXIES": proxies}):
            return DatabaseThrottle.get_ident(None, factory.get("/x", **meta))

    def test_forwarding_headers_are_ignored_without_a_proxy(self):
        self.assertEqual(self.ident("192.0.2.1", "203.0.113.9"), "192.0.2.1")

    def test_a_trusted_proxy_supplies_the_last_address(self):
        self.assertEqual(self.ident("10.0.0.2", "198.51.100.1, 203.0.113.9", 1, ("10.0.0.0/24",)), "203.0.113.9")

    def test_a_caller_that_is_not_the_proxy_cannot_name_itself(self):
        self.assertEqual(self.ident("192.0.2.1", "203.0.113.9", 1, ("10.0.0.0/24",)), "192.0.2.1")

    def test_garbage_from_the_proxy_falls_back_to_the_peer(self):
        self.assertEqual(self.ident("10.0.0.2", "not-an-address", 1, ("10.0.0.0/24",)), "10.0.0.2")

    def test_ipv6_is_grouped_by_network_and_mapped_ipv4_is_ipv4(self):
        self.assertEqual(self.ident("2001:db8:1:2:aaaa::1"), self.ident("2001:db8:1:2:bbbb::2"))
        self.assertNotEqual(self.ident("2001:db8:1:2::1"), self.ident("2001:db8:1:3::1"))
        self.assertEqual(self.ident("::ffff:192.0.2.1"), "192.0.2.1")


def views(patterns):
    for pattern in patterns:
        if isinstance(pattern, URLResolver):
            yield from views(pattern.url_patterns)
        elif cls := getattr(pattern.callback, "view_class", None):
            yield cls


class CoverageTests(TestCase):
    def test_every_endpoint_limits_through_the_database(self):
        for view in views(get_resolver().url_patterns):
            for throttle in getattr(view, "throttle_classes", []):
                with self.subTest(view=view.__name__, throttle=throttle.__name__):
                    self.assertTrue(issubclass(throttle, DatabaseThrottle))

    def test_every_picture_upload_and_publish_is_limited_per_account(self):
        takes = {v for v in views(get_resolver().url_patterns) if BoundedMultiPartParser in getattr(v, "parser_classes", [])}
        self.assertGreaterEqual(len(takes), 8)
        for view in takes | {PublishApplicationPictureView}:  # publishing decodes a stored picture, from a JSON body
            with self.subTest(view=view.__name__):
                self.assertTrue(issubclass(view, PictureUploads))  # so a refused minute never counts against the hour
                self.assertIn(PictureMinuteThrottle, view.throttle_classes)
