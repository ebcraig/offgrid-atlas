"""Read and write PMTiles v3 archives with the standard library only (range_server.py reads, build-terrain.py writes).

Format: https://github.com/protomaps/PMTiles/blob/main/spec/v3/spec.md. A 127-byte header, a root directory in
the first 16 KB, then tile data, metadata and leaf directories at offsets the header names. A directory is four
columns of varints (tile id deltas, run lengths, lengths, offsets), gzipped. Tile ids follow a Hilbert curve."""
import collections, gzip, json, os, struct, threading

HEADER_LEN, ROOT_MAX = 127, 16384
TILE_TYPES = {1: 'application/x-protobuf', 2: 'image/png', 3: 'image/jpeg', 4: 'image/webp', 5: 'image/avif'}
_FIELDS = ('root_offset', 'root_length', 'metadata_offset', 'metadata_length', 'leaf_offset', 'leaf_length',
           'data_offset', 'data_length', 'addressed_tiles', 'tile_entries', 'tile_contents')

def parse_header(b):
    if b[:7] != b'PMTiles' or b[7] != 3: raise ValueError('not a PMTiles v3 archive')
    h = dict(zip(_FIELDS, struct.unpack_from('<11Q', b, 8)))
    h.update(clustered=b[96], internal_compression=b[97], tile_compression=b[98], tile_type=b[99], min_zoom=b[100], max_zoom=b[101])
    h['bounds'] = [v / 1e7 for v in struct.unpack_from('<4i', b, 102)]
    return h

def build_header(h):
    w, s, e, n = h['bounds']
    return (b'PMTiles\x03' + struct.pack('<11Q', *(h[k] for k in _FIELDS))
            + bytes([h.get('clustered', 1), 2, h.get('tile_compression', 1), h['tile_type'], h['min_zoom'], h['max_zoom']])
            + struct.pack('<4i', *(round(v * 1e7) for v in (w, s, e, n)))
            + bytes([h['min_zoom']]) + struct.pack('<2i', round((w + e) / 2 * 1e7), round((s + n) / 2 * 1e7)))

def tile_id(z, x, y):
    acc = ((1 << (2 * z)) - 1) // 3; d = 0; s = (1 << z) >> 1
    while s > 0:
        rx = 1 if x & s else 0; ry = 1 if y & s else 0
        d += s * s * ((3 * rx) ^ ry)
        if ry == 0:
            if rx == 1: x, y = s - 1 - x, s - 1 - y
            x, y = y, x
        s >>= 1
    return acc + d

def _read_varints(b):
    out = []; n = shift = 0
    for byte in b:
        n |= (byte & 0x7f) << shift
        if byte & 0x80: shift += 7
        else: out.append(n); n = shift = 0
    return out

def _write_varints(values):
    out = bytearray()
    for v in values:
        while v > 0x7f: out.append((v & 0x7f) | 0x80); v >>= 7
        out.append(v)
    return bytes(out)

def parse_directory(raw, compression=2):
    """-> [(tile_id, run_length, offset, length)] sorted by tile id. A run length of 0 points at a leaf directory."""
    if compression == 2: raw = gzip.decompress(raw)
    elif compression != 1: raise ValueError('unsupported directory compression %d' % compression)
    v = _read_varints(raw); n = v[0]
    ids, runs, lens, offs = v[1:1 + n], v[1 + n:1 + 2 * n], v[1 + 2 * n:1 + 3 * n], v[1 + 3 * n:1 + 4 * n]
    out = []; tid = 0
    for i in range(n):
        tid += ids[i]
        off = out[-1][2] + out[-1][3] if offs[i] == 0 and i > 0 else offs[i] - 1
        out.append((tid, runs[i], off, lens[i]))
    return out

def build_directory(entries):
    ids = []; offs = []; last = 0; nxt = None
    for i, (tid, run, off, length) in enumerate(entries):
        ids.append(tid - last); last = tid
        offs.append(0 if i > 0 and off == nxt else off + 1); nxt = off + length
    return gzip.compress(_write_varints([len(entries)] + ids + [e[1] for e in entries] + [e[3] for e in entries] + offs), mtime=0)

