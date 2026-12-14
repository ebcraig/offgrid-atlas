"""scripts/range_server.py, run for real on a spare port against a temporary folder."""
import json, os, socket, tempfile, unittest
from helpers import PLACES, atlas_server, fake_tile, get, get_json, http_stub, write_archive, write_places

class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = tmp.name
    def path(self, *parts): return os.path.join(self.dir, *parts)
    def serve(self, **kw):
        cm = atlas_server(self.dir, **kw); base = cm.__enter__(); self.addCleanup(cm.__exit__, None, None, None); return base

class EmptyFolder(Case):
    def test_everything_reports_missing(self):
        base = self.serve()
        self.assertEqual(get_json(base + '/status'), (200, {'tiles': False, 'search': False, 'search_meta': None, 'routing': False, 'terrain': None}))
        status, body = get_json(base + '/search?q=asheville'); self.assertEqual(status, 503); self.assertIn('build-search.sh', body['error'])
        status, body = get_json(base + '/route?point=1,2&point=3,4&profile=car'); self.assertEqual(status, 503); self.assertIn('graphhopper.sh serve', body['error'])
        self.assertEqual(get_json(base + '/terrain/0/0/0.webp'), (404, {'error': 'no such terrain tile'}))
        self.assertEqual(get(base + '/us.pmtiles')[0], 404)

    def test_street_map_in_place(self):
        open(self.path('us.pmtiles'), 'wb').close()
        self.assertTrue(get_json(self.serve() + '/status')[1]['tiles'])

    def test_listens_on_this_machine_only(self):
        base = self.serve(); port = int(base.rsplit(':', 1)[1])
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:      # no packet is sent: this only asks which address would be used
            try: s.connect(('192.0.2.1', 9)); mine = s.getsockname()[0]
            except OSError: self.skipTest('no network address besides loopback')
        if mine.startswith('127.'): self.skipTest('no network address besides loopback')
        with self.assertRaises(OSError): socket.create_connection((mine, port), timeout=2).close()

class StaticFiles(Case):
    def setUp(self):
        super().setUp(); self.data = bytes(range(256)) * 40
        with open(self.path('map.pmtiles'), 'wb') as f: f.write(self.data)
        os.mkdir(self.path('viewer'))
        with open(self.path('viewer', 'index.html'), 'w') as f: f.write('<!doctype html><title>map</title>')
        self.base = self.serve(); self.url = self.base + '/map.pmtiles'

    def test_whole_file(self):
        status, headers, body = get(self.url)
        self.assertEqual((status, body), (200, self.data)); self.assertEqual(headers['Accept-Ranges'], 'bytes'); self.assertEqual(headers['Content-Length'], str(len(self.data)))
        self.assertEqual(headers['Access-Control-Allow-Origin'], '*')

    def test_byte_ranges(self):
        n = len(self.data)
        for rng, start, end in (('bytes=0-0', 0, 0), ('bytes=0-126', 0, 126), ('bytes=16384-16400', None, None), ('bytes=5000-5999', 5000, 5999), (f'bytes={n - 1}-', n - 1, n - 1),
                                ('bytes=10000-', 10000, n - 1), ('bytes=-10', n - 10, n - 1), ('bytes=-999999', 0, n - 1), ('bytes=9000-999999', 9000, n - 1)):
            status, headers, body = get(self.url, {'Range': rng})
            if start is None:
                self.assertEqual(status, 416, rng); self.assertEqual(headers['Content-Range'], f'bytes */{n}'); continue
            self.assertEqual(status, 206, rng); self.assertEqual(body, self.data[start:end + 1], rng)
            self.assertEqual(headers['Content-Range'], f'bytes {start}-{end}/{n}', rng); self.assertEqual(headers['Content-Length'], str(end - start + 1), rng)

    def test_ranges_past_the_end(self):
        for rng in (f'bytes={len(self.data)}-', 'bytes=20000-30000', 'bytes=7-3'):
            status, headers, body = get(self.url, {'Range': rng})
            self.assertEqual((status, body), (416, b''), rng); self.assertEqual(headers['Content-Range'], f'bytes */{len(self.data)}')

    def test_a_range_that_cannot_be_read_gets_the_whole_file(self):
        for rng in ('bytes=-', 'bytes=abc', 'items=0-5', 'bytes', ''):
            status, _, body = get(self.url, {'Range': rng})
            self.assertEqual((status, body), (200, self.data), repr(rng))

    def test_many_ranged_requests_on_one_server(self):
        for i in range(300):                                    # a map view makes hundreds of these; none may leave a file open
            self.assertEqual(get(self.url, {'Range': f'bytes={i}-{i + 9}'})[2], self.data[i:i + 10])

    def test_pages_and_missing_files(self):
        status, headers, body = get(self.base + '/viewer/'); self.assertEqual(status, 200); self.assertIn(b'<title>map</title>', body); self.assertIn('text/html', headers['Content-Type'])
        self.assertEqual(get(self.base + '/viewer/nope.js')[0], 404)

    def test_nothing_outside_the_folder(self):
        secret = self.dir + '-outside.txt'
        with open(secret, 'w') as f: f.write('outside'); self.addCleanup(os.remove, secret)
        name = os.path.basename(secret)
        for p in (f'/../{name}', f'/..%2f{name}', f'/viewer/../../{name}', f'/%2e%2e/{name}', f'//{name}'):
            status, _, body = get(self.base + p)
            self.assertEqual(status, 404, p); self.assertNotIn(b'outside', body)

