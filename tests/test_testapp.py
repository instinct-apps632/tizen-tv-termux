"""Tests for the built-in test app builder."""

import os
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

from tizentv import testapp


class TestBuildWgt(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "test.wgt")
        testapp.build_test_wgt(self.path)

    def test_members(self):
        with zipfile.ZipFile(self.path) as zf:
            names = zf.namelist()
        self.assertIn("config.xml", names)
        self.assertIn("index.html", names)
        self.assertIn("icon.png", names)
        self.assertEqual(len(names), 3)

    def test_config_parses_and_ids(self):
        with zipfile.ZipFile(self.path) as zf:
            root = ET.fromstring(zf.read("config.xml"))
        ns = {"t": "http://tizen.org/ns/widgets"}
        app = root.find("t:application", ns)
        self.assertEqual(app.get("package"), testapp.PACKAGE_ID)
        self.assertEqual(len(testapp.PACKAGE_ID), 10)
        self.assertTrue(testapp.PACKAGE_ID.isalnum())
        self.assertEqual(app.get("id"), testapp.APP_ID)
        content = root.find("{http://www.w3.org/ns/widgets}content")
        self.assertEqual(content.get("src"), "index.html")

    def test_icon_is_valid_png(self):
        with zipfile.ZipFile(self.path) as zf:
            png = zf.read("icon.png")
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        width, height = struct.unpack(">II", png[16:24])
        self.assertEqual((width, height), (96, 96))

    def test_index_is_static_hebrew(self):
        with zipfile.ZipFile(self.path) as zf:
            html = zf.read("index.html").decode("utf-8")
        self.assertIn('dir="rtl"', html)
        self.assertNotIn("http://", html.replace("www.w3.org", ""))
        self.assertNotIn("<script", html)


if __name__ == "__main__":
    unittest.main()
