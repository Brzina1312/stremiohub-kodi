# -*- coding: utf-8 -*-
"""Stream storage and playback resolution."""
from __future__ import absolute_import, division, print_function, unicode_literals

import glob
import json
import os
import re
import time
import uuid

import xbmc
import xbmcgui
import xbmcplugin

import debrid
from utils import (
    TMP_DIR,
    debug,
    ensure_tmp,
    error,
    get_int,
    get_str,
    human_size,
    log,
    notify,
)


# --------------------------------------------------------------------------- #
# Stream hand-off store (survives across plugin invocations)
# --------------------------------------------------------------------------- #
def store_streams(streams):
    """Persist a list of stream dicts and return a short session id."""
    ensure_tmp()
    sid = uuid.uuid4().hex[:16]
    path = os.path.join(TMP_DIR, "{0}.json".format(sid))
    try:
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(streams, handle, ensure_ascii=False)
    except Exception as exc:
        error("Failed to store streams: {0}".format(exc))
    _prune()
    return sid


def load_streams(sid):
    path = os.path.join(TMP_DIR, "{0}.json".format(sid))
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except Exception as exc:
        error("Failed to load streams {0}: {1}".format(sid, exc))
        return []


def _prune(max_age=6 * 3600):
    try:
        cutoff = time.time() - max_age
        for path in glob.glob(os.path.join(TMP_DIR, "*.json")):
            try:
                if os.path.getmtime(path) < cutoff:
                    os.remove(path)
            except Exception:
                pass
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# Playback
# --------------------------------------------------------------------------- #
def _manifest_type(url):
    """Return "hls", "dash" or None for a direct stream URL."""
    if not url:
        return None
    low = url.lower()
    path = low.split("?", 1)[0].split("#", 1)[0]
    if path.endswith(".m3u8") or ".m3u8" in path:
        return "hls"
    if path.endswith(".mpd") or ".mpd" in path:
        return "dash"
    return None


def _ia_available():
    try:
        import xbmcaddon

        xbmcaddon.Addon("inputstream.adaptive")
        return True
    except Exception:
        return False


def _collect_headers(stream):
    """Forward only the request headers the addon explicitly declares."""
    headers = {}
    if not isinstance(stream, dict):
        return headers
    behavior = stream.get("behaviorHints") or {}
    proxy = behavior.get("proxyHeaders") or {}
    request = proxy.get("request") or {}
    if isinstance(request, dict):
        for key, value in request.items():
            if value:
                headers[key] = str(value)
    return headers


def _url_with_headers(url, headers):
    """Append headers using Kodi/ffmpeg's pipe syntax for plain file URLs."""
    if not headers:
        return url
    parts = ["{0}={1}".format(key, value) for key, value in headers.items()]
    separator = "&" if "|" in url else "|"
    return url + separator + "&".join(parts)


def _headers_netstring(headers):
    return "&".join("{0}={1}".format(key, value) for key, value in headers.items())


def _play_resolved(handle, url, title, mime=None, headers=None):
    """Hand a URL to Kodi, routing adaptive streams through inputstream.adaptive."""
    manifest_type = _manifest_type(url)
    item = xbmcgui.ListItem(label=title)
    item.setProperty("IsPlayable", "true")
    if mime:
        item.setMimeType(mime)
    item.setInfo("video", {"title": title})

    if manifest_type and _ia_available():
        item.setPath(url)
        item.setProperty("inputstream", "inputstream.adaptive")
        item.setProperty("inputstream.adaptive.manifest_type", manifest_type)
        if headers:
            netstring = _headers_netstring(headers)
            item.setProperty("inputstream.adaptive.manifest_headers", netstring)
            item.setProperty("inputstream.adaptive.stream_headers", netstring)
        xbmcplugin.setResolvedUrl(handle, True, item)
        return

    item.setPath(_url_with_headers(url, headers) if headers else url)
    xbmcplugin.setResolvedUrl(handle, True, item)


def _fail(handle, message):
    try:
        xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem())
    except Exception:
        pass
    if message:
        notify(message, icon=xbmcgui.NOTIFICATION_WARNING)


def _ask_action(options):
    dialog = xbmcgui.Dialog()
    labels = [label for label, _ in options]
    index = dialog.select("Choose an action", labels, useDetails=False)
    if index < 0:
        return None
    return options[index][1]


