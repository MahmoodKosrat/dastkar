"""A record of audited actions outside the database. A restored backup forgets every suspension, deletion, role
change and moderation made after it; these lines, kept off the server, say which to do again. Ids, states and flags
only: no name, address, telephone or written reason."""

import json
import logging

from django.db import transaction

from .audit_safe import safe_changes

log = logging.getLogger("dastkar.security")

REPLAYABLE = {
    "status", "is_active", "is_artisan", "is_driver", "is_staff", "is_superuser", "permissions", "restricted",
    "version", "outcome", "driver", "attempt", "order_status", "stock_state", "payment_status", "report",
    "credentials_reset",  # a restored backup brings the old password back
    "recovery",  # and undoes an account recovery
}  # fmt: skip


def record(sender, instance, created, **kwargs):
    """`post_save` of `AuditLog`. Written after commit, so an action that was rolled back is not listed."""
    if not created:
        return
    changes = safe_changes(instance.changes)
    line = json.dumps({
        "id": instance.pk, "at": instance.created_at.isoformat(), "action": instance.action, "actor": instance.actor_id,
        "target": instance.target_id, "object": [instance.object_type, instance.object_id],
        "changes": {key: value for key, value in changes.items() if key in REPLAYABLE},
    })  # fmt: skip
    transaction.on_commit(lambda: log.info("audit %s", line))
