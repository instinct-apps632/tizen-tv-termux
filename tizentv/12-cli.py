#!/usr/bin/env python3
"""כלי התקנת אפליקציות לטלוויזיית סמסונג Tizen - מהטלפון, דרך Termux.

ממשק טקסט פשוט ומונגש ל-TalkBack: בלי צבעים, בלי מסגרות, שורות קצרות.
"""

import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tizentv import diag as diag_mod
from tizentv import discovery, tvrest
from tizentv.client import SdbClient, SdbConnectError
from tizentv.installer import (
    InstallRejected,
    WgtError,
    inspect_wgt,
    install,
    launch_app,
    list_apps_raw,
)

CONFIG_DIR = os.path.expanduser(os.path.join("~", ".tizen-tv-tool"))
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

TIPS = {
    "fail_devmode": [
        "פורט הפיתוח 26101 סגור.",
        "בטלוויזיה: אפליקציות, הגדרות אפליקציות, הקש 12345, הדלק מצב מפתח,",
        "רשום את כתובת ה-IP של הטלפון, ואתחל את הטלוויזיה (ניתוק מהחשמל לדקה).",
    ],
    "ok_sdb": ["חיבור הפיתוח לטלוויזיה עובד."],
    "fail_reset": [
        "הטלוויזיה מאפסת את החיבור מיד. כמעט תמיד זה אומר שה-Host IP ששמור",
        "בטלוויזיה לא תואם לכתובת ה-IP של הטלפון.",
        "פתרון נפוץ בטלוויזיות בעברית: כבה והדלק מצב מפתח, והקש את ה-IP בסדר הפוך.",
    ],
    "fail_auth": ["הטלוויזיה דחתה את מפתח ההתחברות. נסה לכבות ולהדליק מצב מפתח ולאתחל."],
    "fail_other": ["חיבור הפיתוח נכשל מסיבה לא ידועה. שלח את הבלוק למטה לאינסטינקט."],
    "ip_match_normal": ["ה-IP ששמור בטלוויזיה תואם ל-IP של הטלפון."],
    "ip_match_reversed": [
        "שים לב: הטלוויזיה שמרה את ה-IP בסדר הפוך (באג ידוע בטלוויזיות בעברית).",
        "אם החיבור נכשל: כבה והדלק מצב מפתח, והקש את ה-IP של הטלפון בסדר הפוך.",
    ],
    "ip_mismatch": ["ה-IP ששמור בטלוויזיה שונה מה-IP של הטלפון. עדכן אותו בטלוויזיה."],
    "ip_unknown": ["לא הצלחתי לקרוא מהטלוויזיה איזה IP שמור בה."],
    "devmode_reported_off": ["הטלוויזיה מדווחת שמצב מפתח כבוי. הדלק אותו ואתחל."],
}


def say(text=""):
    print(text, flush=True)


def ask(prompt):
    say(prompt)
    try:
        return input("> ").strip()
    except (EOFError, KeyboardInterrupt):
        say("")
        return ""


def load_config():
    try:
        with open(CONFIG_PATH) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w") as fh:
        json.dump(cfg, fh)


def get_tv_ip(cfg):
    tv_ip = cfg.get("tv_ip", "")
    answer = ask(f"כתובת IP של הטלוויזיה? (אנטר = {tv_ip or 'חיפוש אוטומטי'})")
    if answer:
        return answer
    if tv_ip:
        return tv_ip
    say("מחפש טלוויזיה ברשת, כמה שניות...")
    found = discovery.scan_subnet(discovery.phone_ip())
    if not found:
        say("לא נמצאה טלוויזיה עם פורט פיתוח פתוח.")
        return ask("רשום את ה-IP של הטלוויזיה ידנית")
    if len(found) == 1:
        say(f"נמצאה טלוויזיה: {found[0]}")
        return found[0]
    for i, host in enumerate(found, 1):
        say(f"{i}. {host}")
    pick = ask("בחר מספר")
    try:
        return found[int(pick) - 1]
    except (ValueError, IndexError):
        return ""


def connect_or_report(tv_ip):
    client = SdbClient(tv_ip, timeout=8.0, attempts=3, attempt_delay=0.5)
    try:
        client.connect()
    except SdbConnectError as exc:
        say(f"לא הצלחתי להתחבר לטלוויזיה. שלב: {exc.stage}. פרט: {exc.detail}")
        say("כדאי להריץ קודם את האבחון המלא (אפשרות 1).")
        return None
    return client


