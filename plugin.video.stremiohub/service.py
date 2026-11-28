# -*- coding: utf-8 -*-
"""Background service: refresh Stremio addon manifests on startup and periodically."""
from __future__ import absolute_import, division, print_function, unicode_literals

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "resources", "lib"))

import xbmc

import store
from utils import clear_memory_cache, debug, error, get_bool, get_int, notify


def refresh(notify_result=False):
    try:
        summary = store.refresh_all(notify_result=notify_result)
        clear_memory_cache()
        debug("Manifest refresh complete: {0}".format(summary))
        return summary
    except Exception as exc:  # noqa: BLE001
        error("Manifest refresh crashed: {0}".format(exc))
        return None


class StremioHubService(xbmc.Monitor):
    def __init__(self):
        super(StremioHubService, self).__init__()

    def onSettingsChanged(self):
        debug("Settings changed; manifests will refresh on next cycle")

    def run(self):
        # Always refresh when Kodi starts so the addon list stays fresh.
        if get_bool("refresh_on_start", True):
            refresh(notify_result=False)

        while not self.abortRequested():
            hours = get_int("refresh_interval_hours", 12)
            seconds = max(hours, 1) * 3600 if hours > 0 else 12 * 3600
            if self.waitForAbort(seconds):
                break
            refresh(notify_result=False)

        debug("Service stopping")


if __name__ == "__main__":
    StremioHubService().run()
