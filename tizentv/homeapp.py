"""Personal home-screen app: build a WGT from the repo's homeapp/ template,
embedding the owner's photo and name at install time.

Privacy: the photo and name are copied from the phone into the package at
build time; they are never part of the public repository.
"""

import os
import shutil
import zipfile

APP_ID = "InstHome01.Home"

_TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "homeapp")

CONFIG_JS = """/* Personal settings - written by the installer on this phone. */
window.HOME_CONFIG = {{
  name: {name!r},
  wallpaper: "wallpaper.jpg"
}};
"""


def template_dir():
    return os.path.normpath(_TEMPLATE)


def build_home_wgt(photo_path, name, dest_path, template=None):
    """Build the unsigned home-screen WGT. Raises FileNotFoundError on bad paths."""
    template = template or template_dir()
    if not os.path.isdir(template):
        raise FileNotFoundError("homeapp template missing: " + template)
    if not os.path.isfile(photo_path):
        raise FileNotFoundError("photo not found: " + photo_path)

    staging = dest_path + ".staging"
    if os.path.isdir(staging):
        shutil.rmtree(staging)
    shutil.copytree(template, staging)
    try:
        shutil.copyfile(photo_path, os.path.join(staging, "wallpaper.jpg"))
        js = CONFIG_JS.format(name=(name or "").strip())
        with open(os.path.join(staging, "js", "config.js"), "w", encoding="utf-8") as fh:
            fh.write(js)
        with zipfile.ZipFile(dest_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for root, _dirs, files in os.walk(staging):
                for fn in files:
                    full = os.path.join(root, fn)
                    rel = os.path.relpath(full, staging)
                    zf.write(full, rel)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return dest_path
