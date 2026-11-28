# -*- coding: utf-8 -*-
"""Build a Kodi-compatible addon zip.

Kodi's installer (CAddonInstaller::InstallFromZip) requires the archive root to
contain exactly one *directory* entry. Some zip writers (notably Windows
PowerShell's Compress-Archive in certain versions) emit only file entries without
explicit directory records, which Kodi then reads as many top-level files and
rejects as an "invalid structure". This script writes explicit directory entries.
"""
import os
import time
import zipfile

ADDON_DIR = "plugin.video.stremiohub"
OUTPUT = "plugin.video.stremiohub.zip"
SKIP_DIRS = {"__pycache__", ".git"}


def build():
    if os.path.exists(OUTPUT):
        os.remove(OUTPUT)
    now = time.localtime()[:6]
    with zipfile.ZipFile(OUTPUT, "w", zipfile.ZIP_DEFLATED) as zf:
        for dirpath, dirnames, filenames in os.walk(ADDON_DIR):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            rel_dir = os.path.relpath(dirpath, ".").replace("\\", "/") + "/"
            info = zipfile.ZipInfo(rel_dir, date_time=now)
            info.external_attr = (0o40755 << 16) | 0x10  # directory bit
            info.compress_type = zipfile.ZIP_STORED
            zf.writestr(info, b"")
            for name in sorted(filenames):
                if name.endswith(".pyc") or name.endswith(".pyo"):
                    continue
                full = os.path.join(dirpath, name)
                arc = os.path.relpath(full, ".").replace("\\", "/")
                zf.write(full, arc)
    print("wrote {0} ({1} bytes)".format(OUTPUT, os.path.getsize(OUTPUT)))


if __name__ == "__main__":
    build()