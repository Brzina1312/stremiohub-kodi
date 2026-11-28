# -*- coding: utf-8 -*-
"""Shared helpers: logging, settings, HTTP, text/size utilities."""
from __future__ import absolute_import, division, print_function, unicode_literals

import base64
import gzip
import json
import os
import re
import threading
import time
import zlib

try:
    import urllib.request as _urlreq
    import urllib.parse as _urlparse
    import urllib.error as _urlerr
except ImportError:  # pragma: no cover - only for out-of-Kodi syntax checks
    _urlreq = _urlparse = _urlerr = None

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

ADDON_ID = "plugin.video.stremiohub"
ADDON = xbmcaddon.Addon(ADDON_ID)
ADDON_NAME = ADDON.getAddonInfo("name")

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
DEFAULT_HEADERS = {
    "User-Agent": UA,
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
}


# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
def profile_dir():
    path = xbmcvfs.translatePath(ADDON.getAddonInfo("profile"))
    if not xbmcvfs.exists(path):
        try:
            xbmcvfs.mkdirs(path)
        except Exception:
            pass
    return path


PROFILE = profile_dir()
TMP_DIR = os.path.join(PROFILE, "tmp")


def ensure_tmp():
    if not xbmcvfs.exists(TMP_DIR):
        try:
            xbmcvfs.mkdirs(TMP_DIR)
        except Exception:
            pass
    return TMP_DIR


def addon_icon():
    try:
        return os.path.join(ADDON.getAddonInfo("path"), "icon.png")
    except Exception:
        return ""


# --------------------------------------------------------------------------- #
# Logging
# --------------------------------------------------------------------------- #
def log(msg, level=xbmc.LOGINFO):
    try:
        xbmc.log("[{0}] {1}".format(ADDON_ID, msg), level)
    except Exception:
        pass


def debug(msg):
    if get_bool("debug", False):
        log(msg, xbmc.LOGDEBUG)


def error(msg):
    log(msg, xbmc.LOGERROR)


def notify(message, heading=None, icon=xbmcgui.NOTIFICATION_INFO, msec=4000):
    try:
        xbmcgui.Dialog().notification(heading or ADDON_NAME, message, icon, msec)
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# Settings
# --------------------------------------------------------------------------- #
def get_str(key, default=""):
    try:
        value = ADDON.getSetting(key)
    except Exception:
        return default
    if value is None or value == "":
        return default
    return value


def get_bool(key, default=False):
    value = ADDON.getSetting(key)
    if value is None or value == "":
        return default
    return str(value).strip().lower() in ("true", "1", "yes", "on")


def get_int(key, default=0):
    value = get_str(key, "")
    try:
        return int(float(value))
    except Exception:
        return default


def get_float(key, default=0.0):
    value = get_str(key, "")
    try:
        return float(value)
    except Exception:
        return default


def set_setting(key, value):
    if isinstance(value, bool):
        value = "true" if value else "false"
    try:
        ADDON.setSetting(key, str(value))
    except Exception as exc:
        debug("set_setting({0}) failed: {1}".format(key, exc))


def toggle_setting(key, default=False):
    new_value = not get_bool(key, default)
    set_setting(key, new_value)
    return new_value


def open_settings():
    try:
        ADDON.openSettings()
    except Exception as exc:
        debug("open_settings failed: {0}".format(exc))


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
class HttpError(Exception):
    def __init__(self, message, code=0):
        super(HttpError, self).__init__(message)
        self.code = code


_MEM_CACHE = {}
_MEM_LOCK = threading.Lock()


def _cache_get(key, ttl):
    with _MEM_LOCK:
        entry = _MEM_CACHE.get(key)
    if not entry:
        return None
    stored_at, value = entry
    if ttl and (time.time() - stored_at) > ttl:
        return None
    return value


def _cache_put(key, value):
    with _MEM_LOCK:
        _MEM_CACHE[key] = (time.time(), value)


def clear_memory_cache():
    with _MEM_LOCK:
        _MEM_CACHE.clear()