def find(entries, ids, tid):
    """The entry covering tile id tid in one directory, or None. ids is [e[0] for e in entries]."""
    lo, hi = 0, len(ids)
    while lo < hi:
        mid = (lo + hi) // 2
        if ids[mid] <= tid: lo = mid + 1
        else: hi = mid
    if lo == 0: return None
    e = entries[lo - 1]
    return e if e[1] == 0 or tid < e[0] + e[1] else None

class Reader:
    """Random access to the tiles of a local archive. Safe to share between threads.
    Parsed directories stay in memory: all of them, or the `keep_dirs` used last. A US street map has about 1,100, each
    most of a megabyte once parsed, so a server that reads one needs the limit; terrain archives have a few dozen."""
    def __init__(self, path, keep_dirs=None):
        self.fd = os.open(path, os.O_RDONLY); self.lock = threading.Lock(); self.dirs = collections.OrderedDict(); self.keep_dirs = keep_dirs
        self.header = parse_header(os.pread(self.fd, HEADER_LEN, 0))
        self.content_type = TILE_TYPES.get(self.header['tile_type'], 'application/octet-stream')
    def _dir(self, offset, length):
        with self.lock:
            if offset not in self.dirs:
                entries = parse_directory(os.pread(self.fd, length, offset), self.header['internal_compression'])
                self.dirs[offset] = (entries, [e[0] for e in entries])
                if self.keep_dirs and len(self.dirs) > self.keep_dirs: self.dirs.popitem(last=False)
            self.dirs.move_to_end(offset); return self.dirs[offset]
    def __del__(self):
        # A replaced archive keeps its disk space until the last open file on it is closed.
        if hasattr(self, 'fd'): os.close(self.fd)
    def metadata(self):
        raw = os.pread(self.fd, self.header['metadata_length'], self.header['metadata_offset'])
        return json.loads(gzip.decompress(raw) if self.header['internal_compression'] == 2 else raw or b'{}')
    def tile(self, z, x, y):
        """The tile's bytes as stored, or None when the archive has no such tile."""
        h = self.header
        if not (h['min_zoom'] <= z <= h['max_zoom']) or not (0 <= x < 1 << z and 0 <= y < 1 << z): return None
        tid = tile_id(z, x, y); offset, length = h['root_offset'], h['root_length']
        for _ in range(4):
            e = find(*self._dir(offset, length), tid)
            if e is None: return None
            if e[1] > 0: return os.pread(self.fd, e[3], h['data_offset'] + e[2])
            offset, length = h['leaf_offset'] + e[2], e[3]
        return None

def finish(f, entries, header, metadata, leaf_size=4096):
    """Complete an archive whose tile data already sits in f from byte ROOT_MAX on. entries are (tile_id, run_length,
    offset, length), sorted, with offsets relative to the start of the tile data. Leaf directories and metadata go
    after the data; the header and a root directory of leaf pointers go into the first 16 KB."""
    f.seek(0, os.SEEK_END); end = f.tell(); data_length = end - ROOT_MAX
    leaves = [build_directory(entries[i:i + leaf_size]) for i in range(0, len(entries), leaf_size)]
    root = []; pos = 0
    for i, leaf in enumerate(leaves):
        root.append((entries[i * leaf_size][0], 0, pos, len(leaf))); pos += len(leaf)
    root_bytes = build_directory(root)
    if HEADER_LEN + len(root_bytes) > ROOT_MAX: raise ValueError('root directory too large; raise leaf_size')
    meta = gzip.compress(json.dumps(metadata).encode(), mtime=0)
    f.write(b''.join(leaves)); f.write(meta)
    h = dict(header, root_offset=HEADER_LEN, root_length=len(root_bytes), data_offset=ROOT_MAX, data_length=data_length,
             leaf_offset=end, leaf_length=pos, metadata_offset=end + pos, metadata_length=len(meta),
             addressed_tiles=sum(e[1] for e in entries), tile_entries=len(entries), tile_contents=len({e[2] for e in entries}))
    f.seek(0); f.write(build_header(h) + root_bytes)
    return h
