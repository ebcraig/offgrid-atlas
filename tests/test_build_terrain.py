"""scripts/build-terrain.py, fed from a stand-in for Mapterhorn's archive that the test server hands out by byte range.
Nothing here reaches the network, and every output is written inside a temporary folder."""
import json, math, os, re, tempfile, unittest
from helpers import atlas_server, fake_tile, get, get_json, pm, run_script, write_archive

def tile_box(z, x, y, inset=0.2):
    """A W S E N box that sits inside one tile."""
    n = 1 << z; lat = lambda yy: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * yy / n)))); lon = lambda xx: xx / n * 360 - 180
    return [lon(x + inset), lat(y + 1 - inset), lon(x + 1 - inset), lat(y + inset)]

def tiles_in(box, z):
    w, s, e, n = box; k = 1 << z
    col = lambda lon: min(k - 1, max(0, int((lon + 180) / 360 * k)))
    row = lambda lat: min(k - 1, max(0, int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * k)))
    return {(z, x, y) for x in range(col(w), col(e) + 1) for y in range(row(n), row(s) + 1)}

class BuildTerrain(unittest.TestCase):
    BOX = [-125.5, 24.0, -66.5, 49.8]                  # the script's own default: the contiguous United States

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(); cls.site = os.path.join(cls.tmp.name, 'site'); os.mkdir(cls.site)
        # A world of zoom 0-6 with holes in it, big enough tiles that one region needs several requests, in many leaf directories.
        cls.world = {(z, x, y): fake_tile(z, x, y, 6000 if z >= 5 else 300) for z in range(7) for x in range(1 << z) for y in range(1 << z) if (x * 7 + y * 3 + z) % 11}
        sea = b'RIFF' + b'\0' * 200
        for x in range(16):
            for y in range(16): cls.world[5, x, y] = sea                                           # one stored tile behind many addresses
        write_archive(os.path.join(cls.site, 'planet.pmtiles'), cls.world, 0, 6, leaf_size=200)
        z12 = {(12, x, y): fake_tile(12, x, y) for x in range(700, 706) for y in range(1600, 1606)}
        write_archive(os.path.join(cls.site, 'deep.pmtiles'), z12, 12, 12); cls.deep = z12
        write_archive(os.path.join(cls.site, 'small.pmtiles'), {(z, x, y): fake_tile(z, x, y) for z in range(3) for x in range(1 << z) for y in range(1 << z)}, 0, 2)
        cls.server = atlas_server(cls.site); cls.base = cls.server.__enter__()
    @classmethod
    def tearDownClass(cls):
        cls.server.__exit__(None, None, None); cls.tmp.cleanup()

    def setUp(self):
        self.work = tempfile.mkdtemp(dir=self.tmp.name)
    def build(self, *args, source='planet.pmtiles', ok=True):
        r = run_script('build-terrain.py', '--source', f'{self.base}/{source}', *args, cwd=self.work)
        if ok: self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r
    def check(self, path, box, zooms, world=None):
        world = self.world if world is None else world; r = pm.Reader(path); inside = set()
        for z in zooms: inside |= tiles_in(box, z)
        for zxy in inside: self.assertEqual(r.tile(*zxy), world.get(zxy), zxy)
        for zxy in world:
            if zxy not in inside: self.assertIsNone(r.tile(*zxy), zxy)
        self.assertEqual(r.header['addressed_tiles'], len(inside & set(world)))
        return r

    def test_default_region_and_zooms(self):
        out = os.path.join(self.work, 'terrain.pmtiles'); r = self.build()                       # no --out: terrain.pmtiles in the current folder
        self.assertEqual(sorted(os.listdir(self.work)), ['terrain.pmtiles'])                     # and no .part files left behind
        got = self.check(out, self.BOX, range(7))                                                # the source stops at zoom 6, so does the result
        self.assertEqual((got.header['min_zoom'], got.header['max_zoom'], got.header['bounds']), (0, 6, self.BOX))
        self.assertEqual(got.content_type, 'image/webp')
        meta = got.metadata(); self.assertEqual(meta['encoding'], 'terrarium'); self.assertIn('Mapterhorn', meta['attribution']); self.assertEqual(meta['bounds'], self.BOX)
        self.assertRegex(r.stdout, r'zoom 0-6')

    def test_a_region_and_a_zoom_range(self):
        box = [-10.0, 35.0, 30.0, 60.0]; out = os.path.join(self.work, 'europe.pmtiles')
        self.build('--bbox', *box, '--minzoom', 3, '--maxzoom', 5, '--out', out)
        got = self.check(out, box, range(3, 6)); self.assertEqual((got.header['min_zoom'], got.header['max_zoom'], got.header['bounds']), (3, 5, box))

    def test_the_server_can_serve_what_it_built(self):
        out = os.path.join(self.site, 'terrain.pmtiles'); self.addCleanup(os.remove, out)
        self.build('--maxzoom', 4, '--out', out)
        self.assertEqual(get_json(self.base + '/status')[1]['terrain'], {'maxzoom': 4, 'bounds': self.BOX})
        for zxy in sorted(tiles_in(self.BOX, 4) & set(self.world))[:8]:
            self.assertEqual(get('{}/terrain/{}/{}/{}.webp'.format(self.base, *zxy))[2], self.world[zxy])

    def test_shared_tiles_are_stored_once(self):
        box = tile_box(1, 0, 0, inset=0.02); out = os.path.join(self.work, 'sea.pmtiles')        # the quarter of the world that holds the shared tile
        self.build('--bbox', *box, '--minzoom', 5, '--maxzoom', 5, '--out', out)
        got = self.check(out, box, [5]); self.assertEqual(got.header['addressed_tiles'], 256); self.assertEqual(got.header['tile_contents'], 1)
        self.assertLess(os.path.getsize(out), pm.ROOT_MAX + 1000)

    def test_a_source_small_enough_to_have_no_leaf_directories(self):
        out = os.path.join(self.work, 'small.pmtiles'); self.build('--maxzoom', 2, '--out', out, source='small.pmtiles')
        self.assertEqual(pm.Reader(out).tile(2, 0, 1), fake_tile(2, 0, 1))

    def test_detail_pack(self):
        box = tile_box(10, 175, 400, inset=0.01)                                                 # holds zoom 12 tiles 700-703, 1600-1603
        self.build('--detail', '--bbox', *box, source='deep.pmtiles')
        self.assertEqual(os.listdir(self.work), ['terrain-z12.pmtiles'])
        got = self.check(os.path.join(self.work, 'terrain-z12.pmtiles'), box, [12], world=self.deep)
        self.assertEqual((got.header['min_zoom'], got.header['max_zoom'], got.header['addressed_tiles']), (12, 12, 16))

    def test_dry_run_writes_nothing(self):
        r = self.build('--dry-run', '--maxzoom', 3)
        want = sum(len(tiles_in(self.BOX, z)) for z in range(4)); have = sum(len(tiles_in(self.BOX, z) & set(self.world)) for z in range(4))
        self.assertIn(f'{want:,} tiles in the box at zoom 0-3; {have:,} exist', r.stdout); self.assertEqual(os.listdir(self.work), [])

    def test_zooms_the_source_does_not_have(self):
        r = self.build('--minzoom', 9, '--maxzoom', 11, ok=False)
        self.assertNotEqual(r.returncode, 0); self.assertIn('the source holds zoom 0-6', r.stderr); self.assertEqual(os.listdir(self.work), [])

    def test_a_source_that_is_not_an_archive(self):
        with open(os.path.join(self.site, 'junk.pmtiles'), 'wb') as f: f.write(b'x' * 5000)
        r = self.build(source='junk.pmtiles', ok=False)
        self.assertNotEqual(r.returncode, 0); self.assertEqual(os.listdir(self.work), [])

    def test_an_interrupted_download_resumes(self):
        box = [-170.0, -60.0, 170.0, 75.0]; args = ('--bbox', *box, '--minzoom', 5, '--maxzoom', 6, '--threads', 2)
        whole = os.path.join(self.work, 'whole.pmtiles'); r = self.build(*args, '--out', whole)
        requests = int(re.search(r'in ([\d,]+) requests', r.stdout).group(1).replace(',', '')); self.assertGreater(requests, 3, 'the test needs a download in several pieces')
        with open(whole, 'rb') as f: finished = f.read()
        with open(os.path.join(self.site, 'planet.pmtiles'), 'rb') as f: source = pm.parse_header(f.read(pm.HEADER_LEN))
        header = pm.parse_header(finished)
        plan = {'source': f'{self.base}/planet.pmtiles', 'bbox': box, 'minzoom': 5, 'maxzoom': 6, 'bytes': header['data_length'], 'source_bytes': source['data_length']}
        def interrupted(out, keep, plan=plan):
            with open(out + '.part', 'wb') as f: f.write(b'\0' * pm.ROOT_MAX + finished[pm.ROOT_MAX:pm.ROOT_MAX + keep])
            with open(out + '.part.json', 'w') as f: json.dump(plan, f)

        half = os.path.join(self.work, 'half.pmtiles'); interrupted(half, header['data_length'] // 2 + 777)      # stopped in the middle of a piece
        r = self.build(*args, '--out', half); m = re.search(r'resuming at ([\d.]+) MB', r.stdout); self.assertTrue(m, r.stdout); self.assertGreater(float(m.group(1)), 0)
        with open(half, 'rb') as f: self.assertEqual(f.read(), finished)

        other = os.path.join(self.work, 'other.pmtiles'); interrupted(other, 50000, plan=dict(plan, bbox=[0.0, 0.0, 1.0, 1.0]))    # left over from a different request
        with open(other + '.part', 'r+b') as f: f.seek(pm.ROOT_MAX); f.write(b'\xff' * 50000)
        r = self.build(*args, '--out', other); self.assertNotIn('resuming', r.stdout)
        with open(other, 'rb') as f: self.assertEqual(f.read(), finished)
        self.assertEqual(sorted(os.listdir(self.work)), ['half.pmtiles', 'other.pmtiles', 'whole.pmtiles'])

if __name__ == '__main__':
    unittest.main()
