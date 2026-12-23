# Contributing

Thanks for wanting to make this better. The project is small on purpose: a handful of shell and Python
scripts and one HTML page, each short enough to read in a sitting. The aim is to keep it that way while it
learns new tricks.

- [Ways to help](#ways-to-help)
- [Set up](#set-up)
- [A test atlas in a minute](#a-test-atlas-in-a-minute)
- [Check your change](#check-your-change)
- [Ground rules](#ground-rules)
- [Pull requests](#pull-requests)

## Ways to help

**Tell me what broke.** A bug report with the exact command, the exact error and your OS is as welcome as a
patch. Field reports count too: if you built this on Linux, or on a machine with 16 GB of RAM, the times and
the potholes are worth an issue even when everything worked.

**Seed.** The prebuilt data travels by torrent, and a torrent is only as alive as the people sharing it. If
you have the disk, keep one running ([DATA.md](DATA.md)).

**Write the missing parts.** Some that are just sitting there:

| Idea | Where to start |
| --- | --- |
| Other countries and regions | `us` is baked into file names (`us.pmtiles`, `graph-us`) and one bounding box in `scripts/build-tiles.sh` |
| Terrain in exported tiles | Terrain mode lives in the browser only. `scripts/export-raster.py` renders through tileserver-gl, which could take a hillshade layer from `terrain.pmtiles`; contours would need pre-built vector tiles |
| Exporters for more devices | `scripts/export-raster.py` writes PNG `{z}/{x}/{y}` tiles; MBTiles or a device's own format would be a short script |
| Search by kind ("coffee near me") | `scripts/build-search.py` already stores each row's class (`amenity:cafe`); `scripts/searchlib.py` ranks by name only |
| Tile export in compose | a `tileserver-gl` service beside the two in `compose.yaml` |
| A tidier directions list | long step names collide with their distances in `viewer/index.html` |

Something bigger in mind? Open an issue first and we'll talk it through before you spend a weekend on it.

## Set up

Clone the repository, then install only what your change touches:

| To work on | You need |
| --- | --- |
| The viewer, the server, search queries | Python 3.9 or newer. Nothing to `pip install`: the server uses the standard library only |
| Building tiles or a routing graph | Java 25 or newer (`brew install openjdk`), then `./bootstrap.sh tools` |
| Building a search index | `osmium-tool` (`brew install osmium-tool`), then `./bootstrap.sh venv` |
| Tile export | Node 22 and tileserver-gl ([reference](docs/reference.md#export-tiles-for-offline-devices)) |
| The map API ([docs/api.md](docs/api.md)) | Python 3.9 or newer; heights also need Pillow, and their tests are skipped without it |
| The containers | Docker with the compose plugin |

`./bootstrap.sh fonts` fetches the map's label fonts. Without them the map stays blank.

## A test atlas in a minute

You don't need the whole country, or 150 GB of free disk, to work on this. Washington, DC is a 21 MB download
and exercises every part:

```sh
./bootstrap.sh all
curl -fL -o us-latest.osm.pbf https://download.geofabrik.de/north-america/us/district-of-columbia-latest.osm.pbf
scripts/build-tiles.sh --bounds=-77.12,38.79,-76.90,39.00    # us.pmtiles, 8 MB
scripts/build-search.sh                                       # search/places.sqlite, 38 MB
HEAP=2g scripts/graphhopper.sh import                         # routing/graph-us/, 28 MB
scripts/build-terrain.py --bbox -77.12 38.79 -76.90 39.00 --maxzoom 12    # terrain.pmtiles, 3.6 MB (optional)
```

On a 16-core Mac the three builds took 37, 8 and 9 seconds, and the terrain download 4 (that one depends on your connection). The first tile build also downloads 1.4 GB of
coastline and Natural Earth data, once. The files keep their `us` names whatever region is inside them; none
of them is tracked by git.

Then run it:

```sh
scripts/graphhopper.sh serve      # in one terminal
scripts/view.sh                   # in another
```

and open http://localhost:8765/viewer/#12/38.9/-77.03. The line under the search box should say that the
search index and routing are both ready. Try `union station to lincoln memorial`.

Any other [Geofabrik](https://download.geofabrik.de/) extract works the same way: pass its bounding box
(west, south, east, north) to `build-tiles.sh`.

> [!WARNING]
> The build scripts replace `us.pmtiles`, `search/places.sqlite` and `routing/graph-us/` in place. If your
> checkout holds the real 30 GB of data, build test data in a second clone.

## Check your change

Run the unit tests. They need nothing but Python 3.9 or newer, take about ten seconds, and write only to
temporary folders, so they are safe in a checkout that holds real data:

```sh
python3 -m unittest discover -s tests
python3 -m unittest discover -s tests -p 'test_server.py' -v     # one file, with names
```

They start the real server on a spare port, read and write small PMTiles archives, rank a handful of places,
fetch "terrain" from a local stand-in for the planet archive, export tiles from a stand-in tile server, and
check the rules in [AGENTS.md](AGENTS.md#invariants) that can be read from the files: nothing loaded from another
machine, pinned downloads, the lists of image files. If you fix a bug or add a feature in a script, add a test
beside the others in `tests/`. CI runs them on Linux and macOS for every pull request, and separately builds the
containers and runs them end to end.

The tests do not open a browser, do not run the shell scripts and never see real map data, so the rest is by
hand.

With the viewer running, these should answer (the middle two need the search index and the routing engine, the
last one `terrain.pmtiles`):

```sh
curl -s localhost:8765/status
curl -s 'localhost:8765/search?q=union+station&lat=38.9&lon=-77.03&limit=3'
curl -s 'localhost:8765/route?point=38.8977,-77.0365&point=38.8893,-77.0502&profile=foot' | head -c 300
curl -s -o /dev/null -w '%{http_code} %{content_type}\n' localhost:8765/terrain/0/0/0.webp
```

For anything you can see, look at it: load the page, search, route, zoom all the way in and all the way out,
and check the browser console for errors.

If you changed a Dockerfile, `compose.yaml` or anything the images copy:

```sh
docker compose up -d --build
docker compose ps        # both services should turn healthy
docker compose down
```

CI (`.github/workflows/container.yml`) builds the images, runs the map API's tests inside its image, imports a routing graph for a small generated
town, brings the stack up with compose, and checks the map files, search and directions by car and on foot
through it.

## Ground rules

These are what make the project what it is. A change that breaks one needs a very good story.

1. **It works with the network unplugged.** Nothing at run time may reach the internet: no CDN scripts, no web
   fonts, no hosted tiles, no analytics. Browser libraries are vendored in `viewer/vendor/`. Only
   `bootstrap.sh` and image builds download anything, and those downloads are pinned to a version and checked
   against a SHA-256.
2. **No map data in git.** Tiles, indexes, graphs and extracts stay out; `.gitignore` covers the usual names.
   Run `git status` before you commit.
3. **Few moving parts.** The servers are standard-library Python, except that the map API reads heights with Pillow. The viewer is one HTML file with no build
   step. Scripts are plain bash and Python. A new dependency has to earn its place.
4. **Local by default.** Servers listen on `127.0.0.1` unless the user opts in. The viewer has no authentication, and
   the map API has keys but no HTTPS of its own.
5. **Credit stays visible.** "© OpenMapTiles © OpenStreetMap contributors" must remain on the map and beside
   anything exported from it. Record new third-party code in [NOTICE.md](NOTICE.md) with its license text in
   `licenses/`.
6. **Numbers are measured.** Sizes and times in the docs came from a real run, and say on what machine. If you
   can't measure a claim, say that it is untested instead of guessing.

Style: match the file you are in. Shell scripts start with `set -euo pipefail` and a header comment showing
how to call them. Comments explain why, such as a limit, a workaround or a measurement, and skip what the code
already says.

## Pull requests

- One topic per pull request, and update the docs in the same one: the [README](README.md) for what users
  see, [docs/reference.md](docs/reference.md) for flags, files and numbers.
- Say what you ran and what you saw. "Built the DC test atlas, routed across it, screenshot attached" is the
  ideal description.
- Commit subjects are plain and say what changed, in the style of `git log`:
  `Search: rank exact name matches first`.
- Use whatever tools you like, AI assistants included. You are the author either way: run it, read it, and be
  ready to explain it. Commits name their human author only, so leave out `Co-Authored-By` trailers and
  "generated with" footers for tools.
- Every change gets a review from the maintainer ([CODEOWNERS](.github/CODEOWNERS)), and CI must pass.

By contributing you agree that your work is released under the project's [MIT license](LICENSE). Data you
build from OpenStreetMap stays under the ODbL ([DATA.md](DATA.md)).

Found a security problem? Please don't open a public issue: [SECURITY.md](SECURITY.md) says how to report it
privately.
