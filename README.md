# offgrid-atlas: A Glovebox Atlas For The Whole Country

*Erik Craig, 2026-12*

You open the map on your phone, and it knows everything: the street you're on, the coffee place two blocks
over, the fastest way to Omaha, and whether that coffee place will still be open by the time you get there. It
feels like the map lives in your pocket.

It doesn't. (You probably suspected.) The map lives in a data center, and your phone is renting a view of it,
one small square at a time. So when you drive past the last cell tower, the rental ends: a blue dot, a gray grid, and
a spinner that is *very* optimistic about your situation. Oof.

**offgrid-atlas** is the other kind of map: the kind you *own*. It puts the whole United States on your own
computer (every road, trail, creek, building outline and house number that OpenStreetMap knows about), and then
it does the things the rented map does, with the Wi-Fi OFF. (OpenStreetMap is the Wikipedia of maps: volunteers
draw it, and anybody may use it.) So what can you do with a country in a folder?

- **Look at it.** Pan and zoom the country in a browser, from the whole continent down to one driveway.
- **Search it.** Places, roads and addresses, typed the way you'd actually type them (18.5 million rows in the
  prebuilt index, and yes, the coffee place is in there).
- **Get directions.** Driving or walking, coast to coast, answered in well under a second.
- **Take it with you.** Export map tiles for the gizmos that *never* have internet: a mesh radio handheld, an
  e-reader, an SD card that lives in the glovebox.

## Wait, The Whole Country? How Big Is That?

Smaller than you'd think! The raw OpenStreetMap file for the US is 12 GB, and the finished map (vector tiles,
zoom 0 through 14) is a single 9.8 GB file. And how long does a continent take to build? 13 minutes and 47
seconds, on a 16-core Mac.

That's the map. All of it! It fits on a thumb drive with room left over for your vacation photos.

Now, the *first* build didn't take 13 minutes; it took 40 seconds, and then it fell over. (The tile builder
sizes one of its tables by the highest node ID in all of OpenStreetMap, which is about 13 billion, and not by
how many nodes are in your file. It asked for 100 GB of memory. The computer declined.) The fix is one flag,
and it's already in the script, so you get to skip that part.

So what's actually in here?

## Mostly Other People's Excellent Work

There's just enough glue in this repo to make five good open tools behave like one thing:

