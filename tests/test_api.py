"""api/: the key tool, the heights code and the server, run for real on a spare port against a temporary folder.
What needs Pillow is skipped without it; container.yml runs this file inside the API image, which has it."""
import base64, gzip, http.client, json, math, os, re, stat, struct, subprocess, sys, tempfile, threading, time, unittest, zlib
from helpers import API, REPO, api_server, fake_tile, get, pm, read, write_archive
import heights, keys as keylib
import server as api

IMAGES = api.can_read_images()
V1 = '/api/v1'

def keytool(*args, keys, code=0):
    r = subprocess.run([sys.executable, '-B', os.path.join(API, 'keys.py'), '--keys', keys, *args], capture_output=True, text=True)
    assert r.returncode == code, (r.returncode, r.stdout, r.stderr); return r

def png(size, pixel):
    """A terrain tile as PNG, written by hand so that the tests need no image library. pixel(i, j) -> meters."""
    rows = bytearray()
    for j in range(size):
        rows.append(0)
        for i in range(size): v = round((pixel(i, j) + 32768) * 256); rows += bytes((v >> 16, v >> 8 & 255, v & 255))
    chunk = lambda kind, body: struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', size, size, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(bytes(rows), 1)) + chunk(b'IEND', b'')

def lonlat(z, gx, gy, size):
    """The place under the center of pixel (gx, gy) of a whole zoom level."""
    n = (1 << z) * size; return (gx + .5) / n * 360 - 180, math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (gy + .5) / n))))

class Fake:
    """Stands in for a pmtileslib.Reader: tiles are made by a function instead of read from a file."""
    def __init__(self, zooms, tile): self.header = {'min_zoom': min(zooms), 'max_zoom': max(zooms)}; self.make = tile; self.asked = []
    def tile(self, z, x, y): self.asked.append((z, x, y)); return self.make(z, x, y) if self.header['min_zoom'] <= z <= self.header['max_zoom'] else None

def raw(size, height): 
    """decode() for tiles that already are their pixels: the 'image' is the tile's address."""
    def decode(address):
        z, x, y = address; out = bytearray()
        for j in range(size):
            for i in range(size): v = round((height(z, x * size + i, y * size + j) + 32768) * 256); out += bytes((v >> 16, v >> 8 & 255, v & 255))
        return size, bytes(out)
    return decode

