#!/bin/bash
# Build us.pmtiles (vector tiles, OpenMapTiles schema, z0-14) from us-latest.osm.pbf with Planetiler.
#   scripts/build-tiles.sh [extra planetiler options]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# Homebrew's OpenJDK first: on a Mac, /usr/bin/java is only a placeholder until a JDK is installed system-wide.
JAVA="${JAVA:-$([ -x /opt/homebrew/opt/openjdk/bin/java ] && echo /opt/homebrew/opt/openjdk/bin/java || echo java)}"
[ -f "$ROOT/tools/planetiler.jar" ] || { echo "missing tools/planetiler.jar: run ./bootstrap.sh tools"; exit 1; }
[ -f "$ROOT/us-latest.osm.pbf" ] || { echo "missing us-latest.osm.pbf: run ./bootstrap.sh pbf"; exit 1; }
cd "$ROOT"
# Planetiler also needs Natural Earth, OSM water polygons and lake centrelines in data/sources/.
# It fetches them itself when any is missing; with all three present it runs with the network unplugged.
DL=false
for f in natural_earth_vector.sqlite.zip water-polygons-split-3857.zip lake_centerline.shp.zip; do
  [ -f "data/sources/$f" ] || DL=true
done
# 24 GB heap. The node map MUST be mmap (disk): the array type is sized by the highest OSM node id (~13 billion
# x 8 bytes = 100+ GB), so --storage=ram runs out of heap in osm_pass1. mmap puts it in data/tmp (sparse file,
# ~100 GB apparent) and lets the OS page cache do the work. Needs ~150 GB free disk.
exec "$JAVA" -Xmx"${HEAP:-24g}" -jar tools/planetiler.jar \
  --download="$DL" --osm-path=us-latest.osm.pbf \
  --area=us --bounds=-125.5,24.0,-66.5,49.8 \
  --output=us.pmtiles --force \
  --nodemap-type=array --storage=mmap --tmpdir=data/tmp \
  --maxzoom=14 --render_maxzoom=14 \
  "$@"
