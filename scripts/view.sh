#!/bin/bash
# Browser map: http://localhost:8765/viewer/  (reads us.pmtiles directly; no tile server needed)
# Uses range_server.py because python's stock http.server has no HTTP Range support and PMTiles needs it.
#   PORT=9000 scripts/view.sh    to use another port
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
PORT="${PORT:-8765}"
echo "open http://localhost:$PORT/viewer/"
exec python3 "$HERE/range_server.py" "$PORT" "$ROOT"
