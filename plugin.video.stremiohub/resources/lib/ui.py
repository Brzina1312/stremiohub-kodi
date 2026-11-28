# -*- coding: utf-8 -*-
"""All Kodi menus and directory listings."""
from __future__ import absolute_import, division, print_function, unicode_literals

import sys
import time
from concurrent.futures import ThreadPoolExecutor

try:
    from urllib.parse import urlencode
except ImportError:  # pragma: no cover
    from urllib import urlencode

import xbmc
import xbmcgui
import xbmcplugin

import filters
import player
import store
import stremio
from utils import (
    ADDON_NAME,
    addon_icon,
    b64d,
    b64e,
    debug,
    error,
    first_line,
    flatten,
    get_bool,
    get_int,
    get_str,
    human_size,
    log,
    notify,
    open_settings,
    set_setting,
    strip_markdown,
    toggle_setting,
)

PAGE_SIZE = 50
ICON = addon_icon()


# --------------------------------------------------------------------------- #
# URL / directory helpers
# --------------------------------------------------------------------------- #
def _base():
    try:
        return sys.argv[0].split("?")[0]
    except Exception:
        return "plugin://plugin.video.stremiohub/"


def build_url(action, **kwargs):
    params = {"action": action}
    for key, value in kwargs.items():
        if value is None:
            continue
        params[key] = value
    return "{0}?{1}".format(_base(), urlencode(params))


def add_dir(handle, label, url, is_folder=True, art=None, info=None, props=None,
            label2=None, total=None):
    item = xbmcgui.ListItem(label=label, offscreen=True)
    if label2 and hasattr(item, "setLabel2"):
        item.setLabel2(label2)
    merged_art = {"icon": ICON, "thumb": ICON}
    if art:
        merged_art.update({k: v for k, v in art.items() if v})
    item.setArt(merged_art)
    if info:
        item.setInfo("video", info)
    for key, value in (props or {}).items():
        item.setProperty(key, str(value))
    xbmcplugin.addDirectoryItem(handle, url, item, isFolder=is_folder,
                                totalItems=total or 0)
    return item


def end_directory(handle, content=None, succeeded=True, cache_to_disc=False):
    if content:
        xbmcplugin.setContent(handle, content)
    xbmcplugin.endOfDirectory(handle, succeeded=succeeded, cacheToDisc=cache_to_disc)


# --------------------------------------------------------------------------- #
# Addon resolution
# --------------------------------------------------------------------------- #
def cinemeta_url():
    return get_str("cinemeta_url", "https://v3-cinemeta.strem.io").rstrip("/") + "/manifest.json"


def resolve_addon(url):
    if not url:
        return None
    if url == "cinemeta" or url == cinemeta_url():
        if get_bool("metadata_addon", True):
            return stremio.cinemeta_addon(cinemeta_url())
        return None
    for entry in store.get_addons():
        if entry.get("url") == url:
            manifest = entry.get("manifest")
            if manifest:
                return stremio.Addon(entry["url"], manifest, entry.get("enabled", True))
    return None


def all_addons(include_cinemeta=True):
    addons = stremio.build_addons(store.get_addons(enabled_only=True))
    if include_cinemeta and get_bool("metadata_addon", True):
        addons.append(stremio.cinemeta_addon(cinemeta_url()))
    return addons


def find_catalog(addon, type_name, catalog_id):
    for catalog in addon.catalogs:
        if catalog.get("type") == type_name and str(catalog.get("id")) == str(catalog_id):
            return catalog
    return None


# --------------------------------------------------------------------------- #
# Root menu
# --------------------------------------------------------------------------- #
def root(handle):
    entries = store.get_addons(enabled_only=True)
    if not entries:
        add_dir(
            handle,
            "[COLOR orange]No addons configured \u2013 add recommended[/COLOR]",
            build_url("add_recommended"),
        )
        add_dir(handle, "Add addon by URL", build_url("add_prompt"))
        end_directory(handle, "files")
        return

    add_dir(handle, "Search movies & series", build_url("search"), art={"icon": ICON})
    add_dir(
        handle,
        "Movies",
        build_url("catalogs", type="movie"),
        art={"icon": ICON, "thumb": "DefaultMovies.png"},
    )
    add_dir(
        handle,
        "Series",
        build_url("catalogs", type="series"),
        art={"icon": ICON, "thumb": "DefaultTVShows.png"},
    )
    add_dir(handle, "Manage addons [COLOR gray]({0})[/COLOR]".format(len(entries)),
            build_url("manage"))
    add_dir(handle, "Filters", build_url("filters"))
    add_dir(handle, "Addon settings", build_url("opensettings"), is_folder=False)
    add_dir(handle, "Refresh addons now", build_url("refresh_addons", force="1"),
            is_folder=False)
    end_directory(handle, "files")


