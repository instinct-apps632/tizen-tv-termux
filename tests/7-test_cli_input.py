"""בדיקות לקלט התפריט: EOF מחזיר None, Ctrl+C מחזיר מחרוזת ריקה."""

import builtins
import unittest
from unittest import mock

from tizentv import cli


class TestAsk(unittest.TestCase):
    def test_eof_returns_none(self):
        with mock.patch.object(builtins, "input", side_effect=EOFError):
            self.assertIsNone(cli.ask("שאלה"))

    def test_keyboard_interrupt_returns_empty(self):
        with mock.patch.object(builtins, "input", side_effect=KeyboardInterrupt):
            self.assertEqual(cli.ask("שאלה"), "")

    def test_normal_input_is_stripped(self):
        with mock.patch.object(builtins, "input", return_value="  7  "):
            self.assertEqual(cli.ask("שאלה"), "7")


if __name__ == "__main__":
    unittest.main()
