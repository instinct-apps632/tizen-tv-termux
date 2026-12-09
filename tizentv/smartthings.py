"""SmartThings cloud API: הפעלה אוטומטית של מסך הבית כשהטלוויזיה נדלקת.

פורט מדויק של tools/smartthings-skylight.ps1 מפרויקט Skylight (MIT).
הטלוויזיה מדווחת "נדלקתי" לענן של סמסונג; כלל (Rule) בענן פותח את מסך הבית.
כלל אחד מכסה התעוררות מסטנדביי, וכלל שני מכסה אתחול קר (ניתוק מהחשמל):
הטלוויזיה מעדכנת חותמת זמן בכל צ'ק-אין, והכלל מגיב לזה.

הטוקן הוא סוד אישי של המשתמש: נשמר רק בטלפון, בקובץ עם הרשאות 600,
ולא מודפס ולא נשלח לשום מקום חוץ מ-api.smartthings.com.
"""

import json
import os
import re
import stat
import urllib.error
import urllib.request

API = "https://api.smartthings.com/v1"
APP_ID = "InstHome01.Home"

RULE_POWERON = "InstHome: open home when the TV turns on"
RULE_CHECKIN = "InstHome: open home when the TV checks in"

TOKEN_PATH = os.path.expanduser(os.path.join("~", ".tizen-tv-tool", "smartthings-token"))

_TOKEN_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class SmartThingsError(Exception):
    pass


def valid_token(token):
    return bool(_TOKEN_RE.match((token or "").strip()))


def save_token(token):
    token = token.strip().strip("'\"").strip()
    os.makedirs(os.path.dirname(TOKEN_PATH), exist_ok=True)
    with open(TOKEN_PATH, "w") as fh:
        fh.write(token)
    os.chmod(TOKEN_PATH, stat.S_IRUSR | stat.S_IWUSR)


def load_token():
    try:
        with open(TOKEN_PATH) as fh:
            token = fh.read().strip()
        return token if valid_token(token) else ""
    except OSError:
        return ""


def forget_token():
    try:
        os.unlink(TOKEN_PATH)
    except OSError:
        pass


class SmartThingsClient:
    def __init__(self, token, timeout=15):
        if not valid_token(token):
            raise SmartThingsError("bad_token_format")
        self.token = token.strip()
        self.timeout = timeout

    def _call(self, method, path, body=None):
        url = API + path
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", "Bearer " + self.token)
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8")[:300]
            except Exception:
                pass
            raise SmartThingsError("http_%d %s %s" % (exc.code, path, detail))
        except (urllib.error.URLError, OSError) as exc:
            raise SmartThingsError("network %s" % exc)

    # ---- מכשירים ----
    def devices(self):
        return self._call("GET", "/devices").get("items", [])

    def find_tv(self, label=""):
        devices = self.devices()
        if label:
            for dev in devices:
                if dev.get("label") == label:
                    return dev
        for dev in devices:
            caps = [
                cap.get("id")
                for comp in dev.get("components", [])
                for cap in comp.get("capabilities", [])
            ]
            if "custom.launchapp" in caps:
                return dev
        for dev in devices:
            hay = "%s %s %s" % (dev.get("deviceTypeName", ""), dev.get("name", ""), dev.get("label", ""))
            if "TV" in hay or "tv" in hay:
                return dev
        return None

    # ---- הרצת בדיקה ----
    def launch_app(self, device_id, app_id=APP_ID):
        return self._call("POST", "/devices/%s/commands" % device_id, {
            "commands": [{
                "component": "main",
                "capability": "custom.launchapp",
                "command": "launchApp",
                "arguments": [app_id],
            }]
        })

    # ---- כללים ----
    def list_rules(self, location_id):
        return self._call("GET", "/rules?locationId=%s" % location_id).get("items", [])

    def delete_rule(self, location_id, rule_id):
        return self._call("DELETE", "/rules/%s?locationId=%s" % (rule_id, location_id))

    def delete_rules_by_name(self, location_id, name):
        deleted = 0
        for rule in self.list_rules(location_id):
            if rule.get("name") == name:
                self.delete_rule(location_id, rule["id"])
                deleted += 1
        return deleted

    def _device_operand(self, device_id, capability, attribute, trigger):
        return {"device": {"devices": [device_id], "component": "main",
                           "capability": capability, "attribute": attribute, "trigger": trigger}}

    def _sleep(self, seconds):
        return {"sleep": {"duration": {"value": {"integer": seconds}, "unit": "Second"}}}

    def _launch_cmd(self, device_id, app_id=APP_ID):
        return {"command": {"devices": [device_id], "commands": [{
            "component": "main", "capability": "custom.launchapp",
            "command": "launchApp", "arguments": [{"string": app_id}]}]}}

    def _press_key(self, device_id, key):
        return {"command": {"devices": [device_id], "commands": [{
            "component": "main", "capability": "samsungvd.remoteControl",
            "command": "send",
            "arguments": [{"string": key}, {"string": "PRESS_AND_RELEASED"}]}]}}

    def create_poweron_rule(self, device_id, location_id, delay_seconds=8, app_id=APP_ID):
        then = []
        if delay_seconds > 0:
            then.append(self._sleep(delay_seconds))
        then.append(self._launch_cmd(device_id, app_id))
        rule = {
            "name": RULE_POWERON,
            "actions": [{
                "if": {
                    "equals": {
                        "left": self._device_operand(device_id, "switch", "switch", "Always"),
                        "right": {"string": "on"},
                    },
                    "then": then,
                }
            }],
        }
        return self._call("POST", "/rules?locationId=%s" % location_id, rule)

    def create_checkin_rule(self, device_id, location_id, boot_delay=15,
                            press_home=True, app_id=APP_ID):
        then = [self._sleep(boot_delay)]
        if press_home:
            then.append(self._press_key(device_id, "HOME"))
            then.append(self._sleep(4))
        then.append(self._launch_cmd(device_id, app_id))
        rule = {
            "name": RULE_CHECKIN,
            "actions": [{
                "if": {
                    "and": [
                        {"greaterThan": {
                            "left": self._device_operand(device_id, "samsungvd.thingStatus", "updatedTime", "Always"),
                            "right": {"integer": 0}}},
                        {"equals": {
                            "left": self._device_operand(device_id, "switch", "switch", "Never"),
                            "right": {"string": "on"}}},
                        {"equals": {
                            "left": self._device_operand(device_id, "tvChannel", "tvChannelName", "Never"),
                            "right": {"string": app_id}}},
                    ],
                    "then": then,
                }
            }],
        }
        return self._call("POST", "/rules?locationId=%s" % location_id, rule)

    def execute_rule(self, location_id, rule_id):
        return self._call("POST", "/rules/execute/%s?locationId=%s" % (rule_id, location_id), {})

    def find_rule_by_name(self, location_id, name):
        for rule in self.list_rules(location_id):
            if rule.get("name") == name:
                return rule
        return None
