"""What the report and moderation endpoints accept (Stage 12.4): the bounded JSON object, field checks and text policy
of `reviews.inputs` and `reviews.text` (reused, not copied; the shared `StrictSerializer` stays untouched, R-19), and
errors that never echo the input. A field is type-checked before any value is used; a rejected reason, target type or
outcome is never repeated in the answer."""

import hashlib
import json
import re
import unicodedata

from rest_framework.exceptions import ErrorDetail, ValidationError

from dastkar.params import MAX_ID, whole
from reviews import text
from reviews.inputs import BoundedJSONParser, fail, integer, string, take  # noqa: F401 - the views import them from here

from .models import ACTIONS, MAX_DETAILS, MAX_NOTE, REASONS, TARGETS

KEY = re.compile(r"[A-Za-z0-9_-]{16,64}")
SLUG = re.compile(r"[A-Za-z0-9_-]{1,60}")
REF = re.compile(r"[0-9a-f]{24}")
MAX_REASON = 500  # a moderator's reason for hiding a review: the column's width
OUTCOMES = ("dismissed", "action_taken")
STATUS_FILTERS = ("open", "dismissed", "action_taken", "withdrawn")
STATES = ("published", "withdrawn", "hidden")


def key(value):
    """The `Idempotency-Key` header of a filing: 16 to 64 letters, digits, `_` or `-`."""
    if not KEY.fullmatch(value or ""):
        raise fail("idempotency_key", "invalid", "Send an Idempotency-Key header of 16 to 64 letters or digits.")
    return value


def _text(value, field, minimum, maximum, required):
    try:
        out = text.normalise(string(value, field), minimum=minimum, maximum=maximum)
    except text.BadText as bad:
        raise fail(field, bad.code, "This text is not allowed.") from None
    if required and not out:
        raise fail(field, "required", "This field is required.")
    return out


def target_of(target_type, value):
    """The identifier as sent, checked for its kind: a product id, a shop slug or a review reference."""
    if target_type == "product":
        return integer(value, "target", 1, MAX_ID)
    pattern = SLUG if target_type == "shop" else REF
    if type(value) is not str or not pattern.fullmatch(value):
        raise fail("target", "invalid", "Not a valid identifier.")
    return value


def report(data):
    """{target_type, target, reason, details} of a filing, validated and normalised."""
    take(data, {"target_type", "target", "reason", "details"}, required=("target_type", "target", "reason"))
    kind = data["target_type"]
    if type(kind) is not str or kind not in TARGETS:
        raise fail("target_type", "invalid", "Use product, shop or review.")
    reason = data["reason"]
    if type(reason) is not str or reason not in REASONS[kind]:
        raise fail("reason", "invalid", "Not a reason for this kind of report.")
    details = _text(data["details"], "details", 3, MAX_DETAILS, False) if "details" in data else ""
    if reason == "other" and not details:
        raise fail("details", "required", "Say what is wrong.")
    return {"target_type": kind, "target": target_of(kind, data["target"]), "reason": reason, "details": details}


def filing_fingerprint(data):
    """The normalised request: the target as sent, the reason and the normalised details."""
    raw = json.dumps(
        [data["target_type"], data["target"], data["reason"], data["details"]], ensure_ascii=True, separators=(",", ":")
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def resolution(data):
    """A resolution of a report, validated: {outcome, note, action?, evidence?, expected_version?, hide_reason?}."""
    take(
        data, {"outcome", "note", "action", "evidence", "expected_version", "hide_reason"}, required=("outcome", "note")
    )
    outcome = data["outcome"]
    if type(outcome) is not str or outcome not in OUTCOMES:
        raise fail("outcome", "invalid", "Use dismissed or action_taken.")
    out = {"outcome": outcome, "note": _text(data["note"], "note", 3, MAX_NOTE, True)}
    for name in ("action", "evidence", "expected_version", "hide_reason"):
        if name in data:
            if outcome == "dismissed":
                raise fail(name, "not_allowed", "Not used when a report is dismissed.")
            out[name] = data[name]
    if outcome == "action_taken":
        action = out.get("action")
        if type(action) is not str or action not in {a for choices in ACTIONS.values() for a in choices}:
            raise fail("action", "invalid" if "action" in out else "required", "Name what was done.")
        if "evidence" in out:
            if "expected_version" in out or "hide_reason" in out:
                raise fail("evidence", "not_allowed", "Send evidence, or hide the review now, not both.")
            out["evidence"] = integer(out["evidence"], "evidence", 1, MAX_ID)
        elif action == "hide_review":
            if "expected_version" not in out:
                raise fail("expected_version", "required", "Send the review's current version.")
            out["expected_version"] = version(out["expected_version"])
            if "hide_reason" not in out:
                raise fail("hide_reason", "required", "Give the reason shown to the author.")
            out["hide_reason"] = _text(out["hide_reason"], "hide_reason", 3, MAX_REASON, True)
        else:
            raise fail("evidence", "evidence_required", "Name the audit entry that shows the action.")
    return out


def resolution_fingerprint(data):
    """Every material parameter: outcome, action, evidence, the version, the normalised note and hide reason."""
    parts = [data["outcome"], data.get("action", ""), data.get("evidence"), data.get("expected_version"), data["note"], data.get("hide_reason", "")]
    return hashlib.sha256(json.dumps(parts, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


def version(value):
    return integer(value, "expected_version", 1, 2**31 - 1)


def moderation_reason(value):
    return _text(value, "reason", 3, MAX_REASON, True)


def choice(params, name, allowed):
    """A filter: absent or one of `allowed`; anything else is a 400 that does not echo it."""
    value = params.get(name, "")
    if value and value not in allowed:
        raise ValidationError({name: [ErrorDetail("Not a valid choice.", code="invalid")]})
    return value


def number(params, name):
    value = params.get(name, "")
    if not value:
        return None
    if not value.isascii() or not value.isdigit():
        raise ValidationError({name: [ErrorDetail("A whole number.", code="invalid")]})
    return whole(value, name)


def search(params, name="q"):
    """A search text: at most 100 characters and no control characters or lone surrogates (PostgreSQL text cannot hold NUL,
    and a surrogate cannot be encoded), refused as a 400 that does not echo it."""
    value = params.get(name, "").strip()
    if len(value) > 100:
        raise ValidationError({name: [ErrorDetail("At most 100 characters.", code="too_long")]})
    if any(unicodedata.category(ch) in ("Cc", "Cs") for ch in value):
        raise ValidationError({name: [ErrorDetail("This text is not allowed.", code="invalid_characters")]})
    return value


def pagination(params):
    """`page` and `page_size`, when sent, are whole numbers of at most nine digits: DRF would otherwise quietly use its
    default for a rubbish page size, or answer a rubbish page with a 404."""
    for name in ("page", "page_size"):
        value = params.get(name)
        if value is not None and not (value.isascii() and value.isdigit() and 0 < len(value) <= 9 and int(value) >= 1):
            raise ValidationError({name: [ErrorDetail("A whole number of at least 1.", code="invalid")]})
