"""The name an account had at a moment, for records of the past (orders and delivery attempts). Every rename through
the API is an audit entry that keeps the old name, so nothing is copied onto the records and older ones are covered.
Whoever creates such a record locks the account `FOR SHARE` first and a rename locks it for update, so "before" and
"after" cannot be confused. shortcut: a rename typed in a server shell is not audited and shows on old records too."""

from .models import AuditLog


def names_at(moments):
    """For each (user, time), the name the user had then, in the same order. One query for all of them."""
    moments = list(moments)
    renames = {}
    rows = (
        AuditLog.objects.filter(target_id__in={user.pk for user, _ in moments}, changes__has_key="full_name")
        .exclude(action=AuditLog.Action.ACCOUNT_CREATED)  # [None, name]: not a rename
        .order_by("id")
        .values_list("target_id", "created_at", "changes")
    )  # fmt: skip
    for target, at, changes in rows:
        renames.setdefault(target, []).append((at, changes["full_name"][0]))
    return [
        next((old for at, old in renames.get(user.pk, []) if at > moment), user.full_name) for user, moment in moments
    ]
