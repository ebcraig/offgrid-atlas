"""Ground heights out of the terrain archives, for places and along lines.

The tiles are images in Terrarium encoding: height in meters = red * 256 + green + blue / 256 - 32768. Reading them
takes an image library, Pillow, which is the one package this repository allows a server (AGENTS.md, invariant 3).
It only ever opens tiles out of the atlas's own archives, never anything a caller sends."""
import collections, io, math, threading

EARTH_M = 6371008.8                     # mean radius: great-circle distances
EQUATOR_M = 40075016.686                # the web map's own equator: ground size of a pixel
MAX_LAT = 85.0511                       # where the web map's square ends
KEEP_TILES = 48                         # decoded tiles kept in memory: 768 KB each at 512 x 512, so about 36 MB

def decode(body):
    """An image's bytes -> (size, RGB bytes)."""
    from PIL import Image
    with Image.open(io.BytesIO(body), formats=('WEBP', 'PNG')) as im:
        if im.width != im.height or im.width > 1024: raise ValueError(f'a terrain tile of {im.width} x {im.height}')
        return im.width, im.convert('RGB').tobytes()

class Terrain:
    """Heights from one or more pmtileslib Readers, the finest tile first. One object per set of open files."""
    def __init__(self, readers, decode=decode):
        self.readers = readers; self.decode = decode; self.lock = threading.Lock(); self.tiles = collections.OrderedDict()
        self.zooms = sorted({z for r in readers for z in range(r.header['min_zoom'], r.header['max_zoom'] + 1)}, reverse=True)
    def tile(self, z, x, y):
        """(size, RGB bytes), or None where there is no such tile. x wraps around the date line."""
        key = (z, x % (1 << z), y)
        with self.lock:
            if key in self.tiles: self.tiles.move_to_end(key); return self.tiles[key]
        body = next((b for b in (r.tile(*key) for r in self.readers) if b is not None), None)
        out = self.decode(body) if body is not None else None
        with self.lock:
            self.tiles[key] = out
            while len(self.tiles) > KEEP_TILES: self.tiles.popitem(last=False)
        return out
    def at(self, lat, lon):
        """-> (height in meters, ground meters per pixel there), or (None, None) without terrain data.
        Between pixels the height is interpolated from the four around the place."""
        if abs(lat) >= MAX_LAT: return None, None
        s = math.sin(math.radians(lat))
        fx, fy = (lon + 180) / 360, 0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)
        for z in self.zooms:
            n = 1 << z; tx, ty = math.floor(fx * n), math.floor(fy * n); here = self.tile(z, tx, ty)
            if here is None: continue
            size = here[0]; px, py = fx * n * size - 0.5, fy * n * size - 0.5     # pixel centers sit at whole numbers
            x0, y0 = math.floor(px), math.floor(py); wx, wy = px - x0, py - y0; h = 0.0
            for gx, gy, w in ((x0, y0, (1 - wx) * (1 - wy)), (x0 + 1, y0, wx * (1 - wy)), (x0, y0 + 1, (1 - wx) * wy), (x0 + 1, y0 + 1, wx * wy)):
                if not w: continue
                t = here if (gx // size, gy // size) == (tx, ty) else self.tile(z, gx // size, gy // size) if 0 <= gy < n * size else None
                if t is None or t[0] != size:           # the edge of the data: use the nearest pixel this tile has
                    t = here; gx = min(max(gx, tx * size), tx * size + size - 1); gy = min(max(gy, ty * size), ty * size + size - 1)
                i = (gy % size * size + gx % size) * 3; h += w * (t[1][i] * 256 + t[1][i + 1] + t[1][i + 2] / 256 - 32768)
            return h, EQUATOR_M * math.cos(math.radians(lat)) / (n * size)
        return None, None

def distance(a, b):
    """Great-circle meters between two (lat, lon)."""
    p, q = math.radians(a[0]), math.radians(b[0]); dl = math.radians(b[1] - a[1])
    h = math.sin((q - p) / 2) ** 2 + math.cos(p) * math.cos(q) * math.sin(dl / 2) ** 2
    return 2 * EARTH_M * math.asin(min(1.0, math.sqrt(h)))

def between(a, b, f, d):
    """The place a fraction f of the way from a to b on the great circle; d is their distance."""
    w = d / EARTH_M
    if w < 1e-9: return a
    p, q, l, m = map(math.radians, (a[0], b[0], a[1], b[1])); u, v = math.sin((1 - f) * w) / math.sin(w), math.sin(f * w) / math.sin(w)
    x = u * math.cos(p) * math.cos(l) + v * math.cos(q) * math.cos(m); y = u * math.cos(p) * math.sin(l) + v * math.cos(q) * math.sin(m)
    return math.degrees(math.atan2(u * math.sin(p) + v * math.sin(q), math.hypot(x, y))), math.degrees(math.atan2(y, x))

def line(terrain, corners, step):
    """Heights along a line through two or more (lat, lon), at most `step` meters apart, every corner included.
    -> (distances, heights, which samples are corners, the coarsest ground meters per pixel used or None)"""
    dist, high, marks = [0.0], [], [0]; h, worst = terrain.at(*corners[0]); high.append(h)
    for a, b in zip(corners, corners[1:]):
        d = distance(a, b); n = max(1, math.ceil(d / step)); start = dist[-1]
        for i in range(1, n + 1):
            h, m = terrain.at(*(b if i == n else between(a, b, i / n, d))); dist.append(start + d * i / n); high.append(h)
            if m is not None: worst = max(worst or 0, m)
        marks.append(len(dist) - 1)
    return dist, high, marks, worst

def thin(high, marks, most):
    """Which samples to keep so that at most `most` are left and no peak is lost: both ends and every corner, then the
    highest and the lowest of each equal stretch. Gaps (None) stay visible. -> sorted indexes"""
    n = len(high)
    if n <= most: return list(range(n))
    keep = set(marks); parts = max(1, (most - len(keep)) // 3)
    for p in range(parts):
        part = range(p * n // parts, (p + 1) * n // parts); known = [i for i in part if high[i] is not None]
        if known: keep |= {max(known, key=high.__getitem__), min(known, key=high.__getitem__)}
        if len(known) < len(part): keep.add(next(i for i in part if high[i] is None))
    return sorted(keep)
