<h1 align="center">
  <img src="docs/images/hero.webp" width="920" alt="offgrid-atlas: the whole United States on your own disk, no signal required. The screenshot shows the browser map with a 186-mile drive from San Francisco to Yosemite Valley and its turn-by-turn directions, served from localhost with the Wi-Fi off.">
</h1>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#use">Use</a> ·
  <a href="#contribute">Contribute</a> ·
  <a href="DATA.md">Data</a> ·
  <a href="docs/reference.md">Reference</a>
</p>

The map on your phone lives in a data center, and your phone rents a view of it, one small square at a time.
Drive past the last cell tower and the rental ends: a blue dot, a gray grid, and a spinner that is *very*
optimistic about your situation.

**offgrid-atlas is the other kind of map: the kind you own.** It puts the whole United States on your own
disk (every road, trail, creek, building outline and house number that
[OpenStreetMap](https://www.openstreetmap.org/about) knows about), and then it does what the rented map does,
with the Wi-Fi off:

- **Look.** Pan and zoom in a browser, from the whole continent down to one driveway.
- **Search.** 18.5 million places, roads and addresses, typed the way you'd actually type them.
- **Get directions.** Driving or walking, coast to coast, answered in under a second.
- **Read the land.** Switch on *Terrain* for shaded hills and contour lines, the way a paper topo map shows
  them.
- **Take it with you.** Export map tiles for the gizmos that *never* have internet: a mesh radio handheld, an
  e-reader, an SD card that lives in the glovebox.

The whole country is one 9.8 GB file, so it fits on a thumb drive with room left for your vacation photos.
There's no traffic, no satellite view and nobody's restaurant reviews. But it's yours, it's fast, and it works
in a basement, on a mountain and in airplane mode, which is where a map earns its keep.

<table>
  <tr>
    <td width="50%"><img src="docs/images/search.webp" alt="Typing biltmore into the search box lists matching places, the ones near Asheville, North Carolina first"></td>
    <td width="50%"><img src="docs/images/street.webp" alt="Street-level detail of North Beach in San Francisco: building outlines, street names and bus stops"></td>
  </tr>
  <tr>
    <td align="center"><sub>Search ranks by what you typed and by what's near the map</sub></td>
    <td align="center"><sub>Detail down to building outlines, all of it from your disk</sub></td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/images/terrain.webp" alt="Yosemite Valley with Terrain on: shaded cliffs and brown contour lines labeled in feet around Yosemite Village and Curry Village"></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><sub>Terrain on: hillshade and contour lines in feet under the street map, drawn in the browser from elevation data on your disk</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/terrain-canyon.webp" alt="The Grand Canyon with Terrain on: the Colorado River between shaded side canyons, contour lines from 3,000 to 7,000 feet, Grand Canyon Village on the south rim"></td>
    <td width="50%"><img src="docs/images/terrain-only.webp" alt="Mount Rainier from the terrain data alone: concentric contour lines up to 14,000 feet on a plain background, with no roads or names"></td>
  </tr>
  <tr>
    <td align="center"><sub>The Grand Canyon, street map and terrain together</sub></td>
    <td align="center"><sub>Mount Rainier from the terrain set alone: a bare topo sheet</sub></td>
  </tr>
</table>

## Install

**1. Get the data.** It isn't in git (the street map alone is 9.8 GB, and git would never forgive us). It
comes in sets, and you take the ones you want:

| Set | What you get | Size | How to get it |
| --- | --- | --- | --- |
| Street map | `us.pmtiles`: roads, trails, water, buildings, names | 9.8 GB | [tiles.torrent](torrents/offgrid-atlas-us-2026-11-tiles.torrent) |
| Terrain | `terrain.pmtiles`: elevation, drawn as shaded hills and contour lines | 4.7 GB | [terrain.torrent](torrents/offgrid-atlas-us-2026-12-terrain.torrent) |
| Terrain detail pack | `terrain-z12.pmtiles`: an add-on to Terrain that doubles its detail | 14.3 GB | [terrain-detail.torrent](torrents/offgrid-atlas-us-2026-12-terrain-detail.torrent) |
| Search and routing | `search/places.sqlite` and `routing/graph-us/` | 19.8 GB | [search-routing.torrent](torrents/offgrid-atlas-us-2026-11-search-routing.torrent) |

The street map and the terrain are independent. Either one alone is a working map, and together you get a
*Terrain* switch on the street map:

| You have | You see |
| --- | --- |
| Street map only | The street map |
| Terrain only | A bare topo sheet: hillshade and contour lines, no roads or names |
| Both | The street map, with *Terrain* to lay the hills and contours under it |

Terrain comes in two fidelities. The Terrain set alone resolves about 30 m on the ground, plenty for reading
a landscape. Add the detail pack and it resolves about 15 m, which sharpens cliffs, gullies and small summits
once you zoom in.

<table>
  <tr>
    <td width="50%"><img src="docs/images/terrain-standard.webp" alt="A ridge in the Teton Range at zoom 13 with the Terrain set alone: smooth contour lines and soft shading"></td>
    <td width="50%"><img src="docs/images/terrain-high.webp" alt="The same ridge with the detail pack added: the contour lines pick out gullies, ribs and small summits that the standard set smooths over"></td>
  </tr>
  <tr>
    <td align="center"><sub>Terrain alone (4.7 GB): a ridge in the Teton Range at zoom 13</sub></td>
    <td align="center"><sub>The same view with the detail pack (14.3 GB more)</sub></td>
  </tr>
</table>

[DATA.md](DATA.md) has the magnet links, the checksums and the licenses. Nobody seeding today? You can build
every file yourself from raw OpenStreetMap ([docs/reference.md](docs/reference.md#build-the-data-yourself)),
and the terrain files need no torrent at all: `scripts/build-terrain.py` fetches them with nothing but Python,
for the country or for one region. [More about terrain](docs/reference.md#terrain).

**2. Put it in one folder**, laid out like this, leaving out what you didn't take:

```
us.pmtiles
terrain.pmtiles
terrain-z12.pmtiles
search/places.sqlite
routing/graph-us/
```

**3. Start it.** With Docker, that is one command for the map, search and directions together:

```sh
git clone https://github.com/ebcraig/offgrid-atlas && cd offgrid-atlas
ATLAS_DATA=/path/to/that/folder docker compose up -d
```

Without Docker, the map and search need only Python 3.9 or newer. Put the data in the checkout, then:

```sh
./bootstrap.sh fonts
scripts/view.sh
```

Directions without Docker want Java 25 or newer: `./bootstrap.sh tools`, then `scripts/graphhopper.sh serve`
in a second terminal.

Either way, the map is at **http://localhost:8765/viewer/** and nothing is reachable from outside your own
machine. The scripts were built and tested on macOS; the containers are built and tested on Linux in CI.

## Use

- **Find a place.** Type a town, a road, an address (`1600 pennsylvania ave washington`) or `lat, lon`. Press
  Enter to fly to the first match.
- **Get directions.** Type `Denver to Omaha` and press Enter, or right-click the map once for the start and
  again for the end. Pick *Drive* or *Walk / hike*; click any step to zoom to that turn.
- **See the shape of the land.** *Terrain* shades the hills and draws contour lines labeled in feet. The
  switch appears once `terrain.pmtiles` is in place, and the map remembers that you left it on. With no street
  map on disk, terrain is the map.
- **Come back later.** The address bar holds the view, so a bookmark returns to the same spot.
- **Pack the map for a trip.** *Save for tiles* downloads the route you're looking at, and
  `scripts/export-raster.py` turns a corridor along it (or any box or polygon) into plain `{z}/{x}/{y}.png`
  tiles, ready to copy onto a card. [How to export](docs/reference.md#export-tiles-for-offline-devices).

The line under the search box says which parts are running, so if search or directions are off, it tells you.

**Your other programs can use it too.** An optional map API hands out tiles, map styles and ground heights, with a key
for each app: [docs/api.md](docs/api.md).

## Contribute

This project is small on purpose: a few hundred lines of glue that make
[Planetiler](https://github.com/onthegomap/planetiler), [MapLibre](https://maplibre.org/),
[PMTiles](https://protomaps.com/), SQLite and [GraphHopper](https://www.graphhopper.com/open-source/) behave
like one thing. The most interesting parts haven't been written yet:

- **Other places.** Nothing here is really about the United States except one bounding box and a file name.
- **Terrain.** OpenStreetMap has no contour lines and no hillshade; USGS elevation data is public domain.
- **More gizmos.** The exporter writes PNG tiles. Your device probably wants something else.
- **"Coffee near me."** Search finds things by name. It doesn't know that a cafe is a place with coffee.
- **Seeding.** A torrent is only as alive as the people sharing it. If you have the disk, keep one running.

You don't need the whole country to work on it: a test atlas of Washington, DC builds in about a minute.
[CONTRIBUTING.md](CONTRIBUTING.md) has that recipe and the ground rules, and [AGENTS.md](AGENTS.md) briefs
coding agents on the same. A bug report with the exact command and the exact error is as welcome as a patch.
And if you do put a country on an SD card, I'd like to hear which glovebox it ended up in.

## License

Code: [MIT](LICENSE). Third-party pieces: [NOTICE.md](NOTICE.md). Data: [DATA.md](DATA.md). Security reports:
[SECURITY.md](SECURITY.md).

Map data © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, who did the hard part.
