"""Keyword search over Unicode text with the ORM only (no search service)."""

import re
import unicodedata
from functools import reduce
from operator import and_, or_

from django.db.models import CharField, Q, TextField, Transform
from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail

MAX_TERMS, MAX_LENGTH = 6, 100
MARK_CHARS = "ً-ٰٟـ"  # Arabic vowel marks and tatweel: people type without them
MARKS = re.compile(f"[{MARK_CHARS}]")
# Arabic-keyboard kaf and yeh are the same letters as the Kurdish ک and ی to a reader.
FOLD = {"ك": "ک", "ي": "ی"}  # ك -> ک, ي -> ی


def fold(text):
    """The form both the query and the stored text are compared in. Nothing stored changes."""
    return MARKS.sub("", unicodedata.normalize("NFC", text or "")).translate(str.maketrans(FOLD))


class Folded(Transform):
    """SQL twin of `fold`, applied to the column at query time."""

    lookup_name = "folded"
    template = f"TRANSLATE(REGEXP_REPLACE(%(expressions)s, '[{MARK_CHARS}]', '', 'g'), '{''.join(FOLD)}', '{''.join(FOLD.values())}')"
    output_field = TextField()


CharField.register_lookup(Folded)
TextField.register_lookup(Folded)


def search_q(raw, fields, param="search"):
    """Every word must appear (case-insensitively) in at least one of `fields`. Returns None for an
    empty query. `icontains` escapes % and _, so the text is never a pattern.
    shortcut: substring match, no stemming or ranking; add pg_trgm or full-text search when the
    catalogue is large enough for it to matter."""
    text = fold(raw).strip()
    if not text:
        return None
    if "\0" in text:  # PostgreSQL text cannot hold it: the query would fail instead of finding nothing
        raise serializers.ValidationError({param: [ErrorDetail("The search has characters that cannot be used.", code="invalid_characters")]})
    if len(text) > MAX_LENGTH or len(text.split()) > MAX_TERMS:
        raise serializers.ValidationError({param: [ErrorDetail("The search is too long.", code="too_long")]})
    return reduce(and_, (reduce(or_, (Q(**{f"{f}__folded__icontains": w}) for f in fields)) for w in text.split()))