# --------------------------------------------------------------------------- #
# Catalog menus
# --------------------------------------------------------------------------- #
def catalogs(handle, type_name):
    count = 0
    for addon in all_addons(include_cinemeta=True):
        route = getattr(addon, "route", addon.url)
        for catalog in addon.catalogs_for(type_name):
            label = "{0} \u2013 {1}".format(addon.name, catalog.get("name"))
            art = {"thumb": addon.logo} if addon.logo else None
            info = {"plot": "Catalog \"{0}\" from {1}".format(
                catalog.get("name"), addon.name), "title": label}
            add_dir(handle, label,
                    build_url("catalog", addon=route, type=type_name,
                              cid=catalog.get("id"), title=label),
                    art=art, info=info)
            count += 1
    if not count:
        add_dir(handle, "[COLOR orange]No {0} catalogs found in your addons[/COLOR]"
                .format(type_name), build_url("root"))
    end_directory(handle, "files")


def _genre_options(catalog):
    genres = catalog.get("genres") or []
    for extra in catalog.get("extra") or []:
        if isinstance(extra, dict) and extra.get("name") == "genre":
            genres = extra.get("options") or genres
    return genres


def catalog(handle, addon_url, type_name, cid, skip=0, genre=None, search=None,
            title=None):
    addon = resolve_addon(addon_url)
    if not addon:
        notify("Addon not available")
        end_directory(handle, "files", succeeded=False)
        return

    catalog_def = find_catalog(addon, type_name, cid)
    if catalog_def is None:
        catalog_def = {"id": cid, "type": type_name, "name": title or cid,
                       "extraSupported": [], "extraRequired": []}

    supported = catalog_def.get("extraSupported", [])
    required = catalog_def.get("extraRequired", [])
    genres = _genre_options(catalog_def)

    # If genre is required and none chosen, present a genre menu first.
    if "genre" in required and not genre and not search and genres:
        _genre_menu(handle, addon_url, type_name, cid, title or catalog_def.get("name"), genres)
        return

    if "genre" in supported and not search and skip == 0 and genres:
        add_dir(handle, "[COLOR deepskyblue]Browse by genre\u2026[/COLOR]",
                build_url("genres", addon=addon_url, type=type_name, cid=cid,
                          title=title or catalog_def.get("name")))

    extra = {}
    if search:
        extra["search"] = search
    if genre:
        extra["genre"] = genre
    if skip:
        extra["skip"] = skip

    try:
        metas = addon.fetch_catalog(type_name, cid, extra)
    except Exception as exc:
        error("Catalog fetch failed ({0}): {1}".format(addon.name, exc))
        notify("Failed to load catalog: {0}".format(exc),
               icon=xbmcgui.NOTIFICATION_WARNING)
        end_directory(handle, "files", succeeded=False)
        return

    label_prefix = ("Search: {0}".format(search) if search else (catalog_def.get("name") or ""))
    if genre:
        label_prefix = "{0} \u2013 {1}".format(label_prefix, genre)

    count = 0
    for meta in metas:
        if _add_meta_item(handle, meta, addon_url, type_name):
            count += 1

    if count == 0:
        add_dir(handle, "[COLOR orange]No results[/COLOR]", build_url("root"))

    if "skip" in supported and len(metas) >= PAGE_SIZE:
        add_dir(
            handle,
            "[COLOR deepskyblue]Next page \u25b6[/COLOR]",
            build_url("catalog", addon=addon_url, type=type_name, cid=cid,
                      skip=skip + PAGE_SIZE, title=title or label_prefix,
                      genre=genre),
        )

    xbmcplugin.setContent(handle, "movies" if type_name == "movie" else "tvshows")
    xbmcplugin.addSortMethod(handle, xbmcplugin.SORT_METHOD_UNSORTED)
    end_directory(handle, cache_to_disc=False)


