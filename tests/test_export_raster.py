"""scripts/export-raster.py, pointed at a stand-in for tileserver-gl."""
import json, math, os, tempfile, unittest, zipfile
from helpers import http_stub, run_script

def tile_of(lat, lon, z):
    n = 1 << z; return int((lon + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)

def tiles_in(s, w, n, e, zooms):
    out = set()
    for z in zooms:
        (x1, y1), (x2, y2) = tile_of(n, w, z), tile_of(s, e, z)
        out |= {(z, x, y) for x in range(x1, x2 + 1) for y in range(y1, y2 + 1)}
    return out

class Export(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = tmp.name
        cm = http_stub(lambda path: (200, 'image/png', b'\x89PNG' + path.encode())); self.url, self.seen = cm.__enter__(); self.addCleanup(cm.__exit__, None, None, None)

    def export(self, *args, out='out'):
        self.seen.clear()
        r = run_script('export-raster.py', *args, '--out', out, '--url', self.url + '/{z}/{x}/{y}.png', cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stderr); self.assertIn(' 0 failed', r.stdout)
        asked = {tuple(int(v) for v in p[1:-4].split('/')) for p in self.seen}; self.assertEqual(len(asked), len(self.seen), 'a tile was fetched twice')
        on_disk = set()
        for folder, _, names in os.walk(os.path.join(self.dir, out, 'tiles')):
            for name in names:
                z, x = os.path.relpath(folder, os.path.join(self.dir, out, 'tiles')).split(os.sep); zxy = (int(z), int(x), int(name[:-4])); on_disk.add(zxy)
                with open(os.path.join(folder, name), 'rb') as f: self.assertEqual(f.read(), b'\x89PNG/%d/%d/%d.png' % zxy)
        return r, asked, on_disk

    def test_a_box_gets_every_tile_it_touches(self):
        box = (38.80, -77.12, 38.99, -76.91)                               # Washington, DC: S W N E
        r, asked, on_disk = self.export('--bbox', *box, '--zooms', 9, 13)
        want = tiles_in(*box, range(9, 14)); self.assertEqual(on_disk, want); self.assertEqual(asked, want)
        self.assertIn(f'{len(want)} tiles, zooms 9-13', r.stdout)

    def test_an_area_smaller_than_a_tile_still_gets_that_tile(self):
        box = (38.80, -77.12, 38.99, -76.91)
        _, _, on_disk = self.export('--bbox', *box, '--zooms', 0, 8)
        self.assertEqual(on_disk, tiles_in(*box, range(9)))               # one tile at each of the low zooms
        self.assertEqual({z for z, _, _ in on_disk}, set(range(9)))

    def test_a_long_thin_box(self):
        box = (38.0, -100.0, 38.1, -60.0)                                  # a tenth of a degree tall: no tile corner or center falls inside
        _, _, on_disk = self.export('--bbox', *box, '--zooms', 4, 7)
        self.assertEqual(on_disk, tiles_in(*box, range(4, 8)))

    def test_a_second_run_fetches_only_what_is_missing(self):
        args = ('--bbox', 38.80, -77.12, 38.99, -76.91, '--zooms', 10, 12)
        _, first, on_disk = self.export(*args); gone = sorted(on_disk)[3]
        os.remove(os.path.join(self.dir, 'out', 'tiles', *map(str, gone[:2]), f'{gone[2]}.png'))
        _, again, after = self.export(*args)
        self.assertEqual(again, {gone}); self.assertEqual(after, first)

    def test_zip(self):
        _, _, on_disk = self.export('--bbox', 38.80, -77.12, 38.99, -76.91, '--zooms', 10, 11, '--zip')
        with zipfile.ZipFile(os.path.join(self.dir, 'out.zip')) as z:
            self.assertEqual(set(z.namelist()), {'%d/%d/%d.png' % t for t in on_disk}); self.assertIsNone(z.testzip())
            self.assertTrue(all(i.compress_type == zipfile.ZIP_STORED for i in z.infolist()))

    def test_geojson_polygon(self):
        ring = [[-78.0, 38.0], [-76.0, 38.0], [-77.0, 39.5], [-78.0, 38.0]]             # a triangle
        for name, doc in {'feature.json': {'type': 'Feature', 'geometry': {'type': 'Polygon', 'coordinates': [ring]}},
                          'collection.json': {'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'geometry': {'type': 'MultiPolygon', 'coordinates': [[ring]]}}]}}.items():
            with open(os.path.join(self.dir, name), 'w') as f: json.dump(doc, f)
            _, _, on_disk = self.export('--geojson', name, '--zooms', 6, 10, out=name[:-5])
            box = tiles_in(38.0, -78.0, 39.5, -76.0, range(6, 11))
            self.assertLessEqual(on_disk, box)                               # nothing outside the triangle's bounding box
            self.assertLess(len([t for t in on_disk if t[0] == 10]), len([t for t in box if t[0] == 10]))   # and not all of it at zoom 10
            for lon, lat in ring + [[-77.0, 38.5]]:                            # the corners and the middle are covered at every zoom
                for z in range(6, 11): self.assertIn((z, *tile_of(lat, lon, z)), on_disk, (z, lon, lat))
            outside = tile_of(39.4, -77.9, 10); self.assertNotIn((10, *outside), on_disk)   # beside the apex, inside the box, outside the triangle

    def test_route_corridor(self):
        coords = [[-77.5 + i * 0.01, 38.5 + i * 0.004] for i in range(101)]            # about 100 km, heading east-northeast
        with open(os.path.join(self.dir, 'routes.json'), 'w') as f: json.dump({'commute': {'coords': coords}, 'other': {'coords': [[0, 0], [1, 1]]}}, f)
        _, _, on_disk = self.export('--route', 'routes.json', '--name', 'commute', '--halfwidth-km', 2, '--zooms', 8, 12)
        for lon, lat in coords:
            for z in range(8, 13): self.assertIn((z, *tile_of(lat, lon, z)), on_disk, (z, lon, lat))
        box = tiles_in(38.5, -77.5, 38.9, -76.5, [12]); z12 = {t for t in on_disk if t[0] == 12}
        self.assertLess(len(z12), len(box) / 2)                                # a corridor, not the whole box around it
        far = tile_of(38.85, -77.45, 12); self.assertNotIn((12, *far), on_disk)      # 35 km off the line

    def test_no_area_given(self):
        r = run_script('export-raster.py', '--zooms', 3, 4, '--out', 'out', cwd=self.dir)
        self.assertNotEqual(r.returncode, 0); self.assertIn('--bbox', r.stderr); self.assertEqual(os.listdir(self.dir), [])

if __name__ == '__main__':
    unittest.main()
