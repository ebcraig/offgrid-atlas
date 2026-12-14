#!/usr/bin/env python3
"""Fetch elevation tiles for a region into terrain.pmtiles, for the viewer's Terrain mode (standard library only).

  scripts/build-terrain.py                         # the United States, zoom 0-11 -> terrain.pmtiles, 4.7 GB
  scripts/build-terrain.py --detail                # the detail pack: zoom 12 alone -> terrain-z12.pmtiles, 14.3 GB
  scripts/build-terrain.py --bbox -119.9 37.5 -119.2 38.0 --maxzoom 12 --out terrain.pmtiles    # W S E N, one file
  scripts/build-terrain.py --dry-run               # count tiles and bytes, download nothing

The viewer server reads terrain.pmtiles and, beside it, terrain-z12.pmtiles when present: standard detail (about
30 m per pixel) from the first, twice that from the two together. A single file built with --maxzoom 12 works too.

The source is Mapterhorn's planet archive (https://mapterhorn.com): Terrarium-encoded 512 px WebP tiles, zoom 0-12,
built in the US from USGS 3DEP (public domain). This reads the archive's index, then asks for only the byte ranges
that hold the tiles of the region, so nothing but the result is downloaded. An interrupted run resumes.
Credit to show with the map: (c) Mapterhorn, https://mapterhorn.com/attribution"""
import argparse, concurrent.futures as cf, json, math, os, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pmtileslib as pm

ap = argparse.ArgumentParser()
ap.add_argument('--bbox', nargs=4, type=float, metavar=('W', 'S', 'E', 'N'), default=[-125.5, 24.0, -66.5, 49.8])
ap.add_argument('--minzoom', type=int, default=0); ap.add_argument('--maxzoom', type=int, default=11)
ap.add_argument('--detail', action='store_true', help='the detail pack: same as --minzoom 12 --maxzoom 12 --out terrain-z12.pmtiles')
ap.add_argument('--out')
ap.add_argument('--source', default='https://download.mapterhorn.com/planet.pmtiles')
ap.add_argument('--threads', type=int, default=4); ap.add_argument('--dry-run', action='store_true')
a = ap.parse_args()
if a.detail: a.minzoom = a.maxzoom = 12
a.out = a.out or ('terrain-z12.pmtiles' if a.detail else 'terrain.pmtiles')
W, S, E, N = a.bbox
size = lambda n: f'{n / 1e9:.2f} GB' if n >= 1e9 else f'{n / 1e6:.1f} MB'
CHUNK, GAP = 16 << 20, 64 << 10     # fetch in pieces of at most 16 MB; bridge holes of up to 64 KB between wanted tiles

def fetch(offset, length):
    for attempt in range(6):
        try:
            req = urllib.request.Request(a.source, headers={'Range': f'bytes={offset}-{offset + length - 1}', 'User-Agent': 'offgrid-atlas build-terrain'})
            with urllib.request.urlopen(req, timeout=120) as r:
                if r.status != 206: raise IOError(f'the server ignored the byte range (HTTP {r.status})')
                data = r.read()
            if len(data) != length: raise IOError(f'short read: {len(data)} of {length} bytes')
            return data
        except Exception as e:
            if attempt == 5: raise
            print(f'  retry {attempt + 1}: {e}', file=sys.stderr); time.sleep(2 ** attempt)

def tile_xy(lat, lon, z):
    n = 1 << z; r = math.radians(lat)
    return min(n - 1, max(0, int((lon + 180) / 360 * n))), min(n - 1, max(0, int((1 - math.asinh(math.tan(r)) / math.pi) / 2 * n)))

# ---- the source's index: header, root directory, then only the leaf directories this region touches ----
src = pm.parse_header(fetch(0, pm.HEADER_LEN))
maxzoom = min(a.maxzoom, src['max_zoom']); minzoom = max(a.minzoom, src['min_zoom'])
if minzoom > maxzoom: sys.exit(f'nothing to fetch: the source holds zoom {src["min_zoom"]}-{src["max_zoom"]}')
root = pm.parse_directory(fetch(src['root_offset'], src['root_length']), src['internal_compression'])
root_ids = [e[0] for e in root]
wanted = []
for z in range(minzoom, maxzoom + 1):
    x1, y1 = tile_xy(N, W, z); x2, y2 = tile_xy(S, E, z)
    wanted += [pm.tile_id(z, x, y) for x in range(x1, x2 + 1) for y in range(y1, y2 + 1)]