def _genre_menu(handle, addon_url, type_name, cid, title, genres):
    for genre in genres:
        if not genre:
            continue
        add_dir(handle, genre,
                build_url("catalog", addon=addon_url, type=type_name, cid=cid,
                          genre=genre, title=title))
    end_directory(handle, "files")


def genres(handle, addon_url, type_name, cid, title):
    addon = resolve_addon(addon_url)
    catalog_def = find_catalog(addon, type_name, cid) if addon else None
    options = _genre_options(catalog_def) if catalog_def else []
    if not options:
        notify("This catalog does not support genres")
    _genre_menu(handle, addon_url, type_name, cid, title, options)


def _add_meta_item(handle, meta, addon_url, type_name):
    if not isinstance(meta, dict) or not meta.get("id"):
        return False
    meta_type = meta.get("type") or type_name
    name = meta.get("name") or meta.get("id")
    poster = meta.get("poster") or ""
    background = meta.get("background") or ""
    logo = meta.get("logo") or ""
    art = {"thumb": poster or ICON, "poster": poster or ICON,
           "fanart": background or ICON, "icon": ICON}
    if logo:
        art["clearlogo"] = logo

    info = {
        "title": name,
        "plot": strip_markdown(meta.get("description") or meta.get("plot") or ""),
        "mediatype": "movie" if meta_type == "movie" else "tvshow",
    }
    if meta.get("releaseInfo"):
        info["year"] = _year(meta.get("releaseInfo"))
        info["premiered"] = meta.get("releaseInfo")
    if meta.get("imdbRating"):
        try:
            info["rating"] = float(meta.get("imdbRating"))
        except Exception:
            pass
    if meta.get("genres"):
        info["genre"] = ", ".join(meta.get("genres"))
    if meta.get("runtime"):
        info["duration"] = meta.get("runtime")

    label2 = flatten(
        "  ".join(filter(None, [
            meta.get("releaseInfo") or "",
            meta.get("imdbRating") and "\u2605 " + str(meta.get("imdbRating")) or "",
        ]))
    )

    if meta_type == "series":
        url = build_url("seasons", addon=addon_url, type="series", id=meta.get("id"),
                        title=name, poster=poster, fanart=background)
    else:
        url = build_url("streams", addon=addon_url, type="movie", id=meta.get("id"),
                        title=name, poster=poster, fanart=background)

    add_dir(handle, name, url, is_folder=True, art=art, info=info, label2=label2)
    return True


def _year(text):
    import re

    match = re.search(r"(\d{4})", str(text or ""))
    return int(match.group(1)) if match else 0


# --------------------------------------------------------------------------- #
# Series: seasons & episodes
# --------------------------------------------------------------------------- #
def fetch_meta(type_name, id_value, preferred_url=None):
    """Return (meta, addon_url) using preferred addon, then Cinemeta, then others."""
    candidates = []
    preferred = resolve_addon(preferred_url) if preferred_url else None
    if preferred and preferred.supports("meta", type_name, id_value):
        candidates.append(preferred)
    if get_bool("metadata_addon", True) and str(id_value).startswith("tt"):
        candidates.append(stremio.cinemeta_addon(cinemeta_url()))
    for addon in stremio.build_addons(store.get_addons(enabled_only=True)):
        if addon.supports("meta", type_name, id_value):
            candidates.append(addon)

    seen = set()
    for addon in candidates:
        if addon.url in seen:
            continue
        seen.add(addon.url)
        try:
            meta = addon.fetch_meta(type_name, id_value)
        except Exception as exc:
            debug("Meta fetch failed on {0}: {1}".format(addon.name, exc))
            continue
        if meta:
            return meta, addon.url
    return None, None


