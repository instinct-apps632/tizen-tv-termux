#!/usr/bin/env python3
"""כלי התקנת אפליקציות לטלוויזיית סמסונג Tizen - מהטלפון, דרך Termux.

ממשק טקסט פשוט ומונגש ל-TalkBack: בלי צבעים, בלי מסגרות, שורות קצרות.
"""

import glob
import json
import os
import socket
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tizentv import certs, diag as diag_mod
from tizentv import discovery, hebrew, homeapp, smartthings, testapp, tvrest, wgt_sign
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
PROFILE_DIR = os.path.join(CONFIG_DIR, "cert-profile")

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
    print(hebrew.disp(text), flush=True)


def ask(prompt):
    """שואל ומחזיר תשובה. EOF (אין קלט מהמקלדת) מחזיר None כדי שהקורא יוכל לעצור."""
    say(prompt)
    try:
        return input("> ").strip()
    except KeyboardInterrupt:
        say("")
        return ""
    except EOFError:
        return None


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
    phone = discovery.phone_ip()
    say(f"ה-IP של הטלפון הזה: {phone}")
    say("בטלוויזיה, במסך Developer mode, ב-Host PC IP צריך להופיע בדיוק המספר הזה.")
    while True:
        answer = ask(f"כתובת IP של הטלוויזיה? (אנטר = {tv_ip or 'חיפוש אוטומטי'})")
        if answer and answer == phone:
            say("זו הכתובת של הטלפון עצמו, לא של הטלוויזיה.")
            say("כתובת הטלוויזיה מופיעה בטלוויזיה: Settings, General, Network, Network Status.")
            continue
        if answer:
            cfg["tv_ip"] = answer
            save_config(cfg)
            return answer
        break
    if tv_ip:
        return tv_ip
    say("מחפש טלוויזיה ברשת, כמה שניות...")
    found = discovery.scan_subnet(phone)
    if not found:
        say("לא נמצאה טלוויזיה עם פורט פיתוח פתוח.")
        return ask("רשום את ה-IP של הטלוויזיה ידנית")
    if len(found) == 1:
        say(f"נמצאה טלוויזיה: {found[0]}")
        cfg["tv_ip"] = found[0]
        save_config(cfg)
        return found[0]
    for i, host in enumerate(found, 1):
        say(f"{i}. {host}")
    pick = ask("בחר מספר")
    try:
        chosen = found[int(pick) - 1]
        cfg["tv_ip"] = chosen
        save_config(cfg)
        return chosen
    except (ValueError, IndexError, TypeError):
        return ""


def connect_or_report(tv_ip):
    client = SdbClient(tv_ip, timeout=8.0, attempts=3, attempt_delay=0.5)
    try:
        client.connect()
    except SdbConnectError as exc:
        say(f"לא הצלחתי להתחבר לטלוויזיה. שלב: {exc.stage}. פרט: {exc.detail}")
        if exc.stage == "tcp":
            say("פורט הפיתוח סגור בטלוויזיה. להדלקה:")
            say("1. בטלוויזיה: Apps, ואז סמל ההגדרות בפינה.")
            say("2. הקש 12345. יפתח מסך Developer mode.")
            say("3. הדלק את Developer mode.")
            say(f"4. ב-Host PC IP רשום: {discovery.phone_ip()} (ה-IP של הטלפון).")
            say("5. אשר, וכבה את הטלוויזיה מהחשמל לדקה והדלק שוב.")
            say("אחרי שהטלוויזיה עולה, נסה שוב.")
        else:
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
    install_path = path
    profile = certs.load_profile(PROFILE_DIR)
    if profile:
        say("נמצא אישור חתימה בטלפון. אחתום מחדש כדי שיתאים לטלוויזיה שלך.")
        try:
            install_path = _sign_copy(path)
        except wgt_sign.SignError as exc:
            say(f"החתימה נכשלה: {exc}")
            return
    elif not info["is_signed"]:
        say("אזהרה: לא נמצאה חתימה בקובץ, ואין בטלפון אישור חתימה.")
        say("ב-Tizen 7 ומעלה הטלוויזיה כמעט בטוח תדחה אותו.")
        say("מומלץ ליצור קודם אישור (אפשרות 7) ואז לחזור לכאן.")
        answer = ask("להמשיך בכל זאת בלי חתימה? כתוב כן, או אנטר לביטול")
        if answer != "כן":
            say("בוטל. אפשרות 7 בתפריט תיצור אישור.")
            return
    confirm = ask(f"להתקין על {cfg.get('tv_ip', 'הטלוויזיה')}? כתוב כן")
    if confirm != "כן":
        say("בוטל.")
        return
    client = connect_or_report(get_tv_ip(cfg))
    if not client:
        return
    try:
        say("מעלה ומתקין. לא לכבות את הטלוויזיה...")

        last_pct = [-1]

        def progress(sent, total):
            pct = int(sent * 100 / total) if total else 0
            if pct % 25 == 0 and pct != last_pct[0]:
                last_pct[0] = pct
                say(f"הועלו {pct} אחוז")

        app_id = install(client, install_path, progress=progress)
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


