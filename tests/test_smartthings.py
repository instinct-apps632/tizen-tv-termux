"""Tests for the SmartThings cloud module (no network: HTTP is faked)."""

import json
import os
import tempfile
import unittest

from tizentv import smartthings

TOKEN = "12345678-1234-1234-1234-1234567890ab"


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def read(self):
        return json.dumps(self.payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeClient(smartthings.SmartThingsClient):
    """Captures requests instead of sending them; replies from a script."""

    def __init__(self, replies=None):
        super().__init__(TOKEN)
        self.calls = []
        self.replies = list(replies or [])

    def _call(self, method, path, body=None):
        self.calls.append((method, path, body))
        if self.replies:
            return self.replies.pop(0)
        return {}


class TestToken(unittest.TestCase):
    def test_valid(self):
        self.assertTrue(smartthings.valid_token(TOKEN))
        self.assertFalse(smartthings.valid_token("short"))
        self.assertFalse(smartthings.valid_token(""))
        self.assertFalse(smartthings.valid_token(None))

    def test_save_load_forget(self):
        path = os.path.join(tempfile.mkdtemp(), "tok")
        original = smartthings.TOKEN_PATH
        smartthings.TOKEN_PATH = path
        try:
            smartthings.save_token("  %s  " % TOKEN)
            self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o600")
            self.assertEqual(smartthings.load_token(), TOKEN)
            smartthings.forget_token()
            self.assertEqual(smartthings.load_token(), "")
        finally:
            smartthings.TOKEN_PATH = original

    def test_client_rejects_bad_token(self):
        with self.assertRaises(smartthings.SmartThingsError):
            smartthings.SmartThingsClient("not-a-token")


TV = {
    "label": "Living room TV",
    "deviceId": "dev-1",
    "locationId": "loc-1",
    "deviceTypeName": "Samsung TV",
    "components": [{"id": "main", "capabilities": [{"id": "switch"}, {"id": "custom.launchapp"}]}],
}


class TestFindTv(unittest.TestCase):
    def test_prefers_launchapp_capability(self):
        client = FakeClient([{"items": [
            {"label": "TV speaker", "deviceId": "x", "deviceTypeName": "TV accessory", "components": []},
            TV,
        ]}])
        self.assertEqual(client.find_tv()["deviceId"], "dev-1")

    def test_by_label(self):
        client = FakeClient([{"items": [TV]}])
        self.assertEqual(client.find_tv("Living room TV")["deviceId"], "dev-1")

    def test_no_tv_at_all(self):
        client = FakeClient([{"items": [
            {"label": "Washer", "deviceId": "w1", "deviceTypeName": "Appliance", "components": []},
        ]}])
        self.assertIsNone(client.find_tv("No such TV"))


class TestCommands(unittest.TestCase):
    def test_launch_app_payload(self):
        client = FakeClient()
        client.launch_app("dev-1")
        method, path, body = client.calls[0]
        self.assertEqual(method, "POST")
        self.assertEqual(path, "/devices/dev-1/commands")
        cmd = body["commands"][0]
        self.assertEqual(cmd["capability"], "custom.launchapp")
        self.assertEqual(cmd["command"], "launchApp")
        self.assertEqual(cmd["arguments"], [smartthings.APP_ID])


class TestRules(unittest.TestCase):
    def test_poweron_rule_shape(self):
        client = FakeClient()
        client.create_poweron_rule("dev-1", "loc-1")
        method, path, body = client.calls[0]
        self.assertEqual(path, "/rules?locationId=loc-1")
        self.assertEqual(body["name"], smartthings.RULE_POWERON)
        cond = body["actions"][0]["if"]
        self.assertEqual(cond["equals"]["left"]["device"]["capability"], "switch")
        self.assertEqual(cond["equals"]["left"]["device"]["trigger"], "Always")
        self.assertEqual(cond["equals"]["right"], {"string": "on"})
        then = cond["then"]
        self.assertEqual(then[0]["sleep"]["duration"]["value"], {"integer": 8})
        launch = then[1]["command"]["commands"][0]
        self.assertEqual(launch["capability"], "custom.launchapp")
        self.assertEqual(launch["arguments"], [{"string": smartthings.APP_ID}])

    def test_checkin_rule_shape(self):
        client = FakeClient()
        client.create_checkin_rule("dev-1", "loc-1", boot_delay=15, press_home=True)
        _, _, body = client.calls[0]
        self.assertEqual(body["name"], smartthings.RULE_CHECKIN)
        ands = body["actions"][0]["if"]["and"]
        self.assertEqual(ands[0]["greaterThan"]["left"]["device"]["capability"], "samsungvd.thingStatus")
        self.assertEqual(ands[0]["greaterThan"]["left"]["device"]["trigger"], "Always")
        self.assertEqual(ands[0]["greaterThan"]["right"], {"integer": 0})
        self.assertEqual(ands[1]["equals"]["left"]["device"]["attribute"], "switch")
        self.assertEqual(ands[1]["equals"]["left"]["device"]["trigger"], "Never")
        self.assertEqual(ands[2]["equals"]["left"]["device"]["capability"], "tvChannel")
        self.assertEqual(ands[2]["equals"]["right"], {"string": smartthings.APP_ID})
        then = body["actions"][0]["if"]["then"]
        self.assertEqual(then[0]["sleep"]["duration"]["value"], {"integer": 15})
        key = then[1]["command"]["commands"][0]
        self.assertEqual(key["capability"], "samsungvd.remoteControl")
        self.assertEqual(key["arguments"][0], {"string": "HOME"})
        self.assertEqual(then[2]["sleep"]["duration"]["value"], {"integer": 4})
        self.assertEqual(then[3]["command"]["commands"][0]["capability"], "custom.launchapp")

    def test_checkin_rule_without_home_key(self):
        client = FakeClient()
        client.create_checkin_rule("dev-1", "loc-1", press_home=False)
        _, _, body = client.calls[0]
        then = body["actions"][0]["if"]["then"]
        self.assertEqual(len(then), 2)
        self.assertEqual(then[1]["command"]["commands"][0]["capability"], "custom.launchapp")

    def test_delete_rules_by_name(self):
        client = FakeClient([
            {"items": [
                {"id": "r1", "name": smartthings.RULE_POWERON},
                {"id": "r2", "name": "someone else's rule"},
                {"id": "r3", "name": smartthings.RULE_POWERON},
            ]},
            {},
            {},
        ])
        self.assertEqual(client.delete_rules_by_name("loc-1", smartthings.RULE_POWERON), 2)
        paths = [p for m, p, b in client.calls if m == "DELETE"]
        self.assertIn("/rules/r1?locationId=loc-1", paths)
        self.assertIn("/rules/r3?locationId=loc-1", paths)
        self.assertNotIn("/rules/r2?locationId=loc-1", paths)


if __name__ == "__main__":
    unittest.main()