def seasons(handle, addon_url, id_value, title=None, poster=None, fanart=None):
    meta, used = fetch_meta("series", id_value, addon_url)
    if not meta:
        notify("Could not load series metadata", icon=xbmcgui.NOTIFICATION_WARNING)
        _manual_episode(handle, addon_url, id_value, title)
        return

    title = title or meta.get("name") or id_value
    poster = poster or meta.get("poster") or ICON
    fanart = fanart or meta.get("background") or ICON
    videos = meta.get("videos") or []

    if not videos:
        _manual_episode(handle, addon_url, id_value, title)
        return

    seasons_map = {}
    for video in videos:
        try:
            season_num = int(video.get("season"))
        except Exception:
            season_num = 0
        seasons_map.setdefault(season_num, []).append(video)

    for season_num in sorted(seasons_map):
        episodes = seasons_map[season_num]
        label = "Season {0}".format(season_num) if season_num > 0 else "Specials"
        art = {"thumb": episodes[0].get("thumbnail") or poster, "poster": poster,
               "fanart": fanart}
        info = {"title": "{0} {1}".format(title, label),
                "plot": meta.get("description") or "",
                "mediatype": "season",
                "season": season_num}
        add_dir(
            handle, label,
            build_url("episodes", addon=addon_url, id=id_value, season=season_num,
                      title=title, poster=poster, fanart=fanart, meta_addon=used),
            art=art, info=info,
        )
    xbmcplugin.setContent(handle, "seasons")
    end_directory(handle, cache_to_disc=False)


def episodes(handle, addon_url, id_value, season, title=None, poster=None,
             fanart=None, meta_addon=None):
    meta, used = fetch_meta("series", id_value, meta_addon or addon_url)
    title = title or (meta or {}).get("name") or id_value
    poster = poster or (meta or {}).get("poster") or ICON
    fanart = fanart or (meta or {}).get("background") or ICON
    videos = (meta or {}).get("videos") or []
    season = int(season)

    picked = [v for v in videos if _safe_eq(v.get("season"), season)]
    picked.sort(key=lambda v: _safe_num(v.get("episode")))

    if not picked:
        _manual_episode(handle, addon_url, id_value, title, season=season)
        return

    for video in picked:
        ep_num = video.get("episode")
        ep_title = video.get("title") or video.get("name") or "Episode {0}".format(ep_num)
        label = "{0:02d}. {1}".format(int(ep_num) if _is_num(ep_num) else 0, ep_title)
        art = {"thumb": video.get("thumbnail") or poster, "poster": poster,
               "fanart": fanart}
        info = {
            "title": ep_title,
            "plot": strip_markdown(video.get("overview") or video.get("description") or
                                   (meta or {}).get("description") or ""),
            "mediatype": "episode",
            "season": season,
            "episode": _safe_num(ep_num),
            "tvshowtitle": title,
        }
        if video.get("released"):
            info["aired"] = video.get("released")
        add_dir(
            handle, label,
            build_url("streams", addon=addon_url, type="series", id=video.get("id"),
                      title="{0} S{1:02d}E{2:02d}".format(
                          title, season, _safe_num(ep_num)),
                      poster=poster, fanart=fanart),
            art=art, info=info,
        )
    xbmcplugin.setContent(handle, "episodes")
    xbmcplugin.addSortMethod(handle, xbmcplugin.SORT_METHOD_EPISODE)
    end_directory(handle, cache_to_disc=False)


def _manual_episode(handle, addon_url, id_value, title, season=None):
    """Fallback when no metadata is available: build ids from user input."""
    add_dir(handle, "[COLOR orange]No episode data \u2013 enter season/episode[/COLOR]",
            build_url("manual_episode", addon=addon_url, id=id_value, title=title))
    end_directory(handle, "files")


def manual_episode(addon_url, id_value, title=None):
    dialog = xbmcgui.Dialog()
    season = dialog.numeric(0, "Season number", "1")
    if season in (None, ""):
        return None
    episode = dialog.numeric(0, "Episode number", "1")
    if episode in (None, ""):
        return None
    # Standard Stremio series id convention.
    base = id_value
    for sep in (":",):
        if sep in base:
            base = base.split(sep)[0]
    ep_id = "{0}:{1}:{2}".format(base, int(season), int(episode))
    return build_url("streams", addon=addon_url, type="series", id=ep_id,
                     title="{0} S{1:02d}E{2:02d}".format(
                         title or base, int(season), int(episode)))


