# -*- coding: utf-8 -*-
"""Plugin entry point / router for Stremio Hub."""
from __future__ import absolute_import, division, print_function, unicode_literals

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "resources", "lib"))

try:
    from urllib.parse import parse_qsl
except ImportError:  # pragma: no cover
    from urlparse import parse_qsl

import xbmcgui
import xbmcplugin

import store
import ui
from utils import debug, error, notify, open_settings


def _get_params():
    params = {}
    if len(sys.argv) < 3:
        return params
    raw = sys.argv[2]
    if raw.startswith("?"):
        raw = raw[1:]
    for key, value in parse_qsl(raw, keep_blank_values=True):
        params[key] = value
    return params


def _handle():
    try:
        return int(sys.argv[1])
    except Exception:
        return -1


def run():
    params = _get_params()
    action = params.get("action", "root")
    handle = _handle()
    debug("Route: {0} {1}".format(action, params))

    if action == "root":
        ui.root(handle)

    elif action == "catalogs":
        ui.catalogs(handle, params.get("type", "movie"))

    elif action == "catalog":
        ui.catalog(
            handle,
            params.get("addon"),
            params.get("type", "movie"),
            params.get("cid"),
            skip=ui_int(params.get("skip"), 0),
            genre=params.get("genre"),
            search=params.get("search"),
            title=params.get("title"),
        )

    elif action == "genres":
        ui.genres(handle, params.get("addon"), params.get("type", "movie"),
                  params.get("cid"), params.get("title"))

    elif action == "seasons":
        ui.seasons(handle, params.get("addon"), params.get("id"),
                   params.get("title"), params.get("poster"), params.get("fanart"))

    elif action == "episodes":
        ui.episodes(handle, params.get("addon"), params.get("id"),
                    params.get("season", 1), params.get("title"),
                    params.get("poster"), params.get("fanart"),
                    params.get("meta_addon"))

    elif action == "manual_episode":
        url = ui.manual_episode(params.get("addon"), params.get("id"), params.get("title"))
        xbmcplugin.endOfDirectory(handle, succeeded=False)
        if url:
            _redirect(handle, url)

    elif action == "streams":
        ui.streams(handle, params.get("addon"), params.get("type", "movie"),
                   params.get("id"), params.get("title"), params.get("poster"),
                   params.get("fanart"))

    elif action == "play":
        import player

        player.play(handle, params.get("sid"), params.get("index", 0))

    elif action == "search":
        ui.search(handle, params.get("query"))

    elif action == "manage":
        ui.manage(handle)

    elif action == "manage_addon":
        ui.manage_addon(handle, params.get("addon"))

    elif action == "toggle_addon":
        addon_url = params.get("addon")
        enabled = _entry_enabled(addon_url)
        store.set_enabled(addon_url, not enabled)
        _refresh_container()

    elif action == "move_addon":
        store.move_addon(params.get("addon"), ui_int(params.get("delta"), 0))
        _refresh_container()

    elif action == "refresh_one":
        _refresh_one(params.get("addon"))

    elif action == "remove_addon":
        addon_url = params.get("addon")
        if xbmcgui.Dialog().yesno("Remove addon", "Remove this addon?\n\n" + str(addon_url)):
            store.remove_addon(addon_url)
            notify("Addon removed")
        _refresh_container()

    elif action == "add_recommended":
        ui.add_recommended(handle)

    elif action == "add_prompt":
        ui.add_prompt()

    elif action == "add_url":
        ui.add_url(params.get("url"), notify_result=True)
        _refresh_container()

    elif action == "filters":
        ui.filters_menu(handle)

    elif action == "filter_toggle":
        ui.filter_toggle(params.get("key"), params.get("default") == "1")
        _refresh_container()

    elif action == "filter_select":
        ui.filter_select(params.get("key"), params.get("labels", ""))
        _refresh_container()

    elif action == "filter_number":
        ui.filter_number(params.get("key"), params.get("prompt", "Value"))
        _refresh_container()

    elif action == "filter_text":
        ui.filter_text(params.get("key"), params.get("prompt", "Value"))
        _refresh_container()

    elif action == "refresh_addons":
        force = params.get("force") == "1"
        summary = store.refresh_all(notify_result=True)
        if force:
            from utils import clear_memory_cache

            clear_memory_cache()
            _refresh_container()

    elif action == "opensettings":
        open_settings()

    elif action == "test_debrid":
        import debrid

        ok, message = debrid.test_token()
        xbmcgui.Dialog().ok(
            "Real-Debrid",
            ("\u2714 " if ok else "\u2716 ") + message,
        )

    else:
        error("Unknown action: {0}".format(action))
        ui.root(handle)


def ui_int(value, default=0):
    try:
        return int(value)
    except Exception:
        return default


def _entry_enabled(addon_url):
    for entry in store.get_addons():
        if entry.get("url") == addon_url:
            return entry.get("enabled", True)
    return True


def _refresh_one(addon_url):
    entry, err = store.add_addon(addon_url)
    if err:
        notify("Refresh failed: {0}".format(err), icon=xbmcgui.NOTIFICATION_ERROR)
    else:
        notify("Refreshed {0}".format(entry.get("name") or addon_url))


def _refresh_container():
    import xbmc

    xbmc.executebuiltin("Container.Refresh")


def _redirect(handle, url):
    import xbmc

    xbmc.executebuiltin("Container.Update({0})".format(url))


if __name__ == "__main__":
    run()