def play(handle, sid, index):
    streams = load_streams(sid)
    index = int(index)
    if index < 0 or index >= len(streams):
        _fail(handle, "Stream no longer available")
        return
    stream = streams[index]
    title = stream.get("name") or stream.get("title") or "Stream"
    mode = get_int("playback_mode", 0)

    kind, payload = _classify(stream)

    if mode in (1, 4):  # Ask / pick actions
        result = _ask_mode(stream, kind)
        if result == "cancel":
            _fail(handle, None)
            return
        if result is not None:
            mode = result

    if kind == "direct":
        _play_resolved(handle, payload, title, headers=_collect_headers(stream))
        return

    if kind == "youtube":
        if get_bool_safe("yt_enabled", True) and _plugin_available("plugin.video.youtube"):
            url = "plugin://plugin.video.youtube/play/?video_id={0}".format(payload)
            _play_resolved(handle, url, title)
            return
        _fail(handle, "YouTube plugin not available")
        return

    if kind == "external":
        _fail(handle, None)
        xbmcgui.Dialog().ok("External link", payload)
        return

    if kind == "torrent":
        _play_torrent(handle, stream, title, mode)
        return

    _fail(handle, "Unsupported stream")


def _classify(stream):
    if stream.get("url"):
        url = stream["url"]
        if url.startswith("magnet:"):
            return "torrent", stream
        return "direct", url
    if stream.get("infoHash"):
        return "torrent", stream
    if stream.get("ytId"):
        return "youtube", stream["ytId"]
    if stream.get("externalUrl"):
        return "external", stream["externalUrl"]
    return "unknown", None


def _ask_mode(stream, kind):
    options = []
    cached = stream.get("_tags", {}).get("cached")
    if kind == "direct":
        options.append(("Play", 0))
    if kind == "torrent":
        if debrid.is_enabled():
            options.append(("Play via Real-Debrid{0}".format(" (cached)" if cached else ""), 3))
        options.append(("Open with Elementum", 2))
        options.append(("Show / copy magnet link", 4))
    if kind == "youtube":
        options.append(("Play on YouTube", 0))
    if kind == "external":
        options.append(("Show link", 4))
    options.append(("Cancel", "cancel"))
    return _ask_action(options)


def _play_torrent(handle, stream, title, mode):
    info_hash = stream.get("infoHash")
    magnet = stream.get("url") if (stream.get("url") or "").startswith("magnet:") else None
    if not magnet and info_hash:
        magnet = "magnet:?xt=urn:btih:{0}".format(info_hash)
    if not info_hash and magnet:
        match = re.search(r"btih:([A-Za-z0-9]+)", magnet)
        if match:
            info_hash = match.group(1)
    if not magnet:
        _fail(handle, "No torrent information available")
        return

    if mode == 2:  # Direct URLs only: torrents cannot be played here.
        _fail(handle, None)
        xbmcgui.Dialog().textviewer("Torrent / magnet link", magnet)
        return

    # Explicit debrid request, or automatic preference.
    use_debrid = mode == 3
    if mode == 0 and debrid.is_enabled():
        only_cached = get_bool_safe("rd_only_cached", True)
        if not only_cached or stream.get("_tags", {}).get("cached"):
            use_debrid = True

    if use_debrid and info_hash:
        _play_with_debrid(handle, stream, title, info_hash)
        return

    if mode == 4:
        _fail(handle, None)
        xbmcgui.Dialog().textviewer("Magnet link", magnet)
        return

    if mode in (0, 2) and get_bool_safe("elementum_enabled", True):
        template = get_str("elementum_play_url", "plugin://plugin.video.elementum/play?uri={magnet}")
        url = template.replace("{magnet}", magnet)
        # elementum handoff: fire it as a plugin call, then close this resolve.
        _fail(handle, None)
        xbmc.executebuiltin('RunPlugin("{0}")'.format(url.replace('"', '\\"')))
        return

    _fail(handle, None)
    xbmcgui.Dialog().textviewer("Magnet link", magnet)


def _play_with_debrid(handle, stream, title, info_hash):
    progress = xbmcgui.DialogProgress()
    progress.create("Stremio Hub", "Resolving with Real-Debrid\u2026")
    try:
        file_idx = stream.get("fileIdx")
        link = debrid.resolve_magnet(info_hash, file_idx=file_idx)
    except Exception as exc:
        progress.close()
        error("Debrid resolve failed: {0}".format(exc))
        _fail(handle, "Real-Debrid: {0}".format(exc))
        return
    progress.close()
    _play_resolved(handle, link, title)


def _plugin_available(addon_id):
    try:
        import xbmcaddon

        xbmcaddon.Addon(addon_id)
        return True
    except Exception:
        return False


def get_bool_safe(key, default=False):
    from utils import get_bool

    return get_bool(key, default)