def _safe_num(value):
    try:
        return int(value)
    except Exception:
        return 0


def _is_num(value):
    try:
        int(value)
        return True
    except Exception:
        return False


def _safe_eq(value, target):
    try:
        return int(value) == int(target)
    except Exception:
        return False


# --------------------------------------------------------------------------- #
# Streams
# --------------------------------------------------------------------------- #
def _stream_worker(addon, type_name, id_value):
    if not addon.supports("stream", type_name, id_value):
        return []
    try:
        raw = addon.fetch_streams(type_name, id_value)
    except Exception as exc:
        debug("Stream fetch failed on {0}: {1}".format(addon.name, exc))
        return []
    out = []
    for stream in raw:
        if not isinstance(stream, dict):
            continue
        item = dict(stream)
        item["_addon"] = addon.name
        item["_addon_url"] = addon.url
        out.append(item)
    return out


def streams(handle, addon_url, type_name, id_value, title=None, poster=None,
            fanart=None):
    addons = [a for a in all_addons(include_cinemeta=False)]
    if not addons:
        notify("No addons configured")
        end_directory(handle, "files", succeeded=False)
        return

    results = []
    workers = [a for a in addons if a.supports("stream", type_name, id_value)]
    if not workers:
        notify("No addon can provide streams for this item",
               icon=xbmcgui.NOTIFICATION_WARNING)
        end_directory(handle, "files", succeeded=False)
        return

    with ThreadPoolExecutor(max_workers=min(8, len(workers))) as executor:
        for part in executor.map(lambda a: _stream_worker(a, type_name, id_value), workers):
            results.extend(part)

    items = []
    for stream in results:
        tags = filters.parse_tags(stream)
        stream["_tags"] = {
            "resolution": tags["resolution"],
            "height": tags["height"],
            "codec": tags["codec"],
            "hdr": tags["hdr"],
            "cached": tags["cached"],
            "size": tags["size"],
            "seeders": tags["seeders"],
            "score": tags["score"],
        }
        items.append((stream, tags))

    total_before = len(items)
    items = filters.process(items)
    debug("Streams: {0} raw, {1} after filters".format(total_before, len(items)))

    if not items:
        if total_before:
            notify("All {0} links were filtered out \u2013 check Filters".format(total_before),
                   icon=xbmcgui.NOTIFICATION_WARNING)
        else:
            notify("No streams found for this item")
        end_directory(handle, "files")
        return

    playable = [stream for stream, _ in items]
    sid = player.store_streams(playable)

    sort_label = "sorted by {0}{1}".format(
        filters.SORT_LABELS[filters.sort_index()].lower(),
        " desc" if get_bool("sort_desc", True) else " asc",
    )
    header = "{0}  \u2013  {1} link(s)".format(title or "Streams", len(playable))
    add_dir(handle, "[COLOR deepskyblue]{0}[/COLOR]".format(header),
            build_url("filters"), is_folder=True,
            info={"title": header, "plot": "Showing {0} of {1} links ({2})".format(
                len(playable), total_before, sort_label)})

    for index, (stream, tags) in enumerate(items):
        _add_stream_item(handle, stream, tags, sid, index, poster, fanart)

    xbmcplugin.setContent(handle, "files")
    xbmcplugin.addSortMethod(handle, xbmcplugin.SORT_METHOD_UNSORTED)
    end_directory(handle, cache_to_disc=False)