class Terrain(Case):
    def base_set(self, name='terrain.pmtiles', mark=''):
        tiles = {(z, x, y): fake_tile(z, x, y, mark=mark) for z in (0, 1) for x in range(1 << z) for y in range(1 << z) if (z, x, y) != (1, 1, 0)}
        write_archive(self.path(name), tiles, 0, 1, bounds=(-125.5, 24.0, -66.5, 49.8)); return tiles
    def detail_pack(self):
        tiles = {(2, x, y): fake_tile(2, x, y) for x in range(4) for y in range(4) if x != 0}
        write_archive(self.path('terrain-z12.pmtiles'), tiles, 2, 2); return tiles

    def test_base_set(self):
        tiles = self.base_set(); base = self.serve()
        self.assertEqual(get_json(base + '/status')[1]['terrain'], {'maxzoom': 1, 'bounds': [-125.5, 24.0, -66.5, 49.8]})
        for (z, x, y), want in tiles.items():
            status, headers, body = get(f'{base}/terrain/{z}/{x}/{y}.webp')
            self.assertEqual((status, body), (200, want)); self.assertEqual(headers['Content-Type'], 'image/webp'); self.assertEqual(headers['Cache-Control'], 'max-age=86400')
        self.assertEqual(get(base + '/terrain/1/0/1')[2], tiles[1, 0, 1])                         # the extension is optional
        for p in ('1/1/0.webp', '2/0/0.webp', '1/2/0.webp', '30/0/0.webp', '0/0', 'a/b/c.webp', '0/0/0.webp/extra', '-1/0/0.webp'):
            self.assertEqual(get_json(f'{base}/terrain/{p}'), (404, {'error': 'no such terrain tile'}), p)

    def test_detail_pack_stacks_on_the_base(self):
        low = self.base_set(); high = self.detail_pack(); base = self.serve()
        self.assertEqual(get_json(base + '/status')[1]['terrain'], {'maxzoom': 2, 'bounds': [-125.5, 24.0, -66.5, 49.8]})
        self.assertEqual(get(base + '/terrain/2/3/3.webp')[2], high[2, 3, 3]); self.assertEqual(get(base + '/terrain/1/0/0.webp')[2], low[1, 0, 0])
        self.assertEqual(get(base + '/terrain/2/0/0.webp')[0], 404)

    def test_detail_pack_alone_is_not_a_map(self):
        self.detail_pack(); base = self.serve()
        self.assertIsNone(get_json(base + '/status')[1]['terrain']); self.assertEqual(get(base + '/terrain/2/3/3.webp')[0], 404)

    def test_files_can_come_and_go_while_serving(self):
        base = self.serve(); self.assertIsNone(get_json(base + '/status')[1]['terrain'])
        first = self.base_set(); self.assertEqual(get(base + '/terrain/0/0/0.webp')[2], first[0, 0, 0])
        self.base_set(name='new.pmtiles', mark='rebuilt'); os.replace(self.path('new.pmtiles'), self.path('terrain.pmtiles'))
        self.assertEqual(get(base + '/terrain/0/0/0.webp')[2], fake_tile(0, 0, 0, mark='rebuilt'))
        self.detail_pack(); self.assertEqual(get_json(base + '/status')[1]['terrain']['maxzoom'], 2)
        os.remove(self.path('terrain.pmtiles'))
        self.assertIsNone(get_json(base + '/status')[1]['terrain']); self.assertEqual(get(base + '/terrain/0/0/0.webp')[0], 404)

    def test_a_file_that_is_not_an_archive(self):
        for junk in (b'', b'not a pmtiles file at all' * 100):
            with open(self.path('terrain.pmtiles'), 'wb') as f: f.write(junk)
            base = self.serve()
            self.assertIsNone(get_json(base + '/status')[1]['terrain']); self.assertEqual(get(base + '/terrain/0/0/0.webp')[0], 404)

