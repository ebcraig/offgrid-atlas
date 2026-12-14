#!/bin/bash
# One-time downloads. Everything after this runs with the network unplugged.
#   ./bootstrap.sh tools    Planetiler 0.10.2 and GraphHopper 11.1 into tools/ (SHA-256 checked)
#   ./bootstrap.sh fonts    OpenMapTiles fonts v2.0 into style/fonts/ (SHA-256 checked)
#   ./bootstrap.sh venv     python venv with pyosmium + shapely in tools/venv (search index builder)
#   ./bootstrap.sh pbf      raw OpenStreetMap for the US from Geofabrik, 12 GB (md5 checked)
#   ./bootstrap.sh all      tools, fonts, venv (not the PBF: see DATA.md for prebuilt data instead)
set -euo pipefail
cd "$(dirname "$0")"
sha() { shasum -a 256 "$1" | cut -d' ' -f1; }
fetch() { # url file sha256
  if [ -f "$2" ] && [ "$(sha "$2")" = "$3" ]; then echo "ok   $2"; return; fi
  echo "get  $2"; curl -fL --retry 3 -o "$2.part" "$1"
  [ "$(sha "$2.part")" = "$3" ] || { echo "SHA-256 mismatch for $2: got $(sha "$2.part")"; exit 1; }
  mv "$2.part" "$2"
}
tools() {
  mkdir -p tools
  fetch https://github.com/onthegomap/planetiler/releases/download/v0.10.2/planetiler.jar tools/planetiler.jar \
        f310bd0413e2e4512b27f4046d418664e8e1d3bf31603c2a70e23de06c167e4d
  fetch https://github.com/graphhopper/graphhopper/releases/download/11.1/graphhopper-web-11.1.jar tools/graphhopper-web-11.1.jar \
        8462f758d9ea49edaded557cec5c687a0a24f004ec371cd4daaeb0534824ea33
}
fonts() {
  fetch https://github.com/openmaptiles/fonts/releases/download/v2.0/v2.0.zip style/fonts.zip \
        3a7a6c2dcd940a840aa6ffac8f39758252a667a0b329945b071fb44bf00e7f47
  mkdir -p style/fonts && unzip -q -o style/fonts.zip -d style/fonts && echo "ok   style/fonts ($(ls style/fonts | wc -l | tr -d ' ') font stacks)"
}
venv() {
  python3 -m venv tools/venv && tools/venv/bin/pip install --quiet osmium shapely && echo "ok   tools/venv"
}
pbf() {
  curl -fL --retry 3 -C - -o us-latest.osm.pbf https://download.geofabrik.de/north-america/us-latest.osm.pbf
  curl -fL -o us-latest.osm.pbf.md5 https://download.geofabrik.de/north-america/us-latest.osm.pbf.md5
  (md5sum us-latest.osm.pbf 2>/dev/null || md5 -r us-latest.osm.pbf) | cut -d' ' -f1 | grep -q "$(cut -d' ' -f1 us-latest.osm.pbf.md5)" && echo "ok   us-latest.osm.pbf (md5 matches)" || { echo "md5 mismatch"; exit 1; }
}
case "${1:-}" in
  tools) tools ;; fonts) fonts ;; venv) venv ;; pbf) pbf ;;
  all) tools; fonts; venv ;;
  *) sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
