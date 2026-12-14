#!/bin/bash
# Offline road and foot routing for the whole US with GraphHopper.
#   scripts/graphhopper.sh import   # once per PBF: builds routing/graph-us from us-latest.osm.pbf (about 40 min, ~40 GB RAM)
#   HEAP=2g scripts/graphhopper.sh import   # the same for a small extract
#   scripts/graphhopper.sh serve    # routing API on http://localhost:8989 (the viewer's Directions panel uses it)
# Needs tools/graphhopper-web-11.1.jar (./bootstrap.sh tools) and Java 25 or newer.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
# Homebrew's OpenJDK first: on a Mac, /usr/bin/java is only a placeholder until a JDK is installed system-wide.
JAVA="${JAVA:-$([ -x /opt/homebrew/opt/openjdk/bin/java ] && echo /opt/homebrew/opt/openjdk/bin/java || echo java)}"
JAR="$ROOT/tools/graphhopper-web-11.1.jar"
[ -f "$JAR" ] || { echo "missing $JAR: run ./bootstrap.sh tools"; exit 1; }
cd "$ROOT/routing"
case "${1:-serve}" in
  # The whole US wants a 40 GB heap. HEAP=2g is plenty for one state or a city extract.
  import) [ -n "${HEAP:-}" ] || XMS=-Xms8g
          exec "$JAVA" -Xmx"${HEAP:-40g}" ${XMS:-} -jar "$JAR" import config.yml ;;
  serve)  exec "$JAVA" -Xmx"${HEAP:-16g}" -jar "$JAR" server config.yml ;;
  *) echo "usage: $0 import|serve"; exit 1 ;;
esac
