#!/bin/bash
# Serve us.pmtiles with tileserver-gl (vector + rasterised PNG) on http://localhost:8080  (PORT=8081 to change)
# tileserver-gl 5.x needs Node 20, 22 or 24 (its native MapLibre renderer has no build for newer Node), so on a
# Mac with a newer default Node install it under Homebrew's node@22:
#   brew install node@22 && PATH=/opt/homebrew/opt/node@22/bin:$PATH npm install -g tileserver-gl
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
[ -d /opt/homebrew/opt/node@22/bin ] && export PATH="/opt/homebrew/opt/node@22/bin:$PATH"
if command -v tileserver-gl >/dev/null 2>&1; then
  exec tileserver-gl --config tileserver-config.json --port "${PORT:-8080}" "$@"
elif command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  exec docker run --rm -it -v "$ROOT":/data -p "${PORT:-8080}":8080 maptiler/tileserver-gl --config /data/tileserver-config.json
else
  echo "install once: brew install node@22 && PATH=/opt/homebrew/opt/node@22/bin:\$PATH npm install -g tileserver-gl"; exit 1
fi
