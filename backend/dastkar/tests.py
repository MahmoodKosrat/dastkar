from unittest.mock import patch

from django.db import OperationalError
from django.test import TestCase


class HealthTests(TestCase):
    def test_reports_ok_with_postgresql(self):
        response = self.client.get("/api/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "database": "postgresql"})

    def test_reports_503_without_leaking_details_when_database_fails(self):
        error = OperationalError("secret connection detail")
        with patch("dastkar.views.connection.cursor", side_effect=error):
            with self.assertLogs("dastkar.views", "ERROR"):
                response = self.client.get("/api/health/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(), {"status": "error", "database": "unavailable"}
        )
