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
            self.assertIn("icons/app0.png", names)
            self.assertNotIn("service/watch.js", names)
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
        self.assertIn("http://tizen.org/privilege/tv.window", privs)
        # tv.inputdevice was dropped: no code registers remote keys anymore
        self.assertNotIn("http://tizen.org/privilege/tv.inputdevice", privs)
        self.assertIn("http://tizen.org/privilege/systeminfo", privs)
        self.assertNotIn("http://tizen.org/privilege/internet", privs)
        # no background service at all in this build
        self.assertIsNone(root.find("t:service", ns))
        setting = root.find("t:setting", ns)
        self.assertEqual(setting.get("background-support"), "disable")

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

    def test_no_background_service_anywhere(self):
        app = self._app_js()
        xml = self._config_xml()
        # no service file, no helper protocol, no comeback machinery
        self.assertNotIn("tizen:service", xml)
        self.assertNotIn('background-support="enable"', xml)
        self.assertFalse(os.path.exists(os.path.join(homeapp.template_dir(), "service")))
        for gone in ("tellHelper", "askHelper", "startPageWatch", "bringSelfBack", "8131"):
            self.assertNotIn(gone, app)

    def test_system_shortcuts_are_fixed_reviewed_constants(self):
        js = self._app_js()
        # exactly two targets, both compile-time constants in SYSTEM_SHORTCUTS
        table = js[js.index("var SYSTEM_SHORTCUTS"):js.index("function isSystemShortcutId")]
        self.assertIn('settings: "com.samsung.tv.coba.setting"', table)
        self.assertIn('store: "com.samsung.tv.store"', table)
        self.assertEqual(len(re.findall(r'"com\.samsung\.tv\.[a-z.]+"', table)), 2)
        # openSystemShortcut takes its id only from that table - never discovery
        body = js[js.index("function openSystemShortcut"):js.index("var hdmiSources")]
        self.assertIn("SYSTEM_SHORTCUTS[key]", body)
        self.assertNotIn("tizen.application.launch", body)
        # shortcuts pass the same single checkpoint as every other launch
        self.assertIn("safeLaunch(id, true", body)
        self.assertIn("isSystemShortcutId(id)", js)
        # and tizen.application.launch exists only inside launchInGroup
        self.assertEqual(js.count("tizen.application.launch("), 1)
        self.assertIn("tizen.application.launch(", js[js.index("function launchInGroup"):js.index("function safeLaunch")])

    def test_hdmi_never_launches_an_app(self):
        js = self._app_js()
        body = js[js.index("var hdmiSources"):js.index("function activateBar")]
        self.assertNotIn("tizen.application.launch", body)
        self.assertIn("tizen.tvwindow", body)

    def test_group_return_is_opt_in_and_bounded(self):
        js = self._app_js()
        # the only appcontrol usage is the GROUP return, gated by the toggle
        self.assertIn('"GROUP"', js)
        # launchInGroup only uses the appcontrol when its caller opts in,
        # and the grid path passes the toggle state as that opt-in
        self.assertIn("if (!useGroup)", js)
        self.assertIn("safeLaunch(id, groupReturn,", js)
        # and it is off until he switches it on from the grid tile
        self.assertIn("var groupReturn = false;", js)

    def test_sims_have_no_absolute_paths(self):
        for name in ("sim_allowlist.js",):
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), name), encoding="utf-8") as fh:
                self.assertNotIn("/home/", fh.read(), name)

    def test_only_curated_apps_are_allowed(self):
        js = self._app_js()
        # allowed:true appears exactly once - on the curated-map branch
        self.assertEqual(js.count("allowed: true"), 1)

    def test_service_has_no_boot_autostart(self):
        xml = self._config_xml()
        self.assertNotIn("on-boot", xml)
        self.assertNotIn("auto-restart", xml)

    def test_unapproved_system_apps_are_fully_hidden(self):
        js = self._app_js()
        self.assertIn("function autoHidden(a)", js)
        self.assertIn("SYSTEM_PREFIX", js)
        self.assertIn("if (a.generic) return true;", js)
        # on the TV itself every unapproved app is hidden, named or not
        self.assertIn("if (HAS_TIZEN) return true;", js)
        self.assertIn("if (a.allowed) return false;", js)
        # the app grid filters auto-hidden apps out, not just manual hides
        load = js[js.index("function loadAppsInto"):]
        self.assertIn("!autoHidden(a)", load[:400])

    def test_allowlist_id_provenance_is_documented(self):
        js = self._app_js()
        self.assertIn("id provenance", js)
        self.assertIn("samsung-tizen-launcher catalog", js)

    def test_no_network_access_at_all(self):
        xml = self._config_xml()
        self.assertNotIn("<access", xml)
        self.assertNotIn("privilege/internet", xml)
        # no remote endpoints anywhere in the app
        for match in re.findall(r"https?://[^\"'\s]+", self._app_js()):
            self.assertTrue("tizen.org" in match or "samsung.com" in match, match)

    def test_no_settings_or_key_grab_privileges(self):
        xml = self._config_xml()
        for denied in ("systemsettings", "keygrab", "tvchannel", "inputgenerator",
                       "privileged", "partner"):
            self.assertNotIn(denied, xml.lower())

