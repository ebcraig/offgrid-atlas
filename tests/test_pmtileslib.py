"""scripts/pmtileslib.py: the PMTiles v3 reader the server uses and the writer build-terrain.py uses."""
import os, random, tempfile, unittest
from helpers import pm, write_archive, fake_tile

class TileId(unittest.TestCase):
    def test_known_ids(self):
        # From the PMTiles v3 spec: ids count along a Hilbert curve, zoom after zoom.
        for zxy, tid in {(0, 0, 0): 0, (1, 0, 0): 1, (1, 0, 1): 2, (1, 1, 1): 3, (1, 1, 0): 4, (2, 0, 0): 5, (12, 3423, 1763): 19078479}.items():
            self.assertEqual(pm.tile_id(*zxy), tid, zxy)

    def test_each_zoom_fills_its_range_exactly(self):
        first = 0
        for z in range(7):
            ids = sorted(pm.tile_id(z, x, y) for x in range(1 << z) for y in range(1 << z))
            self.assertEqual(ids, list(range(first, first + 4 ** z)), f'zoom {z}')
            first += 4 ** z

    def test_neighbours_on_the_curve_touch(self):
        z = 5; where = {pm.tile_id(z, x, y): (x, y) for x in range(32) for y in range(32)}
        ids = sorted(where)
        for a, b in zip(ids, ids[1:]):
            (x1, y1), (x2, y2) = where[a], where[b]
            self.assertEqual(abs(x1 - x2) + abs(y1 - y2), 1)

class KeepingDirectories(unittest.TestCase):
    def test_a_limit_on_parsed_directories_changes_no_answer(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'a.pmtiles'); tiles = {(4, x, y): fake_tile(4, x, y) for x in range(16) for y in range(16)}; write_archive(path, tiles, 4, 4, leaf_size=16)
            every, few = pm.Reader(path), pm.Reader(path, keep_dirs=3); order = list(tiles) * 2; random.Random(7).shuffle(order)
            for zxy in order: self.assertEqual(every.tile(*zxy), tiles[zxy]); self.assertEqual(few.tile(*zxy), tiles[zxy]); self.assertLessEqual(len(few.dirs), 3)
            self.assertEqual(len(every.dirs), 17)                               # the root and 16 leaves
            fd = few.fd; del few
            with self.assertRaises(OSError): os.fstat(fd)                       # closed with its last user

class Encoding(unittest.TestCase):
    def test_varints_round_trip(self):
        values = [0, 1, 127, 128, 255, 16383, 16384, 2 ** 32, 2 ** 53, 355579263191]
        self.assertEqual(pm._read_varints(pm._write_varints(values)), values)

    def test_directory_round_trip(self):
        rnd = random.Random(7); entries = []; tid = 0; off = 0
        for _ in range(3000):
            tid += rnd.randint(1, 50); run = rnd.choice([1, 1, 1, 2, 9]); length = rnd.randint(1, 200000)
            if rnd.random() < 0.3: off += rnd.randint(1, 5000)        # a hole: the offset cannot be left implicit
            entries.append((tid, run, off, length)); off += length; tid += run - 1
        self.assertEqual(pm.parse_directory(pm.build_directory(entries)), entries)

    def test_directory_with_shared_offsets(self):
        # Many ids pointing at one stored tile (open sea) must survive the "0 means right after the last" shortcut.
        entries = [(10, 1, 0, 100), (11, 1, 100, 50), (12, 1, 0, 100), (13, 1, 100, 50), (20, 1, 150, 7)]
        self.assertEqual(pm.parse_directory(pm.build_directory(entries)), entries)

    def test_header_round_trip(self):
        h = dict(root_offset=127, root_length=600, metadata_offset=9000, metadata_length=91, leaf_offset=9091, leaf_length=4000,
                 data_offset=16384, data_length=2 ** 38, addressed_tiles=76457, tile_entries=62677, tile_contents=61699,
                 clustered=1, tile_compression=1, tile_type=4, min_zoom=0, max_zoom=11, bounds=[-125.5, 24.0, -66.5, 49.8])
        raw = pm.build_header(h); self.assertEqual(len(raw), pm.HEADER_LEN)
        back = pm.parse_header(raw)
        for k, v in h.items(): self.assertEqual(back[k], v, k)
        self.assertEqual(back['internal_compression'], 2)

    def test_header_rejects_other_files(self):
        with self.assertRaises(ValueError): pm.parse_header(b'RIFF' + b'\0' * 200)
        with self.assertRaises(ValueError): pm.parse_header(b'PMTiles\x02' + b'\0' * 200)

    def test_find(self):
        entries = [(5, 1, 0, 10), (8, 3, 10, 10), (20, 0, 0, 99)]; ids = [e[0] for e in entries]
        self.assertIsNone(pm.find(entries, ids, 4))             # before the first entry
        self.assertEqual(pm.find(entries, ids, 5), entries[0])
        self.assertIsNone(pm.find(entries, ids, 6))             # a gap
        for tid in (8, 9, 10): self.assertEqual(pm.find(entries, ids, tid), entries[1])    # inside a run
        self.assertIsNone(pm.find(entries, ids, 11))
        self.assertEqual(pm.find(entries, ids, 500), entries[2])                             # a leaf pointer covers everything after it