def _add_stream_item(handle, stream, tags, sid, index, poster, fanart):
    addon_name = stream.get("_addon") or ""
    name = flatten(strip_markdown(stream.get("name") or addon_name or "Stream"))
    detail = strip_markdown(
        stream.get("title") or stream.get("description") or ""
    ).strip()

    prefix = ""
    if get_bool("show_addon_name", True) and addon_name and addon_name.lower() not in name.lower():
        prefix = "[COLOR gray][{0}][/COLOR] ".format(addon_name)

    label = prefix + name
    label2 = first_line(flatten(detail), 160) if detail else tags_display(tags)

    art = {"thumb": poster or ICON, "poster": poster or ICON,
           "fanart": fanart or ICON}
    plot = detail or name
    plot = "{0}\n\n[COLOR gray]Source: {1}[/COLOR]".format(plot, addon_name)
    plot += "\n[COLOR gray]{0}[/COLOR]".format(tags_display(tags))

    info = {
        "title": name,
        "plot": plot,
        "mediatype": "video",
        "size": tags["size"],
    }

    props = {
        "IsPlayable": "true",
        "quality": tags["resolution"] or "",
        "codec": tags["codec"] or "",
        "hdr": ",".join(tags["hdr"]),
        "cached": "yes" if tags["cached"] else "",
        "seeders": tags["seeders"],
        "size": human_size(tags["size"]),
        "source_addon": addon_name,
        "filename": (stream.get("behaviorHints") or {}).get("filename") or "",
    }

    item = xbmcgui.ListItem(label=label, offscreen=True)
    if label2 and hasattr(item, "setLabel2"):
        item.setLabel2(label2)
    item.setArt({k: v for k, v in art.items() if v})
    item.setInfo("video", info)
    if tags["height"]:
        item.addStreamInfo("video", {
            "codec": tags["codec"] or "",
            "width": int(tags["height"] * 16 / 9),
            "height": tags["height"],
        })
    for key, value in props.items():
        item.setProperty(key, str(value))
    item.setProperty("IsPlayable", "true")

    url = build_url("play", sid=sid, index=index)
    xbmcplugin.addDirectoryItem(handle, url, item, isFolder=False)


def tags_display(tags):
    parts = []
    if tags["resolution"]:
        parts.append(tags["resolution"])
    if tags["codec"]:
        parts.append(tags["codec"])
    if tags["hdr"]:
        parts.append("/".join(tags["hdr"]))
    if tags["size"]:
        parts.append(human_size(tags["size"]))
    if tags["seeders"]:
        parts.append("{0} seed".format(tags["seeders"]))
    if tags["cached"]:
        parts.append("[COLOR lime]cached[/COLOR]")
    if tags["cam"]:
        parts.append("[COLOR red]CAM/TS[/COLOR]")
    return "  ".join(parts)


# --------------------------------------------------------------------------- #
# Search
# --------------------------------------------------------------------------- #
def search(handle, query=None):
    if not query:
        keyboard = xbmc.Keyboard("", "Search movies & series")
        keyboard.doModal()
        if not keyboard.isConfirmed():
            end_directory(handle, "files", succeeded=False)
            return
        query = keyboard.getText().strip()
    if not query:
        end_directory(handle, "files", succeeded=False)
        return

    tasks = []
    addons = [a for a in all_addons(include_cinemeta=True)]
    for addon in addons:
        for type_name in ("movie", "series"):
            for catalog in addon.catalogs_for(type_name, search_only=True):
                tasks.append((addon, type_name, catalog.get("id")))

    if not tasks:
        notify("No addon supports search")
        end_directory(handle, "files", succeeded=False)
        return

    def run(task):
        addon, type_name, cid = task
        try:
            metas = addon.fetch_catalog(type_name, cid, {"search": query})
        except Exception as exc:
            debug("Search failed on {0}/{1}: {2}".format(addon.name, cid, exc))
            return []
        return [(meta, addon.url, type_name) for meta in metas]

    results = []
    with ThreadPoolExecutor(max_workers=8) as executor:
        for part in executor.map(run, tasks):
            results.extend(part)

    seen = set()
    count = 0
    for meta, addon_url, type_name in results:
        if not isinstance(meta, dict) or not meta.get("id"):
            continue
        key = (meta.get("id"), type_name)
        if key in seen:
            continue
        seen.add(key)
        if _add_meta_item(handle, meta, addon_url, type_name):
            count += 1

    if not count:
        add_dir(handle, "[COLOR orange]No results for \"{0}\"[/COLOR]".format(query),
                build_url("root"))
    xbmcplugin.setContent(handle, "files")
    end_directory(handle, cache_to_disc=False)


def open_search(handle, query):
    # Direct query route (used when a query is supplied by other addons).
    search(handle, query=query)


