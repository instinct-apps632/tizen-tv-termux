"""Built-in tiny test app: proves sign + install on the real TV.

Builds a minimal, harmless Tizen web app (WGT) on the fly: one static
Hebrew page, huge high-contrast text, no network, no permissions.
After install the tool launches it, so the user sees the proof on screen
immediately.
"""

import os
import struct
import zipfile
import zlib

PACKAGE_ID = "InstTstv01"
APP_ID = PACKAGE_ID + ".HelloTv"
APP_NAME = "Instinct TV Test"

CONFIG_XML = """<?xml version="1.0" encoding="UTF-8"?>
<widget xmlns="http://www.w3.org/ns/widgets" xmlns:tizen="http://tizen.org/ns/widgets" id="http://instinct.local/hellotv" version="1.0.0" viewmodes="maximized">
    <tizen:application id="{app_id}" package="{package_id}" required_version="2.3"/>
    <content src="index.html"/>
    <icon src="icon.png"/>
    <name>{name}</name>
    <tizen:profile name="tv"/>
    <tizen:setting screen-orientation="landscape" context-menu="disable" background-support="disable" encryption="disable" hwkey-event="enable"/>
</widget>
""".format(app_id=APP_ID, package_id=PACKAGE_ID, name=APP_NAME)

INDEX_HTML = """<!DOCTYPE html>
<html lang="he" dir="rtl">
<head>
<meta charset="utf-8">
<title>בדיקת Instinct</title>
<style>
html, body { margin: 0; height: 100%; background: #000; color: #fff; }
body { display: flex; flex-direction: column; justify-content: center; align-items: center; text-align: center; font-family: sans-serif; }
h1 { font-size: 90px; margin: 0 40px 30px; color: #7CFC00; }
p { font-size: 54px; margin: 12px 60px; line-height: 1.4; }
.small { font-size: 34px; color: #bbb; margin-top: 50px; }
</style>
</head>
<body>
<h1>ההתקנה עבדה!</h1>
<p>האפליקציה הזאת נחתמה והותקנה מהטלפון שלך, בלי מחשב.</p>
<p>אפשר למחוק אותה מתוך רשימת האפליקציות בטלוויזיה מתי שרוצים.</p>
<p class="small">אפליקציית בדיקה של כלי Tizen. אין רשת, אין הרשאות, אין שום פעולה אחרת.</p>
</body>
</html>
"""


def _png_96():
    """A valid 96x96 solid dark-green PNG, built with zlib only."""
    raw = b""
    row = b"\x00" + b"\x00\x80\x00" * 96  # filter byte + RGB pixels
    for _ in range(96):
        raw += row

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", 96, 96, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def build_test_wgt(dest_path):
    """Write the test app WGT (unsigned) to dest_path. Returns dest_path."""
    with zipfile.ZipFile(dest_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("config.xml", CONFIG_XML)
        zf.writestr("index.html", INDEX_HTML)
        zf.writestr("icon.png", _png_96())
    return dest_path
