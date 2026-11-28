# -*- coding: utf-8 -*-
"""Parse stream metadata into tags and apply user filters / sorting."""
from __future__ import absolute_import, division, print_function, unicode_literals

import re

from utils import get_bool, get_int, get_float, get_str, parse_size, split_csv

RES_HEIGHTS = {
    "4320p": 4320,
    "2160p": 2160,
    "1440p": 1440,
    "1080p": 1080,
    "720p": 720,
    "576p": 576,
    "480p": 480,
    "360p": 360,
}

# Dropdown indexes used by settings.xml
MAX_QUALITY = {0: 0, 1: 2160, 2: 1080, 3: 720, 4: 480}
MIN_QUALITY = {0: 0, 1: 480, 2: 720, 3: 1080, 4: 2160}

# Human-readable labels. The stored setting value is the label itself (Kodi 19+
# spinner with format="string"), so parsing must accept labels, legacy numeric
# indexes and raw heights alike.
MAX_LABELS = ["No limit", "2160p (4K)", "1080p", "720p", "480p"]
MIN_LABELS = ["No limit", "480p or higher", "720p or higher", "1080p or higher", "2160p only"]
SORT_LABELS = ["Default order", "Resolution", "Size", "Seeders", "Quality score", "Name"]

_MAX_HEIGHTS = [0, 2160, 1080, 720, 480]
_MIN_HEIGHTS = [0, 480, 720, 1080, 2160]

_MAX_ALIASES = {
    "no limit": 0, "none": 0, "off": 0,
    "2160p (4k)": 2160, "2160p": 2160, "4k": 2160, "uhd": 2160, "4320p": 4320,
    "1080p": 1080, "fhd": 1080, "720p": 720, "480p": 480,
}
_MIN_ALIASES = {
    "no limit": 0, "none": 0, "off": 0,
    "480p or higher": 480, "480p+": 480, "480p": 480,
    "720p or higher": 720, "720p+": 720, "720p": 720,
    "1080p or higher": 1080, "1080p+": 1080, "1080p": 1080,
    "2160p only": 2160, "2160p+": 2160, "2160p": 2160, "4k": 2160,
}
_SORT_ALIASES = {
    "default order": 0, "default order (as provided)": 0, "default": 0,
    "resolution": 1, "size": 2, "seeders": 3, "quality score": 4,
    "quality": 4, "name": 5,
}


def _resolve_setting(raw, labels, heights, aliases, default=0):
    """Map a stored setting value (label, alias, index or height) to a number."""
    value = (raw or "").strip()
    if not value:
        return heights[default]
    low = value.lower()
    for index, label in enumerate(labels):
        if low == label.lower():
            return heights[index]
    if low in aliases:
        return aliases[low]
    try:
        number = int(float(value))
    except Exception:
        return heights[default]
    if 0 <= number < len(labels):
        return heights[number]
    if number in heights:
        return number
    return heights[default]


def max_quality_value():
    return _resolve_setting(get_str("max_quality", ""), MAX_LABELS, _MAX_HEIGHTS, _MAX_ALIASES)


def min_quality_value():
    return _resolve_setting(get_str("min_quality", ""), MIN_LABELS, _MIN_HEIGHTS, _MIN_ALIASES)


def max_quality_index():
    value = max_quality_value()
    return _MAX_HEIGHTS.index(value) if value in _MAX_HEIGHTS else 0


def min_quality_index():
    value = min_quality_value()
    return _MIN_HEIGHTS.index(value) if value in _MIN_HEIGHTS else 0


def sort_index():
    value = _resolve_setting(
        get_str("sort_by", ""), SORT_LABELS, list(range(len(SORT_LABELS))), _SORT_ALIASES
    )
    return value if 0 <= value < len(SORT_LABELS) else 0

_QUALITY_WEIGHT = {4320: 60, 2160: 50, 1440: 42, 1080: 36, 720: 28, 576: 22, 480: 16, 360: 10}
_CODEC_WEIGHT = {"h265": 8, "av1": 7, "h264": 6, "vp9": 5, "xvid": 2, None: 0}

_SOURCE_PATTERNS = [
    ("remux", r"\bremux\b"),
    ("bluray", r"\b(blu-?ray|bdrip|brrip|bdremux)\b"),
    ("webdl", r"\b(web-?dl|webdl)\b"),
    ("webrip", r"\bweb-?rip\b"),
    ("hdtv", r"\bhdtv\b"),
    ("dvdrip", r"\b(dvdrip|dvd-?rip|dvd)\b"),
    ("hdcam", r"\b(hdcam|cam|telesync|hdts|ts)\b"),
    ("hdtc", r"\b(telecine|hd-?tc|tc)\b"),
]

