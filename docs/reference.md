# Reference

Everything the [README](../README.md) leaves out: what each file is, how the containers behave, how to build
the data from raw OpenStreetMap, how to export tiles, and what the local HTTP API returns.

Sizes and times on this page were measured on a 16-core, 64 GB Apple Silicon Mac unless a line says otherwise.

- [Layout](#layout)
- [The containers](#the-containers)
- [Running without Docker](#running-without-docker)
- [Build the data yourself](#build-the-data-yourself)
- [Export tiles for offline devices](#export-tiles-for-offline-devices)
- [The local API](#the-local-api)
- [Sharing built data](#sharing-built-data)

## Layout

```
bootstrap.sh                 one-time downloads (tools, fonts, python env, raw data), all checksum-verified
compose.yaml                 the viewer and the routing engine together
Dockerfile                   the viewer image: browser map, search API, /route proxy
routing/
  Dockerfile, entrypoint.sh  the routing image: GraphHopper 11.1
  config.yml                 GraphHopper profiles (car, foot), used with and without Docker
api/                         the map API for other programs: server, heights, keys, contract, image (docs/api.md)
scripts/
  view.sh, range_server.py   the viewer server on http://localhost:8765 (static files, /search, /route, /terrain, /status)
  searchlib.py               query normalization and ranking, shared by the index builder and the server
  build-tiles.sh             us-latest.osm.pbf -> us.pmtiles (Planetiler)
  build-search.sh/.py        us-latest.osm.pbf -> search/places.sqlite
  build-terrain.py           elevation tiles for a region -> terrain.pmtiles (a download, not a build)
  pmtileslib.py              reads and writes PMTiles archives; shared by the server and build-terrain.py
  graphhopper.sh             us-latest.osm.pbf -> routing/graph-us; serve the routing API on :8989
  serve.sh                   tileserver-gl on http://localhost:8080 (rasterized PNG tiles, for export)
  export-raster.py           PNG tiles for a bbox, a GeoJSON polygon or a route corridor
  make-torrent.py            package built data for sharing
viewer/                      the browser map: one HTML file; MapLibre, PMTiles and maplibre-contour vendored
style/                       OSM Bright style and sprites; fonts land in style/fonts/
search/tags-filter.txt       which OpenStreetMap tags go into the search index
tileserver-config.json       tileserver-gl config
torrents/                    .torrent files and SHA-256 sums for the prebuilt data
tests/                       unit tests: python3 -m unittest discover -s tests

not in git, created or downloaded locally:
us-latest.osm.pbf            raw OpenStreetMap for the US, 12 GB
us.pmtiles                   vector tiles, 9.8 GB
search/places.sqlite         search index, 5.4 GB
routing/graph-us/            routing graph, 13 GB
terrain.pmtiles              elevation tiles for Terrain mode, zoom 0-11, 4.7 GB
terrain-z12.pmtiles          the terrain detail pack, zoom 12 alone, 14.3 GB (optional)
tools/, data/, style/fonts/  downloaded tools, Planetiler inputs and scratch space, fonts
```

## The containers

`docker compose up -d` starts two containers and publishes one port, `127.0.0.1:8765`. A third, the
[map API](api.md) on `127.0.0.1:8766`, starts only with `docker compose --profile api up -d`:

| Service | Image | What it does |
| --- | --- | --- |
| `atlas` | `ghcr.io/ebcraig/offgrid-atlas` | the browser map, the search API and the `/route` proxy |
| `routing` | `ghcr.io/ebcraig/offgrid-atlas-routing` | GraphHopper 11.1, car and foot; reachable only by `atlas` |
| `api` (optional) | `ghcr.io/ebcraig/offgrid-atlas-api` | tiles, styles and heights for other programs, with a key for each |

No image holds map data. All mount one data folder read-only at `/data` and run as an unprivileged user:

```
/data/us.pmtiles                 the street map
/data/terrain.pmtiles            elevation: turns Terrain mode on, and is the whole map when us.pmtiles is absent
/data/terrain-z12.pmtiles        optional: the detail pack, twice the terrain's resolution
/data/search/places.sqlite       optional: turns the search box on
/data/routing/graph-us/          optional: turns directions on
```

Settings, as environment variables for `docker compose`:

| Variable | Default | Meaning |
| --- | --- | --- |
| `ATLAS_DATA` | `.` (the checkout) | the data folder |
| `ATLAS_PORT` | `8765` | the port on your machine |
| `ROUTING_HEAP` | `2g` | Java heap for the routing engine |

- **Compose pulls the published images.** `docker compose up -d --build` builds both from the checkout
  instead; the builds download the fonts and the GraphHopper jar (SHA-256 checked), so they need the network
  once.
- **Missing data is not an error.** Without a search index the search box reports it. Without a routing graph
  the `routing` container waits, checks again every 20 seconds, and starts by itself when the graph appears.
- **The routing engine memory-maps the graph** instead of loading it into the heap, which is why 2 GB of heap
  serves the whole country. Measured on the host with the full US graph in this mode: ready 2 seconds after
  start, 0.4 GB resident, Seattle to Miami (3,246 miles) in 0.8 seconds on a first request. The operating
  system's file cache does the rest, so spare RAM makes it faster. Inside Docker this mode has only been run
  against a small graph, in CI; Docker Desktop's file sharing on macOS may make first requests slower.
- **To share the map with your network**, change the port line in `compose.yaml` from `127.0.0.1:` to
  `0.0.0.0:`. There is no authentication, so do that on networks you trust.

Each image also runs alone:

```sh
docker run --rm -p 127.0.0.1:8765:8765 -v /path/to/data:/data:ro ghcr.io/ebcraig/offgrid-atlas
docker run --rm -p 127.0.0.1:8989:8989 -v /path/to/data:/data:ro ghcr.io/ebcraig/offgrid-atlas-routing
```

The viewer finds a routing engine through `-e GRAPHHOPPER_URL=http://some-host:8989` (default
`http://localhost:8989`).

The routing image can also build a graph, which wants the data folder writable and, for the whole US, a
40 GB heap (`-e HEAP=2g` is enough for one state):

```sh
docker run --rm --user "$(id -u):$(id -g)" -v /path/to/data:/data ghcr.io/ebcraig/offgrid-atlas-routing import
```

It reads `/data/us-latest.osm.pbf` and writes `/data/routing/graph-us/`.

## Running without Docker

```sh
scripts/view.sh                 # :8765  viewer, search and the /route proxy     (python, standard library only)
scripts/graphhopper.sh serve    # :8989  routing engine, 16 GB heap              (java 25+)
scripts/serve.sh                # :8080  raster tiles, only for export-raster.py (node 22)
```

Each stays in the foreground; Ctrl-C stops it. `scripts/view.sh` serves the checkout, and the page at
`/viewer/` reads `us.pmtiles` with HTTP range requests. Python's stock `http.server` cannot serve ranges (the
map stays blank), which is why `range_server.py` exists.

- `PORT=9000 scripts/view.sh` uses another port.
- `HOST=0.0.0.0 scripts/view.sh` shares the map with your network. There is no authentication.
- `HEAP=8g scripts/graphhopper.sh serve` changes the routing engine's heap.

## Build the data yourself

Needs Java 25 or newer, about 150 GB of free disk while the tiles build, and for the whole US a machine with
room for a 40 GB Java heap (the routing import peaks at 38 GB). Any smaller extract from
[Geofabrik](https://download.geofabrik.de/) builds on a laptop:
[CONTRIBUTING.md](../CONTRIBUTING.md#a-test-atlas-in-a-minute) has a one-minute recipe.

```sh
./bootstrap.sh all              # Planetiler, GraphHopper, fonts, python env
./bootstrap.sh pbf              # us-latest.osm.pbf, 12 GB from Geofabrik
scripts/build-tiles.sh          # us.pmtiles: 14 minutes
scripts/build-search.sh         # search/places.sqlite: about an hour
scripts/graphhopper.sh import   # routing/graph-us/: 41 minutes
```

### Tiles

`scripts/build-tiles.sh` runs Planetiler's OpenMapTiles profile over `us-latest.osm.pbf`. Measured: 13 min 47 s,
4,559,678 tiles, 9.82 GB output, about 150 GB of transient disk (`data/tmp/node.db` is a sparse 115 GB file,
deleted at the end). Re-run whenever you download a newer PBF.

- `--storage=mmap` is required. With `--storage=ram` the build dies in under a minute with a Java heap error:
  the node map is sized by the highest OpenStreetMap node ID (about 13 billion × 8 bytes), not by the nodes in
  the file.
- `--maxzoom=14` is the OpenMapTiles norm. Geometry inside a z14 tile is quantized to about half a meter at
  mid latitudes, so renders stay crisp to z18. For a small region at z20, build a regional extract with
  `--maxzoom=15`.
- Planetiler also needs Natural Earth, water polygons and lake centerlines in `data/sources/` (1.4 GB). The
  script lets Planetiler fetch them when they are missing, and runs fully offline once they are there.
- `JAVA=/path/to/java` and `HEAP=24g` override the defaults. Extra arguments go straight to Planetiler and win
  over the script's own, so `--bounds=W,S,E,N` narrows the build to a region.

### Search

`scripts/build-search.sh` builds `search/places.sqlite`. It needs `osmium-tool` (`brew install osmium-tool`)
and `./bootstrap.sh venv`.

1. `osmium tags-filter` pulls every object with a place, road, water, POI, boundary or address tag out of the
   PBF (`search/tags-filter.txt`; 6.9 GB, 2.5 min).
2. `build-search.py` keeps named features and house-number addresses, attaches state, county and city by
   point-in-polygon against OpenStreetMap's admin boundaries, collapses road segments to one row per road and
   city, and builds an FTS5 full-text index plus an R-tree.

`--addr-states NC,VA` limits house-number addresses to those states; everything else is always nationwide. With
ten states of addresses the build took 55 minutes, peaked at 24 GB of RAM and produced 5.4 GB (18.5 M rows).
The default is every state, which is several times larger and slower and has not been timed.

### Routing

```sh
scripts/graphhopper.sh import     # once per PBF: 41 min, peak 38 GB heap, writes routing/graph-us/ (13 GB)
scripts/graphhopper.sh serve      # routing API on http://localhost:8989
```

Profiles `car` and `foot` (trails included), both with contraction hierarchies. `HEAP=2g` is enough to import
one state. If the import stops at once with "Encoded values missing", paste the list it prints into
`graph.encoded_values` in `routing/config.yml`. A graph only loads in the GraphHopper version that wrote it.

### Terrain

Terrain mode needs `terrain.pmtiles`: elevation as images, from which the browser shades the hills and draws
the contour lines. Nothing is built for it. The prebuilt files come by torrent ([DATA.md](../DATA.md)), or
`scripts/build-terrain.py` copies the tiles for a region out of [Mapterhorn](https://mapterhorn.com)'s planet
archive (355 GB) by asking for only the byte ranges it needs. Standard-library Python, no other tools:

```sh
scripts/build-terrain.py --dry-run                   # count tiles and bytes, download nothing
scripts/build-terrain.py                             # the US, zoom 0-11 -> terrain.pmtiles
scripts/build-terrain.py --detail                    # the US, zoom 12 alone -> terrain-z12.pmtiles
scripts/build-terrain.py --bbox -120.0 37.4 -119.0 38.2 --maxzoom 12 --out /somewhere/terrain.pmtiles
```

It comes in two fidelities, as two files that stack:

| Fidelity | Files | Zoom | Ground distance per pixel | Size |
| --- | --- | --- | --- | --- |
| Standard | `terrain.pmtiles` | 0-11 | about 30 m | 4.73 GB |
| High | `terrain.pmtiles` and `terrain-z12.pmtiles` | 0-12 | about 15 m | 4.73 GB + 14.28 GB |

The detail pack holds zoom 12 and nothing else, so it is an add-on: the server reads it only when
`terrain.pmtiles` is beside it, and a standard download is never wasted by going to high later. With standard
alone, zooming in past 11 interpolates the lines; with the pack, zoom 12 is drawn from measured elevation and
interpolation starts one level later. Zoom 12 is as deep as Mapterhorn's US-wide data goes. A single file that
holds everything (`--maxzoom 12 --out terrain.pmtiles`) works as well, and so does a shallower one for a small
disk (`--maxzoom 10` is 1.58 GB by `--dry-run`, at about 60 m per pixel).

| Region | Zoom | Tiles | Size and download time |
| --- | --- | --- | --- |
| The US (`-125.5 24.0 -66.5 49.8`, the default) | 0-11 | 76,457 | 4.73 GB, 106 seconds |
| The US, `--detail` | 12 | 228,400 | 14.28 GB, 245 seconds |
| Yosemite (`-120.0 37.4 -119.0 38.2`) | 0-12 | 237 | 30 MB, 6 seconds |
| Washington, DC (`-77.12 38.79 -76.90 39.00`) | 0-12 | 39 | 3.6 MB, 4 seconds |

Sizes and times were measured on 2026-12-14; the times are downloads over one fast connection (about
45 MB/s) and will differ on yours. An interrupted run picks up where it stopped (the
partial file is `terrain.pmtiles.part`), and the result of a resumed run was byte-for-byte the same as an
uninterrupted one.

In the US the elevation comes from the USGS 3D Elevation Program (public domain). The default box also takes
in strips of Canada and Mexico, which come from other open sources; see [DATA.md](../DATA.md#license). Ground
distance per pixel in the table is for 38 degrees north. The tiles are 512-pixel WebP images in Terrarium encoding.

How the viewer uses it: the server hands out single tiles at `/terrain/{z}/{x}/{y}` from whichever of the two
files holds them, and
[maplibre-contour](https://github.com/onthegomap/maplibre-contour) (vendored) traces contour lines from them in
the browser, at intervals that tighten as you zoom in: none below zoom 9, every 500 ft at zoom 9 and 10, 200 ft
at 11, 100 ft at 12 and 13, 40 ft from 14 on. Every fifth line is heavier and labeled. The same tiles feed MapLibre's hillshade. Past the file's deepest zoom the
lines are interpolated, so they get smoother, not more detailed. Elevations are shown in feet.

`terrain.pmtiles` and `us.pmtiles` do not depend on each other. With both, the viewer shows the street map and
a *Terrain* switch that lays hillshade and contours under the roads and labels. With only `terrain.pmtiles`
it starts in terrain: hillshade and contours on a plain background, with no roads or names, and the line
under the search box says so. With only `us.pmtiles` there is no switch. Search and directions work in all
three cases if their own files are present.

Terrain is in the browser viewer only. PNG tiles exported for devices (below) do not carry hillshade or
contours.

## Export tiles for offline devices

Start `scripts/serve.sh` (tileserver-gl 5.x rendering `us.pmtiles` with OSM Bright; raster tiles at
`http://localhost:8080/styles/osm-bright/{z}/{x}/{y}.png`), then:

```sh
scripts/export-raster.py --bbox S W N E --zooms 12 17 --out DIR [--zip]
scripts/export-raster.py --geojson polygon.geojson --zooms 15 17 --out DIR
scripts/export-raster.py --route routes.json --name Denver-Omaha --halfwidth-km 10 --zooms 14 16 --out DIR
```

It writes `DIR/tiles/{z}/{x}/{y}.png`, skips tiles already present, and prints the count and size.
`routes.json` comes from the viewer's *Save for tiles* button, which names each route after its two ends
(`Denver-Omaha`, `San_Francisco-Yosemite_Valley`); that name is what `--name` takes. Rural tiles at z16-17 are 3-5 KB each. A 4 km box at z12-17 is about 450
tiles and 4 MB; a 40 km radius at z17 is about 80,000 tiles.

tileserver-gl needs Node 20, 22 or 24. Under a newer Node, `npm install -g tileserver-gl` can silently pick a
2016 release that fails to compile. On a Mac:

```sh
brew install node@22
PATH=/opt/homebrew/opt/node@22/bin:$PATH npm install -g tileserver-gl
```

`serve.sh` puts node@22 first on the PATH when it is installed, and falls back to Docker
(`maptiler/tileserver-gl`) when tileserver-gl is not. It needs the fonts from `./bootstrap.sh fonts` in
`style/fonts/`.

## The local API

This is what the viewer uses. It has no keys and may change with the viewer. Other programs should use the
[map API](api.md), which has both keys and a stable contract.

The viewer server (`scripts/range_server.py`, port 8765) answers three JSON routes and one tile route beside the
static files.

`GET /status` says what is available:

```json
{"tiles": true, "search": true, "search_meta": {"built": "2026-11-17 15:11:09", "addr_states": "NC,VA"}, "routing": true, "terrain": {"maxzoom": 11, "bounds": [-125.5, 24.0, -66.5, 49.8]}}
```

`terrain` is `null` when there is no `terrain.pmtiles`; `maxzoom` is 12 with the detail pack in place.

`GET /search?q=biltmore&lat=35.59&lon=-82.55&limit=12` returns the best matches first. `lat` and `lon` are
the map center and are optional; `limit` defaults to 15.

```json
[{"id": 123, "label": "Biltmore Forest, Buncombe County, NC", "cls": "place:village", "lat": 35.53, "lon": -82.53}]
```

Queries are normalized like the index (Rd = Road, N = North, ...), the last word matches as a prefix, and
results rank by text match, importance (state > county > city > road > POI > address) and distance from the
map center. A leading number switches to address mode (`1600 pennsylvania ave washington`); `lat, lon` is
accepted directly.

`GET /route?point=39.74,-104.99&point=41.26,-95.93&profile=car` forwards to GraphHopper and returns its
answer: `paths[0]` holds `distance` (meters), `time` (milliseconds), `points` (GeoJSON LineString), `bbox`
and `instructions`. `profile` is `car` or `foot`. Without a routing engine it answers 503.

`GET /terrain/{z}/{x}/{y}` (an extension such as `.webp` is accepted and ignored) returns one elevation tile
as stored in `terrain.pmtiles` or `terrain-z12.pmtiles`, or 404 where neither has one.

## Sharing built data

`scripts/make-torrent.py` writes a `.torrent` for built files without copying them; see `torrents/` and
[DATA.md](../DATA.md). Anything you share that was built from OpenStreetMap stays under the ODbL and needs the
credit line "© OpenMapTiles © OpenStreetMap contributors". The terrain files are not OpenStreetMap data: they
travel with `torrents/ATTRIBUTION-terrain.txt` and the credit "© Mapterhorn".
