# AGENTS.md

Briefing for coding agents working in this repository. Humans: [CONTRIBUTING.md](CONTRIBUTING.md) covers the
same ground at a friendlier pace.

## What this is

offgrid-atlas serves a map of the whole United States from local files, with search, directions and tile
export, and no network at run time. It is glue around Planetiler, MapLibre GL JS, PMTiles, SQLite FTS5 and
GraphHopper. There is no package manifest and no build step: the code is bash, Python and one HTML file. The
tests in `tests/` use `unittest` from the standard library.

## Do not destroy the data

A checkout may hold, or link to, about 30 GB of built data that takes hours and 40 GB of RAM to rebuild:
`us.pmtiles`, `search/places.sqlite`, `routing/graph-us/`, `us-latest.osm.pbf`, and perhaps `terrain.pmtiles`
and `terrain-z12.pmtiles` (4.7 and 14.3 GB downloads). These are ignored by git, so
`git status` will not show that you damaged them, and they are often symlinks to files elsewhere on disk.

- **Never run these in a checkout that has real data, unless the user asked for a rebuild:**
  `scripts/build-tiles.sh` (overwrites `us.pmtiles` with `--force`, through a symlink too),
  `scripts/build-search.sh` (deletes and rebuilds `search/places.sqlite`),
  `scripts/graphhopper.sh import` (writes `routing/graph-us/`), `./bootstrap.sh pbf` (12 GB download),
  `scripts/build-terrain.py` without `--out` (a 4.7 GB download that replaces `terrain.pmtiles`, or with
  `--detail` a 14.3 GB one that replaces `terrain-z12.pmtiles`; `--dry-run` and a small `--bbox` with `--out`
  in a scratch directory are safe).
