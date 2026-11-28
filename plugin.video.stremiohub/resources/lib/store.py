# -*- coding: utf-8 -*-
"""Persistent store of configured Stremio addons (manifest URLs + cached manifests)."""
from __future__ import absolute_import, division, print_function, unicode_literals

import json
import os
import threading

import xbmcgui

from utils import (
    PROFILE,
    debug,
    error,
    get_json,
    log,
    now,
    notify,
)

STORE_FILE = os.path.join(PROFILE, "addons.json")
_STORE_LOCK = threading.Lock()

# Curated, well known public addons offered from the "Add recommended" menu.
RECOMMENDED = [
    {
        "name": "Cinemeta",
        "url": "https://v3-cinemeta.strem.io/manifest.json",
        "note": "Metadata & catalogs (no streams)",
    },
    {
        "name": "Torrentio",
        "url": "https://torrentio.strem.fun/manifest.json",
        "note": "Torrent streams (configure at torrentio.strem.fun)",
    },
    {
        "name": "ThePirateBay+",
        "url": "https://thepiratebay-plus.strem.fun/manifest.json",
        "note": "Torrent streams",
    },
    {
        "name": "MediaFusion",
        "url": "https://mediafusion.elfhosted.com/manifest.json",
        "note": "Streams (configure on the website)",
    },
    {
        "name": "OpenSubtitles v3",
        "url": "https://opensubtitles-v3.strem.io/manifest.json",
        "note": "Subtitles",
    },
    {
        "name": "WatchHub",
        "url": "https://watchhub.strem.io/manifest.json",
        "note": "Legal streaming catalogs",
    },
]


def _empty_store():
    return {"version": 1, "addons": []}


def load_store():
    with _STORE_LOCK:
        if not os.path.exists(STORE_FILE):
            return _empty_store()
        try:
            with open(STORE_FILE, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            if not isinstance(data, dict):
                return _empty_store()
            data.setdefault("version", 1)
            data.setdefault("addons", [])
            return data
        except Exception as exc:
            error("Failed to read addon store: {0}".format(exc))
            return _empty_store()


def save_store(store):
    with _STORE_LOCK:
        try:
            tmp = STORE_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(store, handle, ensure_ascii=False, indent=2)
            if os.path.exists(STORE_FILE):
                try:
                    os.remove(STORE_FILE)
                except Exception:
                    pass
            os.rename(tmp, STORE_FILE)
        except Exception as exc:
            error("Failed to write addon store: {0}".format(exc))


def get_addons(enabled_only=False):
    store = load_store()
    addons = store.get("addons", [])
    if enabled_only:
        addons = [a for a in addons if a.get("enabled", True)]
    return addons


def _index_of(store, url):
    for index, addon in enumerate(store.get("addons", [])):
        if addon.get("url") == url:
            return index
    return -1


def normalize_manifest_url(url):
    if not url:
        return ""
    url = url.strip()
    if url.startswith("stremio://"):
        url = "https://" + url[len("stremio://"):]
    if not url.startswith("http://") and not url.startswith("https://"):
        url = "https://" + url
    # Stremio install links sometimes embed a config payload in a query string.
    base = url.split("?")[0].rstrip("/")
    if not base.endswith("manifest.json"):
        base = base + "/manifest.json"
    return base


def fetch_manifest(url):
    """Fetch and validate a manifest, returning a summary dict (without full body)."""
    manifest = get_json(url, timeout=25, retries=2)
    if not isinstance(manifest, dict) or "id" not in manifest:
        raise ValueError("Not a valid Stremio manifest")
    return manifest


def add_addon(url, refresh=True):
    """Add (or update) an addon by manifest URL. Returns (entry, error_message)."""
    url = normalize_manifest_url(url)
    if not url:
        return None, "No URL provided"
    store = load_store()
    entry = None
    index = _index_of(store, url)
    if index >= 0:
        entry = store["addons"][index]
        entry["enabled"] = True
    else:
        entry = {"url": url, "enabled": True}
        store.setdefault("addons", []).append(entry)

    if refresh:
        try:
            manifest = fetch_manifest(url)
            entry["manifest"] = manifest
            entry["name"] = manifest.get("name") or url
            entry["version"] = manifest.get("version") or ""
            entry["types"] = manifest.get("types") or []
            entry["resources"] = manifest.get("resources") or []
            entry["last_updated"] = now()
            entry["error"] = None
        except Exception as exc:
            entry["error"] = str(exc)
            if index < 0:
                store["addons"].pop()
            save_store(store)
            return entry, str(exc)
    save_store(store)
    return entry, None


def remove_addon(url):
    store = load_store()
    index = _index_of(store, url)
    if index < 0:
        return False
    store["addons"].pop(index)
    save_store(store)
    return True


def set_enabled(url, enabled):
    store = load_store()
    index = _index_of(store, url)
    if index < 0:
        return False
    store["addons"][index]["enabled"] = bool(enabled)
    save_store(store)
    return True


def move_addon(url, delta):
    store = load_store()
    addons = store.get("addons", [])
    index = _index_of(store, url)
    target = index + delta
    if index < 0 or target < 0 or target >= len(addons):
        return False
    addons[index], addons[target] = addons[target], addons[index]
    save_store(store)
    return True


def refresh_all(notify_result=False):
    """Re-download every enabled manifest. Returns a summary dict."""
    store = load_store()
    addons = store.get("addons", [])
    ok = 0
    failed = 0
    for entry in addons:
        if not entry.get("enabled", True):
            continue
        url = entry.get("url")
        if not url:
            continue
        try:
            manifest = fetch_manifest(url)
            entry["manifest"] = manifest
            entry["name"] = manifest.get("name") or entry.get("name") or url
            entry["version"] = manifest.get("version") or ""
            entry["types"] = manifest.get("types") or []
            entry["resources"] = manifest.get("resources") or []
            entry["last_updated"] = now()
            entry["error"] = None
            ok += 1
            debug("Refreshed manifest: {0} v{1}".format(entry.get("name"), entry.get("version")))
        except Exception as exc:
            entry["error"] = str(exc)
            failed += 1
            error("Manifest refresh failed for {0}: {1}".format(url, exc))
    save_store(store)
    summary = {"ok": ok, "failed": failed, "total": ok + failed}
    if notify_result:
        if summary["total"] == 0:
            notify("No addons configured yet")
        else:
            icon = xbmcgui.NOTIFICATION_WARNING if failed else xbmcgui.NOTIFICATION_INFO
            notify("Updated {0}/{1} addons".format(ok, summary["total"]), icon=icon)
    return summary


def recommended_missing():
    """Return recommendations that are not yet configured."""
    configured = {a.get("url") for a in get_addons()}
    out = []
    for item in RECOMMENDED:
        if normalize_manifest_url(item["url"]) not in configured:
            out.append(item)
    return out


def has_any():
    return bool(get_addons(enabled_only=True))