class Archive(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, 'a.pmtiles')

    def test_write_then_read(self):
        tiles = {(z, x, y): fake_tile(z, x, y) for z in range(4) for x in range(1 << z) for y in range(1 << z) if (x + y) % 3}
        h = write_archive(self.path, tiles, 0, 3, bounds=(-10.5, 20.25, 30.0, 40.75), metadata={'encoding': 'terrarium', 'n': 1})
        r = pm.Reader(self.path)
        self.assertEqual((r.header['min_zoom'], r.header['max_zoom'], r.header['bounds']), (0, 3, [-10.5, 20.25, 30.0, 40.75]))
        self.assertEqual(r.header['addressed_tiles'], len(tiles)); self.assertEqual(h['tile_contents'], len(tiles))
        self.assertEqual(r.content_type, 'image/webp'); self.assertEqual(r.metadata(), {'encoding': 'terrarium', 'n': 1})
        for z in range(4):
            for x in range(1 << z):
                for y in range(1 << z):
                    self.assertEqual(r.tile(z, x, y), tiles.get((z, x, y)), (z, x, y))

    def test_outside_the_archive(self):
        write_archive(self.path, {(2, 1, 1): b'RIFFone'}, 2, 2)
        r = pm.Reader(self.path)
        self.assertEqual(r.tile(2, 1, 1), b'RIFFone')
        for zxy in ((1, 0, 0), (3, 2, 2), (2, 4, 0), (2, 0, 4), (2, -1, 0), (2, 0, 0)):
            self.assertIsNone(r.tile(*zxy), zxy)

    def test_many_leaf_directories(self):
        z = 6; tiles = {(z, x, y): fake_tile(z, x, y, 24) for x in range(64) for y in range(64)}
        write_archive(self.path, tiles, z, z, leaf_size=50)        # 4096 tiles in 82 leaves
        r = pm.Reader(self.path)
        self.assertGreater(len(pm.parse_directory(os.pread(r.fd, r.header['root_length'], r.header['root_offset']))), 80)
        for zxy, body in tiles.items(): self.assertEqual(r.tile(*zxy), body, zxy)

    def test_equal_tiles_are_stored_once(self):
        sea = b'RIFF' + b'\0' * 500; tiles = {(3, x, y): sea for x in range(8) for y in range(8)}; tiles[(3, 4, 4)] = b'RIFFland'
        h = write_archive(self.path, tiles, 3, 3)
        self.assertEqual((h['addressed_tiles'], h['tile_contents']), (64, 2))
        self.assertLess(os.path.getsize(self.path), pm.ROOT_MAX + 2000)
        r = pm.Reader(self.path)
        self.assertEqual(r.tile(3, 0, 0), sea); self.assertEqual(r.tile(3, 7, 7), sea); self.assertEqual(r.tile(3, 4, 4), b'RIFFland')

    def test_run_length_entries(self):
        with open(self.path, 'w+b') as f:
            f.write(b'\0' * pm.ROOT_MAX); f.write(b'RIFFsame')
            pm.finish(f, [(pm.tile_id(2, 0, 0), 6, 0, 8)], {'tile_type': 4, 'min_zoom': 2, 'max_zoom': 2, 'bounds': [-180, -85, 180, 85]}, {})
        r = pm.Reader(self.path); got = [r.tile(2, x, y) for x in range(4) for y in range(4)]
        self.assertEqual(got.count(b'RIFFsame'), 6); self.assertEqual(got.count(None), 10); self.assertEqual(r.header['addressed_tiles'], 6)

    def test_root_directory_must_fit(self):
        rnd = random.Random(1); entries = []; tid = 0
        for _ in range(9000):
            tid += rnd.randint(1, 10 ** 6); entries.append((tid, 1, rnd.randint(0, 10 ** 9), rnd.randint(1, 10 ** 6)))
        with open(self.path, 'w+b') as f:
            f.write(b'\0' * pm.ROOT_MAX)
            with self.assertRaises(ValueError): pm.finish(f, entries, {'tile_type': 4, 'min_zoom': 0, 'max_zoom': 20, 'bounds': [0, 0, 1, 1]}, {}, leaf_size=1)

if __name__ == '__main__':
    unittest.main()
