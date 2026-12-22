"""Malformed text and oversized bodies answer a 4xx in the normal error shape, never a 500, wherever they arrive."""

import json

from django.test import SimpleTestCase
from django.urls import URLResolver, get_resolver
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.settings import api_settings

from accounts.test_api import LOGIN, REGISTER, ApiTestCase
from accounts.test_rbac import account
from dastkar import errors
from dastkar.parsers import BoundedJSONParser, BoundedMultiPartParser


class HostileTextTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.client.raise_request_exception = False

    def raw(self, url, body, **extra):
        return self.client.post(url, body, content_type="application/json", **extra)

    def refused(self, response, *statuses):
        self.assertIn(response.status_code, statuses or (400, 404), response.content[:200])
        self.assertIn("error", response.json())

    def test_a_field_name_that_cannot_be_encoded(self):
        for name in ("\ud800", "a\x00b", "k" * 500):
            with self.subTest(name=name[:5]):
                response = self.raw(REGISTER, json.dumps({name: 1}))
                self.refused(response, 400)
                self.assertNotIn(name, response.json()["error"]["fields"])

    def test_a_value_echoed_by_an_error_message(self):
        self.refused(self.raw(REGISTER, json.dumps({"preferred_language": "\ud800"})), 400)
        self.refused(self.raw(LOGIN, json.dumps({"email": "\ud800@x.example", "password": "\ud800"})), 400, 401)

    def test_nul_in_search_and_filter_parameters(self):
        boss = account("super_admin")
        for url, user in [
            ("/api/products/?city=%00", None),
            ("/api/products/?district=%00", None),
            ("/api/products/?search=%00", None),
            ("/api/shops/?city=%00", None),
            ("/api/shops/%00/", None),
            ("/api/admin/audit-logs/?search=%00", boss),
            ("/api/admin/audit-logs/?object_type=%00", boss),
            ("/api/admin/users/?search=%00", boss),
        ]:
            with self.subTest(url=url):
                if user:  # `force_authenticate(None)` needs the session app, which is not installed
                    self.client.force_authenticate(user)
                response = self.client.get(url)
                self.assertLess(response.status_code, 500, url)

    def test_every_error_is_safe_to_render_whatever_raised_it(self):
        exc = ValidationError({"\ud800": ["x"], "name": ["bad \udfff value"], "rows": [{"a\x00": ["x"]}], 3: ["x"]})
        data = errors.exception_handler(exc, {}).data
        json.dumps(data, ensure_ascii=False).encode()  # what the renderer does
        self.assertIn("name", data["error"]["fields"])
        self.assertIn("non_field_errors", data["error"]["fields"])


class BodySizeTests(ApiTestCase):
    def test_a_json_body_over_the_limit_is_refused_unread(self):
        big = json.dumps({"email": "a@b.example", "password": "x" * BoundedJSONParser.max_bytes})
        response = self.client.post(LOGIN, big, content_type="application/json")
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (413, "request_too_large"))

    def test_an_upload_declared_over_the_limit_is_refused(self):
        self.client.force_authenticate(account("super_admin"))
        response = self.client.put(
            "/api/admin/catalog/categories/1/image/", b"--x--", content_type="multipart/form-data; boundary=x",
            CONTENT_LENGTH=str(BoundedMultiPartParser.max_bytes + 1),
        )
        self.assertEqual(response.status_code, 413, response.content[:200])


class ChunkedBodyTests(ApiTestCase):
    """A body with no declared length (sent chunked) is never read: the answer says so, whatever it holds."""

    def test_a_chunked_json_body_is_refused_with_its_own_answer(self):
        response = self.client.post(LOGIN, b'{"email": "a@b.example", "password": "x"}', content_type="application/json",
                                    CONTENT_LENGTH="", HTTP_TRANSFER_ENCODING="chunked")  # fmt: skip
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (411, "length_required"))

    def test_a_chunked_upload_is_refused_too(self):
        self.client.force_authenticate(account("super_admin"))
        response = self.client.put("/api/admin/catalog/categories/1/image/", b"--x--", content_type="multipart/form-data; boundary=x",
                                   CONTENT_LENGTH="", HTTP_TRANSFER_ENCODING="chunked")  # fmt: skip
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (411, "length_required"))

    def test_a_request_with_no_body_and_no_length_is_not_affected(self):
        response = self.client.post(LOGIN, b"", content_type="application/json", CONTENT_LENGTH="")
        self.assertEqual(response.status_code, 400)  # the empty body is not valid, but is not "chunked"


class ParserCoverageTests(SimpleTestCase):
    def test_no_endpoint_reads_a_body_without_a_limit(self):
        def views(patterns):
            for pattern in patterns:
                if isinstance(pattern, URLResolver):
                    yield from views(pattern.url_patterns)
                elif cls := getattr(pattern.callback, "view_class", None):
                    yield cls

        self.assertTrue(all(issubclass(p, BoundedJSONParser) for p in api_settings.DEFAULT_PARSER_CLASSES))
        for view in views(get_resolver().url_patterns):
            for parser in getattr(view, "parser_classes", []):
                with self.subTest(view=view.__name__, parser=parser.__name__):
                    if issubclass(parser, (JSONParser, MultiPartParser)):
                        self.assertTrue(issubclass(parser, (BoundedJSONParser, BoundedMultiPartParser)))
