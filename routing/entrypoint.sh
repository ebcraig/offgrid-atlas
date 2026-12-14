#!/bin/sh
# Entry point of the offgrid-atlas-routing image.
#   serve    (default) routing API on port 8989, from the graph in /data/routing/graph-us
#   import   build that graph from /data/us-latest.osm.pbf; /data must be writable for this one
# HEAP sets the Java heap (serve: 2g, import: 40g). GRAPH and PBF move the two paths.
set -eu
GRAPH="${GRAPH:-/data/routing/graph-us}"
PBF="${PBF:-/data/us-latest.osm.pbf}"
JAR=/graphhopper/graphhopper-web.jar
CONFIG=/graphhopper/config.yml

case "${1:-serve}" in
  serve)
    # No graph is an ordinary state (the map works without directions), so wait for one instead of failing.
    if [ ! -f "$GRAPH/properties" ]; then
      echo "offgrid-atlas routing: no routing graph at $GRAPH, so directions are off."
      echo "Put the search-and-routing set from DATA.md there and this container picks it up within a minute."
      while [ ! -f "$GRAPH/properties" ]; do sleep 20; done
      echo "offgrid-atlas routing: found a graph at $GRAPH"
    fi
    # GraphHopper creates a lock file beside the graph even to read it. Hand it a scratch folder of links, so
    # that /data can stay mounted read-only.
    WORK="${TMPDIR:-/tmp}/graph"
    rm -rf "$WORK"; mkdir -p "$WORK"; ln -s "$GRAPH"/* "$WORK"/
    # The graph is memory-mapped read-only, not loaded into the heap: the whole US serves from a 2 GB heap, and
    # the operating system's page cache holds whichever parts of the 13 GB graph are in use.
    exec java -Xmx"${HEAP:-2g}" \
      -Ddw.graphhopper.graph.location="$WORK" \
      -Ddw.graphhopper.graph.dataaccess.default_type=MMAP_RO \
      "-Ddw.server.application_connectors[0].bind_host=0.0.0.0" \
      -jar "$JAR" server "$CONFIG"
    ;;
  import)
    [ -f "$PBF" ] || { echo "offgrid-atlas routing: no OpenStreetMap extract at $PBF"; exit 1; }
    mkdir -p "$(dirname "$GRAPH")"
    exec java -Xmx"${HEAP:-40g}" \
      -Ddw.graphhopper.datareader.file="$PBF" \
      -Ddw.graphhopper.graph.location="$GRAPH" \
      -jar "$JAR" import "$CONFIG"
    ;;
  *)
    exec "$@"
    ;;
esac
