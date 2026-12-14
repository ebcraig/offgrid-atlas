#!/bin/bash
# Build the offline search index: us-latest.osm.pbf -> search/filtered.osm.pbf (osmium) -> search/places.sqlite (python).
# Needs osmium-tool, and a python with pyosmium + shapely in tools/venv (./bootstrap.sh venv).
#   scripts/build-search.sh                       # full build (about 1 h for ten states of addresses; longer for all)
#   scripts/build-search.sh --addr-states NC,VA   # house-number addresses for these states only
#   scripts/build-search.sh --no-filter           # reuse the existing search/filtered.osm.pbf
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="${PY:-$ROOT/tools/venv/bin/python}"
[ -x "$PY" ] || { echo "python with pyosmium+shapely not found at $PY: run ./bootstrap.sh venv"; exit 1; }
cd "$ROOT"
if [ "${1:-}" = "--no-filter" ]; then
  shift
else
  grep -v '^#' search/tags-filter.txt | grep -v fire_hydrant > search/tags-filter.clean
  osmium tags-filter us-latest.osm.pbf -e search/tags-filter.clean -o search/filtered.osm.pbf --overwrite --progress
fi
exec "$PY" scripts/build-search.py "$@"
