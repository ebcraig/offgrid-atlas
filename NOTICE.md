# Third-party software and data

The MIT license in `LICENSE` covers the files written for this project: everything in `scripts/` and `api/`,
`viewer/index.html`, `bootstrap.sh`, the configs and the docs. The pieces below keep their own licenses.

## Shipped in this repository

| Path | What | License |
|---|---|---|
| `viewer/vendor/maplibre-gl.js`, `maplibre-gl.css` | MapLibre GL JS 4.7.1 | BSD 3-Clause, https://github.com/maplibre/maplibre-gl-js/blob/v4.7.1/LICENSE.txt |
| `viewer/vendor/pmtiles.js` | PMTiles 3.2.1 | BSD 3-Clause, https://github.com/protomaps/PMTiles/blob/main/LICENSE |
| `viewer/vendor/maplibre-contour.js` | maplibre-contour 0.2.0 (`dist/index.min.js` from the npm package, unmodified) | BSD 3-Clause, https://github.com/onthegomap/maplibre-contour/blob/main/LICENSE |
| `style/osm-bright-gl-style-master/`, `style/osm-bright-*.json`, `style/sprites/` | OSM Bright GL style (the two JSON files are copies with local source, font and sprite paths) | Code BSD 3-Clause, design CC-BY 4.0; full text in `style/osm-bright-gl-style-master/LICENSE.md`. Copyright MapTiler.com and OpenMapTiles contributors; derived from Mapbox Open Styles |
| `style/api-light.json`, `style/api-dark.json` | Positron and Dark Matter GL styles by OpenMapTiles, adapted: other colors, Noto Sans only, no icons, ferry names left out | Code BSD 3-Clause, design CC-BY 4.0; full text in `licenses/Positron-and-Dark-Matter-LICENSE.md`. Copyright MapTiler.com and OpenMapTiles contributors, and CartoDB Inc.; derived from CartoDB Basemaps |
| `routing/config-example-11.1.yml` | GraphHopper's example config | Apache 2.0 |

Full license texts for the pieces above are in `licenses/`. `routing/config.yml` is a modified copy of GraphHopper's
example config and stays under Apache 2.0 alongside it.

The viewer shows the credit "© OpenMapTiles © OpenStreetMap contributors" in the corner of the map, as both
licenses ask. Keep it there if you change the page, and add the same line next to any map you print or export.
With Terrain on, the corner also credits "© Mapterhorn", the source of the elevation tiles.

## Downloaded by `bootstrap.sh` (not in the repository)

| What | License |
|---|---|
| Planetiler 0.10.2 | Apache 2.0, https://github.com/onthegomap/planetiler |
| GraphHopper 11.1 | Apache 2.0, https://github.com/graphhopper/graphhopper |
| OpenMapTiles fonts v2.0 (Noto Sans, Open Sans, Roboto, PT Sans, Metropolis) | Each font's own open license (SIL OFL 1.1, Apache 2.0, public domain), https://github.com/openmaptiles/fonts |
| pyosmium, Shapely | BSD |

Installed separately by you: tileserver-gl (BSD 2-Clause), osmium-tool (GPL 3; run as a program, not linked), Java, Node, Python.

## Installed in the map API's image (not in the repository)

| What | License |
|---|---|
| Pillow 13.0.0, with the image libraries in its wheel | MIT-CMU; its license file, and those of the libraries, are in the image beside it |

## Data

See `DATA.md`. In short: map data © OpenStreetMap contributors, Open Database License (ODbL) 1.0. The vector
tiles follow the OpenMapTiles schema (© OpenMapTiles, CC-BY 4.0). Planetiler's low-zoom layers use Natural Earth
(public domain). The optional elevation tiles come from Mapterhorn, which builds them from open elevation data
(in the US, the USGS 3D Elevation Program, public domain).
