# Data: where it comes from, what you may do with it, how to get it

Nothing in this repository is map data. You either build it from raw OpenStreetMap (`README.md`, steps 1, 4, 5)
or download a prebuilt set.

## License

- **OpenStreetMap data** is © OpenStreetMap contributors and licensed under the
  [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/). You may copy, share and adapt it.
  Two conditions: credit OpenStreetMap, and if you share a database derived from it, share it under the ODbL too.
  Details: https://www.openstreetmap.org/copyright
- **`us.pmtiles`** is a database derived from OpenStreetMap (ODbL), laid out in the
  [OpenMapTiles](https://openmaptiles.org/) schema (© OpenMapTiles, CC-BY 4.0), with low-zoom context from
  [Natural Earth](https://www.naturalearthdata.com/) (public domain) and coastline polygons from osmdata.openstreetmap.de (ODbL).
- **`places.sqlite`** (search index) and **`graph-us/`** (routing graph) are databases derived from OpenStreetMap: ODbL.

Credit line to show wherever these maps are displayed or printed:

> © OpenMapTiles © OpenStreetMap contributors

## Prebuilt sets

Built 2026-11-17 from the Geofabrik US extract of that week.

| Set | Contents | Size |
|---|---|---|
| `offgrid-atlas-us-2026-11-tiles` | `us.pmtiles`: the whole US as vector tiles, zoom 0-14 | 9.8 GB |
| `offgrid-atlas-us-2026-11-search-routing` | `search/places.sqlite` (18.5 M places, roads, POIs; house-number addresses for NC, SC, TN, KY, IL, IN, VA, GA, MO, WV) and `routing/graph-us/` (GraphHopper 11.1, car and foot) | 5.4 GB + 13 GB |

Torrent files and SHA-256 sums are in `torrents/`. Add the `.torrent` to any BitTorrent client, then move or
link the files into place:

```
us.pmtiles                      -> ./us.pmtiles
search/places.sqlite            -> ./search/places.sqlite
routing/graph-us/               -> ./routing/graph-us/
```

The routing graph only loads in GraphHopper 11.1 (the version `bootstrap.sh tools` fetches). A torrent stays
available only while someone seeds it; if a set is unreachable, build from source.

## Raw sources (for building it yourself)

| File | From | License |
|---|---|---|
| `us-latest.osm.pbf` (12 GB) | https://download.geofabrik.de/north-america/us.html | ODbL |
| `data/sources/natural_earth_vector.sqlite.zip` | Natural Earth (fetched by Planetiler) | public domain |
| `data/sources/water-polygons-split-3857.zip` | osmdata.openstreetmap.de (fetched by Planetiler) | ODbL |
| `data/sources/lake_centerline.shp.zip` | OSM lake centerlines (fetched by Planetiler) | ODbL |
