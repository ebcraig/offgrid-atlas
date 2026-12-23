# offgrid-atlas map API: tiles, styles, fonts and ground heights for other programs, each with its own key. No map data and
# no keys inside. Built from the repository root, because it shares code, styles and fonts with the viewer:
#   docker build -f api/Dockerfile -t ghcr.io/ebcraig/offgrid-atlas-api .
#   docker run --rm -p 127.0.0.1:8766:8766 -v /path/to/data:/data:ro -v /path/to/keys:/keys:ro ghcr.io/ebcraig/offgrid-atlas-api
# See docs/api.md.

FROM python:3.15-slim AS fonts
# The same glyphs as the viewer image: OpenMapTiles fonts v2.0 (Noto Sans, SIL OFL 1.1).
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

FROM python:3.15-slim
LABEL org.opencontainers.image.source="https://github.com/ebcraig/offgrid-atlas" \
      org.opencontainers.image.description="The offgrid-atlas map API: tiles, styles, fonts and ground heights for other programs, with a key for each. Bring your own map data." \
      org.opencontainers.image.licenses="MIT"
WORKDIR /atlas
COPY api/requirements.txt api/
# Pillow, the one package: an exact version, checked against its hash, as a ready-made wheel with nothing built here.
RUN pip install --no-cache-dir --no-deps --only-binary :all: --require-hashes -r api/requirements.txt
COPY api/server.py api/heights.py api/keys.py api/openapi.json api/
COPY scripts/pmtileslib.py scripts/
COPY style/api-light.json style/api-dark.json style/
COPY LICENSE NOTICE.md DATA.md ./
COPY licenses/ licenses/
COPY --from=fonts /fonts/ style/fonts/
COPY --from=fonts /fonts-license/ licenses/
ENV HOST=0.0.0.0 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 ATLAS_KEYS_FILE=/keys/keys.json
EXPOSE 8766
VOLUME /data
USER nobody
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8766/api/v1/health', timeout=3)"]
CMD ["python", "api/server.py", "8766", "/data"]
