# -*- coding: utf-8 -*-
"""Build a Kodi add-on repository (ready for GitHub Pages / any static host).

Usage:
    python build_repo.py https://YOURNAME.github.io/YOURREPO

It produces a self-contained ``docs/`` folder:

    docs/
        addons.xml
        addons.xml.md5
        .nojekyll
        index.html
        repository.stremiohub-<ver>.zip        (short direct link)
        plugin.video.stremiohub-<ver>.zip      (short direct link)
        plugin.video.stremiohub/
            plugin.video.stremiohub-<ver>.zip  (repository data folder)
        repository.stremiohub/
            repository.stremiohub-<ver>.zip    (repository data folder)

Publish ``docs/`` with GitHub Pages (Settings -> Pages -> Deploy from branch
-> /docs) or any HTTPS static host, then install the repository zip in Kodi.
"""
from __future__ import print_function

import hashlib
import os
import shutil
import sys
import time
import xml.etree.ElementTree as ET
import zipfile

import build_zip

PLUGIN_ID = "plugin.video.stremiohub"
PLUGIN_DIR = PLUGIN_ID
REPO_ID = "repository.stremiohub"
REPO_NAME = "Stremio Hub Repository"
REPO_VERSION = "1.0.0"
OUT_DIR = "docs"
SKIP_DIRS = {"__pycache__", ".git"}


def _read_version(addon_xml_path):
    return ET.parse(addon_xml_path).getroot().get("version", "1.0.0")


def _repo_addon_xml(base_url):
    base = base_url.rstrip("/")
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<addon id="{rid}" name="{rname}" version="{rver}" provider-name="Stremio Hub">\n'
        '    <requires>\n'
        '        <import addon="xbmc.addon" version="12.0.0"/>\n'
        '    </requires>\n'
        '    <extension point="xbmc.addon.repository" name="{rname}">\n'
        '        <dir>\n'
        '            <info compressed="false">{base}/addons.xml</info>\n'
        '            <checksum>{base}/addons.xml.md5</checksum>\n'
        '            <datadir zip="true">{base}/</datadir>\n'
        '        </dir>\n'
        '    </extension>\n'
        '    <extension point="xbmc.addon.metadata">\n'
        '        <summary lang="en_GB">Stremio Hub add-on repository</summary>\n'
        '        <description lang="en_GB">Install and update the Stremio Hub video add-on.</description>\n'
        '        <platform>all</platform>\n'
        '        <assets>\n'
        '            <icon>icon.png</icon>\n'
        '        </assets>\n'
        '    </extension>\n'
        '</addon>\n'
    ).format(rid=REPO_ID, rname=REPO_NAME, rver=REPO_VERSION, base=base)


def _zip_dir(src_dir, output_path):
    """Zip a directory with explicit directory entries (Kodi-friendly)."""
    if os.path.exists(output_path):
        os.remove(output_path)
    stamp = time.localtime()[:6]
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for dirpath, dirnames, filenames in os.walk(src_dir):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            rel_dir = os.path.relpath(dirpath, ".").replace("\\", "/") + "/"
            info = zipfile.ZipInfo(rel_dir, date_time=stamp)
            info.external_attr = (0o40755 << 16) | 0x10
            info.compress_type = zipfile.ZIP_STORED
            zf.writestr(info, b"")
            for name in sorted(filenames):
                if name.endswith((".pyc", ".pyo")):
                    continue
                full = os.path.join(dirpath, name)
                arc = os.path.relpath(full, ".").replace("\\", "/")
                zf.write(full, arc)
    return output_path


def _build_addons_xml(addon_paths, output_path):
    """Concatenate the <addon> nodes into a Kodi addons.xml and return bytes."""
    root = ET.Element("addons")
    for path in addon_paths:
        root.append(ET.parse(path).getroot())
    data = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    data += ET.tostring(root, encoding="utf-8")
    with open(output_path, "wb") as handle:
        handle.write(data)
    return data


def _write_index(base_url, plugin_version):
    base = base_url.rstrip("/")
    repo_zip = "{0}-{1}.zip".format(REPO_ID, REPO_VERSION)
    plugin_zip = "{0}-{1}.zip".format(PLUGIN_ID, plugin_version)
    html = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Stremio Hub - Kodi repository</title>