# --------------------------------------------------------------------------- #
# Manage addons
# --------------------------------------------------------------------------- #
def manage(handle):
    add_dir(handle, "[COLOR deepskyblue]+ Add recommended addons[/COLOR]",
            build_url("add_recommended"))
    add_dir(handle, "[COLOR deepskyblue]+ Add addon by URL\u2026[/COLOR]",
            build_url("add_prompt"))
    add_dir(handle, "Refresh all now", build_url("refresh_addons", force="1"),
            is_folder=False)

    entries = store.get_addons()
    if entries:
        add_dir(handle, "[COLOR gray]Configured addons[/COLOR]", build_url("root"))
    for entry in entries:
        name = entry.get("name") or entry.get("url")
        version = entry.get("version") or "?"
        enabled = entry.get("enabled", True)
        mark = "[COLOR lime]\u2714[/COLOR]" if enabled else "[COLOR gray]\u2716[/COLOR]"
        err = entry.get("error")
        label = "{0} {1} [COLOR gray]v{2}[/COLOR]".format(mark, name, version)
        if err:
            label += " [COLOR red](error)[/COLOR]"
        info = {"title": name,
                "plot": "{0}\n\n{1}".format(entry.get("url"), err or "OK")}
        add_dir(handle, label, build_url("manage_addon", addon=entry.get("url")),
                info=info)
    end_directory(handle, "files")


def manage_addon(handle, addon_url):
    entry = None
    for item in store.get_addons():
        if item.get("url") == addon_url:
            entry = item
            break
    if not entry:
        notify("Addon not found")
        end_directory(handle, "files", succeeded=False)
        return

    enabled = entry.get("enabled", True)
    name = entry.get("name") or addon_url
    add_dir(handle, "Disable" if enabled else "Enable",
            build_url("toggle_addon", addon=addon_url), is_folder=False)
    add_dir(handle, "Move up", build_url("move_addon", addon=addon_url, delta="-1"),
            is_folder=False)
    add_dir(handle, "Move down", build_url("move_addon", addon=addon_url, delta="1"),
            is_folder=False)
    add_dir(handle, "Refresh this addon", build_url("refresh_one", addon=addon_url),
            is_folder=False)
    add_dir(handle, "Remove \u2013 [COLOR red]{0}[/COLOR]".format(name),
            build_url("remove_addon", addon=addon_url), is_folder=False,
            info={"title": "Remove", "plot": addon_url})
    end_directory(handle, "files")


def add_recommended(handle):
    missing = store.recommended_missing()
    if not missing:
        notify("All recommended addons are already added")
    for item in missing:
        add_dir(handle, "{0} \u2013 [COLOR gray]{1}[/COLOR]".format(item["name"], item["note"]),
                build_url("add_url", url=item["url"]), is_folder=False)
    end_directory(handle, "files")


def add_prompt():
    keyboard = xbmc.Keyboard("", "Enter Stremio manifest URL")
    keyboard.doModal()
    if not keyboard.isConfirmed():
        return
    add_url(keyboard.getText().strip(), notify_result=True)
    xbmc.executebuiltin("Container.Refresh")


def add_url(url, notify_result=False):
    if not url:
        return False
    entry, err = store.add_addon(url)
    if err:
        notify("Failed: {0}".format(err), icon=xbmcgui.NOTIFICATION_ERROR)
        return False
    if notify_result:
        notify("Added: {0}".format(entry.get("name") or url))
    return True


# --------------------------------------------------------------------------- #
# Quick filters
# --------------------------------------------------------------------------- #
def _check(label, key, default=False):
    mark = "[COLOR lime]\u2714[/COLOR]" if get_bool(key, default) else "[COLOR gray]\u2716[/COLOR]"
    return "{0} {1}".format(mark, label)