- To exercise them, make a second clone in a scratch directory and build the Washington, DC test atlas there
  ([recipe](CONTRIBUTING.md#a-test-atlas-in-a-minute); about a minute).
- Never `git add -A` without reading `git status` first, and never use `git clean -x` here: it deletes the
  ignored data. Never commit map data, extracts, `tools/`, `data/` or `style/fonts/`.
- Serving is safe: `scripts/view.sh` and `scripts/graphhopper.sh serve` do not modify the data.

## Map of the code

| Path | Role |
| --- | --- |
| `viewer/index.html` | The whole front end: MapLibre map, search box, directions panel, Terrain toggle. Inline CSS and JS, no build. `viewer/vendor/` holds pinned MapLibre 4.7.1, PMTiles 3.2.1 and maplibre-contour 0.2.0 |
| `scripts/range_server.py` | The viewer's server: static files with HTTP Range (PMTiles needs it), `/search`, `/route` (proxy to GraphHopper), `/terrain/{z}/{x}/{y}`, `/status`. Standard library only |
| `api/server.py` | The map API for other programs, a second server with its own container: tiles, styles, fonts, heights, one key per app. `api/openapi.json` is its contract, `docs/api.md` its manual |
| `api/heights.py`, `api/keys.py` | Ground heights from the terrain tiles (the one use of Pillow); the key list and the command that edits it (standard library, runs on the host) |
| `style/api-light.json`, `style/api-dark.json` | The API's two map styles, adapted from Positron and Dark Matter. The server fills in `sources` and `glyphs` |
| `scripts/pmtileslib.py` | PMTiles v3 reader and writer, standard library only. Both servers read with it; `build-terrain.py` writes with it |
| `scripts/build-terrain.py` | Copies a region's elevation tiles out of Mapterhorn's planet archive by HTTP range into `terrain.pmtiles` (zoom 0-11) or, with `--detail`, `terrain-z12.pmtiles` (zoom 12 alone). Standard library only |
| `scripts/searchlib.py` | Query normalization and ranking over `places.sqlite` (tables `feat`, `fts`, `meta`) |
| `scripts/build-search.sh`, `build-search.py` | Build `places.sqlite` from the PBF with osmium, pyosmium and shapely |
| `scripts/build-tiles.sh` | Planetiler: PBF to `us.pmtiles` |
| `scripts/graphhopper.sh`, `routing/config.yml` | GraphHopper 11.1 import and serve, profiles `car` and `foot` |
| `scripts/serve.sh`, `tileserver-config.json`, `scripts/export-raster.py` | Raster tile rendering and export |
| `scripts/make-torrent.py`, `torrents/` | Packaging of the prebuilt data |
| `style/` | OSM Bright style. `osm-bright-viewer.json` is the browser's copy, `osm-bright-tileserver.json` is tileserver-gl's |
| `Dockerfile`, `routing/Dockerfile`, `routing/entrypoint.sh`, `api/Dockerfile`, `compose.yaml` | The three images and how they run together; the API only with `--profile api` |
| `tests/` | Unit tests, standard library only. They start the real server on a spare port against temporary folders, and feed the scripts from local stand-ins: no map data, no network |
| `.github/workflows/tests.yml` | CI: the unit tests on Linux and macOS with the newest Python, and on macOS with 3.9 |
| `.github/workflows/container.yml` | CI: builds the images, tests them end to end with compose, and runs `tests/test_api.py` inside the API image |
| `bootstrap.sh` | Pinned, checksum-verified downloads of tools and fonts |
| `docs/reference.md` | Flags, files, measured numbers, the HTTP API |

Ports: 8765 viewer server, 8766 map API, 8989 GraphHopper (8990 its admin port), 8080 tileserver-gl.

## Commands

```sh
scripts/view.sh                          # serve the checkout on 127.0.0.1:8765 (PORT=8799 for a spare port)
scripts/graphhopper.sh serve             # routing engine on :8989; needs routing/graph-us and Java 25+
curl -s localhost:8765/status            # {"tiles": .., "search": .., "routing": ..}
docker compose up -d --build             # viewer and routing from this checkout (ATLAS_DATA=/data/folder); --profile api adds the API
python3 api/server.py 8766 /data/folder  # the map API without Docker; heights need Pillow
```

Before you call a change done:

```sh
python3 -m unittest discover -s tests    # about ten seconds; safe beside real data, it writes only to temporary folders
```

That covers the syntax of every script, the server's routes, the PMTiles code, search ranking, the terrain
builder, tile export, torrents, the map API, and most of the invariants below. Tests that need Pillow are skipped
without it. Add a test with a fix or a feature in any of
those. It does not cover the viewer in a browser, the shell scripts' behavior or the real data.

Then exercise what you touched against a running server: the `curl` checks in
[CONTRIBUTING.md](CONTRIBUTING.md#check-your-change), and for viewer changes load the page and read the
browser console. Syntax checks alone prove little here. If no data is available, say plainly which checks you
could not run. Stop any server you started.

## Invariants

1. **Offline at run time.** No CDN, web font, hosted tile or telemetry URL anywhere the viewer or servers
   load from. New browser libraries are vendored, pinned and recorded in `NOTICE.md` with a license text in
   `licenses/`.
2. **Downloads are pinned and verified.** A version and a SHA-256 for everything `bootstrap.sh` or a
   Dockerfile fetches. The GraphHopper jar hash appears in `bootstrap.sh` and `routing/Dockerfile`, the fonts
   hash in `bootstrap.sh` and `Dockerfile`; each pair must match.
3. **The runtime server stays standard-library Python** (3.9 or newer). The viewer image installs no
   packages. Only `build-search.py` may import third-party modules, with one exception: the map API's image installs
   Pillow, pinned and hash-checked in `api/requirements.txt`, because terrain tiles are WebP images and the standard
   library cannot open one. It opens tiles from the atlas's own files and nothing a caller sends. No second package.
4. **Servers bind to `127.0.0.1` by default.** Only the map API has authentication; the viewer has none. Compose
   publishes on `127.0.0.1` and mounts the data and the keys read-only; every container runs as `nobody`.
5. **The credit "© OpenMapTiles © OpenStreetMap contributors" stays visible** on the map and in exports, and
   "© Mapterhorn" beside it whenever Terrain is on.
6. **Docs carry measured numbers.** Do not invent sizes or timings. Re-measure, or mark the claim as
   untested.
7. **The API's `v1` only grows, and it keeps no places.** Change `api/openapi.json` with the server; add, never rename,
   remove or redefine. Nothing it logs may hold an address, a place, a tile number or a key.

## Things that will bite you

- **Search normalization lives in two places.** `norm` and `ABBR` exist in both `scripts/searchlib.py` (query
  side) and `scripts/build-search.py` (index side). A change to one without the other, or without rebuilding
  the index, quietly breaks matching. The tests catch the first; nothing catches the second.
- **The style has `http://localhost:8765` baked in** for glyphs and sprites. `transformRequest` in the viewer
  rewrites it to the page's own origin; keep that when you touch map setup.
- **Terrain is two files that stack.** `terrain.pmtiles` is the base and `terrain-z12.pmtiles` an add-on with
  one more zoom level; the names are fixed in `TERRAIN_FILES` in `range_server.py` and linked by name in the
  `Dockerfile`. The detail pack alone is ignored. The prebuilt torrents hash these exact files, so a rebuilt
  file needs a new torrent and a new set name.
- **Terrain tiles go through the server, not through `pmtiles://`.** maplibre-contour fetches plain
  `{z}/{x}/{y}` URLs from its own worker and cannot read a `.pmtiles` file, so `range_server.py` serves
  `/terrain/` out of `terrain.pmtiles`. One `DemSource` in the viewer feeds the hillshade and both contour
  sources.
- **Contour labels use their own, smoothed source** (`overzoom: 2`). At full detail the lines bend a little at
  every pixel and MapLibre's `text-max-angle` check rejects every label position; do not merge the two sources
  back together.
- **The viewer runs on `us.pmtiles`, on `terrain.pmtiles`, or on both.** The map is created without a style;
  `startMap()` loads it after `/status` and, when there is no street map, strips it to the background so
  nothing requests the missing file. Test all three cases when you touch map setup.
- **Three lists name the files the viewer image needs:** `COPY` lines in `Dockerfile`, the allow-list in
  `.dockerignore`, and `paths:` in the workflow (twice). Add a file to all of them or CI will not see it;
  `tests/test_repo.py` fails when they disagree.
- **The API image has the same three lists:** `COPY` in `api/Dockerfile`, `api/Dockerfile.dockerignore` (Docker prefers
  it to the root one because of its name) and `paths:`. A new Python in `api/Dockerfile` needs new wheel hashes in
  `api/requirements.txt`, and the build fails until they are there.
- **The key list is replaced, not edited,** so that a server never reads half of one. A container therefore has to mount
  its folder.
- **`routing/.dockerignore` is an allow-list too**, because a built 13 GB graph can sit in that folder.
- **GraphHopper writes a lock file beside the graph even to read it.** `routing/entrypoint.sh` links the
  graph into a scratch folder so `/data` can stay read-only. Do not "simplify" that away.
- **A routing graph loads only in the GraphHopper version that built it.** Bumping the version invalidates
  the prebuilt torrent; say so in the change.
- **Planetiler needs `--storage=mmap`.** With `ram` it sizes a table by the highest OpenStreetMap node ID and
  asks for 100 GB of heap.
- **Everything is named `us`** (`us.pmtiles`, `graph-us`, `us-latest.osm.pbf`) even when a smaller region is
  inside.
- **Scripts were written on macOS.** They prefer Homebrew paths when present (`/opt/homebrew/opt/openjdk`,
  `node@22`) and fall back to `PATH`. Keep both branches working; BSD and GNU tools differ (`md5` versus
  `md5sum`, for one).
- **Images in `docs/images/` are real captures of the viewer.** `hero.html` is the source of `hero.webp` and
  says how to rebuild it. If you change how the viewer looks, say that the screenshots are out of date; do not
  fake new ones.

## Commits and pull requests

- Small, single-topic commits with a plain subject that names the area: `Search: rank exact matches first`.
- Update `README.md` (user-facing behavior) and `docs/reference.md` (flags, files, numbers) in the same change.
- Commits, pull requests and issues name the human author only. Do not add `Co-Authored-By` trailers,
  session links or "generated with" footers for yourself or any other tool.
- Do not push, tag, open pull requests or change repository settings unless the user asked for it.
- In the pull request text, list what you ran and what you could not verify.
