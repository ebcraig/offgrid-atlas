# offgrid-atlas: the browser map, the search API and the /route proxy in one small image. No map data inside.
#   docker run --rm -p 127.0.0.1:8765:8765 -v /path/to/data:/data:ro ghcr.io/ebcraig/offgrid-atlas
# /data/us.pmtiles is the street map, /data/terrain.pmtiles the terrain (either or both; /data/terrain-z12.pmtiles
# adds detail to the terrain); /data/search/places.sqlite turns search on. See docs/reference.md, "The containers".
# Directions come from a second image, routing/Dockerfile; compose.yaml runs the two together.

FROM python:3.13-slim AS fonts
# Glyphs for the three font stacks the OSM Bright style uses, from OpenMapTiles fonts v2.0 (Noto Sans, SIL OFL 1.1).
ADD --checksum=sha256:3a7a6c2dcd940a840aa6ffac8f39758252a667a0b329945b071fb44bf00e7f47 \
    https://github.com/openmaptiles/fonts/releases/download/v2.0/v2.0.zip /tmp/fonts.zip
ADD https://raw.githubusercontent.com/openmaptiles/fonts/v2.0/noto-sans/LICENSE /fonts-license/Noto-Sans-OFL-1.1.txt
RUN python - <<'PY'
import zipfile
keep = ('Noto Sans Regular/', 'Noto Sans Bold/', 'Noto Sans Italic/')
z = zipfile.ZipFile('/tmp/fonts.zip')
names = [n for n in z.namelist() if n.startswith(keep)]
assert len(names) > 700, len(names)
z.extractall('/fonts', names)
PY

FROM python:3.13-slim
LABEL org.opencontainers.image.source="https://github.com/ebcraig/offgrid-atlas" \
      org.opencontainers.image.description="A whole-US map that runs offline: browser viewer and search. Bring your own us.pmtiles, terrain.pmtiles or both." \
      org.opencontainers.image.licenses="MIT"
WORKDIR /atlas
COPY viewer/ viewer/
COPY style/ style/
COPY scripts/range_server.py scripts/searchlib.py scripts/pmtileslib.py scripts/
COPY LICENSE NOTICE.md DATA.md ./
COPY licenses/ licenses/
COPY --from=fonts /fonts/ style/fonts/
COPY --from=fonts /fonts-license/ licenses/
# The server serves /atlas; the map data is mounted at /data and linked in where the viewer expects it.
RUN mkdir -p search && ln -s /data/us.pmtiles us.pmtiles && ln -s /data/terrain.pmtiles terrain.pmtiles && ln -s /data/terrain-z12.pmtiles terrain-z12.pmtiles && ln -s /data/search/places.sqlite search/places.sqlite
ENV HOST=0.0.0.0 PYTHONUNBUFFERED=1
EXPOSE 8765
VOLUME /data
USER nobody
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/status', timeout=3)"]
CMD ["python", "scripts/range_server.py", "8765", "/atlas"]
