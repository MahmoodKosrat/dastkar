"""The review text policy against the messaging policy (parity), and its own rules. `messaging/` is only read here."""

import unicodedata

from django.test import SimpleTestCase

from messaging import validation as messaging
from rest_framework.exceptions import ValidationError

from . import text

CORPUS = [
    "plain text", "  trimmed  ", "line\nbreak", "two\r\nlines", "old\rmac", "sep arator", "para graph", "a\n\n\n\n\nb",
    "tab\there", "\u0000", "a\u0000b", "\u0007bell", "\x1b[0m", "\x7f", "\ud800", "x\udfffy", "ok‮evil", "iso⁦late⁩",
    "​zero", "­soft", "⁠join", "﻿bom", "⠀braille", "ㅤfiller", "ᅟᅠ", "឴឵", "᠎",
    "کوردی‌یە", "ZWNJ‌ here", "ZWJ‍ here", "‎LRM‏", "emoji 🌸", "عمل يدوي", "!!!", "...", "   ", "́", "‌",
    "é", "é", "٣٤٥", "①", "a", "ab", "abc", "\n", "",
]  # fmt: skip


def messaging_verdict(raw):
    try:
        return "ok", messaging.normalise(raw)
    except ValidationError as error:
        return "refused", None


def review_verdict(raw):
    try:
        return "ok", text.normalise(raw, minimum=1, maximum=2000)
    except text.BadText:
        return "refused", None


class ParityTests(SimpleTestCase):
    def test_the_two_policies_accept_and_refuse_the_same_characters(self):
        """The one difference is by design: whitespace only is an empty review text, a refused message."""
        for raw in CORPUS:
            with self.subTest(raw=repr(raw)):
                a, b = messaging_verdict(raw), review_verdict(raw)
                if not raw.strip():
                    self.assertEqual(b, ("ok", ""))
                    continue
                self.assertEqual(a, b)

    def test_the_character_sets_are_the_same(self):
        self.assertEqual((text.BIDI_CONTROLS, text.INVISIBLE, text.LINE_BREAKS), (messaging.BIDI_CONTROLS, messaging.INVISIBLE, messaging.LINE_BREAKS))


class RuleTests(SimpleTestCase):
    def norm(self, raw):
        return text.normalise(raw, minimum=3, maximum=1000)

    def test_normalisation(self):
        self.assertEqual(self.norm("éclair"), unicodedata.normalize("NFC", "éclair"))
        self.assertEqual(self.norm("  a\r\n\r\n\r\n\r\nb  "), "a\n\nb")
        self.assertEqual(self.norm("   \n "), "")
        self.assertEqual(self.norm("ڕەنگی جوان‌ە"), "ڕەنگی جوان‌ە")

    def test_length_in_characters_after_normalisation(self):
        self.assertEqual(self.norm("abc"), "abc")
        self.assertEqual(len(self.norm("x" * 1000)), 1000)
        for raw, code in (("ab", "too_short"), ("x" * 1001, "too_long"), ("!!", "too_short"), ("́́́", "required"), ("x" * 5000, "too_long")):
            with self.assertRaises(text.BadText) as caught:
                self.norm(raw)
            self.assertEqual(caught.exception.code, code, raw[:10])
        with self.assertRaises(text.BadText) as caught:
            self.norm("\u0000" * 3)
        self.assertEqual(caught.exception.code, "invalid_characters")
