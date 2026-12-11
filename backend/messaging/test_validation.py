from django.test import SimpleTestCase
from rest_framework.exceptions import ValidationError

from . import validation
from .models import MAX_BODY, PREVIEW


class NormaliseTests(SimpleTestCase):
    def code(self, text):
        with self.assertRaises(ValidationError) as caught:
            validation.normalise(text)
        return caught.exception.get_codes()["body"][0]

    def test_ordinary_text_in_the_three_languages_and_emoji_is_kept(self):
        for text in ("Hello, is the bowl blue?", "سڵاو، ئەم دەفرە شینە؟", "مرحبا، هل الوعاء أزرق؟", "👍", "1", "?", "🇮🇶", "👨‍👩‍👧"):
            self.assertEqual(validation.normalise(text), text)

    def test_zwnj_and_zwj_and_direction_marks_survive_inside_text(self):
        for text in ("دەستکار‌ان", "کوردی‍یە", "abc‏def", "abc‎def"):
            self.assertEqual(validation.normalise(text), text)

    def test_text_is_normalised_to_nfc_and_trimmed(self):
        self.assertEqual(validation.normalise("  é  "), "é")  # e + acute is one character
        self.assertEqual(validation.normalise("\n\n a \n\n"), "a")

    def test_line_breaks_become_one_form_and_blank_lines_are_limited(self):
        self.assertEqual(validation.normalise("a\r\nb\rc d e"), "a\nb\nc\nd\ne")
        self.assertEqual(validation.normalise("a\n\n\n\n\nb"), "a\n\nb")
        self.assertEqual(validation.normalise("a\tb"), "a\tb")

    def test_a_message_that_looks_empty_is_refused(self):
        for text in ("", "   ", "\n\t ", "‌", "‍‍", "‎", "́", "️", "  "):
            self.assertEqual(self.code(text), "required", repr(text))

    def test_invisible_characters_are_refused_anywhere(self):
        for ch in ("​", "⁠", "﻿", "­", "ㅤ", "ᅟ", "ᅠ", "⠀", "឴", "឵", "᠎"):
            for text in (ch, f"hello{ch}", f"{ch}hello"):
                self.assertEqual(self.code(text), "invalid_characters", repr(text))

    def test_direction_overrides_and_isolates_are_refused(self):
        for ch in ("‪", "‫", "‬", "‭", "‮", "⁦", "⁧", "⁨", "⁩"):
            self.assertEqual(self.code(f"abc{ch}def"), "invalid_characters", repr(ch))

    def test_control_characters_are_refused_but_tab_and_newline_are_not(self):
        for ch in ("\x00", "\x01", "\x07", "\x1b", "\x7f", "\x85", "\x9f", "\ud800"):
            self.assertEqual(self.code(f"a{ch}b"), "invalid_characters", repr(ch))

    def test_length_is_counted_in_characters_after_normalising(self):
        self.assertEqual(len(validation.normalise("a" * MAX_BODY)), MAX_BODY)
        self.assertEqual(self.code("a" * (MAX_BODY + 1)), "too_long")
        self.assertEqual(len(validation.normalise("😀" * MAX_BODY)), MAX_BODY)  # not UTF-8 bytes
        self.assertEqual(self.code("😀" * (MAX_BODY + 1)), "too_long")

    def test_only_text_is_accepted(self):
        for value in (None, 5, ["a"], {"a": 1}):
            self.assertEqual(self.code(value), "invalid")

    def test_the_preview_is_one_short_line(self):
        self.assertEqual(validation.preview("a\n\n  b\tc"), "a b c")
        self.assertEqual(len(validation.preview("x" * 500)), PREVIEW)
        self.assertFalse(validation.preview("x" * (PREVIEW - 1) + "‍‌" + "tail").endswith("‍"))
