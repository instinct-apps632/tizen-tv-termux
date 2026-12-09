"""בדיקות למודול התצוגה hebrew (סדר עברית בטרמינל)."""

import unittest

from tizentv import hebrew


class TestHebrewDisplay(unittest.TestCase):
    def setUp(self):
        hebrew.set_mode("talkback")

    def tearDown(self):
        hebrew.set_mode("talkback")

    def test_talkback_mode_returns_text_unchanged(self):
        text = "שלום עולם 123"
        self.assertEqual(hebrew.disp(text), text)

    def test_default_mode_is_talkback(self):
        self.assertEqual(hebrew.get_mode(), "talkback")

    def test_set_mode_ignores_unknown_values(self):
        hebrew.set_mode("screen")
        hebrew.set_mode("bogus")
        self.assertEqual(hebrew.get_mode(), "screen")

    def test_screen_mode_falls_back_without_bidi(self):
        original = hebrew.get_display
        try:
            hebrew.get_display = None
            hebrew.set_mode("screen")
            text = "שלום עולם"
            self.assertEqual(hebrew.disp(text), text)
        finally:
            hebrew.get_display = original

    @unittest.skipUnless(hebrew.available(), "python-bidi not installed")
    def test_screen_mode_reverses_hebrew_visually(self):
        hebrew.set_mode("screen")
        self.assertEqual(hebrew.disp("שלום"), "םולש")

    @unittest.skipUnless(hebrew.available(), "python-bidi not installed")
    def test_screen_mode_wraps_long_lines(self):
        hebrew.set_mode("screen")
        long_text = " ".join(["מילה"] * 60)
        for line in hebrew.disp(long_text).split("\n"):
            self.assertLessEqual(len(line), 80)


if __name__ == "__main__":
    unittest.main()
