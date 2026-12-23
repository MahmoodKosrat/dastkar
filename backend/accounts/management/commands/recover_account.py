from django.core.management.base import BaseCommand, CommandError

from accounts import recovery


class Command(BaseCommand):
    help = (
        "The owner's manual recovery of an account, run on the server after checking the person's identity: start, "
        "then finish 72 hours after the warning was sent. No password is typed or set; see docs/user-management.md."
    )

    def add_arguments(self, parser):
        actions = parser.add_subparsers(dest="action", required=True)
        start = actions.add_parser("start", help="ask for a recovery and warn the old address")
        start.add_argument("email", help="the account's present email address")
        start.add_argument("--new-email", required=True, help="the address the holder can receive at")
        start.add_argument("--evidence", nargs="+", required=True, choices=recovery.EVIDENCE, help="the checks you made")
        start.add_argument("--confirm", action="store_true", help="you made those checks yourself")
        finish = actions.add_parser("finish", help="72 hours after the warning: move the account and end its password")
        finish.add_argument("id", type=int)
        finish.add_argument("--confirm", action="store_true", help="you still know this is the holder")
        finish.add_argument("--dispute-reviewed", action="store_true", help="you checked a dispute or a change again")
        for name in ("cancel", "dispute"):
            actions.add_parser(name).add_argument("id", type=int)
        actions.add_parser("list")

    def handle(self, *args, action, **options):
        try:
            if action in ("start", "finish") and not options["confirm"]:
                raise recovery.Refused("Add --confirm to state that you checked who this person is.")
            if action == "start":
                row = recovery.start(options["email"], options["new_email"], options["evidence"])
                if row.ready_at:
                    self.stdout.write(
                        f"recovery {row.pk} started. NO WARNING: this account never proved an email address, so nobody "
                        "is told and your identity checks are the only protection. It can be finished from "
                        f"{row.ready_at:%Y-%m-%d %H:%M} UTC."
                    )
                else:
                    self.stdout.write(
                        f"recovery {row.pk} started. A warning is queued for the verified address. The 72 hours start "
                        "when the mail server takes it; `recover_account list` shows when they end."
                    )
            elif action == "finish":
                recovery.finish(options["id"], options["dispute_reviewed"])
                self.stdout.write("Finished: sessions ended, and the holder can now set a password from the new address.")
            elif action in ("cancel", "dispute"):
                getattr(recovery, action)(options["id"])
                self.stdout.write(f"recovery {options['id']}: {action} recorded.")
            else:
                for row in recovery.open_recoveries():
                    ends = recovery.hold_ends(row)
                    ready = f"ready {ends:%Y-%m-%d %H:%M} UTC" if ends else "warning not sent yet"
                    self.stdout.write(
                        f"recovery {row.pk}  {row.status}  account {row.user_id} {row.user.email} -> {row.new_email}"
                        f"  {ready}  ({row.evidence})"
                    )
        except recovery.Refused as refused:
            raise CommandError(str(refused))