def do_cert(cfg):
    say("יצירת אישור חתימה של סמסונג.")
    say("הטלוויזיה שלך (Tizen 7 ומעלה) מתקינה רק אפליקציות חתומות באישור")
    say("שמכיל את מזהה הטלוויזיה (DUID). סמסונג מנפיקה אישור כזה בחינם,")
    say("אבל רק אחרי התחברות לחשבון סמסונג.")
    say("")
    existing = certs.load_profile(PROFILE_DIR)
    if existing:
        say("כבר קיים אישור שמור בטלפון.")
        answer = ask("ליצור חדש במקומו? כתוב כן, או אנטר לשמור את הקיים")
        if answer != "כן":
            say("נשאר האישור הקיים.")
            return
    tv_ip = get_tv_ip(cfg)
    if not tv_ip:
        return
    cfg["tv_ip"] = tv_ip
    save_config(cfg)
    client = connect_or_report(tv_ip)
    if not client:
        return
    try:
        duid = client.shell_text("0 getduid").strip()
    except Exception as exc:
        say(f"לא הצלחתי לקרוא את מזהה הטלוויזיה (DUID). {exc!r}")
        client.close()
        return
    client.close()
    if not duid:
        say("הטלוויזיה לא החזירה DUID. נסה אבחון מלא קודם (אפשרות 1).")
        return
    say(f"מזהה הטלוויזיה (DUID): {duid}")
    say("")
    state = certs.secrets.token_hex(16)
    url = certs.build_authorize_url(state)
    say("עכשיו ההתחברות לסמסונג. הסיסמה שלך לא עוברת דרכנו בכלל:")
    say("1. הקישור למטה ייפתח בדפדפן הטלפון. אם הוא לא נפתח לבד,")
    say("   העתק אותו ופתח בדפדפן.")
    say("2. התחבר לחשבון סמסונג שלך (אפשר גם עם 'התחברות באמצעות Google').")
    say("3. בסוף תופיע שורה 'Sign-in received'. חזור לכאן.")
    say("")
    say("הקישור:")
    say(url)
    say("")
    say("מנסה לפתוח את הדפדפן ומחכה להתחברות (עד 10 דקות)...")
    try:
        import shutil
        import subprocess
        opener = shutil.which("termux-open-url") or shutil.which("xdg-open")
        if opener:
            subprocess.Popen(
                [opener, url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
    except Exception:
        pass

    try:
        auth = certs.wait_for_samsung_login(state, 600, None)
    except certs.CertError as exc:
        if str(exc) == "login_timeout":
            say("עברו 10 דקות בלי התחברות. לא קרה כלום - אפשר לנסות שוב.")
        else:
            say(f"ההתחברות לא הושלמה. {exc}")
        return
    email = auth.get("inputEmailID") or ""
    say(f"התחברות התקבלה לחשבון: {email}")
    say("פונה לשרת האישורים של סמסונג ובונה את האישור...")

    STEPS = {
        "genkey": "יוצר מפתח חתימה פרטי בטלפון...",
        "csr": "מכין בקשת אישור עם מזהה הטלוויזיה...",
        "post_author": "מבקש מסמסונג אישור יוצר...",
        "post_distributor": "מבקש מסמסונג אישור הפצה לטלוויזיה שלך...",
        "export": "שומר את האישור בטלפון...",
        "done": "סיום.",
    }

    def on_step(name):
        line = STEPS.get(name)
        if line:
            say(line)

    try:
        certs.provision_certificate(duid, auth, PROFILE_DIR, on_step=on_step)
    except certs.CertError as exc:
        detail = str(exc)
        if detail.startswith("samsung_server_error"):
            say("שרת סמסונג דחה את הבקשה. פרט טכני:")
            say(detail[:300])
            say("אפשר לנסות שוב. אם זה חוזר, שלח את הפרט לאינסטינקט.")
        elif detail.startswith("network_error"):
            say("בעיית רשת מול שרת סמסונג. בדוק אינטרנט ונסה שוב.")
        elif detail == "email_missing":
            say("לחשבון סמסונג אין כתובת אימייל משויכת, וסמסונג דורשת זאת")
            say("לאישור. הוסף אימייל לחשבון ונסה שוב.")
        else:
            say(f"יצירת האישור נכשלה. {detail}")
        return
    say("")
    say("האישור נוצר ונשמר בטלפון (בתיקייה פרטית עם הרשאות מוגבלות).")
    say("מעכשיו התקנת אפליקציות (אפשרות 4) תחתום אוטומטית.")


def _sign_copy(path):
    profile = certs.load_profile(PROFILE_DIR)
    if not profile:
        return None
    author_p12, distributor_p12, password = profile
    base, ext = os.path.splitext(path)
    out = base + "-signed" + ext
    say("חותם את הקובץ באישור שלך...")
    wgt_sign.resign_wgt(path, author_p12, distributor_p12, password, output_path=out)
    return out


def do_sign_file(cfg):
    if not certs.load_profile(PROFILE_DIR):
        say("עוד אין אישור חתימה. צור קודם (אפשרות 7).")
        return
    wgts = _find_wgts()
    if wgts:
        for i, path in enumerate(wgts, 1):
            say(f"{i}. {os.path.basename(path)}")
        pick = ask("בחר מספר, או רשום נתיב מלא")
        try:
            path = wgts[int(pick) - 1]
        except (ValueError, IndexError):
            path = pick
    else:
        path = ask("רשום נתיב מלא לקובץ WGT")
    if not path or not os.path.isfile(path):
        say("הקובץ לא נמצא.")
        return
    try:
        out = _sign_copy(path)
    except wgt_sign.SignError as exc:
        say(f"החתימה נכשלה: {exc}")
        return
    say(f"נחתם בהצלחה: {out}")


def do_test_app(cfg):
    if not certs.load_profile(PROFILE_DIR):
        say("צריך קודם אישור חתימה. בחר אפשרות 7 בתפריט, ואז חזור לכאן.")
        return
    say("בונה אפליקציית בדיקה קטנה. היא סטטית לגמרי, בלי רשת ובלי הרשאות.")
    tmp_dir = os.path.join(CONFIG_DIR, "tmp")
    os.makedirs(tmp_dir, exist_ok=True)
    unsigned = os.path.join(tmp_dir, "instinct-test-unsigned.wgt")
    testapp.build_test_wgt(unsigned)
    signed = os.path.join(tmp_dir, "instinct-test-signed.wgt")
    try:
        profile = certs.load_profile(PROFILE_DIR)
        author_p12, distributor_p12, password = profile
        say("חותם באישור שלך...")
        wgt_sign.resign_wgt(unsigned, author_p12, distributor_p12, password,
                            output_path=signed)
    except wgt_sign.SignError as exc:
        say(f"החתימה נכשלה: {exc}")
        return
    confirm = ask(f"להתקין ולהריץ על {cfg.get('tv_ip', 'הטלוויזיה')}? כתוב כן")
    if confirm != "כן":
        say("בוטל.")
        return
    client = connect_or_report(get_tv_ip(cfg))
    if not client:
        return
    try:
        say("מעלה ומתקין. לא לכבות את הטלוויזיה...")
        app_id = install(client, signed)
        say(f"ההתקנה הצליחה. מזהה: {app_id}")
        say("ממריץ על הטלוויזיה...")
        launch_app(client, testapp.APP_ID)
        say("אם מופיע על המסך כיתוב ירוק 'ההתקנה עבדה', החתימה וההתקנה עובדות באמת.")
        say("אפשר למחוק את האפליקציה מרשימת האפליקציות בטלוויזיה מתי שרוצים.")
    except InstallRejected as exc:
        if exc.kind == "signature":
            say("הטלוויזיה דחתה את החתימה. ייתכן שהאישור לא תואם את הטלוויזיה.")
            say("כדאי ליצור אישור מחדש (אפשרות 7) כשהטלוויזיה מחוברת, ולנסות שוב.")
        else:
            say(f"ההתקנה נדחתה: {exc}")
    except SdbConnectError as exc:
        say(f"החיבור נפל: {exc}")
    except (TimeoutError, socket.timeout):
        say("הטלוויזיה הפסיקה לענות באמצע ההעלאה, גם אחרי ניסיונות חוזרים.")
        say("ודא שהטלוויזיה דולקת ועל אותה רשת Wi-Fi, ונסה שוב.")
    finally:
        client.close()


def _find_photos():
    photos = []
    for folder in (
        os.path.expanduser(os.path.join("~", "storage", "downloads")),
        os.path.expanduser(os.path.join("~", "storage", "shared", "Download")),
        os.path.expanduser(os.path.join("~", "storage", "shared", "DCIM")),
        os.path.expanduser(os.path.join("~", "storage", "shared", "Pictures")),
        os.path.expanduser(os.path.join("~", "storage", "shared", "WhatsApp", "Media", "WhatsApp Images")),
        os.path.expanduser(os.path.join("~", "storage", "shared", "WhatsApp", "Media", "WhatsApp Images", "Sent")),
        os.path.expanduser(os.path.join("~", "storage", "shared", "Android", "media", "com.whatsapp", "WhatsApp", "Media", "WhatsApp Images")),
    ):
        for ext in ("*.jpg", "*.jpeg", "*.png"):
            photos.extend(glob.glob(os.path.join(folder, ext)))
    photos = [p for p in photos if os.path.isfile(p)]
    photos.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    seen = []
    for p in photos:
        if p not in seen:
            seen.append(p)
    return seen[:12]


def _image_size(path):
    """מחזיר (רוחב, גובה) של קובץ JPEG/PNG בלי תלות חיצונית, או (0, 0)."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(24)
            if head[:8] == b"\x89PNG\r\n\x1a\n":
                return struct.unpack(">II", head[16:24])
            if head[:2] == b"\xff\xd8":
                sof = tuple(bytes([0xC0 + i]) for i in (0, 1, 2, 3, 5, 6, 7, 9, 10, 11, 13, 14, 15))
                fh.seek(2)
                while True:
                    if fh.read(1) != b"\xff":
                        return 0, 0
                    marker = fh.read(1)
                    while marker == b"\xff":
                        marker = fh.read(1)
                    if not marker:
                        return 0, 0
                    if marker in sof:
                        fh.read(3)
                        h, w = struct.unpack(">HH", fh.read(4))
                        return w, h
                    if marker in (b"\xd8", b"\xd9", b"\x01") or b"\xd0" <= marker <= b"\xd7":
                        continue
                    seg = fh.read(2)
                    if len(seg) < 2:
                        return 0, 0
                    fh.seek(struct.unpack(">H", seg)[0] - 2, 1)
    except (OSError, struct.error):
        return 0, 0
    return 0, 0


def do_home_app(cfg):
    if not certs.load_profile(PROFILE_DIR):
        say("צריך קודם אישור חתימה. בחר אפשרות 7 בתפריט, ואז חזור לכאן.")
        return
    photos = _find_photos()
    photo = None
    entries = []
    if photos:
        entries = [(p, *_image_size(p), os.path.getmtime(p)) for p in photos]
        entries.sort(key=lambda e: (0 if e[1] > e[2] > 0 else 1, -e[3]))

    def show_list():
        say("תמונות אחרונות בטלפון (רחבות קודם - הן מתאימות לטלוויזיה):")
        for i, (p, w, h, mt) in enumerate(entries, 1):
            base = os.path.basename(p)
            if w and h:
                if w > h:
                    shape = "רחבה"
                    if 1.55 <= w / h <= 1.95:
                        shape = "רחבה 16:9, מתאימה לרקע טלוויזיה"
                else:
                    shape = "עומדת"
                day = time.strftime("%d.%m.%Y", time.localtime(mt))
                say(f"{i}. {base}, {w}x{h}, {shape}, {day}")
            else:
                say(f"{i}. {base}")

    if entries:
        auto = next(
            (e for e in entries if e[1] and e[2] and e[1] > e[2] and 1.4 <= e[1] / e[2] <= 2.2),
            None,
        )
        if auto is not None:
            p, w, h, mt = auto
            day = time.strftime("%d.%m.%Y", time.localtime(mt))
            say(f"מצאתי תמונה רחבה שמתאימה לרקע טלוויזיה: {os.path.basename(p)}, {w}x{h}, {day}.")
            pick = ask("אנטר לבחור אותה. לרשימת כל התמונות כתוב רשימה. או רשום נתיב מלא")
            if not pick:
                photo = p
            elif pick != "רשימה":
                photo = pick
        if photo is None:
            show_list()
            pick = ask("בחר מספר תמונה לרקע, או רשום נתיב מלא")
            try:
                photo = entries[int(pick) - 1][0]
            except (ValueError, IndexError, TypeError):
                photo = pick
    else:
        photo = ask("רשום נתיב מלא לתמונת הרקע")
    if not photo or not os.path.isfile(photo):
        say("לא נמצאה תמונה. בוטל.")
        return
    saved_name = cfg.get("home_name", "")
    if saved_name:
        say(f"הברכה תופיע עם השם: {saved_name}.")
        name_in = ask("אנטר להשאיר, או רשום שם אחר")
        name = name_in or saved_name
    else:
        name = ask("איזה שם לכתוב בברכה? אנטר לדלג")
    cfg["home_name"] = name
    save_config(cfg)
    tmp_dir = os.path.join(CONFIG_DIR, "tmp")
    os.makedirs(tmp_dir, exist_ok=True)
    unsigned = os.path.join(tmp_dir, "home-unsigned.wgt")
    signed = os.path.join(tmp_dir, "home-signed.wgt")
    try:
        say("בונה את מסך הבית עם התמונה שלך...")
        homeapp.build_home_wgt(photo, name, unsigned)
        profile = certs.load_profile(PROFILE_DIR)
        author_p12, distributor_p12, password = profile
        say("חותם...")
        wgt_sign.resign_wgt(unsigned, author_p12, distributor_p12, password,
                            output_path=signed)
    except (FileNotFoundError, wgt_sign.SignError) as exc:
        say(f"נכשל: {exc}")
        return
    confirm = ask("להתקין ולהריץ על הטלוויזיה? כתוב כן")
    if confirm != "כן":
        say("בוטל.")
        return
    client = connect_or_report(get_tv_ip(cfg))
    if not client:
        return
    try:
        say(f"מעלה ומתקין... גודל החבילה: {os.path.getsize(signed) // 1024}KB")
        last_pct = [-1]

        def progress(sent, total):
            pct = sent * 100 // total if total else 0
            if pct // 10 != last_pct[0]:
                last_pct[0] = pct // 10
                say(f"מעלה... {pct}% ({sent // 1024}KB מתוך {total // 1024}KB)")

        app_id = install(client, signed, progress=progress)
        say(f"ההתקנה הצליחה. מזהה: {app_id}")
        say("פותח את מסך הבית על הטלוויזיה...")
        launch_app(client, homeapp.APP_ID)
        say("זהו - מסך הבית האישי שלך על הטלוויזיה.")
        say("ניווט: חצים, אנטר לפתיחה. למעלה מגיע לסרגל העליון:")
        say("חיפוש, הגדרות, מקורות, ו-Smart Hub של סמסונג ל-3 דקות.")
        say("לחיצה ארוכה על אנטר בשורה הראשית מזיזה אריחים; במסך האפליקציות מסתירה.")
        say("כשיוצאים מאפליקציה, מסך הבית חוזר לבד.")
        say("כדי שייפתח לבד גם כשהטלוויזיה נדלקת: אפשרות 12 בתפריט.")
        say("מחיקה: מרשימת האפליקציות בטלוויזיה, כמו כל אפליקציה.")
    except InstallRejected as exc:
        if exc.kind == "signature":
            say("הטלוויזיה דחתה את החתימה. צור אישור מחדש (אפשרות 7) ונסה שוב.")
        else:
            say(f"ההתקנה נדחתה: {exc}")
    except SdbConnectError as exc:
        say(f"החיבור נפל: {exc}")
    except (TimeoutError, socket.timeout) as exc:
        say("הטלוויזיה הפסיקה לענות באמצע ההעלאה, גם אחרי ניסיונות חוזרים.")
        say("ודא שהטלוויזיה דולקת ועל אותה רשת Wi-Fi, ונסה שוב.")
        say(f"פרט טכני לתמיכה: {exc}")
    finally:
        client.close()


def _ask_token():
    """קלט טוקן נסתר (לא מוצג על המסך ולא נשמר בהיסטוריה)."""
    import getpass
    say("הדבק את הטוקן ולחץ אנטר. הוא לא יוצג על המסך.")
    try:
        return getpass.getpass("> ").strip()
    except (KeyboardInterrupt, EOFError):
        return ""


def do_persistent_home(cfg):
    say("מסך בית קבוע: הטלוויזיה תפתח את מסך הבית שלך לבד כשהיא נדלקת,")
    say("וגם אחרי כפתור הבית בשלט. בלי root, בלי שינוי מערכת.")
    say("המנגנון: שני כללים בענן SmartThings של סמסונג, בחשבון שלך.")
    say("")
    say("שלב 1 מתוך 5: ודא שמסך הבית האישי כבר מותקן (אפשרות 10 בתפריט).")
    answer = ask("מסך הבית מותקן ועובד? כתוב כן")
    if answer != "כן":
        say("קודם התקן את מסך הבית באפשרות 10, ואז חזור לכאן.")
        return
    say("")
    say("שלב 2 מתוך 5: הוסף את הטלוויזיה לאפליקציית SmartThings בטלפון.")
    say("1. פתח את אפליקציית SmartThings (של סמסונג) בטלפון.")
    say("2. לחץ על פלוס, ואז 'הוספת מכשיר', ובחר את הטלוויזיה.")
    say("3. ודא שהטלוויזיה מופיעה ברשימת המכשירים ואפשר לכבות אותה מהאפליקציה.")
    answer = ask("הטלוויזיה מופיעה ב-SmartThings? כתוב כן")
    if answer != "כן":
        say("צריך שהטלוויזיה תופיע ב-SmartThings לפני שממשיכים. עצרתי כאן.")
        return
    say("")
    say("שלב 3 מתוך 5: יצירת טוקן (מפתח גישה אישי) בחשבון SmartThings שלך.")
    say("1. פתח בדפדפן הטלפון את הכתובת: account.smartthings.com/tokens")
    say("2. התחבר עם אותו חשבון סמסונג שב-SmartThings.")
    say("3. לחץ 'Create new token'. תן שם כלשהו.")
    say("4. סמן: Devices (קריאה והרצה), Locations (קריאה), Rules (קריאה, כתיבה והרצה).")
    say("5. לחץ Create, והעתק את הטוקן שמופיע.")
    say("הטוקן נשמר רק בטלפון שלך, בקובץ מוגן, ומשמש רק מול שרת סמסונג.")
    token = _ask_token()
    if not token:
        say("לא התקבל טוקן. בוטל, שום דבר לא נשמר.")
        return
    if not smartthings.valid_token(token):
        say("הטוקן לא נראה תקין (צריך להיות בצורה 8-4-4-4-12 של ספרות ואותיות).")
        say("ייתכן שההעתקה לא מלאה. נסה שוב דרך אפשרות 12.")
        return
    say("")
    say("שלב 4 מתוך 5: מוצא את הטלוויזיה בענן...")
    client = smartthings.SmartThingsClient(token)
    try:
        tv = client.find_tv()
    except smartthings.SmartThingsError as exc:
        say(f"החיבור ל-SmartThings נכשל: {exc}")
        say("אם זו שגיאת הרשאה, ייתכן שהטוקן בלי הסימונים הנכונים. צור חדש ונסה שוב.")
        return
    if not tv:
        say("לא נמצאה טלוויזיה בחשבון SmartThings. ודא שהיא נוספה לאפליקציה ונסה שוב.")
        return
    label = tv.get("label", "")
    device_id = tv.get("deviceId", "")
    location_id = tv.get("locationId", "")
    say(f"נמצאה טלוויזיה: {label}")
    answer = ask("זו הטלוויזיה הנכונה? כתוב כן")
    if answer != "כן":
        say("בוטל. אם יש כמה טלוויזיות, שנה את שם הטלוויזיה ב-SmartThings ונסה שוב.")
        return
    say("")
    say("בודק שהטלוויזיה מקבלת פקודת פתיחת אפליקציה...")
    try:
        client.launch_app(device_id)
    except smartthings.SmartThingsError as exc:
        say(f"הטלוויזיה לא קיבלה את הפקודה: {exc}")
        say("ייתכן שהדגם לא חושף את היכולת הזאת לענן. לא נוצר שום כלל.")
        return
    answer = ask("מסך הבית נפתח עכשיו על הטלוויזיה? כתוב כן, או לא")
    if answer != "כן":
        say("הפקודה נשלחה אבל מסך הבית לא נפתח. אפשר להמשיך וליצור את הכללים")
        answer2 = ask("בכל זאת, או לעצור כאן? כתוב המשך או עצור")
        if answer2 != "המשך":
            say("עצרתי. לא נוצר שום כלל.")
            return
    say("")
    say("שלב 5 מתוך 5: יוצר את שני הכללים בענן...")
    try:
        client.create_poweron_rule(device_id, location_id)
        say("נוצר כלל 1: כשהטלוויזיה נדלקת מסטנדביי, מסך הבית נפתח.")
        client.create_checkin_rule(device_id, location_id)
        say("נוצר כלל 2: אחרי ניתוק מהחשמל, מסך הבית נפתח כשהטלוויזיה חוזרת לרשת.")
    except smartthings.SmartThingsError as exc:
        say(f"יצירת הכללים נכשלה: {exc}")
        return
    smartthings.save_token(token)
    say("")
    say("הכל מוכן. מעכשיו הטלוויזיה פותחת את מסך הבית שלך לבד.")
    say("שים לב: אחרי ניתוק מהחשמל לוקח כדקה וחצי עד שהוא נפתח.")
    say("לביטול מלא ולשחזור המצב הקודם: אפשרות 13 בתפריט.")


def do_remove_home_app(cfg):
    """הסרת אפליקציית מסך הבית מהטלוויזיה דרך sdb."""
    client = connect_or_report(get_tv_ip(cfg))
    if not client:
        return
    confirm = ask("להסיר את אפליקציית מסך הבית מהטלוויזיה? כתוב כן")
    if confirm != "כן":
        say("בוטל.")
        return
    try:
        reply = client.shell_text("0 vd_appuninstall InstHome01")
    except Exception as exc:
        say(f"ההסרה נכשלה: {exc}")
        return
    low = reply.lower()
    if "fail" in low or "error" in low:
        say("הטלוויזיה לא אישרה הסרה. ייתכן שהאפליקציה כבר לא מותקנת. פרט: " + reply.strip()[:120])
    else:
        say("אפליקציית מסך הבית הוסרה מהטלוויזיה.")


def do_restore_home(cfg):
    say("שחזור: ביטול מסך הבית הקבוע והחזרת הטלוויזיה למצבה הקודם.")
    say("זה מוחק את כללי SmartThings, ואופציונלית גם את האפליקציה.")
    token = smartthings.load_token()
    if token:
        say("שלב 1: מוחק את הכללים מהענן...")
        client = smartthings.SmartThingsClient(token)
        try:
            tv = client.find_tv()
            if tv:
                location_id = tv.get("locationId", "")
                n1 = client.delete_rules_by_name(location_id, smartthings.RULE_POWERON)
                n2 = client.delete_rules_by_name(location_id, smartthings.RULE_CHECKIN)
                say(f"נמחקו {n1 + n2} כללים.")
            else:
                say("לא נמצאה טלוויזיה בחשבון. אולי הכללים כבר נמחקו.")
        except smartthings.SmartThingsError as exc:
            say(f"המחיקה מהענן נכשלה: {exc}")
            say("אפשר למחוק ידנית: my.smartthings.com, Advanced, Rules.")
        smartthings.forget_token()
        say("הטוקן נמחק מהטלפון.")
    else:
        say("לא נמצא טוקן שמור בטלפון. אם יצרת כללים, מחק אותם ב-")
        say("my.smartthings.com, Advanced, Rules.")
    say("")
    say("שלב 2: מחיקת האפליקציה מהטלוויזיה (אופציונלי).")
    answer = ask("למחוק גם את מסך הבית מהטלוויזיה? כתוב כן, או אנטר לדלג")
    if answer == "כן":
        say("בטלוויזיה: פתח את מסך האפליקציות, עבור על 'מסך הבית שלי',")
        say("לחץ לחיצה ארוכה על אנטר, ובחר מחיקה.")
        say("אחרי המחיקה הטלוויזיה בדיוק כפי שהייתה לפני ההתקנה.")
    say("השחזור הסתיים.")


def do_uninstall_tool():
    say("להסרת הכלי מהטלפון, הרץ:")
    say("sh ~/.tizen-tv-termux/current/uninstall.sh")
    say("זה מוחק רק את הכלי. לא נוגע בטלוויזיה ולא באפליקציות שהותקנו.")


def main():
    say("כלי Tizen לטלוויזיה. פועל מהטלפון בלבד.")
    # כשהכלי מופעל בסוף סקריפט ההתקנה (curl | bash) ה-stdin הוא הצינור של curl
    # והתפריט לא יכול לקבל הקלדה. פותחים מחדש את הטרמינל עצמו.
    if not sys.stdin.isatty():
        try:
            sys.stdin = open("/dev/tty")
        except OSError:
            pass
    cfg = load_config()
    hebrew.set_mode(cfg.get("display_mode", "talkback"))
    if not cfg.get("display_hint_shown"):
        cfg["display_hint_shown"] = True
        save_config(cfg)
        say("אם העברית נראית הפוכה על המסך, אפשרות 11 בתפריט מתקנת את הסדר.")
        say("אם אתה קורא עם TalkBack, השאר כפי שיש - TalkBack קורא נכון.")
    if len(sys.argv) > 1 and sys.argv[1] == "diag":
        do_diag(cfg)
        return
    eof_count = 0
    while True:
        say("")
        say("תפריט:")
        say("1. אבחון מלא")
        say("2. איתור טלוויזיה ברשת")
        say("3. רשימת אפליקציות מותקנות")
        say("4. התקנת אפליקציה מקובץ WGT")
        say("5. הרצת אפליקציה")
        say("6. הוראות הסרה של הכלי")
        say("7. יצירת אישור חתימה (דורש חשבון סמסונג בחינם)")
        say("8. חתימת קובץ WGT בלי התקנה")
        say("9. התקנת אפליקציית בדיקה מובנית (מוכיח שהחתימה עובדת)")
        say("10. מסך בית אישי עם התמונה שלך")
        say("11. תיקון סדר האותיות על המסך (מי שלא משתמש ב-TalkBack)")
        say("12. מסך בית קבוע: נפתח לבד כשהטלוויזיה נדלקת (SmartThings)")
        say("13. שחזור: ביטול מסך הבית הקבוע ומחיקת הכללים")
        say("14. הסרת אפליקציית מסך הבית מהטלוויזיה")
        say("0. יציאה")
        choice = ask("בחר מספר")
        if choice is None:
            eof_count = eof_count + 1
            if eof_count >= 3:
                say("לא מתקבלת הקלדה מהמקלדת. סגור, והפעל מחדש עם הפקודה: tizentv")
                return
            continue
        eof_count = 0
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
        elif choice == "7":
            do_cert(cfg)
        elif choice == "8":
            do_sign_file(cfg)
        elif choice == "9":
            do_test_app(cfg)
        elif choice == "10":
            do_home_app(cfg)
        elif choice == "11":
            new_mode = "talkback" if hebrew.get_mode() == "screen" else "screen"
            if new_mode == "screen" and not hebrew.available():
                say("חסרה חבילת python-bidi. התקן: pip install python-bidi")
            else:
                hebrew.set_mode(new_mode)
                cfg["display_mode"] = new_mode
                save_config(cfg)
                if new_mode == "screen":
                    say("מצב מסך: העברית מוצגת בסדר הנכון לקריאה מהמסך.")
                    say("שים לב: במצב זה TalkBack קורא הפוך. לחזרה, שוב אפשרות 11.")
                else:
                    say("מצב TalkBack: הטקסט בסדר לוגי, TalkBack קורא נכון.")
        elif choice == "12":
            do_persistent_home(cfg)
        elif choice == "13":
            do_restore_home(cfg)
        elif choice == "14":
            do_remove_home_app(cfg)
        elif choice == "0":
            say("להתראות.")
            return
        else:
            say("לא הבנתי. בחר מספר מהתפריט.")


if __name__ == "__main__":
    main()
