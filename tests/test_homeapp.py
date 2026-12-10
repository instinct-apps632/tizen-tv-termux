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

    def test_allowlist_is_exact_id_only(self):
        js = self._app_js()
        table = js[js.index("var KNOWN_APPS"):js.index("var ID_SKIP")]
        # no regular expressions in the table
        self.assertNotIn("/", table.replace('"', ""))
        # launch matching is exact id membership, nothing else
        by_id = js[js.index("function knownById"):js.index("function knownByName")]
        self.assertNotIn(".test(", by_id)
        self.assertNotIn("names", by_id)
        # a name match never grants launch: allowed:true only via the id branch
        self.assertIn("if (byId) return { name: byId.label, generic: false, allowed: true };", js)
        self.assertIn("if (byName) return { name: byName.label, generic: false, allowed: false };", js)
        self.assertEqual(js.count("allowed: true"), 1)

    def test_no_system_shortcuts(self):
        js = self._app_js()
        for gone in ("tryLaunchCandidates", "SHORTCUT_IDS", "SETTINGS_IDS",
                     "SOURCE_IDS", "SAMSUNG_HOME_IDS", "openSamsungHome"):
            self.assertNotIn(gone, js)

    def test_single_launch_checkpoint(self):
        js = self._app_js()
        self.assertIn("function isLaunchAllowed(id)", js)
        open_app = js[js.index("function openApp(id)"):js.index("/* ---------- actions on bar items")]
        self.assertIn("isLaunchAllowed(id)", open_app)

    def test_service_off_by_default_and_cancels_pending(self):
        app = self._app_js()
        watch = self._watch_js()
        self.assertIn("home.serviceOff", app)
        # app side: off unless he explicitly switched it on
        self.assertIn('getItem(SERVICE_KEY) !== "on"', app)
        # service side: starts off, watch/away ignored while off
        self.assertIn("off: true", watch)
        self.assertIn("service is off; not watching", watch)
        self.assertIn("cmd === 'off'", watch)
        self.assertIn("guard.off", watch)
        # off cancels pending timers/actions
        self.assertIn("clearInterval(guard.timer)", watch)
        self.assertIn("guard.force = false;", watch)
        # the tick must treat a running AND visible app as on-screen
        self.assertIn("if (state.visible)", watch)

    def test_sims_have_no_absolute_paths(self):
        for name in ("sim_service.js", "sim_allowlist.js"):
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), name), encoding="utf-8") as fh:
                self.assertNotIn("/home/", fh.read(), name)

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

    def test_open_app_skips_helper_and_watch_when_service_off(self):
        js = self._app_js()
        # the helper ping and the local page watch are gated on the service state
        self.assertIn("if (!serviceOff()) { askHelper(id); startPageWatch(id); }", js)

    def test_comeback_paths_check_service_state(self):
        js = self._app_js()
        watch = self._watch_js()
        # app side: bringSelfBack and the pageWatch callback bail when off
        bring = js[js.index("function bringSelfBack"):]
        self.assertIn("if (serviceOff()) return;", bring[:300])
        self.assertIn("if (serviceOff()) { stopPageWatch(); return; }", js)
        self.assertIn("if (!HAS_TIZEN || serviceOff()) return;", js)
        # service side: launchHome is the chokepoint, every async callback re-checks
        launch = watch[watch.index("function launchHome"):]
        self.assertIn("service is off; not bringing the home screen back", launch[:200])
        self.assertGreaterEqual(watch.count("turned off mid-operation"), 5)

    def test_unapproved_system_apps_are_fully_hidden(self):
        js = self._app_js()
        self.assertIn("function autoHidden(a)", js)
        self.assertIn("SYSTEM_PREFIX", js)
        self.assertIn("if (a.generic) return true;", js)
        self.assertIn("if (a.allowed) return false;", js)
        # the app grid filters auto-hidden apps out, not just manual hides
        load = js[js.index("function loadAppsInto"):]
        self.assertIn("!autoHidden(a)", load[:400])

    def test_allowlist_id_provenance_is_documented(self):
        js = self._app_js()
        self.assertIn("id provenance", js)
        self.assertIn("samsung-tizen-launcher catalog", js)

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
