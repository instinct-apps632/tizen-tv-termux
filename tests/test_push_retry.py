"""בדיקות למנגנון הניסיונות החוזרים של push כשהטלוויזיה מפסיקה לענות."""

import os
import tempfile
import unittest
from unittest import mock

from tizentv.client import SdbClient


def _bare_client():
    c = SdbClient.__new__(SdbClient)
    c.host = "127.0.0.1"
    c.port = 1
    c.timeout = 0.01
    c.attempts = 1
    c.attempt_delay = 0
    c.key_path = ""
    c._key_loader = None
    c.max_data = 1024
    c.device_id = "test"
    c._sock = None
    c._channel = None
    c._next_id = 0
    return c


class TestPushRetry(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp()
        with os.fdopen(fd, "wb") as fh:
            fh.write(b"x" * 100)
        self.addCleanup(os.unlink, self.path)

    def test_retries_then_raises_original_timeout(self):
        c = _bare_client()
        calls = {"open": 0, "connect": 0, "close": 0}

        def fake_open(service):
            calls["open"] += 1
            raise TimeoutError("timed out")

        c.open_channel = fake_open
        c.connect = lambda: calls.__setitem__("connect", calls["connect"] + 1)
        c.close = lambda: calls.__setitem__("close", calls["close"] + 1)
        with mock.patch("tizentv.client.time.sleep"):
            with self.assertRaises(TimeoutError):
                c.push(self.path, "/tmp/x.wgt", attempts=3)
        self.assertEqual(calls["open"], 3)
        # reconnect happens before attempts 2 and 3, not before the first
        self.assertEqual(calls["connect"], 2)
        self.assertEqual(calls["close"], 2)

    def test_success_after_first_stall(self):
        c = _bare_client()
        state = {"open": 0}
        sentinel = object()

        class FakeChannel:
            def close(self):
                pass

        def fake_open(service):
            state["open"] += 1
            if state["open"] == 1:
                raise TimeoutError("timed out")
            return FakeChannel()

        c.open_channel = fake_open
        c.connect = lambda: None
        c.close = lambda: None
        c._sync_write_packet = lambda ch, ident, payload: None
        c._sync_read_response = lambda ch: (b"OKAY", b"")
        with mock.patch("tizentv.client.time.sleep"):
            self.assertIsNone(c.push(self.path, "/tmp/x.wgt", attempts=3))
        self.assertEqual(state["open"], 2)


if __name__ == "__main__":
    unittest.main()
