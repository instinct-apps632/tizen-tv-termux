"""WGT inspection and installation over SDB."""

import os
import re
import zipfile
import xml.etree.ElementTree as ET

from .client import SdbSyncError

# web-app packages install from the web temp dir; the TV refuses other
# paths with "You cannot push files to this path" (then we fall back).
REMOTE_DIRS = ("/opt/usr/apps/tmp", "/home/owner/share/tmp/sdk_tools")

SIGNATURE_FILES = ("author-signature.xml", "signature1.xml", "signature.xml")


class WgtError(Exception):
    """The package file itself is invalid."""


class InstallRejected(Exception):
    """The TV refused the install. `kind` classifies it for the UI."""

    def __init__(self, kind: str, detail: str):
        super().__init__(f"{kind}: {detail}")
        self.kind = kind
        self.detail = detail


def inspect_wgt(path: str) -> dict:
    """Validate a .wgt and return {app_id, version, is_signed, size}."""
    if not os.path.isfile(path):
        raise WgtError(f"file not found: {path}")
    if not zipfile.is_zipfile(path):
        raise WgtError("not a zip archive (a .wgt must be a zip)")
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        config_name = next((n for n in names if n.split("/")[-1] == "config.xml"), None)
        if config_name is None:
            raise WgtError("config.xml missing - not a Tizen web app package")
        try:
            root = ET.fromstring(zf.read(config_name))
        except ET.ParseError as exc:
            raise WgtError(f"config.xml is not valid XML: {exc}")
        app_id = ""
        for elem in root.iter():
            if elem.tag.split("}")[-1] == "application":
                app_id = (elem.get("id") or "").strip()
                break
        if not app_id:
            app_id = (root.get("id") or "").strip()
        if not app_id:
            raise WgtError("no application id in config.xml")
        version = (root.get("version") or "").strip()
        is_signed = any(n.split("/")[-1] in SIGNATURE_FILES for n in names)
    return {
        "app_id": app_id,
        "version": version,
        "is_signed": is_signed,
        "size": os.path.getsize(path),
    }


def classify_install_reply(reply: str):
    """Map a vd_appinstall reply to (ok, kind, detail)."""
    low = reply.lower()
    if "install completed" in low or "installed successfully" in low:
        return True, "ok", reply
    if any(word in low for word in ("certificate", "signature", "author", "distributor", "not allowed to install")):
        return False, "signature", reply
    if "not enough" in low or "no space" in low or "storage" in low:
        return False, "storage", reply
    if "downgrad" in low or "lower version" in low:
        return False, "downgrade", reply
    return False, "unknown", reply


def _remote_name(local_path: str) -> str:
    name = os.path.basename(local_path)
    if re.search(r"\s", name):
        name = "install-package.wgt"
    return name


def install(client, wgt_path: str, progress=None) -> str:
    """Push and install a .wgt. Returns the installed application id."""
    info = inspect_wgt(wgt_path)
    app_id = info["app_id"]
    remote_name = _remote_name(wgt_path)

    pushed_to = None
    last_error = None
    for remote_dir in REMOTE_DIRS:
        remote_path = f"{remote_dir}/{remote_name}"
        try:
            client.push(wgt_path, remote_path, progress=progress)
            pushed_to = remote_path
            break
        except SdbSyncError as exc:
            last_error = exc
            if "cannot push" in str(exc).lower() or "permission" in str(exc).lower():
                continue
            raise
    if pushed_to is None:
        raise InstallRejected("push", str(last_error))

    try:
        reply = client.shell_text(f"0 vd_appinstall {app_id} {pushed_to}")
    finally:
        try:
            client.shell("0 rmfile")
        except Exception:
            pass

    ok, kind, detail = classify_install_reply(reply)
    if not ok:
        raise InstallRejected(kind, detail.strip())
    return app_id


def list_apps_raw(client) -> str:
    return client.shell_text("0 vd_applist")


def launch_app(client, app_id: str) -> str:
    return client.shell_text(f"0 was_execute {app_id}")
