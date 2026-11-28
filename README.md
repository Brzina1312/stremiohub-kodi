# Stremio Hub for Kodi

Kodi 19+ video add-on that aggregates multiple Stremio add-on manifests into one
browsable library: catalogs, search, unified stream lists with quality/codec/HDR
filters, and playback (HLS/DASH via Inputstream Adaptive).

This repository also hosts a small **Kodi add-on repository** (GitHub Pages) so
the add-on can be installed and updated from a link.

## Install in Kodi

### Option A - via the repository (recommended, auto-updates)

1. Download the repository zip from
   <https://brzina1312.github.io/stremiohub-kodi/repository.stremiohub-1.0.0.zip>
   (or open <https://brzina1312.github.io/stremiohub-kodi/>).
2. In Kodi: **Add-ons -> Install from zip file** -> pick the downloaded zip.
   If asked, enable **Settings -> System -> Add-ons -> Unknown sources**.
3. **Restart Kodi once.** Kodi only refreshes repository contents on start-up,
   so a freshly installed repository can still say "could not connect to
   repository" until the next start.
4. **Add-ons -> Install from repository -> Stremio Hub Repository ->
   Video add-ons -> Stremio Hub -> Install**.

After this, Kodi keeps the add-on updated from this repository.

### Option B - via a file source (no manual download; good for LibreELEC/TV)

1. **Settings -> File manager -> Add source** and enter
   `https://brzina1312.github.io/stremiohub-kodi/`.
2. **Add-ons -> Install from zip file ->** that source -> choose
   `repository.stremiohub-1.0.0.zip` (the *repository*, not the add-on zip).
3. **Restart Kodi** (see note above), then use **Install from repository**.

### If the repository still says "could not connect to repository"

- **Add-ons -> My add-ons -> All -> Stremio Hub Repository** -> context menu
  (press `C` / long-press) -> **Check for updates**, or Disable then Enable it.
- Make sure the device date & time are correct (a wrong clock makes HTTPS fail).
- Confirm the device can reach <https://brzina1312.github.io/stremiohub-kodi/addons.xml>
  in a browser.
- As a fallback that skips the repository entirely, install the add-on zip
  directly: download
  <https://brzina1312.github.io/stremiohub-kodi/plugin.video.stremiohub-1.0.0.zip>
  and use **Install from zip file** on it. (You then update it manually.)

## Build

```bat
python build_zip.py
python build_repo.py https://brzina1312.github.io/stremiohub-kodi
```

- `build_zip.py` produces `plugin.video.stremiohub.zip` (single add-on zip).
- `build_repo.py` produces the publishable `docs/` folder (`addons.xml`,
  `addons.xml.md5`, the add-on zip and the repository add-on zip).

## Updating the add-on

1. Bump `<addon version="...">` in `plugin.video.stremiohub/addon.xml`
   (and `REPO_VERSION` in `build_repo.py` if the repository add-on changes).
2. Run `python build_repo.py https://brzina1312.github.io/stremiohub-kodi`.
3. Commit and push. Kodi picks up the new version from `addons.xml`.

## Layout

```
plugin.video.stremiohub/   the video add-on (Python 3, Kodi 19+)
repository.stremiohub/     the Kodi repository add-on (generated)
docs/                      published GitHub Pages site (generated)
build_zip.py               builds the installable add-on zip
build_repo.py              builds the repository + docs/ site
```

## Disclaimer

This add-on does not host or provide any content. It only connects to
third-party Stremio add-ons that you configure yourself.