class Search(Case):
    def setUp(self):
        super().setUp(); write_places(self.path('search', 'places.sqlite'), PLACES); self.base = self.serve()

    def test_status(self):
        s = get_json(self.base + '/status')[1]
        self.assertTrue(s['search']); self.assertEqual(s['search_meta'], {'built': '2026-01-02 03:04:05'})

    def test_results(self):
        status, rows = get_json(self.base + '/search?q=north+main+street+asheville')
        self.assertEqual(status, 200); self.assertEqual(rows[0]['label'], 'North Main Street, Asheville, Buncombe County, NC'); self.assertEqual(set(rows[0]), {'id', 'label', 'cls', 'lat', 'lon'})
        self.assertEqual(get_json(self.base + '/search?q=O%27Hare')[1][0]['cls'], 'aeroway:aerodrome')
        self.assertEqual(get_json(self.base + '/search?q=springfield&lat=37&lon=-93&limit=1')[1], [{'id': 6, 'label': 'Springfield, Greene County, MO', 'cls': 'place:city', 'lat': 37.21, 'lon': -93.29}])
        self.assertEqual(get_json(self.base + '/search?q=35.5951,-82.5515')[1][0]['cls'], 'coordinate')

    def test_nothing_found(self):
        for q in ('/search', '/search?q=', '/search?q=zzzzqqq', '/search?q=%22'):
            self.assertEqual(get_json(self.base + q), (200, []), q)

    def test_bad_numbers_get_an_error_and_the_server_carries_on(self):
        for q in ('/search?q=asheville&limit=many', '/search?q=asheville&lat=north&lon=-82'):
            status, body = get_json(self.base + q); self.assertGreaterEqual(status, 400, q); self.assertIn('error', body)
        self.assertEqual(get_json(self.base + '/search?q=asheville')[0], 200)

    def test_searching_leaves_the_index_as_it_was(self):
        before = os.stat(self.path('search', 'places.sqlite')); get(self.base + '/search?q=asheville'); get(self.base + '/status')
        self.assertEqual(sorted(os.listdir(self.path('search'))), ['places.sqlite'])                 # no journal or wal files beside it
        after = os.stat(self.path('search', 'places.sqlite')); self.assertEqual((before.st_size, before.st_mtime), (after.st_size, after.st_mtime))

class Routing(Case):
    def test_proxy(self):
        route = {'paths': [{'distance': 1234.5, 'time': 99000, 'points': {'type': 'LineString', 'coordinates': [[-77.0, 38.9], [-77.1, 38.95]]}}]}
        def engine(path):
            if path == '/info': return 200, 'application/json', b'{"version": "11.1"}'
            if 'profile=boat' in path: return 400, 'application/json', b'{"message": "The requested profile \'boat\' does not exist"}'
            return 200, 'application/json', json.dumps(route).encode()
        with http_stub(engine) as (gh, seen):
            base = self.serve(graphhopper=gh)
            self.assertTrue(get_json(base + '/status')[1]['routing'])
            self.assertEqual(get_json(base + '/route?point=38.9,-77.0&point=38.95,-77.1&profile=foot'), (200, route))
            sent = seen[-1]; self.assertTrue(sent.startswith('/route?point=38.9,-77.0&point=38.95,-77.1&profile=foot&'), sent)
            for extra in ('points_encoded=false', 'instructions=true', 'locale=en'): self.assertIn(extra, sent)
            status, body = get_json(base + '/route?point=1,2&point=3,4&profile=boat')      # the engine's own errors pass through
            self.assertEqual(status, 400); self.assertIn('boat', body['message'])

    def test_engine_that_is_up_but_not_ready(self):
        with http_stub(lambda path: (503, 'text/plain', b'loading')) as (gh, _):
            self.assertFalse(get_json(self.serve(graphhopper=gh) + '/status')[1]['routing'])

if __name__ == '__main__':
    unittest.main()
