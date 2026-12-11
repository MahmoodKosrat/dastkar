"""What a message may contain (Stage 10.1, approved). Plain text only: no markup, links or previews are made.

Kept on purpose: ZWNJ and ZWJ (Sorani spelling needs them), LRM and RLM, every emoji, line breaks and tabs.
Refused: control characters, the bidi embedding, override and isolate controls (they spoof text direction), and
invisible characters that make a message look empty. A message needs at least one letter, number, punctuation
mark or symbol, so whitespace, a combining mark alone or a format character alone is not a message."""

import re
import unicodedata

from orders.services import fail

from .models import MAX_BODY, PREVIEW

BIDI_CONTROLS = {*map(chr, range(0x202A, 0x202F)), *map(chr, range(0x2066, 0x206A))}
INVISIBLE = {
    "­", "ᅟ", "ᅠ", "឴", "឵", "᠎", "​", "⁠", "⠀", "ㅤ", "﻿",
}  # fmt: skip
LINE_BREAKS = {" ": "\n", " ": "\n", "\r\n": "\n", "\r": "\n"}


def normalise(raw):
    """The stored body: NFC, line breaks as `\\n`, trimmed, at most one blank line in a row. The same text is
    always the same fingerprint input. Raises a 400 on `body` with `required`, `too_long` or `invalid_characters`."""
    if not isinstance(raw, str):
        fail("body", "invalid", "Send the message as text.")
    text = unicodedata.normalize("NFC", raw)
    for old, new in LINE_BREAKS.items():
        text = text.replace(old, new)
    for ch in text:
        if ch in BIDI_CONTROLS or ch in INVISIBLE or (unicodedata.category(ch) in ("Cc", "Cs") and ch not in "\n\t"):
            fail("body", "invalid_characters", "This message contains characters that are not allowed.")
    text = re.sub(r"\n{3,}", "\n\n", text.strip())
    if not any(unicodedata.category(ch)[0] in "LNPS" for ch in text):
        fail("body", "required", "Write a message.")
    if len(text) > MAX_BODY:
        fail("body", "too_long", f"A message has at most {MAX_BODY} characters.")
    return text


def preview(body):
    """One line of the sender's own words; the conversation row keeps it for the inbox."""
    line = " ".join(body.split())[:PREVIEW]
    return line.rstrip("‌‍")  # never end on a joiner that lost its partner
