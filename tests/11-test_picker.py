"""בדיקות לזיהוי מידות תמונה בבורר הרקע של מסך הבית."""

import os
import struct
import tempfile
import unittest

from tizentv.cli import _image_size


def _png_bytes(w, h):
    return b"\x89PNG\r\n\x1a\n" + b"\x00" * 8 + struct.pack(">II", w, h)


def _jpeg_bytes(w, h):
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"\x00" * 14
    sof = b"\xff\xc0" + struct.pack(">H", 17) + b"\x08" + struct.pack(">HH", h, w)
    return b"\xff\xd8" + app0 + sof


class TestImageSize(unittest.TestCase):
    def _write(self, data, suffix):
        fd, path = tempfile.mkstemp(suffix=suffix)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        self.addCleanup(os.unlink, path)
        return path

    def test_png_landscape(self):
        self.assertEqual(_image_size(self._write(_png_bytes(1429, 804), ".png")), (1429, 804))

    def test_png_portrait(self):
        self.assertEqual(_image_size(self._write(_png_bytes(941, 1672), ".png")), (941, 1672))

    def test_jpeg(self):
        self.assertEqual(_image_size(self._write(_jpeg_bytes(1920, 1080), ".jpg")), (1920, 1080))

    def test_nonexistent_file(self):
        self.assertEqual(_image_size("/no/such/file.jpg"), (0, 0))

    def test_not_an_image(self):
        self.assertEqual(_image_size(self._write(b"hello world", ".jpg")), (0, 0))


if __name__ == "__main__":
    unittest.main()
