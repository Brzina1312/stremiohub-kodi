# -*- coding: utf-8 -*-
"""Optional Real-Debrid resolver for torrent streams."""
from __future__ import absolute_import, division, print_function, unicode_literals

import time

from utils import HttpError, debug, get_bool, get_str, post_form, get_json

RD_API = "https://api.real-debrid.com/rest/1.0"
RD_OAUTH = "https://api.real-debrid.com/oauth/v2"


class DebridError(Exception):
    pass


def provider():
    return get_int_provider()


def get_int_provider():
    from utils import get_int

    return get_int("debrid_provider", 0)


def _token():
    return get_str("rd_token", "").strip()


def is_enabled():
    return get_int_provider() == 1 and bool(_token())


def _auth_headers():
    return {"Authorization": "Bearer {0}".format(_token())}


def _api_get(path, params=None, timeout=20):
    url = RD_API + path
    if params:
        from urllib.parse import urlencode

        url += "?" + urlencode(params)
    data = get_json(url, headers=_auth_headers(), timeout=timeout, retries=1)
    return data


def _api_post(path, fields=None, timeout=30):
    try:
        status, raw, _ = post_form(RD_API + path, fields or {}, headers=_auth_headers(), timeout=timeout)
    except HttpError as exc:
        raise DebridError(str(exc))
    import json

    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return {}


def test_token():
    """Return (ok, message)."""
    if get_int_provider() != 1:
        return False, "No debrid provider selected"
    if not _token():
        return False, "No Real-Debrid token set"
    try:
        user = _api_get("/user")
        return True, "Connected as {0}".format(user.get("username", "?"))
    except Exception as exc:
        return False, str(exc)


def is_cached(info_hash):
    try:
        data = _api_get("/torrents/instantAvailability/{0}".format(info_hash.lower()))
    except Exception as exc:
        debug("RD instantAvailability failed: {0}".format(exc))
        return False
    entry = data.get(info_hash.lower())
    if not entry:
        return False
    for _, files in entry.items():
        if files:
            return True
    return False


def resolve_magnet(info_hash, file_idx=None, timeout=45):
    """Resolve a torrent hash to a direct HTTP link using Real-Debrid.

    Only instant (cached) torrents are supported so playback starts quickly.
    """
    if not is_enabled():
        raise DebridError("Real-Debrid is not configured")

    magnet = "magnet:?xt=urn:btih:{0}".format(info_hash)
    try:
        added = _api_post("/torrents/addMagnet", {"magnet": magnet})
    except DebridError:
        raise
    torrent_id = added.get("id")
    if not torrent_id:
        raise DebridError("Could not add magnet to Real-Debrid")

    info = _wait_for_files(torrent_id, timeout)
    files = info.get("files") or []
    chosen = _choose_file(files, file_idx)
    if not chosen:
        raise DebridError("No playable file found in torrent")

    # Select a single file so the returned link maps unambiguously to it.
    _api_post("/torrents/selectFiles/{0}".format(torrent_id),
              {"files": str(chosen.get("id"))})
    info = _wait_for_files(torrent_id, timeout, require_links=True)
    links = info.get("links") or []
    if not links:
        raise DebridError("Real-Debrid did not return a download link (torrent not cached)")

    unlocked = _api_post("/unrestrict/link", {"link": links[0]})
    download = unlocked.get("download")
    if not download:
        raise DebridError("Real-Debrid failed to unrestrict the link")
    return download


def _choose_file(files, file_idx):
    video_ext = (".mkv", ".mp4", ".avi", ".mov", ".m4v", ".ts", ".webm", ".wmv", ".flv")
    videos = [f for f in (files or []) if str(f.get("path", "")).lower().endswith(video_ext)]
    if file_idx is not None:
        # Stremio fileIdx is 0-based over all files.
        for f in files or []:
            if f.get("id") == file_idx + 1:
                return f
    if videos:
        return max(videos, key=lambda f: f.get("bytes", 0))
    return files[0] if files else None


def _wait_for_files(torrent_id, timeout=45, require_links=False):
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        last = _api_get("/torrents/info/{0}".format(torrent_id))
        status = last.get("status")
        links = last.get("links") or []
        if links or (not require_links and last.get("files")):
            return last
        if status in ("magnet_error", "error", "virus", "dead"):
            raise DebridError("Real-Debrid torrent error: {0}".format(status))
        time.sleep(1.5)
    return last