def filters_menu(handle):
    add_dir(handle, _check("Filters enabled", "filter_enabled", True),
            build_url("filter_toggle", key="filter_enabled", default="1"), is_folder=False)
    add_dir(handle, _check("Exclude Dolby Vision", "exclude_dv"), 
            build_url("filter_toggle", key="exclude_dv"), is_folder=False)
    add_dir(handle, _check("Require HDR", "require_hdr"),
            build_url("filter_toggle", key="require_hdr"), is_folder=False)
    add_dir(handle, _check("Exclude CAM/TS", "exclude_cam", True),
            build_url("filter_toggle", key="exclude_cam", default="1"), is_folder=False)
    add_dir(handle, _check("Cached / instant only", "only_cached"),
            build_url("filter_toggle", key="only_cached"), is_folder=False)
    add_dir(handle, _check("Hide non-cached torrents", "hide_torrents"),
            build_url("filter_toggle", key="hide_torrents"), is_folder=False)
    add_dir(handle, _check("Allow H.264", "allow_h264", True),
            build_url("filter_toggle", key="allow_h264", default="1"), is_folder=False)
    add_dir(handle, _check("Allow H.265 / HEVC", "allow_h265", True),
            build_url("filter_toggle", key="allow_h265", default="1"), is_folder=False)
    add_dir(handle, _check("Allow AV1", "allow_av1", True),
            build_url("filter_toggle", key="allow_av1", default="1"), is_folder=False)
    add_dir(handle, _check("Allow other codecs", "allow_other_codec", True),
            build_url("filter_toggle", key="allow_other_codec", default="1"), is_folder=False)

    max_labels = filters.MAX_LABELS
    min_labels = filters.MIN_LABELS
    sort_labels = filters.SORT_LABELS
    add_dir(handle, "Max quality: [COLOR deepskyblue]{0}[/COLOR]".format(
        max_labels[filters.max_quality_index()]),
        build_url("filter_select", key="max_quality", labels="|".join(max_labels)),
        is_folder=False)
    add_dir(handle, "Min quality: [COLOR deepskyblue]{0}[/COLOR]".format(
        min_labels[filters.min_quality_index()]),
        build_url("filter_select", key="min_quality", labels="|".join(min_labels)),
        is_folder=False)
    add_dir(handle, "Sort by: [COLOR deepskyblue]{0}[/COLOR]".format(
        sort_labels[filters.sort_index()]),
        build_url("filter_select", key="sort_by", labels="|".join(sort_labels)),
        is_folder=False)
    add_dir(handle, _check("Sort descending", "sort_desc", True),
            build_url("filter_toggle", key="sort_desc", default="1"), is_folder=False)
    add_dir(handle, "Min seeders: [COLOR deepskyblue]{0}[/COLOR]".format(
        get_int("min_seeders", 0)),
        build_url("filter_number", key="min_seeders", prompt="Minimum seeders"),
        is_folder=False)
    add_dir(handle, "Max links to show: [COLOR deepskyblue]{0}[/COLOR]".format(
        get_int("max_display", 50)),
        build_url("filter_number", key="max_display", prompt="Maximum links to show"),
        is_folder=False)
    add_dir(handle, "Exclude keywords: [COLOR gray]{0}[/COLOR]".format(
        get_str("exclude_keywords", "") or "(none)"),
        build_url("filter_text", key="exclude_keywords", prompt="Exclude keywords (comma separated)"),
        is_folder=False)
    add_dir(handle, "Require keywords: [COLOR gray]{0}[/COLOR]".format(
        get_str("require_keywords", "") or "(none)"),
        build_url("filter_text", key="require_keywords", prompt="Require keywords (comma separated)"),
        is_folder=False)
    add_dir(handle, "Subtitles / other settings\u2026", build_url("opensettings"),
            is_folder=False)
    end_directory(handle, "files")


def filter_toggle(key, default=False):
    toggle_setting(key, get_bool(key, default))


def filter_select(key, labels):
    options = labels.split("|")
    if key == "max_quality":
        preselect = filters.max_quality_index()
    elif key == "min_quality":
        preselect = filters.min_quality_index()
    elif key == "sort_by":
        preselect = filters.sort_index()
    else:
        preselect = 0
    if preselect < 0 or preselect >= len(options):
        preselect = 0
    index = xbmcgui.Dialog().select("Select", options, preselect=preselect)
    if index >= 0:
        set_setting(key, options[index])


def filter_number(key, prompt):
    current = get_int(key, 0)
    value = xbmcgui.Dialog().numeric(0, prompt, str(current))
    if value in (None, ""):
        return
    set_setting(key, value)


def filter_text(key, prompt):
    current = get_str(key, "")
    keyboard = xbmc.Keyboard(current, prompt)
    keyboard.doModal()
    if keyboard.isConfirmed():
        set_setting(key, keyboard.getText())
