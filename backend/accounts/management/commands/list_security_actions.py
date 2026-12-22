import json
import re
from datetime import datetime

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Max
from django.utils.dateparse import parse_datetime

from accounts.models import AuditLog

LINE = re.compile(r" audit (\{.*\})\s*$")


class Command(BaseCommand):
    help = (
        "Read only. After a restore: lists the audited actions in a copy of the security record (`dastkar.security`) "
        "that are newer than this database's last audit entry, oldest first. Do each again as the Super Admin."
    )

    def add_arguments(self, parser):
        parser.add_argument("record", help="the copied record file")
        parser.add_argument("--since", help="ISO time; default: the newest audit entry in this database")

    def handle(self, *args, record, since=None, **options):
        cutoff = parse_datetime(since) if since else AuditLog.objects.aggregate(last=Max("created_at"))["last"]
        if since and cutoff is None:
            raise CommandError("--since is not an ISO time.")
        found, seen, unreadable, older = [], set(), 0, 0
        with open(record, encoding="utf-8", errors="replace") as lines:
            for text in lines:
                match = LINE.search(text)
                if not match:
                    unreadable += " audit {" in text
                    continue
                try:
                    entry = json.loads(match.group(1))
                    at = datetime.fromisoformat(entry["at"])
                    key = (entry["id"], entry["at"])
                except (ValueError, KeyError, TypeError):
                    unreadable += 1
                    continue
                if key in seen:
                    continue
                seen.add(key)
                if cutoff and at <= cutoff:
                    older += 1
                else:
                    found.append((at, entry))
        for at, entry in sorted(found, key=lambda pair: (pair[0], pair[1]["id"])):
            changes = ", ".join(f"{key} {value}" for key, value in entry.get("changes", {}).items())
            self.stdout.write(
                f"{entry['at']}  entry {entry['id']}  {entry['action']}  actor {entry['actor']} -> target {entry['target']}"
                f"  {entry['object']}  {changes}"
            )
        self.stdout.write(f"{len(found)} action(s) after {cutoff or 'the beginning'}; {older} older line(s) skipped.")
        if unreadable:
            raise CommandError(f"{unreadable} line(s) of the record could not be read: check the copy before relying on it.")
