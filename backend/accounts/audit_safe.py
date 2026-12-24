"""What the audit API may show of an entry's `changes`.

The history itself is never edited. Output is built from an explicit allowlist of the
structures the application writes (`{"field": [old, new]}` pairs, a few flags, a reason, an id
list), so a field added to a future entry stays hidden until it is listed here. Pictures show
only whether one is set, never a storage name; nested objects are dropped; text that looks like
a file system path is hidden (moderation reasons are kept as written).
"""

import re

# Fields the accounts, catalog, attribute, artisan and product producers write.
KNOWN = {
    "full_name", "email", "phone_number", "preferred_language", "status", "is_active", "is_artisan", "is_seller",
    "is_driver", "is_staff", "is_superuser", "permissions", "credentials_reset", "archived", "display_order",
    "icon", "slug", "key", "type", "unit", "min_value", "max_value", "max_length", "is_required", "scope", "option",
    "order", "specialties", "subcategory", "restricted", "reason", "payment_status",
    "attempt", "driver", "order_status", "stock_state", "cash_iqd",  # a delivery step: codes and numbers only
    "version", "outcome", "evidence", "target_type", "report",  # Phase 12.4: codes, numbers and a random reference only
    "email_verified", "recovery", "dispute_reviewed", "no_verified_address",  # Phase A.4a: flags, states, kinds only
    "suggestion",  # the category name an Artisan proposed
}  # fmt: skip
KNOWN_PATTERN = re.compile(r"^(name|label|help|description)_(en|ckb|ar)$")
PATH_LIKE = re.compile(r"(^\.\.)|(^[/\\~])|(^[A-Za-z]:[/\\])|([/\\]\.\.)|(private_media|\.(jpe?g|png|webp|gif)\b)", re.I)
MAX_TEXT, MAX_LIST = 500, 200


def _scalar(value, key):
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        if key != "reason" and PATH_LIKE.search(value):
            return "[hidden]"
        return value[:MAX_TEXT]
    return "[hidden]"


def _value(value, key, depth=0):
    if isinstance(value, (list, tuple)):
        if depth >= 2:
            return "[hidden]"
        return [_value(v, key, depth + 1) for v in value[:MAX_LIST]]
    return _scalar(value, key)


def safe_changes(changes):
    out = {}
    for key, value in (changes or {}).items():
        if key == "image":  # a storage name is a file system detail: only whether a picture is set
            pair = value if isinstance(value, (list, tuple)) and len(value) == 2 else [None, value]
            out["image"] = [bool(pair[0]), bool(pair[1])]
        elif key == "permissions":
            out[key] = [[p for p in side if isinstance(p, str) and re.fullmatch(r"manage_[a-z]+", p)] if isinstance(side, (list, tuple)) else None for side in (value if isinstance(value, (list, tuple)) and len(value) == 2 else [None, value])]
        elif key in KNOWN or KNOWN_PATTERN.match(key):
            out[key] = _value(value, key)
    return out
