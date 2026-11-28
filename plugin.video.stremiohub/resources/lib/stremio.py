# -*- coding: utf-8 -*-
"""Stremio addon protocol client (manifest, catalog, meta, stream)."""
from __future__ import absolute_import, division, print_function, unicode_literals

try:
    import urllib.parse as _urlparse
except ImportError:  # pragma: no cover
    _urlparse = None

from utils import HttpError, debug, get_json, log, now


def _quote(value):
    if _urlparse is None:
        return str(value)
    return _urlparse.quote(str(value), safe="")


# Extras a user can meaningfully browse without external context. Catalogs that
# require anything else (e.g. an id list) cannot be listed standalone.
BROWSABLE_EXTRAS = {"genre", "search", "skip"}


def is_browsable(catalog):
    for name in catalog.get("extraRequired") or []:
        if name not in BROWSABLE_EXTRAS:
            return False
    return True


def normalize_resources(resources):
    """Normalize the manifest `resources` field into {name: spec-or-None}."""
    out = {}
    if not resources:
        return out
    for item in resources:
        if isinstance(item, str):
            out.setdefault(item, None)
        elif isinstance(item, dict):
            name = item.get("name")
            if not name:
                continue
            out[name] = {
                "types": item.get("types"),
                "idPrefixes": item.get("idPrefixes"),
            }
    return out


def normalize_catalogs(catalogs):
    """Normalize `catalogs` (list or dict keyed by type) into a flat list."""
    out = []
    if not catalogs:
        return out
    if isinstance(catalogs, dict):
        for type_name, items in catalogs.items():
            for item in items or []:
                entry = dict(item)
                entry.setdefault("type", type_name)
                out.append(entry)
    elif isinstance(catalogs, list):
        for item in catalogs:
            if isinstance(item, dict):
                out.append(dict(item))
    for entry in out:
        entry.setdefault("name", entry.get("id", "Catalog"))
        entry.setdefault("extraSupported", [])
        entry.setdefault("extraRequired", [])
        # `extra` may be a list of {name, options} or plain strings.
        extra = entry.get("extra") or []
        supported = [e.get("name") if isinstance(e, dict) else e for e in extra]
        for name in supported:
            if name and name not in entry["extraSupported"]:
                entry["extraSupported"].append(name)
    return out


class Addon(object):
    """A configured Stremio addon instance."""

    def __init__(self, url, manifest, enabled=True, route=None):
        self.url = url
        self.route = route or url
        self.manifest = manifest or {}
        self.enabled = enabled
        base = url
        if base.endswith("manifest.json"):
            base = base[: -len("manifest.json")]
        self.base = base.rstrip("/")
        self.name = self.manifest.get("name") or self._host()
        self.id = self.manifest.get("id") or self.name
        self.version = self.manifest.get("version") or ""
        self.logo = self.manifest.get("logo") or ""
        self.types = self.manifest.get("types") or []
        self.id_prefixes = self.manifest.get("idPrefixes") or []
        self.resources = normalize_resources(self.manifest.get("resources"))
        self.catalogs = normalize_catalogs(self.manifest.get("catalogs"))

    def _host(self):
        try:
            return self.base.split("//", 1)[1].split("/", 1)[0]
        except Exception:
            return self.url

    # -- capability checks ------------------------------------------------- #
    def supports(self, resource, type_name=None, id_value=None):
        if resource not in self.resources:
            return False
        type_ok = True
        id_ok = True
        if self.types and type_name:
            type_ok = type_name in self.types
        spec = self.resources.get(resource)
        if spec:
            if spec.get("types") and type_name:
                type_ok = type_ok and type_name in spec["types"]
            if spec.get("idPrefixes") and id_value:
                id_ok = any(str(id_value).startswith(p) for p in spec["idPrefixes"])
        elif self.id_prefixes and id_value:
            id_ok = any(str(id_value).startswith(p) for p in self.id_prefixes)
        return type_ok and id_ok

    def catalogs_for(self, type_name, search_only=False):
        out = []
        for catalog in self.catalogs:
            if catalog.get("type") != type_name:
                continue
            if not is_browsable(catalog):
                continue
            if search_only and "search" not in catalog.get("extraSupported", []):
                continue
            out.append(catalog)
        return out

    # -- requests ---------------------------------------------------------- #
    def _catalog_url(self, type_name, catalog_id, extra=None):
        url = "{0}/catalog/{1}/{2}.json".format(
            self.base, _quote(type_name), _quote(catalog_id)
        )
        parts = []
        for key, value in (extra or {}).items():
            if value is None or value == "":
                continue
            parts.append("{0}={1}".format(_quote(key), _quote(value)))
        if parts:
            url = "{0}/catalog/{1}/{2}/{3}.json".format(
                self.base, _quote(type_name), _quote(catalog_id), "&".join(parts)
            )
        return url

    def fetch_catalog(self, type_name, catalog_id, extra=None, ttl=180):
        url = self._catalog_url(type_name, catalog_id, extra)
        debug("Catalog request: {0}".format(url))
        data = get_json(url, timeout=25, ttl=ttl)
        metas = data.get("metas") if isinstance(data, dict) else None
        return metas or []

    def fetch_meta(self, type_name, id_value, ttl=900):
        url = "{0}/meta/{1}/{2}.json".format(
            self.base, _quote(type_name), _quote(id_value)
        )
        debug("Meta request: {0}".format(url))
        data = get_json(url, timeout=25, ttl=ttl)
        if isinstance(data, dict):
            return data.get("meta")
        return None

    def fetch_streams(self, type_name, id_value):
        url = "{0}/stream/{1}/{2}.json".format(
            self.base, _quote(type_name), _quote(id_value)
        )
        debug("Stream request: {0}".format(url))
        data = get_json(url, timeout=30, retries=1)
        streams = data.get("streams") if isinstance(data, dict) else None
        return streams or []


def build_addons(entries, enabled_only=True):
    """Turn stored entries into Addon objects."""
    out = []
    for entry in entries:
        if enabled_only and not entry.get("enabled", True):
            continue
        manifest = entry.get("manifest")
        if not manifest:
            continue
        out.append(Addon(entry.get("url"), manifest, entry.get("enabled", True)))
    return out


CINEMETA_GENRES = [
    "Action", "Adventure", "Animation", "Biography", "Comedy", "Crime",
    "Documentary", "Drama", "Family", "Fantasy", "History", "Horror",
    "Music", "Mystery", "Romance", "Sci-Fi", "Sport", "Thriller", "War",
    "Western",
]


def cinemeta_addon(url):
    """Construct the built-in metadata fallback addon (Cinemeta)."""
    catalogs = []
    for type_name, name in (("movie", "Popular movies"), ("series", "Popular series")):
        catalogs.append({
            "type": type_name,
            "id": "top",
            "name": name,
            "extra": [
                {"name": "genre", "options": CINEMETA_GENRES},
                {"name": "search"},
            ],
        })
    manifest = {
        "id": "org.stremio.cinemeta",
        "name": "Cinemeta",
        "version": "built-in",
        "types": ["movie", "series"],
        "resources": ["catalog", "meta"],
        "idPrefixes": ["tt"],
        "catalogs": catalogs,
    }
    return Addon(url, manifest, route="cinemeta")