def do_diag(cfg):
    tv_ip = get_tv_ip(cfg)
    if not tv_ip:
        return
    cfg["tv_ip"] = tv_ip
    save_config(cfg)
    say("מריץ אבחון מלא. זה לוקח עד כחצי דקה...")
    state = diag_mod.collect(tv_ip)
    phone_ip = state.get("phone_ip", "")
    rest = state.get("rest") or {}
    sdb = state.get("sdb") or {}
    say("")
    say("תוצאות:")
    say(f"ה-IP של הטלפון: {phone_ip}")
    say(f"ה-IP ההפוך: {tvrest.reverse_ip(phone_ip)}")
    if rest:
        say(f"דגם: {rest.get('model', '')}. גרסת Tizen: {rest.get('tizen_version', '')}")
        say(f"מצב מפתח לפי הטלוויזיה: {rest.get('developer_mode', '')}")
        say(f"ה-IP ששמור בטלוויזיה: {rest.get('developer_ip', '')}")
    else:
        say("ממשק המידע של הטלוויזיה (8001/8002) לא ענה.")
    say(f"חיבור פיתוח (SDB): {'עובד' if sdb.get('connected') else 'נכשל'}")
    if sdb.get("connected"):
        say(f"מזהה מכשיר: {sdb.get('device_id', '')}")
        say(f"DUID: {sdb.get('duid', '')}")
        if sdb.get("app_count") is not None:
            say(f"אפליקציות מותקנות: {sdb.get('app_count')}")
    elif sdb.get("stage"):
        say(f"נכשל בשלב: {sdb.get('stage')}. פרט: {sdb.get('error', '')}")
    say("")
    say("מה לעשות:")
    for tip_key in diag_mod.guidance(state):
        for line in TIPS.get(tip_key, []):
            if "הפוך" in line and "הקש" in line and phone_ip:
                line = line + f" כלומר: {tvrest.reverse_ip(phone_ip)}"
            say(line)
    say("")
    say("בלוק להעתקה ושליחה לאינסטינקט:")
    say("התחלה")
    say(diag_mod.pasteback_block(state))
    say("סוף")


def do_list_apps(cfg):
    client = connect_or_report(get_tv_ip(cfg))
    if not client:
        return
    try:
        say("אפליקציות מותקנות:")
        raw = list_apps_raw(client)
        lines = [l.strip() for l in raw.splitlines() if l.strip()]
        if not lines:
            say("הטלוויזיה לא החזירה רשימה.")
        for i, line in enumerate(lines, 1):
            say(f"{i}. {line}")
    finally:
        client.close()


def _find_wgts():
    candidates = []
    for folder in (
        os.path.expanduser(os.path.join("~", "storage", "downloads")),
        os.path.expanduser(os.path.join("~", "storage", "shared", "Download")),
        os.getcwd(),
    ):
        candidates.extend(sorted(glob.glob(os.path.join(folder, "*.wgt"))))
    seen = []
    for path in candidates:
        if path not in seen:
            seen.append(path)
    return seen