wanted.sort()
by_leaf = {}
for tid in wanted:
    e = pm.find(root, root_ids, tid)
    if e is not None: by_leaf.setdefault((e[2], e[3]), []).append(tid)
def leaf_tiles(item):
    (off, length), tids = item
    if length == 0: return []
    entries = pm.parse_directory(fetch(src['leaf_offset'] + off, length), src['internal_compression']); ids = [e[0] for e in entries]
    return [(tid, e[2], e[3]) for tid in tids for e in [pm.find(entries, ids, tid)] if e is not None and e[1] > 0]
if any(e[1] > 0 for e in root):          # a small archive keeps tiles in the root directory itself
    found = [(tid, e[2], e[3]) for tid in wanted for e in [pm.find(root, root_ids, tid)] if e is not None and e[1] > 0]
else:
    with cf.ThreadPoolExecutor(a.threads) as ex: found = [t for part in ex.map(leaf_tiles, sorted(by_leaf.items())) for t in part]
found.sort()

# ---- lay out the result: each distinct tile once, in the order the source stores them ----
contents = sorted({(off, length) for _, off, length in found})
new_offset = {}; pos = 0
for off, length in contents: new_offset[off] = pos; pos += length
entries = []
for tid, off, length in found:
    if entries and entries[-1][0] + entries[-1][1] == tid and entries[-1][2] == new_offset[off]: entries[-1][1] += 1
    else: entries.append([tid, 1, new_offset[off], length])
entries = [tuple(e) for e in entries]
chunks = []                               # (source offset, length, [(offset in chunk, length), ...])
for off, length in contents:
    if chunks and off - (chunks[-1][0] + chunks[-1][1]) <= GAP and off + length - chunks[-1][0] <= CHUNK:
        c = chunks[-1]; c[2].append((off - c[0], length)); c[1] = off + length - c[0]
    else: chunks.append([off, length, [(0, length)]])
print(f'{len(wanted):,} tiles in the box at zoom {minzoom}-{maxzoom}; {len(found):,} exist ({len(contents):,} distinct), '
      f'{size(pos)}, in {len(chunks):,} requests')
if a.dry_run: sys.exit(0)

# ---- download: tile data goes straight into place after the first 16 KB; a .part file allows resuming ----
part = a.out + '.part'; state = a.out + '.part.json'
plan = {'source': a.source, 'bbox': a.bbox, 'minzoom': minzoom, 'maxzoom': maxzoom, 'bytes': pos, 'source_bytes': src['data_length']}
done = 0
if os.path.exists(part) and os.path.exists(state) and json.load(open(state)) == plan:
    have = os.path.getsize(part) - pm.ROOT_MAX; kept = 0
    for c in chunks:                      # keep whole chunks only
        n = sum(length for _, length in c[2])
        if kept + n > have: break
        kept += n; done += 1
    with open(part, 'r+b') as f: f.truncate(pm.ROOT_MAX + kept)
    print(f'resuming at {size(kept)}')
else:
    with open(part, 'wb') as f: f.write(b'\0' * pm.ROOT_MAX)
    json.dump(plan, open(state, 'w'))
def get(c):
    data = fetch(src['data_offset'] + c[0], c[1])
    return b''.join(data[o:o + n] for o, n in c[2])
t0 = time.time(); got = 0; last = t0
with open(part, 'r+b') as f, cf.ThreadPoolExecutor(a.threads) as ex:
    f.seek(0, os.SEEK_END)
    for blob in ex.map(get, chunks[done:]):
        f.write(blob); got += len(blob)
        if time.time() - last > 10:
            last = time.time(); print(f'  {size(f.tell() - pm.ROOT_MAX)} of {size(pos)}, {got / 1e6 / (last - t0):.1f} MB/s', flush=True)
    assert f.tell() - pm.ROOT_MAX == pos, 'downloaded size does not match the plan'
    meta = {'name': 'terrain', 'format': 'webp', 'encoding': 'terrarium', 'tileSize': 512,
            'attribution': '<a href="https://mapterhorn.com/attribution">© Mapterhorn</a>', 'source': a.source, 'bounds': a.bbox}
    pm.finish(f, entries, {'tile_type': src['tile_type'], 'tile_compression': src['tile_compression'], 'clustered': src['clustered'],
                           'min_zoom': minzoom, 'max_zoom': maxzoom, 'bounds': a.bbox}, meta)
os.replace(part, a.out); os.remove(state)
print(f'done: {a.out}, {size(os.path.getsize(a.out))}, {len(found):,} tiles in {time.time() - t0:.0f} s')