class KeyTool(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = tmp.name; self.keys = os.path.join(tmp.name, 'keys', 'keys.json')
    def path(self, *p): return os.path.join(self.dir, *p)
    def entries(self):
        with open(self.keys) as f: return json.load(f)['keys']

    def test_add_writes_the_key_to_the_app_and_only_its_hash_to_the_list(self):
        r = keytool('add', 'my-app', '--scopes', 'heights,tiles', '--out', self.path('secret'), keys=self.keys)
        with open(self.path('secret')) as f: key = f.read()
        self.assertTrue(key.endswith('\n')); key = key.strip(); self.assertRegex(key, keylib.KEY)
        self.assertEqual(stat.S_IMODE(os.stat(self.path('secret')).st_mode), 0o600); self.assertEqual(stat.S_IMODE(os.stat(self.keys).st_mode), 0o644)
        [e] = self.entries(); self.assertEqual((e['app'], e['scopes'], e['sha256']), ('my-app', ['tiles', 'heights'], keylib.digest(key)))
        for text in (r.stdout, r.stderr, read(self.keys)): self.assertNotIn(key, text); self.assertNotIn(key.split('_', 2)[2], text)

    def test_out_dash_prints_it(self):
        r = keytool('add', 'a', '--scopes', 'tiles', '--out', '-', keys=self.keys); self.assertRegex(r.stdout.strip(), keylib.KEY)

    def test_an_existing_secret_is_kept_unless_told_otherwise(self):
        keytool('add', 'a', '--scopes', 'tiles', '--out', self.path('s'), keys=self.keys); old = read(self.path('s')); before = self.entries()
        r = keytool('add', 'a', '--scopes', 'tiles', '--out', self.path('s'), keys=self.keys, code=1)
        self.assertIn('--replace', r.stderr); self.assertEqual(read(self.path('s')), old); self.assertEqual(self.entries(), before)
        r = keytool('add', 'a', '--scopes', 'tiles', '--out', self.path('s'), '--replace', keys=self.keys)
        self.assertNotEqual(read(self.path('s')), old); self.assertEqual(len(self.entries()), 2); self.assertIn(before[0]['id'], r.stderr)       # the old one works until revoked
        self.assertEqual(sorted(os.listdir(self.dir)), ['keys', 's'])                                                                          # no half-written files stay behind
        keytool('revoke', before[0]['id'], keys=self.keys); self.assertEqual(len(self.entries()), 1)

    def test_nothing_is_left_when_the_secret_cannot_be_written(self):
        keytool('add', 'a', '--scopes', 'tiles', '--out', self.path('no', 'such', 'folder'), keys=self.keys, code=1); self.assertEqual(self.entries(), [])

    def test_list_and_revoke_by_app(self):
        for app in ('a', 'b', 'a'): keytool('add', app, '--scopes', 'tiles', '--out', '-', keys=self.keys)
        self.assertEqual([line.split()[1] for line in keytool('list', keys=self.keys).stdout.splitlines()], ['a', 'b', 'a'])
        keytool('revoke', 'a', keys=self.keys); self.assertEqual([e['app'] for e in self.entries()], ['b']); keytool('revoke', 'a', keys=self.keys, code=1)

    def test_bad_names_and_permissions(self):
        for args in (('A b', '--scopes', 'tiles'), ('a', '--scopes', 'everything'), ('a', '--scopes', ''), ('-x', '--scopes', 'tiles'), ('a',)): keytool('add', *args, '--out', '-', keys=self.keys, code=2)

    def test_a_damaged_list_is_never_overwritten(self):
        os.mkdir(self.path('keys'))
        with open(self.keys, 'w') as f: f.write('{"keys": [')
        keytool('add', 'a', '--scopes', 'tiles', '--out', '-', keys=self.keys, code=1); self.assertEqual(read(self.keys), '{"keys": [')

    def test_many_at_once_lose_nothing(self):
        ps = [subprocess.Popen([sys.executable, '-B', os.path.join(API, 'keys.py'), '--keys', self.keys, 'add', f'app{i}', '--scopes', 'tiles', '--out', '-'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for i in range(12)]
        self.assertEqual({p.wait() for p in ps}, {0}); self.assertEqual({e['app'] for e in self.entries()}, {f'app{i}' for i in range(12)})

class Heights(unittest.TestCase):
    """The arithmetic, on made-up tiles and without an image library."""
    def test_a_plane_comes_back_exactly_between_pixels_and_across_tiles(self):
        plane = lambda z, gx, gy: 0.5 * gx - 0.25 * gy + 100; z, size = 3, 16; reader = Fake([z], lambda *a: a); t = heights.Terrain([reader], raw(size, plane))
        for gx, gy in ((20.0, 40.0), (20.5, 40.0), (31.5, 47.5), (31.75, 48.1), (64.2, 63.6)):       # the last three straddle tile edges
            lon, lat = lonlat(z, gx, gy, size); self.assertAlmostEqual(t.at(lat, lon)[0], plane(z, gx, gy), delta=0.01)
        self.assertEqual(len(reader.asked), len(set(reader.asked)))                                                  # each tile is read once

    def test_the_finest_tile_wins_and_coarser_ones_fill_in(self):
        west = Fake([4], lambda z, x, y: (z, x, y) if x < 8 else None); base = Fake([1, 2, 3], lambda *a: a); t = heights.Terrain([base, west], raw(16, lambda z, gx, gy: z * 100))
        self.assertAlmostEqual(t.at(40, -90)[0], 400, places=2); self.assertAlmostEqual(t.at(40, 90)[0], 300, places=2)
        self.assertAlmostEqual(t.at(0.1, -90)[1] * 2, t.at(0.1, 90)[1], places=3)
        self.assertAlmostEqual(t.at(0, 90)[1], 40075016.686 / (8 * 16), places=3)

    def test_the_edge_of_the_data_uses_the_nearest_pixel(self):
        only = Fake([2], lambda z, x, y: (z, x, y) if (x, y) == (1, 1) else None); t = heights.Terrain([only], raw(8, lambda z, gx, gy: gx))
        lon, lat = lonlat(2, 15.4, 12, 8); self.assertAlmostEqual(t.at(lat, lon)[0], 15, places=2)
        lon, lat = lonlat(2, 16.4, 12, 8); self.assertEqual(t.at(lat, lon), (None, None))

    def test_ends_of_the_world(self):
        t = heights.Terrain([Fake([0, 1], lambda *a: a)], raw(8, lambda z, gx, gy: 7))
        for lat, lon in ((0, 180), (0, -180), (85, 0), (-85, 179.9999)): self.assertAlmostEqual(t.at(lat, lon)[0], 7, places=2)
        for lat in (86, -86, 90, -90): self.assertEqual(t.at(lat, 0), (None, None))

    def test_memory_is_bounded(self):
        t = heights.Terrain([Fake([8], lambda *a: a)], raw(2, lambda *a: 1))
        for i in range(3 * heights.KEEP_TILES): t.at(0.5, -179 + i * 1.5)
        self.assertEqual(len(t.tiles), heights.KEEP_TILES)

    def test_distance_and_great_circle(self):
        self.assertAlmostEqual(heights.distance((0, 0), (0, 1)), 111195.08, delta=0.1); self.assertAlmostEqual(heights.distance((35.6, -82.55), (35.6, -82.55)), 0)
        a, b = (40.0, -105.0), (40.0, -80.0); d = heights.distance(a, b); lat, lon = heights.between(a, b, 0.5, d)
        self.assertGreater(lat, 40.5); self.assertAlmostEqual(lon, -92.5, places=6); self.assertAlmostEqual(heights.distance(a, (lat, lon)), d / 2, places=3)

    def test_line_spacing_and_corners(self):
        t = heights.Terrain([Fake([5], lambda *a: a)], raw(8, lambda *a: 5)); corners = [(35.0, -82.0), (35.01, -82.0), (35.01, -82.013)]; dist, high, marks, worst = heights.line(t, corners, 15)
        self.assertEqual(len(dist), len(high)); self.assertEqual(marks[0], 0); self.assertEqual(marks[-1], len(dist) - 1); self.assertEqual(len(marks), 3)
        gaps = [b - a for a, b in zip(dist, dist[1:])]; self.assertLessEqual(max(gaps), 15.0001); self.assertGreater(min(gaps), 14)
        self.assertAlmostEqual(dist[marks[1]], heights.distance(*corners[:2]), places=6)
        self.assertEqual(heights.line(t, [corners[0], corners[0]], 15)[0], [0.0, 0.0])                               # a line of no length is not an error

    def test_thinning_keeps_peaks_ends_corners_and_gaps(self):
        high = [100 + 10 * math.sin(i / 90) for i in range(9000)]; high[4321] = 999; high[77] = -50
        for i in range(6000, 6050): high[i] = None
        keep = heights.thin(high, [0, 5000, 8999], 300)
        self.assertLessEqual(len(keep), 300); self.assertGreater(len(keep), 150); self.assertEqual(keep, sorted(set(keep)))
        for i in (0, 5000, 8999, 4321, 77): self.assertIn(i, keep)
        self.assertTrue(any(high[i] is None for i in keep)); self.assertEqual(heights.thin([1, 2, 3], [0, 2], 200), [0, 1, 2])

    @unittest.skipUnless(IMAGES, 'needs Pillow with WebP')
    def test_images(self):
        # A 4 x 4 lossless WebP whose pixel (i, j) is i * 100 + j * 7.5 - 20 meters.
        webp = base64.b64decode(WEBP); size, px = heights.decode(webp); self.assertEqual(size, 4)
        self.assertEqual([px[k] * 256 + px[k + 1] + px[k + 2] / 256 - 32768 for k in range(0, 48, 3)], [i * 100 + j * 7.5 - 20 for j in range(4) for i in range(4)])
        self.assertEqual(heights.decode(png(4, lambda i, j: i * 100 + j * 7.5 - 20)), (size, px))
        for bad in (b'', b'RIFF', b'GIF89a' + bytes(20), webp[:40]):
            with self.assertRaises(Exception): heights.decode(bad)

WEBP = 'UklGRkwAAABXRUJQVlA4TEAAAAAvA8AAAH9gpm2bc2dwFNBQDlBx5B4RAkkbl/zRP4DzHz9FQxxEQ4xADliAHAIEARBrFixYsGHBggWbEf0PeoFe'

class Service(unittest.TestCase):
    """The real server. Streets: three gzipped tiles. Terrain: hand-made PNG tiles, a slope up to the east."""
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(); cls.addClassCleanup(tmp.cleanup); cls.dir = tmp.name; cls.data = os.path.join(tmp.name, 'data'); os.mkdir(cls.data)
        cls.keys = os.path.join(tmp.name, 'keys', 'keys.json'); cls.key = {}
        for app, scopes in (('all', 'tiles,heights'), ('maps', 'tiles'), ('ground', 'heights')): cls.key[app] = keytool('add', app, '--scopes', scopes, '--out', '-', keys=cls.keys).stdout.strip()
        cls.street = {(0, 0, 0): b'root', (1, 0, 0): b'northwest', (2, 1, 1): b'a street' * 50}
        write_archive(os.path.join(cls.data, 'us.pmtiles'), {k: gzip.compress(v, mtime=0) for k, v in cls.street.items()}, 0, 2, tile_type=1, tile_compression=2)
        cls.slope = {(z, x, y): png(64, lambda i, j, z=z, x=x: (x * 64 + i + .5) / (1 << z) * 10) for z in (0, 1, 2) for x in range(1 << z) for y in range(1 << z)}      # 0 to 640 m around the world
        write_archive(os.path.join(cls.data, 'terrain.pmtiles'), {k: v for k, v in cls.slope.items() if k[0] < 2}, 0, 1, tile_type=2)
        write_archive(os.path.join(cls.data, 'terrain-z12.pmtiles'), {k: v for k, v in cls.slope.items() if k[0] == 2 and k[1] < 2}, 2, 2, tile_type=2)
        cls.logfile = open(os.path.join(tmp.name, 'log'), 'w'); cls.addClassCleanup(cls.logfile.close)
        cm = api_server(cls.data, cls.keys, log=cls.logfile, ATLAS_USAGE_SECONDS='0.2'); cls.base = cm.__enter__() + V1; cls.addClassCleanup(cm.__exit__, None, None, None)
    def call(self, path, key='all', body=None, headers=None, **kw):
        head = {'Authorization': 'Bearer ' + self.key.get(key, key)} if key else {}
        status, h, b = get(self.base + path, {**head, **(headers or {})}, data=json.dumps(body).encode() if isinstance(body, dict) else body, **kw)
        return status, h, json.loads(b) if h.get('Content-Type') == 'application/json' and not h.get('Content-Encoding') else b
    def refused(self, status, code, *a, **kw):
        got, h, body = self.call(*a, **kw); self.assertEqual((got, body['error']['code']), (status, code), (a, kw)); self.assertEqual(h['Cache-Control'], 'no-store'); check(body, 'Error'); return h

    # ---- who may do what ----
    def test_health_is_the_only_thing_without_a_key(self):
        self.assertEqual(self.call('/health', key=None)[2], {'status': 'ok'})
        for path in ('/info', '/openapi.json', '/tiles/streets/0/0/0', '/styles/light', '/fonts/x/0-255.pbf', '/nothing', '/', '/health/', '/heights/line'):
            self.assertEqual(self.refused(401, 'unknown_key', path, key=None)['WWW-Authenticate'], 'Bearer')
        self.refused(401, 'unknown_key', '/heights/points', key=None, body={'points': [{'lat': 1, 'lon': 1}]})
        self.assertEqual(get(self.base.replace(V1, '') + '/us.pmtiles')[0], 401)

    def test_keys_that_are_not_right(self):
        good = self.key['all']; other = '0' * 8 if good[6:14] != '0' * 8 else '1' * 8
        for key in ('x', good[:-1], good + 'A', good.upper(), good[:-1] + ('A' if good[-1] != 'A' else 'B'), good[:6] + other + good[14:], 'atlas_' + self.key['maps'][6:14] + good[14:]): self.refused(401, 'unknown_key', '/info', key=key)
        for header in (good, 'Basic ' + good, 'Bearer', 'Bearer ' + good + ' x', ''): self.refused(401, 'unknown_key', '/info', key=None, headers={'Authorization': header})
        self.refused(401, 'unknown_key', '/info?key=' + good, key=None)                                            # never in an address, where it would be logged
        self.assertEqual(self.call('/info', key=None, headers={'Authorization': 'bearer  ' + good})[0], 200)
        c = http.client.HTTPConnection(self.base.split('/')[2], timeout=10); c.putrequest('GET', V1 + '/info')
        for k in ('x', good): c.putheader('Authorization', 'Bearer ' + k)
        c.endheaders(); self.assertEqual(c.getresponse().status, 401); c.close()

    def test_permissions(self):
        spot = {'points': [{'lat': 10, 'lon': -90}]}
        for path in ('/tiles/streets/0/0/0', '/tiles/terrain/0/0/0', '/styles/dark'): self.assertEqual(self.call(path, key='maps')[0], 200); self.refused(403, 'not_permitted', path, key='ground')
        self.refused(403, 'not_permitted', '/heights/points', key='maps', body=spot); self.refused(403, 'not_permitted', '/heights/line', key='maps', body={})
        for key in ('maps', 'ground'): self.assertEqual(self.call('/info', key=key)[2]['key']['app'], key)

    def test_a_key_works_and_stops_without_a_restart(self):
        with tempfile.TemporaryDirectory() as d:
            keys = os.path.join(d, 'keys', 'keys.json'); add = lambda app: keytool('add', app, '--scopes', 'tiles', '--out', '-', keys=keys).stdout.strip()
            with api_server(self.data, keys) as base:
                ask = lambda key: get(base + V1 + '/info', {'Authorization': 'Bearer ' + key})[0]
                self.assertEqual(ask(self.key['all']), 401); a = add('a'); self.assertEqual(ask(a), 200); b = add('b'); self.assertEqual((ask(a), ask(b)), (200, 200))
                keytool('revoke', 'a', keys=keys); self.assertEqual((ask(a), ask(b)), (401, 200))
                with open(keys, 'a') as f: f.write('oops')
                self.assertEqual((ask(a), ask(b)), (503, 503)); os.unlink(keys); self.assertEqual(ask(b), 401)      # a damaged list opens nothing
                self.assertEqual(get(base + V1 + '/health')[0], 200)

    # ---- maps ----
    def test_street_tiles(self):
        version = self.call('/info')[2]['streets']['version']; path = '/tiles/streets/2/1/1'
        status, h, body = self.call(path); self.assertEqual((status, body, h['Content-Type'], h['Content-Encoding']), (200, self.street[2, 1, 1], 'application/x-protobuf', None)); self.assertIn('no-cache', h['Cache-Control'])
        for accept, zipped in (('gzip, deflate, br', True), ('br;q=1.0, gzip;q=0.8', True), ('*', True), ('gzip;q=0', False), ('identity', False), ('gzip; q=0.0, br', False)):
            h, body = self.call(path, headers={'Accept-Encoding': accept})[1:]; self.assertEqual(h['Content-Encoding'], 'gzip' if zipped else None, accept); self.assertEqual(gzip.decompress(body) if zipped else body, self.street[2, 1, 1])
        h = self.call(f'{path}?v={version}')[1]; self.assertIn('immutable', h['Cache-Control']); self.assertIn('private', h['Cache-Control']); self.assertIn('Authorization', h['Vary'])
        self.assertIn('no-cache', self.call(f'{path}?v=old')[1]['Cache-Control'])
        self.assertEqual(self.call(path, headers={'If-None-Match': h['ETag']})[0::2], (304, b'')); self.assertEqual(self.call(path, headers={'If-None-Match': '"old"'})[0], 200)
        self.assertEqual(self.call('/tiles/streets/2/3/3')[0::2], (204, b''))                                       # nothing on the map there
        for bad in ('3/0/0', '2/4/0', '2/0/4', '99/0/0'): self.refused(404, 'no_tile', '/tiles/streets/' + bad)
        for bad in ('2/-1/0', '2/1', '2/1/1/1', '2/1/1.pbf', '2/1/x', '2/1/%31', '2/1/1/..', '2/1/999999999'): self.refused(404, 'not_found', '/tiles/streets/' + bad)

    def test_terrain_tiles(self):
        for zxy in ((0, 0, 0), (1, 1, 0), (2, 1, 3)):
            status, h, body = self.call('/tiles/terrain/%d/%d/%d' % zxy); self.assertEqual((status, body, h['Content-Type'], h['Content-Encoding']), (200, self.slope[zxy], 'image/png', None))
        self.refused(404, 'no_tile', '/tiles/terrain/2/3/0'); self.refused(404, 'no_tile', '/tiles/terrain/3/0/0')

    def test_styles(self):
        for name in ('light', 'dark'):
            s = self.call(f'/styles/{name}?base=https://example.net/maps/')[2]; v = self.call('/info')[2]['streets']['version']
            self.assertEqual(s['glyphs'], 'https://example.net/maps/fonts/{fontstack}/{range}.pbf'); [src] = s['sources'].values(); self.assertEqual({x['source'] for x in s['layers'] if 'source' in x}, set(s['sources']))
            self.assertEqual((src['tiles'], src['minzoom'], src['maxzoom']), (['https://example.net/maps/tiles/streets/{z}/{x}/{y}?v=' + v], 0, 2)); self.assertIn('&copy; OpenStreetMap contributors', src['attribution'])
        self.assertEqual(self.call('/styles/light')[2]['glyphs'], V1 + '/fonts/{fontstack}/{range}.pbf'); self.assertEqual(self.call('/styles/light?base=/maps')[2]['glyphs'], '/maps/fonts/{fontstack}/{range}.pbf')
        for bad in ('javascript:alert(1)', '//evil.example', 'https://a"b', 'https://a/{x}', 'ftp://a', 'x', '/' + 'a' * 300, 'https://a%0Ab', '/a&base=/b'): self.refused(400, 'bad_request', '/styles/light?base=' + bad)
        self.refused(404, 'not_found', '/styles/bright'); self.assertTrue(self.call('/info?base=/maps')[2]['terrain']['tiles'].startswith('/maps/tiles/terrain/{z}/{x}/{y}?v=')); self.refused(400, 'bad_request', '/info?base=x')

    def test_fonts_stay_in_their_folder(self):
        for bad in ('/fonts/Comic/0-255.pbf', '/fonts/%2e%2e/0-255.pbf', '/fonts/..%2f..%2fstyle/0-255.pbf', '/fonts/./0-255.pbf'): self.refused(404, 'no_font', bad)
        self.refused(404, 'not_found', '/fonts/a/b/0-255.pbf')
        if os.path.isdir(os.path.join(REPO, 'style', 'fonts', 'Noto Sans Regular')):
            for name in ('Noto%20Sans%20Regular', 'Noto%20Sans%20Bold', 'Noto%20Sans%20Italic'):
                status, h, body = self.call(f'/fonts/{name}/0-255.pbf'); self.assertEqual(status, 200); self.assertGreater(len(body), 10000); self.assertEqual(self.call(f'/fonts/{name}/0-255.pbf', headers={'If-None-Match': h['ETag']})[0], 304)
            self.refused(404, 'no_font', '/fonts/Noto%20Sans%20Regular/1-2.pbf')

    def test_missing_and_replaced_data(self):
        with tempfile.TemporaryDirectory() as d, api_server(d, self.keys) as base:
            ask = lambda p, **kw: get(base + V1 + p, {'Authorization': 'Bearer ' + self.key['all']}, **kw)
            info = json.loads(ask('/info')[2]); self.assertEqual((info['streets'], info['terrain']), (None, None))
            for p in ('/tiles/streets/0/0/0', '/tiles/terrain/0/0/0', '/styles/light'): self.assertEqual((ask(p)[0], json.loads(ask(p)[2])['error']['code']), (503, 'no_data'))
            self.assertEqual(ask('/heights/points', data=b'{"points":[{"lat":1,"lon":1}]}')[0], 503); path = os.path.join(d, 'us.pmtiles'); seen = set()
            for mark in ('one', 'two'):
                write_archive(path + '.new', {(0, 0, 0): fake_tile(0, 0, 0, mark=mark)}, 0, 0, metadata={'built': mark}, tile_type=1); os.replace(path + '.new', path)
                self.assertEqual(ask('/tiles/streets/0/0/0')[2], fake_tile(0, 0, 0, mark=mark)); seen.add(json.loads(ask('/info')[2])['streets']['version'])
            self.assertEqual(len(seen), 2)
            with open(path, 'wb') as f: f.write(b'not a map')
            self.assertEqual(ask('/tiles/streets/0/0/0')[0], 503)
            write_archive(os.path.join(d, 'terrain-z12.pmtiles'), {(12, 0, 0): b'x'}, 12, 12); self.assertIsNone(json.loads(ask('/info')[2])['terrain'])      # the detail pack alone is not a map

    # ---- heights ----
    @unittest.skipUnless(IMAGES, 'needs Pillow with WebP')
    def test_heights_at_places(self):
        body = self.call('/heights/points', body={'points': [{'lat': 0.5, 'lon': -90}, {'lat': -40, 'lon': 90}, {'lat': 89, 'lon': 0}]})[2]; check(body, 'Heights')
        self.assertEqual(body['heights_m'], [160.0, 480.0, None]); self.assertGreater(body['resolution_m'], 200000)

    @unittest.skipUnless(IMAGES, 'needs Pillow with WebP')
    def test_heights_along_a_line(self):
        line = [{'lat': 0, 'lon': -91}, {'lat': 0, 'lon': -90}, {'lat': 0, 'lon': -89}]; body = self.call('/heights/line', body={'line': line, 'step_m': 1000})[2]; check(body, 'Line')
        self.assertAlmostEqual(body['length_m'], 2 * 111195.1, delta=0.5); self.assertEqual(body['samples'], 225); self.assertEqual(len(body['heights_m']), 225); self.assertEqual(len(body['corners_m']), 3)
        self.assertAlmostEqual(body['heights_m'][0], (180 - 91) / 360 * 640, delta=0.06); self.assertAlmostEqual(body['heights_m'][-1], (180 - 89) / 360 * 640, delta=0.06); self.assertEqual(body['heights_m'], sorted(body['heights_m']))
        z = self.call('/heights/line', body={'line': line, 'max_points': 200}, headers={'Accept-Encoding': 'gzip'}); body = json.loads(gzip.decompress(z[2])); self.assertEqual(body['samples'], 2 * math.ceil(111195.08 / 15) + 1); self.assertLessEqual(len(body['heights_m']), 200)
        self.refused(400, 'too_long', '/heights/line', body={'line': [{'lat': 0, 'lon': 0}, {'lat': 0, 'lon': 5}]})

    def test_requests_that_make_no_sense(self):
        p = {'lat': 1, 'lon': 1}
        for path, body in [('/heights/points', b) for b in (b'', b'x', b'[]', b'\xff', b'[' * 5000, {}, {'points': []}, {'points': [p] * 1001}, {'points': {}}, {'points': [[1, 1]]}, {'points': [{'lat': 1}]}, {'points': [dict(p, alt=3)]}, {'points': [{'lat': 91, 'lon': 0}]},
                {'points': [{'lat': 0, 'lon': -181}]}, {'points': [{'lat': '1', 'lon': 1}]}, {'points': [{'lat': True, 'lon': 1}]}, b'{"points":[{"lat":NaN,"lon":1}]}', b'{"points":[{"lat":1e999,"lon":1}]}', {'points': [p], 'step_m': 15})] + [
                ('/heights/line', b) for b in ({'line': [p]}, {'line': [p] * 101}, {'line': [p, p], 'step_m': 1}, {'line': [p, p], 'step_m': '15'}, {'line': [p, p], 'max_points': 10}, {'line': [p, p], 'max_points': 200.5}, {'line': [p, p], 'max_points': True}, {'line': [p, p], 'steps': 3})]:
            self.refused(400, 'bad_request', path, body=body)
        self.refused(413, 'too_large', '/heights/points', body=b' ' * (128 << 10) + b' '); self.refused(405, 'wrong_method', '/heights/points'); self.assertEqual(self.refused(405, 'wrong_method', '/info', body=b'{}')['Allow'], 'GET')
        self.refused(401, 'unknown_key', '/heights/points', key=None, body=b' ' * 100000)                            # the answer arrives although the body was not wanted
        c = http.client.HTTPConnection(self.base.split('/')[2], timeout=10); c.request('POST', V1 + '/heights/points', iter([b'{}']), {'Authorization': 'Bearer ' + self.key['all'], 'Transfer-Encoding': 'chunked'}, encode_chunked=True)
        self.assertEqual(c.getresponse().status, 411); c.close(); self.assertEqual(self.call('/info', method='PUT', body=b'{}')[0], 501)

    # ---- what is written down ----
    def test_the_log_holds_counts_and_no_places_or_keys(self):
        self.call('/heights/points', body={'points': [{'lat': 12.345678, 'lon': -98.765432}]}); self.call('/tiles/streets/2/1/1?v=mark'); self.call('/info', key='wrong'); time.sleep(0.5); log = read(self.logfile.name)
        self.assertRegex(log, r'usage: all/[0-9a-f]{8} v1 last=\S+Z .*heights=\d'); self.assertRegex(log, r'usage: all/\S+ .*tiles=\d'); self.assertRegex(log, r'usage: no-key v1 .*refused=\d')
        for secret in ['12.345', '98.765', 'streets/', 'v=mark', '127.0.0.1'] + list(self.key.values()): self.assertNotIn(secret, log)
        self.assertNotRegex(log, r'(?i)traceback|error')

    def test_starting_looks_up_no_names(self):
        from unittest import mock
        with mock.patch('socket.getfqdn', side_effect=AssertionError('a name lookup')): api.Server(('127.0.0.1', 0), self.data, self.keys).server_close()

    def test_many_at_once(self):
        out = []; work = lambda: out.append(self.call('/tiles/streets/2/1/1')[0]); ts = [threading.Thread(target=work) for _ in range(60)]
        for t in ts: t.start()
        for t in ts: t.join()
        self.assertEqual(out, [200] * 60)

    # ---- the contract ----
    def test_answers_match_the_contract(self):
        check(self.call('/info')[2], 'Info'); self.assertEqual(self.call('/openapi.json')[2], CONTRACT)

CONTRACT = json.loads(read('api', 'openapi.json'))
def check(value, schema, at='answer'):
    """Enough of JSON Schema for the contract: every field in an answer has to be described there."""
    s = CONTRACT['components']['schemas'][schema] if isinstance(schema, str) else schema
    if '$ref' in s: return check(value, s['$ref'].rsplit('/', 1)[1], at)
    if 'const' in s: assert value == s['const'], at
    kinds = s.get('type', []); kinds = [kinds] if isinstance(kinds, str) else kinds; is_a = {'object': dict, 'array': list, 'string': str, 'integer': int, 'number': (int, float), 'null': type(None)}
    assert not kinds or any(isinstance(value, is_a[k]) and not isinstance(value, bool) for k in kinds), f'{at}: {value!r} is not {kinds}'
    if isinstance(value, dict):
        assert set(s.get('required', [])) <= set(value) <= set(s['properties']), f"{at}: {sorted(value)} against {sorted(s['properties'])}"
        for k, v in value.items(): check(v, s['properties'][k], f'{at}.{k}')
    if isinstance(value, list):
        for i, v in enumerate(value): check(v, s['items'], f'{at}[{i}]')

class Contract(unittest.TestCase):
    def test_every_address_is_served_and_every_served_address_is_described(self):
        served = {(m, scope, kind_fn) for m, _, scope, _, kind_fn in api.Handler.ROUTES}; described = set(); samples = {'z': '1', 'x': '1', 'y': '1', 'name': 'light', 'range': '0-255'}
        for path, ops in CONTRACT['paths'].items():
            for method, op in ops.items():
                if path == '/health': self.assertEqual(op['security'], []); continue
                address = V1 + re.sub(r'\{(\w+)\}', lambda m: samples[m.group(1)], path); hits = [r for r in api.Handler.ROUTES if r[0] == method.upper() and r[1].fullmatch(address)]
                self.assertEqual(len(hits), 1, path); self.assertEqual(hits[0][2], op.get('x-permission'), path); described.add((hits[0][0], hits[0][2], hits[0][4]))
                self.assertNotIn('security', op); self.assertIn('401', op['responses']); self.assertEqual('403' in op['responses'], 'x-permission' in op, path)
        self.assertEqual(described, served); self.assertEqual({r[2] for r in api.Handler.ROUTES} - {None}, set(keylib.SCOPES))

    def test_limits_and_error_codes(self):
        p = CONTRACT['paths']; points = p['/heights/points']['post']['requestBody']['content']['application/json']['schema']['properties']['points']; line = p['/heights/line']['post']['requestBody']['content']['application/json']['schema']['properties']
        self.assertEqual((points['maxItems'], line['line']['maxItems']), (api.MAX_POINTS, api.MAX_CORNERS)); self.assertEqual((line['step_m']['minimum'], line['step_m']['maximum'], line['step_m']['default'], line['max_points']['minimum']), (api.MIN_STEP_M, api.MAX_STEP_M, api.STEP_M, api.MIN_KEPT))
        self.assertIn(f'{api.MAX_LINE_M // 1000} km', line['line']['description']); text = CONTRACT['components']['schemas']['Error']['properties']['error']['properties']['code']['description']
        for code in set(re.findall(r"Problem\(\d+, '(\w+)'", read('api', 'server.py'))) | {'internal'}: self.assertRegex(text, rf'\b{code}\b')

    def test_styles_use_only_the_promised_layers_and_fonts(self):
        fonts = next(p for p in CONTRACT['paths']['/fonts/{name}/{range}.pbf']['get']['parameters'] if p['name'] == 'name')['schema']['enum']
        for name in ('light', 'dark'):
            text = read('style', f'api-{name}.json'); s = json.loads(text); self.assertGreater(len(s['layers']), 40)
            self.assertLessEqual({x['source-layer'] for x in s['layers'] if 'source-layer' in x}, set(CONTRACT['x-street-layers'])); self.assertEqual({x['source'] for x in s['layers'] if x['type'] != 'background'}, {'streets'})
            self.assertLessEqual({f for x in s['layers'] for f in x.get('layout', {}).get('text-font', [])}, set(fonts)); self.assertNotIn('sprite', s); self.assertNotRegex(text, r'"(icon-image|[a-z]+-pattern)"')
            self.assertEqual(re.findall(r'https?://[^"]+', text), [s['metadata']['derived-from']])                 # a note on where it came from; nothing to load

if __name__ == '__main__':
    unittest.main()