def http_request(url, headers=None, timeout=20, data=None, method=None, retries=2):
    """Perform an HTTP request. Returns (status, body_bytes, final_url)."""
    if _urlreq is None:
        raise HttpError("HTTP unavailable in this environment")
    req_headers = dict(DEFAULT_HEADERS)
    if headers:
        req_headers.update({k: v for k, v in headers.items() if v is not None})
    last_error = None
    for attempt in range(retries + 1):
        try:
            req = _urlreq.Request(url, data=data, headers=req_headers, method=method)
            with _urlreq.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                encoding = (resp.headers.get("Content-Encoding") or "").lower()
                if "gzip" in encoding:
                    try:
                        raw = gzip.decompress(raw)
                    except Exception:
                        pass
                elif "deflate" in encoding:
                    try:
                        raw = zlib.decompress(raw)
                    except Exception:
                        try:
                            raw = zlib.decompress(raw, -zlib.MAX_WBITS)
                        except Exception:
                            pass
                return resp.getcode(), raw, resp.geturl()
        except _urlerr.HTTPError as exc:  # noqa: F821
            body = b""
            try:
                body = exc.read()
            except Exception:
                pass
            last_error = HttpError(
                "HTTP {0} from {1}".format(exc.code, url), exc.code
            )
            if 400 <= exc.code < 500:
                break
        except Exception as exc:  # noqa: BLE001
            last_error = HttpError("{0} ({1})".format(exc, url))
        time.sleep(0.4 * (attempt + 1))
    raise last_error or HttpError("Request failed: {0}".format(url))


def get_text(url, headers=None, timeout=20, encoding="utf-8"):
    _, raw, _ = http_request(url, headers=headers, timeout=timeout)
    return raw.decode(encoding, "replace")


def get_json(url, headers=None, timeout=20, ttl=0, cache_key=None, retries=2):
    key = cache_key or url
    if ttl:
        cached = _cache_get(key, ttl)
        if cached is not None:
            return cached
    _, raw, _ = http_request(url, headers=headers, timeout=timeout, retries=retries)
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        raise HttpError("Invalid JSON from {0}".format(url))
    if ttl:
        _cache_put(key, data)
    return data


def post_form(url, fields, headers=None, timeout=20):
    if _urlparse is None:
        raise HttpError("HTTP unavailable")
    body = _urlparse.urlencode(fields).encode("utf-8")
    hdrs = {"Content-Type": "application/x-www-form-urlencoded"}
    if headers:
        hdrs.update(headers)
    return http_request(url, headers=hdrs, timeout=timeout, data=body, method="POST")


# --------------------------------------------------------------------------- #
# Text / value helpers
# --------------------------------------------------------------------------- #
_SIZE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(TB|TiB|GB|GiB|MB|MiB|KB|KiB|B)\b", re.I)
_SIZE_UNITS = {
    "TB": 1024 ** 4, "TIB": 1024 ** 4,
    "GB": 1024 ** 3, "GIB": 1024 ** 3,
    "MB": 1024 ** 2, "MIB": 1024 ** 2,
    "KB": 1024, "KIB": 1024,
    "B": 1,
}


def parse_size(text):
    """Parse a human readable size into bytes. Returns 0 when unknown."""
    if text is None:
        return 0
    if isinstance(text, (int, float)):
        try:
            return int(text)
        except Exception:
            return 0
    match = _SIZE_RE.search(str(text))
    if not match:
        return 0
    try:
        number = float(match.group(1).replace(",", "."))
    except Exception:
        return 0
    unit = match.group(2).upper()
    return int(number * _SIZE_UNITS.get(unit, 0))


def human_size(num_bytes):
    if not num_bytes:
        return ""
    value = float(num_bytes)
    for suffix in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or suffix == "TB":
            if suffix == "B":
                return "{0:.0f} B".format(value)
            return "{0:.2f} {1}".format(value, suffix)
        value /= 1024
    return ""


def strip_markdown(text):
    if not text:
        return ""
    text = re.sub(r"\[/?(?:b|i|color|font|size|br)[^\]]*\]", " ", str(text), flags=re.I)
    text = text.replace("[CR]", "\n")
    return text


def first_line(text, limit=120):
    if not text:
        return ""
    line = strip_markdown(str(text)).split("\n")[0].strip()
    if len(line) > limit:
        line = line[: limit - 1] + "\u2026"
    return line


def flatten(text, sep=" \u00b7 "):
    if not text:
        return ""
    lines = [ln.strip() for ln in strip_markdown(str(text)).split("\n")]
    lines = [ln for ln in lines if ln]
    out = sep.join(lines)
    return out.strip()


def uniq(seq):
    seen = set()
    out = []
    for item in seq:
        if item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out


def split_csv(text):
    if not text:
        return []
    return [part.strip() for part in re.split(r"[,\n;]", str(text)) if part.strip()]


def b64e(text):
    if isinstance(text, str):
        text = text.encode("utf-8")
    return base64.urlsafe_b64encode(text).decode("ascii").rstrip("=")


def b64d(text):
    if not text:
        return ""
    padding = "=" * (-len(text) % 4)
    try:
        return base64.urlsafe_b64decode(text + padding).decode("utf-8")
    except Exception:
        return ""


def safe_int(value, default=0):
    try:
        return int(value)
    except Exception:
        return default


def now():
    return int(time.time())
