"""Tests for the personal home-screen app builder."""

import os
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

from tizentv import homeapp


def _fake_photo(path):
    # tiny valid-enough stand-in; builder copies bytes verbatim
    with open(path, "wb") as fh:
        fh.write(b"\xff\xd8\xff\xe0" + b"\x00" * 64)
    return path


class TestBuildHomeWgt(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.photo = _fake_photo(os.path.join(self.dir, "me.jpg"))
        self.dest = os.path.join(self.dir, "home.wgt")

    def test_builds_with_photo_and_name(self):
        homeapp.build_home_wgt(self.photo, "יהודה", self.dest)
        with zipfile.ZipFile(self.dest) as zf:
            names = zf.namelist()
            self.assertIn("config.xml", names)
            self.assertIn("index.html", names)
            self.assertIn("wallpaper.jpg", names)
            self.assertIn("js/config.js", names)
            self.assertIn("js/app.js", names)
            self.assertIn("css/style.css", names)
            self.assertIn("service/watch.js", names)
            self.assertIn("icon.png", names)
            self.assertEqual(zf.read("wallpaper.jpg"), open(self.photo, "rb").read())
            cfg = zf.read("js/config.js").decode("utf-8")
            self.assertIn("יהודה", cfg)
            self.assertIn("wallpaper.jpg", cfg)

    def test_config_xml_valid_tv_app(self):
        homeapp.build_home_wgt(self.photo, "", self.dest)
        with zipfile.ZipFile(self.dest) as zf:
            root = ET.fromstring(zf.read("config.xml"))
        ns = {"t": "http://tizen.org/ns/widgets"}
        app = root.find("t:application", ns)
        self.assertEqual(app.get("package"), "InstHome01")
        self.assertEqual(app.get("id"), homeapp.APP_ID)
        privs = [p.get("name") for p in root.findall("t:privilege", ns)]
        self.assertIn("http://tizen.org/privilege/application.launch", privs)
        self.assertIn("http://tizen.org/privilege/application.info", privs)
        self.assertIn("http://tizen.org/privilege/internet", privs)
        service = root.find("t:service", ns)
        self.assertIsNotNone(service)
        self.assertEqual(service.get("id"), "InstHome01.HomeWatch")
        content = service.find("t:content", ns)
        self.assertEqual(content.get("src"), "service/watch.js")
        setting = root.find("t:setting", ns)
        self.assertEqual(setting.get("background-support"), "enable")

    def test_empty_name_is_allowed(self):
        homeapp.build_home_wgt(self.photo, "", self.dest)
        with zipfile.ZipFile(self.dest) as zf:
            cfg = zf.read("js/config.js").decode("utf-8")
        self.assertIn("name: ''", cfg)

    def test_missing_photo_raises(self):
        with self.assertRaises(FileNotFoundError):
            homeapp.build_home_wgt(os.path.join(self.dir, "nope.jpg"), "x", self.dest)

    def test_template_has_no_personal_data(self):
        # the committed template must stay neutral: default config has no name
        with open(os.path.join(homeapp.template_dir(), "js", "config.js"),
                  encoding="utf-8") as fh:
            committed = fh.read()
        self.assertIn('name: ""', committed)


if __name__ == "__main__":
    unittest.main()

class TestSafetyAudit(unittest.TestCase):
    """Static safety guarantees for the home app (v1.4.3 audit)."""

    def _app_js(self):
        with open(os.path.join(homeapp.template_dir(), "js", "app.js"), encoding="utf-8") as fh:
            return fh.read()

    def _config_xml(self):
        with open(os.path.join(homeapp.template_dir(), "config.xml"), encoding="utf-8") as fh:
            return fh.read()

    def _watch_js(self):
        with open(os.path.join(homeapp.template_dir(), "service", "watch.js"), encoding="utf-8") as fh:
            return fh.read()

    def test_launch_is_allowlisted_at_code_level(self):
        js = self._app_js()
        self.assertIn("allowed", js)
        self.assertIn("אפליקציה לא מאומתת", js)
        # the double-press override from v1.4.2 is gone
        self.assertNotIn("confirmUntil", js)
        self.assertNotIn("confirmId", js)

    def test_only_curated_apps_are_allowed(self):
        js = self._app_js()
        # allowed:true appears exactly once - on the curated-map branch
        self.assertEqual(js.count("allowed: true"), 1)

    def test_service_never_launches_foreign_apps(self):
        js = self._watch_js()
        calls = re.findall(r"tizen\.application\.launch\(([^,)]+)", js)
        self.assertTrue(calls, "expected at least one launch call")
        for target in calls:
            self.assertEqual(target.strip(), "HOME_APP")

    def test_service_has_no_boot_autostart(self):
        xml = self._config_xml()
        self.assertNotIn("on-boot", xml)
        self.assertNotIn("auto-restart", xml)

    def test_network_access_is_localhost_only(self):
        xml = self._config_xml()
        self.assertNotIn('origin="*"', xml)
        for line in xml.splitlines():
            if "<access" in line:
                self.assertTrue("127.0.0.1" in line or "localhost" in line, line)
        # no remote endpoints anywhere in the app or the service
        for body in (self._app_js(), self._watch_js()):
            for match in re.findall(r"https?://[^\"'\s]+", body):
                self.assertTrue(
                    "127.0.0.1" in match or "localhost" in match or "tizen.org" in match,
                    match,
                )

    def test_no_settings_or_key_grab_privileges(self):
        xml = self._config_xml()
        for denied in ("systemsettings", "keygrab", "tvchannel", "inputgenerator",
                       "privileged", "partner"):
            self.assertNotIn(denied, xml.lower())
