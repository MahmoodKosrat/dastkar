"""`list_security_actions`: what to do again after a restore."""

import json
import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

LOG = "2026-12-21 20:00:00,000 INFO dastkar.security audit "


def line(entry_id, at, action="account_updated", **changes):
    body = {"id": entry_id, "at": at, "action": action, "actor": 1, "target": 2, "object": ["", None], "changes": changes}
    return LOG + json.dumps(body)


class SecurityRecordTests(TestCase):
    def run_command(self, lines, *options):
        with tempfile.TemporaryDirectory() as folder:
            record = Path(folder, "security.log")
            record.write_text("\n".join(lines) + "\n", encoding="utf-8")
            out = StringIO()
            try:
                call_command("list_security_actions", str(record), *options, stdout=out)
            except CommandError as error:
                return out.getvalue(), str(error)
        return out.getvalue(), None

    def test_only_newer_actions_are_listed_oldest_first_and_once(self):
        lines = [
            line(1, "2026-12-21T10:00:00+00:00", status=["active", "suspended"]),
            line(3, "2026-12-21T12:00:00+00:00", status=["suspended", "active"]),
            line(2, "2026-12-21T11:00:00+00:00", action="account_deleted"),
            line(2, "2026-12-21T11:00:00+00:00", action="account_deleted"),  # a second copy of the record overlaps
            "unrelated log line",
        ]
        out, error = self.run_command(lines, "--since", "2026-12-21T10:30:00+00:00")
        self.assertIsNone(error)
        listed = [text for text in out.splitlines() if "entry" in text]
        self.assertEqual([text.split()[2] for text in listed], ["2", "3"])
        self.assertIn("account_deleted", listed[0])
        self.assertIn("status ['suspended', 'active']", listed[1])
        self.assertIn("2 action(s)", out)
        self.assertIn("1 older", out)

    def test_a_damaged_line_is_an_error_after_the_rest_is_listed(self):
        out, error = self.run_command([line(5, "2026-12-21T12:00:00+00:00"), LOG + "{broken"], "--since", "2026-01-01T00:00:00+00:00")
        self.assertIn("entry 5", out)
        self.assertIn("could not be read", error)

    def test_default_cutoff_is_the_newest_entry_in_the_database(self):
        out, _ = self.run_command([line(9, "2001-01-01T00:00:00+00:00")])
        self.assertIn("1 action(s)", out)  # an empty database has no entries: everything is newer