- **Tiles.** [Planetiler](https://github.com/onthegomap/planetiler) turns raw OpenStreetMap into `us.pmtiles`.
- **Viewer.** One HTML page ([MapLibre GL JS](https://maplibre.org/) and [PMTiles](https://protomaps.com/))
  reads that file straight off your disk, through a Python server about 90 lines long. No database, no tile
  server, no Node.
- **Search.** A SQLite full-text index, built from the same raw file.
- **Directions.** [GraphHopper](https://www.graphhopper.com/open-source/), for car and for foot (trails
  included).
- **Export.** Plain `{z}/{x}/{y}.png` tiles for a box, a polygon or a corridor along a route.

OK, here's the whole trick in one trip. Type `Denver to Omaha` into the search box, and you get 539 miles and
20 turns back before you've let go of the Enter key; press "Save for tiles", and that same drive becomes a
corridor of map tiles, ready to copy onto a card. You just planned a road trip *and* packed the map for it,
and at no point did anything ask the internet for permission.

(Not bad for a folder of shell scripts!)

Is it as polished as the rented map? No. There's no traffic, no satellite view and nobody's restaurant
reviews, and what OpenStreetMap doesn't know this doesn't know either, so if a road opened last month and no
mapper has driven it yet, it isn't here. But it's yours, it's fast, and it works in a basement, on a mountain
and in airplane mode, which is where I think a map earns its keep.

## OK, I'm In. What Do I Type?

So where's the data? Not in git (it's 9.8 GB, and git would never forgive us). It travels by BitTorrent: open
one of these in any torrent client, and you're downloading the map from other people who already have it.

| Set | What you get | Size | Torrent |
| --- | --- | --- | --- |
| Tiles | `us.pmtiles`: the whole US map. This one is all the viewer needs | 9.8 GB | [offgrid-atlas-us-2026-11-tiles.torrent](torrents/offgrid-atlas-us-2026-11-tiles.torrent) |
| Search and routing | the search index and the GraphHopper routing graph | 19.8 GB | [offgrid-atlas-us-2026-11-search-routing.torrent](torrents/offgrid-atlas-us-2026-11-search-routing.torrent) |

[DATA.md](DATA.md) has the magnet links, the checksums, where each file goes and the license (short version:
it's OpenStreetMap data, it's free to share, and it asks for credit). If a torrent has nobody sharing it when
you try, you can always build the same files yourself; that's the third door below.

Get the tiles first, then pick a door.

**Docker** (nothing to install but Docker). Put `us.pmtiles` in a folder, and `search/places.sqlite` beside it
if you want search:

```
docker run --rm -p 127.0.0.1:8765:8765 -v /path/to/that/folder:/data:ro ghcr.io/ebcraig/offgrid-atlas
```

Open http://localhost:8765/viewer/ and start zooming! With this repo checked out, `docker compose up` does the
same thing and reads the data from the checkout (or from `ATLAS_DATA=/some/folder`).

**Straight from the checkout** (Python 3.9 or newer, nothing else):

```
./bootstrap.sh fonts
scripts/view.sh                 # open http://localhost:8765/viewer/
```

**From raw OpenStreetMap**, if you'd rather build the map than download it (Java 25 or newer):

```
./bootstrap.sh all              # Planetiler, GraphHopper, fonts, python env
./bootstrap.sh pbf              # 12 GB from Geofabrik
scripts/build-tiles.sh          # about 15 minutes; needs ~150 GB of free disk while it runs
scripts/view.sh
```

Search and directions are optional. The viewer's status line tells you which ones are running.

Everything here was built and tested on macOS. The scripts are plain bash and Python and *should* travel, but
Linux outside the container is untested (see below).

## Build On It

So what's missing? Plenty! This project is small on purpose, and I think the most interesting parts haven't
been written yet. Here are a few that are just sitting there:

- **Other places.** Nothing here is really about the United States except one bounding box and a file name.
  Point it at a [Geofabrik](https://download.geofabrik.de/) extract for Canada, for Europe, for your county.
- **Terrain.** OpenStreetMap has no contour lines and no hillshade. USGS elevation data is public domain and
  nobody has wired it in.
- **More gizmos.** The exporter writes plain PNG tiles. Your device probably wants something else; an exporter
  for it would be a short script and a real gift to the next person.
- **Linux, and smaller machines.** The numbers on this page come from one big Mac. If you build this on
  something else, the times and the potholes are worth writing down.
- **Directions in the container.** The image serves the map and search. GraphHopper still runs on the host;
  a compose service for it is waiting for someone with a spare afternoon.
- **Seeding.** The prebuilt data travels by torrent, and a torrent is only as alive as the people sharing it.
  If you have the disk, keep one running.

It's MIT licensed, so you don't have to ask. Fork it, bend it, open a pull request, or just open an issue and
tell me what you built! A bug report with the exact command and the exact error is as welcome as a patch. And
if you do put a country on an SD card, I'd like to hear which glovebox it ended up in.

The rest of this page is reference.

## Layout

```
bootstrap.sh                 one-time downloads (tools, fonts, python env, raw data)
Dockerfile, compose.yaml     the viewer and search as a container
scripts/
  build-tiles.sh             step 1: us-latest.osm.pbf -> us.pmtiles (Planetiler)
  view.sh, range_server.py   step 2: viewer on http://localhost:8765 (static files, /search, /route proxy)
  serve.sh                   step 3: tileserver-gl on http://localhost:8080 (rasterized PNG tiles)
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

Sizes and times below were measured on a 16-core, 64 GB Apple Silicon Mac.

## The Container

`ghcr.io/ebcraig/offgrid-atlas` holds the viewer, the style, the three Noto Sans font stacks the style uses and
the search server. It holds no map data. It expects:

```
/data/us.pmtiles                 required
/data/search/places.sqlite       optional: turns the search box on
```

- It listens on port 8765 inside the container. Publish it as `-p 127.0.0.1:8765:8765` to keep it on your own
  machine, or `-p 8765:8765` to share it with your network (there is no authentication).
- For directions, run GraphHopper on the host (step 5) and add
  `-e GRAPHHOPPER_URL=http://host.docker.internal:8989` (on Linux also
  `--add-host host.docker.internal:host-gateway`).
- `docker build -t offgrid-atlas .` builds the same image from a checkout. The build downloads the fonts
  (SHA-256 checked), so it needs the network once.

## Step 1: Build The Vector Tiles

`scripts/build-tiles.sh` runs Planetiler's OpenMapTiles profile over `us-latest.osm.pbf`. Measured: 13 min 47 s,
4,559,678 tiles, 9.82 GB output, about 150 GB of transient disk (`data/tmp/node.db` is a sparse 115 GB file,
deleted at the end). Re-run whenever you download a newer PBF.

- `--storage=mmap` is required. With `--storage=ram` the build dies in under a minute with a Java heap error:
  the node map is sized by the highest OpenStreetMap node ID (about 13 billion × 8 bytes), not by the nodes in
  the file.
- `--maxzoom=14` is the OpenMapTiles norm. Geometry inside a z14 tile is quantized to about half a meter at
  mid latitudes, so renders stay crisp to z18. For a small region at z20, build a regional extract with
  `--maxzoom=15`.
- Planetiler also needs Natural Earth, water polygons and lake centerlines in `data/sources/`. The script lets
  Planetiler fetch them when they are missing, and runs fully offline once they are there.
- `JAVA=/path/to/java` and `HEAP=24g` override the defaults. Extra arguments go straight to Planetiler.

## Step 2: Browse

`scripts/view.sh` serves this folder on port 8765 (`PORT=9000 scripts/view.sh` for another) and the page at
`/viewer/` reads `us.pmtiles` with HTTP range requests. Python's stock `http.server` cannot serve ranges (the
map stays blank), which is why `range_server.py` exists. Type `lat, lon` in the box to jump anywhere; the URL
hash holds zoom/lat/lon, so a view can be bookmarked.

The server listens on your own machine only. `HOST=0.0.0.0 scripts/view.sh` shares it with your network; it
has no authentication, so do that on networks you trust.

## Step 3: Export Raster Tiles For Offline Devices

Start `scripts/serve.sh` (tileserver-gl 5.x rendering `us.pmtiles` with OSM Bright; raster tiles at
`http://localhost:8080/styles/osm-bright/{z}/{x}/{y}.png`), then:

```
scripts/export-raster.py --bbox S W N E --zooms 12 17 --out DIR [--zip]
scripts/export-raster.py --geojson polygon.geojson --zooms 15 17 --out DIR
scripts/export-raster.py --route routes.json --name my-drive --halfwidth-km 10 --zooms 14 16 --out DIR
```

It writes `DIR/tiles/{z}/{x}/{y}.png`, skips tiles already present, and prints the count and size. Rural tiles
at z16-17 are 3-5 KB each. A 4 km box at z12-17 is about 450 tiles and 4 MB; a 40 km radius at z17 is about
80,000 tiles. `routes.json` comes from the viewer's "Save for tiles" button.

tileserver-gl needs Node 20, 22 or 24. Under a newer Node, `npm install -g tileserver-gl` can silently pick a
2016 release that fails to compile. On a Mac:

```
brew install node@22
PATH=/opt/homebrew/opt/node@22/bin:$PATH npm install -g tileserver-gl
```

`serve.sh` puts node@22 first on the PATH when it is installed, and falls back to Docker
(`maptiler/tileserver-gl`) when tileserver-gl is not.

## Step 4: Search

`scripts/build-search.sh` builds `search/places.sqlite`:

1. `osmium tags-filter` pulls every object with a place, road, water, POI, boundary or address tag out of the
   PBF (`search/tags-filter.txt`; 6.9 GB, 2.5 min).
2. `build-search.py` keeps named features and house-number addresses, attaches state, county and city by
   point-in-polygon against OpenStreetMap's admin boundaries, collapses road segments to one row per road and
   city, and builds an FTS5 full-text index plus an R-tree.

`--addr-states NC,VA` limits house-number addresses to those states; everything else is always nationwide. With
ten states of addresses the build took 55 minutes, peaked at 24 GB of RAM and produced 5.4 GB (18.5 M rows).
The default is every state, which is several times larger and slower and has not been timed.

The viewer calls `GET /search?q=...&lat=..&lon=..`. Queries are normalized like the index (Rd = Road, N =
North, ...), the last word matches as a prefix, and results rank by text match, importance (state > county >
city > road > POI > address) and distance from the map center. A leading number switches to address mode
("1600 pennsylvania ave washington"); "lat, lon" is accepted directly.

Needs `osmium-tool` (`brew install osmium-tool`) and `./bootstrap.sh venv`.

## Step 5: Directions

```
scripts/graphhopper.sh import     # once per PBF: 41 min, peak 38 GB heap, writes routing/graph-us/ (13 GB)
scripts/graphhopper.sh serve      # routing API on http://localhost:8989
```

Profiles `car` and `foot`, both with contraction hierarchies. The viewer's Directions panel calls `/route` on
the viewer server, which forwards to GraphHopper and returns GeoJSON plus turn instructions. If the import
stops at once with "Encoded values missing", paste the list it prints into `graph.encoded_values` in
`routing/config.yml`.

## Running Everything

```
scripts/view.sh                 # :8765 viewer + search + /route proxy      (python)
scripts/graphhopper.sh serve    # :8989 routing engine                      (java)
scripts/serve.sh                # :8080 raster tiles for export-raster.py   (node)
```

Each stays in the foreground; Ctrl-C stops it.

## Sharing Built Data

`scripts/make-torrent.py` writes a `.torrent` for built files without copying them; see `torrents/` and
[DATA.md](DATA.md). Anything you share that was built from OpenStreetMap stays under the ODbL and needs the
credit line "© OpenMapTiles © OpenStreetMap contributors".

## License

Code: MIT (`LICENSE`). Third-party pieces: [NOTICE.md](NOTICE.md). Data: [DATA.md](DATA.md). Security reports:
[SECURITY.md](SECURITY.md).

Map data © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, who did the hard part.
