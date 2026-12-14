# offgrid-atlas

A map of the whole United States that runs on your own computer with the network unplugged: pan and zoom in a
browser, search places, roads and addresses, get driving and walking directions, and export map tiles for
devices that have no internet at all (mesh-radio handhelds, e-readers, an SD card in a glovebox).

It is a small set of scripts around open tools and open data:

- **Tiles**: [Planetiler](https://github.com/onthegomap/planetiler) turns raw OpenStreetMap into one 9.8 GB
  `us.pmtiles` file (vector tiles, zoom 0-14).
- **Viewer**: a single HTML page ([MapLibre GL JS](https://maplibre.org/) + [PMTiles](https://protomaps.com/))
  reads that file straight from disk through a 90-line Python server. No Node, no database, no tile server.
- **Search**: a SQLite FTS5 index built from the same OpenStreetMap file (18.5 million rows).
- **Directions**: [GraphHopper](https://www.graphhopper.com/open-source/) for car and foot, coast to coast in
  under a second.
- **Export**: PNG tiles in the plain `{z}/{x}/{y}.png` layout for a box, a polygon or a corridor along a route.

Map data © OpenStreetMap contributors (ODbL). See [DATA.md](DATA.md) and [NOTICE.md](NOTICE.md).

## Layout

```
bootstrap.sh                 one-time downloads (tools, fonts, python env, raw data)
scripts/
  build-tiles.sh             step 1: us-latest.osm.pbf -> us.pmtiles (Planetiler)
  view.sh, range_server.py   step 2: viewer on http://localhost:8765 (static files, /search, /route proxy)
  serve.sh                   step 3: tileserver-gl on http://localhost:8080 (rasterised PNG tiles)
  export-raster.py           step 3: PNG tiles for a bbox, a GeoJSON polygon or a route corridor
  build-search.sh/.py, searchlib.py   step 4: us-latest.osm.pbf -> search/places.sqlite
  graphhopper.sh             step 5: us-latest.osm.pbf -> routing/graph-us; serve the routing API
  make-torrent.py            package built data for sharing
viewer/                      the browser map (MapLibre and pmtiles vendored)
style/                       OSM Bright style and sprites; fonts land in style/fonts/
routing/config.yml           GraphHopper profiles (car, foot)
search/tags-filter.txt       which OpenStreetMap tags go into the search index
tileserver-config.json       tileserver-gl config

not in git, created locally:
us-latest.osm.pbf            raw OpenStreetMap for the US, 12 GB
us.pmtiles                   vector tiles, 9.8 GB
search/places.sqlite         search index, 5.4 GB
routing/graph-us/            routing graph, 13 GB
tools/, data/, style/fonts/  downloaded tools, Planetiler inputs and scratch space, fonts
```

## Quick start

You need Python 3.9+ and, for building or routing, Java 25+. Sizes and times below were measured on a
16-core, 64 GB Apple Silicon Mac.

**With prebuilt data** (fastest): fetch the sets listed in [DATA.md](DATA.md), put the files where it says, then

```
./bootstrap.sh fonts
scripts/view.sh                 # open http://localhost:8765/viewer/
```

**From raw OpenStreetMap**:

```
./bootstrap.sh all              # Planetiler, GraphHopper, fonts, python env
./bootstrap.sh pbf              # 12 GB from Geofabrik
scripts/build-tiles.sh          # about 15 minutes, needs ~150 GB free disk while it runs
scripts/view.sh
```

Search and directions are optional; the viewer's status line says which are available.

## Step 1: build the vector tiles

`scripts/build-tiles.sh` runs Planetiler's OpenMapTiles profile over `us-latest.osm.pbf`. Measured: 13 min 47 s,
4,559,678 tiles, 9.82 GB output, about 150 GB of transient disk (`data/tmp/node.db` is a sparse 115 GB file,
deleted at the end). Re-run whenever you download a newer PBF.

- `--storage=mmap` is required. With `--storage=ram` the build dies in under a minute with a Java heap error:
  the node map is sized by the highest OpenStreetMap node id (about 13 billion × 8 bytes), not by the nodes in
  the file.
- `--maxzoom=14` is the OpenMapTiles norm. Geometry inside a z14 tile is quantised to about half a metre at
  mid latitudes, so renders stay crisp to z18. For a small region at z20, build a regional extract with
  `--maxzoom=15`.
- Planetiler also needs Natural Earth, water polygons and lake centrelines in `data/sources/`. The script lets
  Planetiler fetch them when they are missing, and runs fully offline once they are there.
- `JAVA=/path/to/java` and `HEAP=24g` override the defaults. Extra arguments go straight to Planetiler.

## Step 2: browse

`scripts/view.sh` serves this folder on port 8765 (`PORT=9000 scripts/view.sh` for another) and the page at
`/viewer/` reads `us.pmtiles` with HTTP range requests. Python's stock `http.server` cannot serve ranges (the
map stays blank), which is why `range_server.py` exists. Type `lat, lon` in the box to jump anywhere; the URL
hash holds zoom/lat/lon, so a view can be bookmarked.

## Step 3: export raster tiles for offline devices

Start `scripts/serve.sh` (tileserver-gl 5.x rendering `us.pmtiles` with OSM Bright; raster tiles at
`http://localhost:8080/styles/osm-bright/{z}/{x}/{y}.png`), then:

```
scripts/export-raster.py --bbox S W N E --zooms 12 17 --out DIR [--zip]
scripts/export-raster.py --geojson polygon.geojson --zooms 15 17 --out DIR
scripts/export-raster.py --route routes.json --name my-drive --halfwidth-km 10 --zooms 14 16 --out DIR
```

It writes `DIR/tiles/{z}/{x}/{y}.png`, skips tiles already present, and prints the count and size. Rural tiles
at z16-17 are 3-5 KB each. A 4 km box at z12-17 is about 450 tiles and 4 MB; a 40 km radius at z17 is about
80,000 tiles. `routes.json` comes from the viewer's "Save for tiles" button, so a planned drive can become a
tile corridor without internet.

tileserver-gl needs Node 20, 22 or 24. Under a newer Node, `npm install -g tileserver-gl` can silently pick a
2016 release that fails to compile. On a Mac:

```
brew install node@22
PATH=/opt/homebrew/opt/node@22/bin:$PATH npm install -g tileserver-gl
```

`serve.sh` puts node@22 first on the PATH when it is installed, and falls back to Docker
(`maptiler/tileserver-gl`) when tileserver-gl is not.

## Step 4: search

`scripts/build-search.sh` builds `search/places.sqlite`:

1. `osmium tags-filter` pulls every object with a place, road, water, POI, boundary or address tag out of the
   PBF (`search/tags-filter.txt`; 6.9 GB, 2.5 min).
2. `build-search.py` keeps named features and house-number addresses, attaches state, county and city by
   point-in-polygon against OpenStreetMap's admin boundaries, collapses road segments to one row per road and
   city, and builds an FTS5 full-text index plus an R-tree.

`--addr-states NC,VA` limits house-number addresses to those states; everything else is always nationwide. With
ten states of addresses the build took 55 minutes, peaked at 24 GB of RAM and produced 5.4 GB (18.5 M rows).
The default is every state, which is several times larger and slower and has not been timed.

The viewer calls `GET /search?q=...&lat=..&lon=..`. Queries are normalised like the index (Rd = Road, N =
North, ...), the last word matches as a prefix, and results rank by text match, importance (state > county >
city > road > POI > address) and distance from the map centre. A leading number switches to address mode
("1600 pennsylvania ave washington"); "lat, lon" is accepted directly.

Needs `osmium-tool` (`brew install osmium-tool`) and `./bootstrap.sh venv`.

## Step 5: directions

```
scripts/graphhopper.sh import     # once per PBF: 41 min, peak 38 GB heap, writes routing/graph-us/ (13 GB)
scripts/graphhopper.sh serve      # routing API on http://localhost:8989
```

Profiles `car` and `foot` (trails included), both with contraction hierarchies, so a 660-mile route answers
instantly. The viewer's Directions panel calls `/route` on the viewer server, which forwards to GraphHopper and
returns GeoJSON plus turn instructions. Typing `Denver to Omaha` in the main box fills From and To and routes.
If the import stops at once with "Encoded values missing", paste the list it prints into
`graph.encoded_values` in `routing/config.yml`.

## Running everything

```
scripts/view.sh                 # :8765 viewer + search + /route proxy      (python)
scripts/graphhopper.sh serve    # :8989 routing engine                      (java)
scripts/serve.sh                # :8080 raster tiles for export-raster.py   (node)
```

Each stays in the foreground; Ctrl-C stops it.

## What the data does and does not contain

OpenStreetMap is vector data: roads, trails, buildings where mapped, water, land use, place names, addresses
where mapped. There is no aerial imagery and no terrain. Both exist as public-domain US federal data (NAIP
imagery, USGS 3DEP elevation) and could be added as extra layers.

## Sharing built data

`scripts/make-torrent.py` writes a `.torrent` for built files without copying them; see `torrents/` and
[DATA.md](DATA.md). Anything you share that was built from OpenStreetMap stays under the ODbL and needs the
credit line "© OpenMapTiles © OpenStreetMap contributors".

## Licence

Code: MIT (`LICENSE`). Third-party pieces and data: `NOTICE.md`, `DATA.md`.