<style>
  body {{ font-family: -apple-system, Segoe UI, Roboto, sans-serif; background:#14171c; color:#e6e6e6;
         max-width:820px; margin:0 auto; padding:32px 20px; line-height:1.55; }}
  h1,h2 {{ color:#4fc3f7; }} code {{ background:#222831; padding:2px 6px; border-radius:4px; }}
  a {{ color:#4fc3f7; }} .box {{ background:#1c212a; border:1px solid #2c333d; border-radius:10px;
        padding:16px 20px; margin:18px 0; }}
  ol {{ padding-left:22px; }} .muted {{ color:#9aa4b2; font-size:0.92em; }}
</style>
</head>
<body>
<h1>Stremio Hub - Kodi repository</h1>
<p>Install the add-on in Kodi 19 or newer (Windows, LibreELEC, Raspberry&nbsp;Pi, Android&nbsp;TV, ...).</p>

<div class="box">
<h2>Step 1 - install the repository (one time)</h2>
<ol>
  <li>In Kodi: <b>Settings &rarr; File manager &rarr; Add source</b> and enter<br>
      <code>{base}/</code></li>
  <li><b>Add-ons &rarr; Install from zip file</b> &rarr; pick that source &rarr; select
      <code>{repo_zip}</code>.</li>
  <li class="muted">If prompted, enable <b>Settings &rarr; System &rarr; Add-ons &rarr;
      Unknown sources</b>.</li>
  <li class="muted"><b>Restart Kodi once.</b> Kodi fetches repository contents on start-up;
      until the first restart an installed repository can still report
      &ldquo;could not connect to repository&rdquo;.</li>
</ol>
</div>

<div class="box">
<h2>Step 2 - install Stremio Hub</h2>
<ol>
  <li><b>Add-ons &rarr; Install from repository &rarr; Stremio Hub Repository</b>.</li>
  <li><b>Video add-ons &rarr; Stremio Hub &rarr; Install</b>.</li>
</ol>
<p class="muted">After this, Kodi keeps the add-on updated from this repository automatically.</p>
</div>

<div class="box">
<h2>Files</h2>
<ul>
  <li><a href="{repo_zip}">{repo_zip}</a> &mdash; the repository (install this one first)</li>
  <li><a href="{plugin_zip}">{plugin_zip}</a> &mdash; the add-on itself (optional direct install)</li>
  <li><a href="addons.xml">addons.xml</a> &mdash; repository index</li>
</ul>
<p class="muted">When Kodi's <b>Install from zip file</b> browser lists these, choose
<code>{repo_zip}</code> (not the add-on zip) the first time.</p>
</div>

<p class="muted">Base URL: <code>{base}/</code></p>
</body>
</html>
""".format(base=base, repo_zip=repo_zip, plugin_zip=plugin_zip)
    with open(os.path.join(OUT_DIR, "index.html"), "w", encoding="utf-8") as handle:
        handle.write(html)


def main():
    if len(sys.argv) < 2 or not sys.argv[1].startswith("http"):
        print("Usage: python build_repo.py https://YOURNAME.github.io/YOURREPO")
        return 1
    base_url = sys.argv[1].rstrip("/")

    plugin_version = _read_version(os.path.join(PLUGIN_DIR, "addon.xml"))
    build_zip.build()

    if os.path.isdir(OUT_DIR):
        shutil.rmtree(OUT_DIR)
    os.makedirs(OUT_DIR)

    plugin_zip_name = "{0}-{1}.zip".format(PLUGIN_ID, plugin_version)
    repo_zip_name = "{0}-{1}.zip".format(REPO_ID, REPO_VERSION)

    # Repository data folder required by Kodi: <id>/<id>-<version>.zip
    plugin_data_dir = os.path.join(OUT_DIR, PLUGIN_ID)
    os.makedirs(plugin_data_dir)
    shutil.copyfile(build_zip.OUTPUT, os.path.join(plugin_data_dir, plugin_zip_name))
    # Short direct link at the site root.
    shutil.copyfile(build_zip.OUTPUT, os.path.join(OUT_DIR, plugin_zip_name))

    # Generate the repository add-on (source folder stays versioned in the repo).
    if not os.path.isdir(REPO_ID):
        os.makedirs(REPO_ID)
    with open(os.path.join(REPO_ID, "addon.xml"), "w", encoding="utf-8") as handle:
        handle.write(_repo_addon_xml(base_url))
    icon_src = os.path.join(PLUGIN_DIR, "icon.png")
    if os.path.exists(icon_src):
        shutil.copyfile(icon_src, os.path.join(REPO_ID, "icon.png"))

    repo_data_dir = os.path.join(OUT_DIR, REPO_ID)
    os.makedirs(repo_data_dir)
    _zip_dir(REPO_ID, os.path.join(repo_data_dir, repo_zip_name))
    # Short direct link at the site root.
    shutil.copyfile(os.path.join(repo_data_dir, repo_zip_name), os.path.join(OUT_DIR, repo_zip_name))

    # Repository index + checksum.
    addons_path = os.path.join(OUT_DIR, "addons.xml")
    data = _build_addons_xml(
        [os.path.join(PLUGIN_DIR, "addon.xml"), os.path.join(REPO_ID, "addon.xml")],
        addons_path,
    )
    with open(os.path.join(OUT_DIR, "addons.xml.md5"), "w", encoding="ascii") as handle:
        handle.write(hashlib.md5(data).hexdigest())

    # Disable Jekyll processing on GitHub Pages.
    open(os.path.join(OUT_DIR, ".nojekyll"), "w").close()

    _write_index(base_url, plugin_version)

    print("Repository written to {0}/ for base URL {1}".format(OUT_DIR, base_url))
    print("  addons.xml.md5 : {0}".format(hashlib.md5(data).hexdigest()))
    print("  repository zip : {0}/{1}".format(REPO_ID, repo_zip_name))
    print("  add-on zip     : {0}/{1}".format(PLUGIN_ID, plugin_zip_name))
    return 0


if __name__ == "__main__":
    sys.exit(main())