_AUDIO_PATTERNS = [
    ("Atmos", r"\batmos\b"),
    ("TrueHD", r"\btrue-?hd\b"),
    ("DTS-HD", r"\bdts-?hd\b"),
    ("DTS-X", r"\bdts[:\-]?x\b"),
    ("DTS", r"\bdts\b"),
    ("DD+", r"\b(dd\+|e-?ac-?3|eac3|dolby\s*digital\s*plus)\b"),
    ("AC3", r"\b(ac-?3|dd5\.?1|dolby\s*digital)\b"),
    ("FLAC", r"\bflac\b"),
    ("AAC", r"\baac\b"),
]

_LANG_NAMES = {
    "english": "en", "multi": "multi", "dual": "dual", "dubbed": "dub",
    "spanish": "es", "latino": "es", "french": "fr", "truefrench": "fr",
    "german": "de", "italian": "it", "portuguese": "pt", "russian": "ru",
    "hindi": "hi", "tamil": "ta", "telugu": "te", "korean": "ko",
    "japanese": "ja", "chinese": "zh",
}


def parse_tags(stream):
    """Extract structured tags from a raw Stremio stream object."""
    behavior = stream.get("behaviorHints") or {}
    text_parts = [
        stream.get("name") or "",
        stream.get("title") or "",
        stream.get("description") or "",
        behavior.get("filename") or "",
    ]
    text = " ".join(text_parts)
    low = text.lower()

    tags = {}

    # Resolution -------------------------------------------------------- #
    resolution = None
    match = re.search(r"\b(4320p|2160p|1440p|1080p|720p|576p|480p|360p)\b", low)
    if match:
        resolution = match.group(1)
    elif re.search(r"\b(8k)\b", low):
        resolution = "4320p"
    elif re.search(r"\b(4k|uhd)\b", low):
        resolution = "2160p"
    elif re.search(r"\bfhd\b", low):
        resolution = "1080p"
    elif re.search(r"\b(uhdrip|hdrip)\b", low):
        resolution = "720p"
    elif re.search(r"\b(sdrip|sd)\b", low):
        resolution = "480p"
    tags["resolution"] = resolution
    tags["height"] = RES_HEIGHTS.get(resolution or "", 0)

    # Codec ------------------------------------------------------------- #
    codec = None
    if re.search(r"\b(x265|h\.?\s?265|hevc|hvec)\b", low):
        codec = "h265"
    elif re.search(r"\b(x264|h\.?\s?264|avc)\b", low):
        codec = "h264"
    elif re.search(r"\bav1\b", low):
        codec = "av1"
    elif re.search(r"\b(vp9|vp8)\b", low):
        codec = "vp9"
    elif re.search(r"\bxvid\b", low):
        codec = "xvid"
    tags["codec"] = codec

    # HDR --------------------------------------------------------------- #
    hdr = []
    if re.search(r"\b(dv|dolby\s*vision|dovi)\b", low):
        hdr.append("DV")
    if re.search(r"hdr10\+|hdr10plus", low):
        hdr.append("HDR10+")
    if re.search(r"\bhdr10\b", low):
        hdr.append("HDR10")
    if re.search(r"\bhdr\b", low) and not hdr:
        hdr.append("HDR")
    if re.search(r"\bhlg\b", low):
        hdr.append("HLG")
    tags["hdr"] = hdr
    tags["dv"] = "DV" in hdr
    tags["hdr_any"] = bool(hdr)

    # Audio ------------------------------------------------------------- #
    audio = []
    for label, pattern in _AUDIO_PATTERNS:
        if re.search(pattern, low):
            audio.append(label)
    tags["audio"] = audio

    # Source ------------------------------------------------------------ #
    source = None
    for label, pattern in _SOURCE_PATTERNS:
        if re.search(pattern, low):
            source = label
            break
    tags["source"] = source
    tags["cam"] = source in ("hdcam", "hdtc")

    # Language tokens --------------------------------------------------- #
    langs = []
    for name, code in _LANG_NAMES.items():
        if re.search(r"\b" + re.escape(name) + r"\b", low):
            langs.append(code)
    # 3d / flags
    if re.search(r"\bmulti\b", low):
        langs.append("multi")
    tags["langs"] = sorted(set(langs))

    # Size -------------------------------------------------------------- #
    size = parse_size(behavior.get("videoSize"))
    if not size:
        size = parse_size(stream.get("title") or "") or parse_size(stream.get("name") or "")
    tags["size"] = size

    # Seeders ----------------------------------------------------------- #
    seeders = 0
    match = re.search(r"(?:\U0001F464|\U0001F465|seeders?|seeds?)\D{0,4}(\d+)", low)
    if match:
        seeders = int(match.group(1))
    else:
        match = re.search(r"\bs[:=]\s*(\d+)\b", low)
        if match:
            seeders = int(match.group(1))
    tags["seeders"] = seeders

    # Providers --------------------------------------------------------- #
    cached = bool(
        re.search(r"(rd\+|pm\+|ad\+|dl\+|\u26A1|cached|instant|\bcache\b)", low)
    )
    if behavior.get("cached") is True:
        cached = True
    tags["cached"] = cached

    tags["is_torrent"] = bool(stream.get("infoHash"))
    tags["is_direct"] = bool(stream.get("url"))
    tags["is_external"] = bool(stream.get("externalUrl"))
    tags["is_youtube"] = bool(stream.get("ytId"))
    tags["playable_directly"] = tags["is_direct"]

    # Quality score ----------------------------------------------------- #
    score = _QUALITY_WEIGHT.get(tags["height"], 0)
    score += _CODEC_WEIGHT.get(codec, 0)
    score += 6 if tags["hdr_any"] else 0
    score += 8 if source == "remux" else 0
    score += 5 if source == "bluray" else 0
    score += 4 if source == "webdl" else 0
    score += 3 if tags["cached"] else 0
    score += min(seeders // 100, 5)
    tags["score"] = score

    tags["text"] = text
    return tags


def _allowed_codecs():
    allowed = set()
    if get_bool("allow_h264", True):
        allowed.add("h264")
    if get_bool("allow_h265", True):
        allowed.add("h265")
    if get_bool("allow_av1", True):
        allowed.add("av1")
    if get_bool("allow_other_codec", True):
        allowed.update(["vp9", "xvid"])
    return allowed


def apply_filters(items):
    """Filter a list of `(stream, tags)` tuples. Returns filtered list."""
    if not get_bool("filter_enabled", True):
        return list(items)

    max_quality = max_quality_value()
    min_quality = min_quality_value()
    allowed_codecs = _allowed_codecs()
    allow_unknown_codec = get_bool("allow_other_codec", True)
    exclude_dv = get_bool("exclude_dv", False)
    require_hdr = get_bool("require_hdr", False)
    exclude_cam = get_bool("exclude_cam", True)
    only_cached = get_bool("only_cached", False)
    hide_torrents = get_bool("hide_torrents", False)
    min_size = get_float("min_size_gb", 0.0) * (1024 ** 3)
    max_size = get_float("max_size_gb", 0.0) * (1024 ** 3)
    min_seeders = get_int("min_seeders", 0)
    exclude_words = [w.lower() for w in split_csv(get_str("exclude_keywords", ""))]
    require_words = [w.lower() for w in split_csv(get_str("require_keywords", ""))]
    exclude_langs = [w.lower() for w in split_csv(get_str("exclude_langs", ""))]
    require_langs = [w.lower() for w in split_csv(get_str("require_langs", ""))]

    out = []
    for stream, tags in items:
        low = tags["text"].lower()
        height = tags["height"]

        if max_quality and height and height > max_quality:
            continue
        if min_quality and height and height < min_quality:
            continue
        if (max_quality or min_quality) and not height:
            # Unknown resolution: keep only if no strict codec/hdr filter applies.
            if min_quality:
                continue

        codec = tags["codec"]
        if codec is None:
            if not allow_unknown_codec:
                continue
        elif codec not in allowed_codecs:
            continue

        if exclude_dv and tags["dv"]:
            continue
        if require_hdr and not tags["hdr_any"]:
            continue
        if exclude_cam and tags["cam"]:
            continue
        if only_cached and not tags["cached"]:
            continue
        if hide_torrents and tags["is_torrent"] and not tags["cached"]:
            continue
        if min_size and tags["size"] and tags["size"] < min_size:
            continue
        if max_size and tags["size"] and tags["size"] > max_size:
            continue
        if min_seeders and tags["seeders"] < min_seeders:
            continue
        if exclude_words and any(word in low for word in exclude_words):
            continue
        if require_words and not all(word in low for word in require_words):
            continue
        if exclude_langs and any(lang in tags["langs"] for lang in exclude_langs):
            continue
        if require_langs and not any(lang in tags["langs"] for lang in require_langs):
            continue
        out.append((stream, tags))
    return out


def sort_streams(items):
    sort_by = sort_index()
    descending = get_bool("sort_desc", True)
    if sort_by == 0:
        return list(items)
    if sort_by == 1:
        key = lambda it: (it[1]["height"], it[1]["score"])
    elif sort_by == 2:
        key = lambda it: (it[1]["size"], it[1]["score"])
    elif sort_by == 3:
        key = lambda it: (it[1]["seeders"], it[1]["score"])
    elif sort_by == 4:
        key = lambda it: it[1]["score"]
    else:
        key = lambda it: it[1]["text"].lower()
    return sorted(items, key=key, reverse=descending)


def dedupe(items):
    """Remove duplicate streams (same infoHash/url + size + resolution)."""
    if not get_bool("dedupe", True):
        return list(items)
    seen = set()
    out = []
    for stream, tags in items:
        key = (
            stream.get("infoHash") or stream.get("url") or stream.get("ytId") or "",
            tags["size"],
            tags["height"],
        )
        if key[0] and key in seen:
            continue
        seen.add(key)
        out.append((stream, tags))
    return out


def limit(items):
    cap = get_int("max_display", 50)
    if cap and cap > 0:
        return items[:cap]
    return items


def process(items):
    """Full pipeline: filter -> dedupe -> sort -> limit."""
    items = apply_filters(items)
    items = dedupe(items)
    items = sort_streams(items)
    items = limit(items)
    return items
