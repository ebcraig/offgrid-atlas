# The map API

Other programs can use the atlas too: a dashboard that wants a map behind its data, a script that needs to know how
high a hill is. The API gives them tiles, ready map styles and ground heights over HTTP, each with its own key, so
none of them has to read the atlas's files or know how they are laid out.

It is a separate server from the viewer, in its own container, and it is off until you start it. The viewer does not
use it and keeps working without keys.

- [Start it](#start-it)
- [Keys](#keys)
- [What it answers](#what-it-answers)
- [A map in a web app](#a-map-in-a-web-app)
- [Heights](#heights)
- [Before another machine calls it](#before-another-machine-calls-it)
- [What it writes down](#what-it-writes-down)
- [Versions](#versions)
- [Settings and limits](#settings-and-limits)

## Start it

```sh
python3 api/keys.py add my-app --scopes tiles,heights --out /path/to/my-app/atlas-key
ATLAS_DATA=/path/to/data docker compose --profile api up -d
curl -s localhost:8766/api/v1/health
curl -s -H "Authorization: Bearer $(cat /path/to/my-app/atlas-key)" localhost:8766/api/v1/info
```

Without Docker: `python3 api/server.py 8766 /path/to/data`. Heights then need Pillow
(`pip install pillow==13.0.0`, Python 3.11 or newer); everything else runs on the standard library.

It needs `us.pmtiles` for streets and styles and `terrain.pmtiles` for terrain and heights, with `terrain-z12.pmtiles`
beside it for the finest detail. What is missing answers 503 and the rest works. New files are picked up without a
restart.

## Keys

`api/keys.py` runs on the machine that holds the list. It needs nothing but Python 3.9 or newer.

```sh
python3 api/keys.py add my-app --scopes tiles --out FILE     # a new key, written to FILE (mode 0600)
python3 api/keys.py list                                     # ids, apps, permissions, dates
python3 api/keys.py revoke 1f3a9c02                          # one key; an app's name revokes all of its keys
```

- **The list holds a SHA-256 of each key, never the key**, and `add` does not show the key unless you ask for it with
  `--out -`. `--owner UID:GID` gives the secret file to the user the app runs as.
- **Changes work at once.** The server looks at the list on every request: a new key works and a revoked one stops
  with no restart. A damaged list opens nothing.
- **To replace a key**, run `add` again with `--replace`, let the app pick up its new file, then revoke the old id. Both
  work in between. An app whose container mounts that one file, not its folder, has to be restarted to see the new one.
- **Permissions** are `tiles` (tiles, styles, fonts) and `heights`. Any key may read `/info`.
- The list is `keys/keys.json` in the checkout, which git ignores, or `--keys FILE`. In Docker the folder comes from
  `ATLAS_KEYS`. Mount the folder, not the file: every change is a new file, and a container keeps seeing the old one of
  a single mounted file.

A key travels in the `Authorization: Bearer` header. It is not accepted in an address, where logs would keep it.

## What it answers

Everything is under `/api/v1`. The full contract is [api/openapi.json](../api/openapi.json), which the server also
hands out at `/openapi.json`, and the tests hold the server to it.

| Address | Permission | Answer |
| --- | --- | --- |
| `GET /health` | none, and no key | `{"status": "ok"}` when the server is up |
| `GET /info` | any key | data versions, zooms, coverage, credits, limits |
| `GET /openapi.json` | any key | the contract |
| `GET /tiles/streets/{z}/{x}/{y}` | tiles | a vector tile, zoom 0-14, in the [OpenMapTiles layout](https://openmaptiles.org/schema/); 204 where the map is empty |
| `GET /tiles/terrain/{z}/{x}/{y}` | tiles | elevation as a 512-pixel image in Terrarium encoding; 404 where there is none |
| `GET /styles/light`, `GET /styles/dark` | tiles | a quiet MapLibre style for drawing your own data on |
| `GET /fonts/{name}/{range}.pbf` | tiles | the letters the styles use |
| `POST /heights/points` | heights | ground height at up to 1,000 places |
| `POST /heights/line` | heights | ground heights along a line of up to 500 km |

Anything else is an error with a code for programs and a sentence for people:

```json
{"error": {"code": "not_permitted", "message": "This key does not have the heights permission."}}
```

401 is a missing or unknown key, 403 a missing permission, 503 map data that is not there.

## A map in a web app

A browser cannot keep a key secret, so the app's own server holds it and passes the requests on. If that server answers
`https://my-app.example/maps/...` by calling `/api/v1/...` with its key, this is the whole map:

```js
new maplibregl.Map({ container: 'map', style: `/maps/styles/dark?base=${location.origin}/maps`, center: [-82.55, 35.6], zoom: 11 });
```

`base` is what the addresses inside the style start with. It has to be a full address, because MapLibre does not load
tiles or fonts from a bare path. Pass on only the addresses the map needs, and pass on `Cache-Control`, `ETag`,
`Content-Type` and `Content-Encoding`: tile addresses in a style carry the version of the map data, so a browser can
keep the tiles for a year and still never mixes old and new.

The style brings the credit "© OpenMapTiles © OpenStreetMap contributors" with it. Keep it visible. If you add terrain,
take the tile address, the encoding and the credit from `/info`, which accepts the same `base`.

## Heights

Places go in the request body, so that they do not end up in anybody's address log.

```sh
curl -s -H "Authorization: Bearer $KEY" localhost:8766/api/v1/heights/points \
  -d '{"points": [{"lat": 35.7648, "lon": -82.2652}]}'
curl -s -H "Authorization: Bearer $KEY" localhost:8766/api/v1/heights/line \
  -d '{"line": [{"lat": 35.60, "lon": -82.55}, {"lat": 35.76, "lon": -82.27}], "max_points": 400}'
```

- Heights are meters above sea level, `null` where there is no terrain data. `resolution_m` is the ground distance per
  pixel of the coarsest tile that was used.
- A line takes a sample at every corner and at least every 15 m between them (`step_m`, 5 to 1,000), along the great
  circle. 15 m is about what the terrain detail pack resolves.
- `max_points` shortens the answer for drawing. It keeps the ends, the corners, and the highest and lowest ground of
  each stretch, so no peak disappears. To decide whether something clears the ground, leave it out and use every sample.
- It is the shape of the ground: no trees, no buildings, no curve of the earth.

## Before another machine calls it

The server listens on this machine only and speaks plain HTTP. A key in plain HTTP can be read by anyone on the way,
so put a proxy with HTTPS in front (Caddy, nginx) before you open it to a network, and forward only `/api/`. The
viewer has no keys at all: whoever reaches port 8765 reaches the whole map, whatever the API refuses.

## What it writes down

Once an hour, and when it stops, one line per key that was used:

```
usage: my-app/1f3a9c02 v1 last=2026-12-23T17:11:05Z heights=12 styles=1 tiles=431
```

Never an address, a place, a tile number or a key. A fault is logged as the kind of error and the line of code, without
its message, because that can quote a request.

## Versions

`v1` only grows. Addresses, options and fields can be added, so ignore fields you do not know; nothing is renamed,
removed or given a new meaning. A change that would break a caller becomes `v2` beside it, and `v1` can go when the
usage lines show that nobody calls it.

## Settings and limits

| Setting | Default | Meaning |
| --- | --- | --- |
| `ATLAS_KEYS` (compose) | `./keys` | the folder that holds `keys.json` |
| `ATLAS_API_PORT` (compose) | `8766` | the port on your machine |
| `ATLAS_KEYS_FILE` | `keys/keys.json` | the key list, for the server and for `api/keys.py` |
| `ATLAS_USAGE_SECONDS` | `3600` | how often usage lines are written |
| `HOST` | `127.0.0.1` | the address to listen on |

Two height requests are worked on at a time and others wait their turn, up to 10 seconds. A request body can be 128 KB.

Measured in a small Linux cloud machine with street tiles of Zurich and made-up terrain, without Docker: a street tile
in 2 ms (median of 775), a 49 km line at 15 m (3,258 samples) in 0.19 seconds, 54 MB of memory after both. Memory grows
with the size of the street map up to a limit: the server keeps the 48 parts of the map's index it used last, about
0.8 MB each, and 48 terrain tiles, 0.8 MB each. The full US map has not been measured.