def do_install(cfg):
    wgts = _find_wgts()
    if wgts:
        say("קבצי WGT שנמצאו בטלפון:")
        for i, path in enumerate(wgts, 1):
            say(f"{i}. {os.path.basename(path)}")
        pick = ask("בחר מספר, או רשום נתיב מלא לקובץ אחר")
        try:
            path = wgts[int(pick) - 1]
        except (ValueError, IndexError):
            path = pick
    else:
        path = ask("לא נמצאו קבצי WGT. רשום נתיב מלא לקובץ")
    if not path:
        return
    try:
        info = inspect_wgt(path)
    except WgtError as exc:
        say(f"הקובץ לא תקין: {exc}")
        return
    say(f"אפליקציה: {info['app_id']}, גרסה {info['version'] or 'לא ידועה'}.")
    if not info["is_signed"]:
        say("אזהרה: לא נמצאה חתימה בקובץ. הטלוויזיה כמעט בטוח תדחה אותו.")
        say("בטלוויזיות Tizen 7 ומעלה נדרשת חתימה שכוללת את ה-DUID של הטלוויזיה.")
    confirm = ask(f"להתקין על {cfg.get('tv_ip', 'הטלוויזיה')}? כתוב כן")
    if confirm != "כן":
        say("בוטל.")
        return
    client = connect_or_report(get_tv_ip(cfg))
    if not client:
        return
    try:
        say("מעלה ומתקין. לא לכבות את הטלוויזיה...")

        def progress(sent, total):
            pct = int(sent * 100 / total) if total else 0
            if pct % 25 == 0:
                say(f"הועלו {pct} אחוז")

        app_id = install(client, path, progress=progress)
        say(f"ההתקנה הצליחה. מזהה האפליקציה: {app_id}")
        say("להרצה מיידית: אפשרות 5 בתפריט.")
    except InstallRejected as exc:
        if exc.kind == "signature":
            say("הטלוויזיה דחתה את החתימה של האפליקציה.")
            say("ב-Tizen 7 ומעלה האפליקציה חייבת להיות חתומה בתעודה שמכילה")
            say("את ה-DUID של הטלוויזיה שלך (תעודת Samsung בחינם, דרך Tizen Studio")
            say("או כלי שחותם בשבילך). פרט טכני:")
        elif exc.kind == "push":
            say("ההעלאה לטלוויזיה נדחתה. פרט:")
        else:
            say("ההתקנה נכשלה. פרט:")
        say(exc.detail[:400])
    except Exception as exc:
        say(f"שגיאה לא צפויה: {exc!r}")
    finally:
        client.close()


def do_launch(cfg):
    client = connect_or_report(get_tv_ip(cfg))
    if not client:
        return
    try:
        raw = list_apps_raw(client)
        lines = [l.strip() for l in raw.splitlines() if l.strip()]
        for i, line in enumerate(lines, 1):
            say(f"{i}. {line}")
        pick = ask("בחר מספר אפליקציה להרצה, או רשום מזהה אפליקציה")
        app_id = ""
        try:
            chosen = lines[int(pick) - 1]
            app_id = chosen.split()[-1] if chosen.split() else chosen
            say(f"מזהה שזוהה: {app_id}")
            fix = ask("אנטר לאישור, או רשום מזהה מתוקן")
            if fix:
                app_id = fix
        except (ValueError, IndexError):
            app_id = pick
        if not app_id:
            return
        reply = launch_app(client, app_id)
        say("נשלחה פקודת הרצה." + (f" תשובת הטלוויזיה: {reply.strip()[:200]}" if reply.strip() else ""))
    finally:
        client.close()


def do_uninstall_tool():
    say("להסרת הכלי מהטלפון, הרץ:")
    say("sh ~/.tizen-tv-termux/current/uninstall.sh")
    say("זה מוחק רק את הכלי. לא נוגע בטלוויזיה ולא באפליקציות שהותקנו.")


def main():
    say("כלי Tizen לטלוויזיה. פועל מהטלפון בלבד.")
    cfg = load_config()
    if len(sys.argv) > 1 and sys.argv[1] == "diag":
        do_diag(cfg)
        return
    while True:
        say("")
        say("תפריט:")
        say("1. אבחון מלא")
        say("2. איתור טלוויזיה ברשת")
        say("3. רשימת אפליקציות מותקנות")
        say("4. התקנת אפליקציה מקובץ WGT")
        say("5. הרצת אפליקציה")
        say("6. הוראות הסרה של הכלי")
        say("0. יציאה")
        choice = ask("בחר מספר")
        if choice == "1":
            do_diag(cfg)
        elif choice == "2":
            ip = discovery.phone_ip()
            say(f"ה-IP של הטלפון: {ip}. ההפוך: {tvrest.reverse_ip(ip)}")
            say("סורק...")
            for host, info in discovery.describe_hosts(discovery.scan_subnet(ip)):
                label = f" ({info['model']})" if info and info.get("model") else ""
                say(f"נמצא: {host}{label}")
        elif choice == "3":
            do_list_apps(cfg)
        elif choice == "4":
            do_install(cfg)
        elif choice == "5":
            do_launch(cfg)
        elif choice == "6":
            do_uninstall_tool()
        elif choice == "0":
            say("להתראות.")
            return
        else:
            say("לא הבנתי. בחר מספר מהתפריט.")


if __name__ == "__main__":
    main()
