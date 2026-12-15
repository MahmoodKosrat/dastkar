"""The text policy of a review (and, later, a report): the same characters the messaging policy refuses and keeps,
written here on purpose so that `messaging/` stays untouched. `test_text.py` compares the two on a corpus, so a
drift in either shows up as a failing test.

Kept: ZWNJ and ZWJ (Sorani spelling needs them), LRM and RLM, emoji, line breaks. Refused: control characters
(NUL included), lone surrogates, bidi embedding, override and isolate controls, and invisible fillers. Nothing is
ever echoed back in an error."""

import re
import unicodedata

BIDI_CONTROLS = {*map(chr, range(0x202A, 0x202F)), *map(chr, range(0x2066, 0x206A))}
INVISIBLE = {"­", "ᅟ", "ᅠ", "឴", "឵", "᠎", "​", "⁠", "⠀", "ㅤ", "﻿"}
LINE_BREAKS = {" ": "\n", " ": "\n", "\r\n": "\n", "\r": "\n"}
BLANK_LINES = re.compile(r"\n{3,}")


class BadText(ValueError):
    """`code` is one of invalid_characters, required, too_short, too_long."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def normalise(raw, *, minimum, maximum):
    """The stored text: NFC, line breaks as `\\n`, trimmed, at most one blank line in a row. Empty (or only
    whitespace) is the empty string, which the caller may allow. A non-empty text needs a letter, number,
    punctuation mark or symbol, and `minimum` to `maximum` characters."""
    if len(raw) > maximum * 4:  # judged first: no work is spent on a huge text
        raise BadText("too_long")
    text = unicodedata.normalize("NFC", raw)
    for old, new in LINE_BREAKS.items():
        text = text.replace(old, new)
    for ch in text:
        if ch in BIDI_CONTROLS or ch in INVISIBLE or (unicodedata.category(ch) in ("Cc", "Cs") and ch not in "\n\t"):
            raise BadText("invalid_characters")
    text = BLANK_LINES.sub("\n\n", text.strip())
    if not text:
        return ""
    if not any(unicodedata.category(ch)[0] in "LNPS" for ch in text):
        raise BadText("required")
    if len(text) < minimum:
        raise BadText("too_short")
    if len(text) > maximum:
        raise BadText("too_long")
    return text
