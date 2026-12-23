#!/usr/bin/env python3
"""The map API: street and terrain tiles, map styles, fonts and ground heights for other programs, each with its own key.
  /api/v1/health                          up or not; the only address that needs no key
  /api/v1/info?base=...                   what is in place: data versions, zooms, coverage, credits, limits
  /api/v1/openapi.json                    the contract, api/openapi.json
  /api/v1/tiles/streets/{z}/{x}/{y}       vector tiles out of us.pmtiles
  /api/v1/tiles/terrain/{z}/{x}/{y}       elevation tiles out of terrain.pmtiles and terrain-z12.pmtiles
  /api/v1/styles/{light|dark}?base=...    a MapLibre style for the street tiles
  /api/v1/fonts/{name}/{range}.pbf        the letters it uses
  /api/v1/heights/points, /heights/line   (POST) ground height at places and along lines
Usage: python3 api/server.py [port] [data folder]   (default 8766, current directory)
Listens on 127.0.0.1 only; HOST=0.0.0.0 opens it to the network. It speaks plain HTTP and a key travels in every request,
so put it behind something that speaks HTTPS before anything on another machine calls it.
Keys come from ATLAS_KEYS_FILE (default keys/keys.json in the checkout); api/keys.py makes and revokes them.
Nothing about a request is logged but counts: no places, no tile numbers. See docs/api.md."""
import collections, gzip, hashlib, http.server, json, math, os, re, signal, socket, socketserver, sys, threading, time, traceback, urllib.parse
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, 'scripts')]
import heights, keys as keylib, pmtileslib

PREFIX = '/api/v1'
FILES = {'streets': ('us.pmtiles',), 'terrain': ('terrain.pmtiles', 'terrain-z12.pmtiles')}    # the base set first, then its detail pack
STREET_CREDIT = ('<a href="https://openmaptiles.org/" target="_blank">&copy; OpenMapTiles</a> '
                 '<a href="https://www.openstreetmap.org/copyright" target="_blank">&copy; OpenStreetMap contributors</a>')
TERRAIN_CREDIT = '<a href="https://mapterhorn.com/attribution" target="_blank">&copy; Mapterhorn</a>'
STEP_M, MIN_STEP_M, MAX_STEP_M = 15, 5, 1000        # 15 m is what the finest terrain resolves at 38 degrees north
MAX_LINE_M, MAX_CORNERS, MAX_POINTS, MIN_KEPT, MAX_BODY = 500_000, 100, 1000, 200, 128 << 10
HEIGHTS_AT_ONCE = 2                                 # each one keeps a processor core busy
YEAR = 31536000

class Problem(Exception):
    """An answer other than the one asked for: HTTP status, a code for programs, a sentence for people."""
    def __init__(self, status, code, message, **headers): super().__init__(code); self.status = status; self.code = code; self.message = message; self.headers = headers

class Layer:
    """The archives behind one set of tiles, opened together, and a version that changes when their contents do."""
    def __init__(self, paths):
        self.readers = [pmtileslib.Reader(p, keep_dirs=48) for p in paths]; h = hashlib.sha256()
        for r, p in zip(self.readers, paths):
            # Header, root directory and metadata hold every size, count and build date, so two houses with the same
            # files agree on the version and nobody has to read tens of gigabytes to find it.
            f = r.header; h.update(str(os.path.getsize(p)).encode())
            for off, n in ((0, pmtileslib.HEADER_LEN), (f['root_offset'], f['root_length']), (f['metadata_offset'], f['metadata_length'])): h.update(os.pread(r.fd, n, off))
        self.version = h.hexdigest()[:12]; self.min_zoom = min(r.header['min_zoom'] for r in self.readers); self.max_zoom = max(r.header['max_zoom'] for r in self.readers)
        self.bounds = self.readers[0].header['bounds']; self.heights = heights.Terrain(self.readers)
    def tile(self, z, x, y):
        for r in self.readers:
            body = r.tile(z, x, y)
            if body is not None: return body, r.content_type, r.header['tile_compression'] == 2
        return None, None, False

class Atlas:
    """The map files in place right now. They are looked at on every request, so new data needs no restart."""
    def __init__(self, folder): self.folder = folder; self.lock = threading.Lock(); self.open = {}
    def layer(self, name):
        """The Layer, or None while its base file is missing or unreadable."""
        paths = [os.path.join(self.folder, f) for f in FILES[name]]; seen = []
        for p in paths:
            try: st = os.stat(p); seen.append((st.st_ino, st.st_size, st.st_mtime_ns))
            except OSError: seen.append(None)
        with self.lock:
            if self.open.get(name, (None, None))[0] != seen:
                try: layer = Layer([p for p, s in zip(paths, seen) if s]) if seen[0] else None
                except Exception as e: layer = None; print(f'data: {name} cannot be read: {type(e).__name__}', flush=True)
                self.open[name] = (seen, layer)
            return self.open[name][1]
    def need(self, name):
        layer = self.layer(name)
        if layer is None: raise Problem(503, 'no_data', f'There is no {name} map on this server.')
        return layer

class Usage:
    """How often each key called what, as one log line per key and hour. Counts only."""
    def __init__(self, every): self.every = every; self.lock = threading.Lock(); self.counts = collections.defaultdict(collections.Counter); self.last = {}
    def add(self, who, what):
        with self.lock: self.counts[who][what] += 1; self.last[who] = time.time()
    def write(self):
        with self.lock: counts, self.counts = self.counts, collections.defaultdict(collections.Counter); last, self.last = self.last, {}
        for who, c in sorted(counts.items()):
            print(f"usage: {who} v1 last={time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(last[who]))} " + ' '.join(f'{k}={n}' for k, n in sorted(c.items())), flush=True)
    def run(self):
        while True: time.sleep(self.every); self.write()

def number(v, what, low, high):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not low <= v <= high: raise Problem(400, 'bad_request', f'{what} must be a number from {low} to {high}.')
    return v
def places(body, field, least, most):
    got = body.get(field)
    if not isinstance(got, list) or not least <= len(got) <= most: raise Problem(400, 'bad_request', f'{field} must be a list of {least} to {most} places.')
    if not all(isinstance(p, dict) and set(p) == {'lat', 'lon'} for p in got): raise Problem(400, 'bad_request', f'Each of the {field} must be an object with lat and lon.')
    return [(number(p['lat'], 'lat', -90, 90), number(p['lon'], 'lon', -180, 180)) for p in got]

def can_read_images():
    try: from PIL import features
    except ImportError: return False
    return features.check('webp')
def takes_gzip(header):
    """Whether an Accept-Encoding header allows gzip."""
    for part in (header or '').lower().split(','):
        name, _, q = part.partition(';')
        if name.strip() in ('gzip', '*'): return q.replace(' ', '') not in ('q=0', 'q=0.0', 'q=0.00', 'q=0.000')      # all the zeros HTTP allows
    return False

class Server(socketserver.ThreadingTCPServer):
    # Not http.server's own class: that one looks up this machine's name before it starts, which took a Mac half a minute.
    daemon_threads = True; allow_reuse_address = True; request_queue_size = 64
    def __init__(self, address, folder, keyfile, usage_every=3600):
        super().__init__(address, Handler); self.atlas = Atlas(folder); self.keys = keylib.Keys(keyfile); self.keylock = threading.Lock()
        self.usage = Usage(usage_every); self.heights = threading.BoundedSemaphore(HEIGHTS_AT_ONCE); self.images = can_read_images()
        fonts = os.path.join(ROOT, 'style', 'fonts'); self.fonts = {f: os.path.join(fonts, f) for f in (os.listdir(fonts) if os.path.isdir(fonts) else [])}
        self.styles = {}
        for name in ('light', 'dark'):
            with open(os.path.join(ROOT, 'style', f'api-{name}.json'), encoding='utf-8') as f: self.styles[name] = json.load(f)
        with open(os.path.join(HERE, 'openapi.json'), 'rb') as f: self.contract = f.read()
    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, socket.timeout)): log_fault()     # those two: the caller went away

def log_fault():
    # Where it broke, never the message: that can quote a place out of a request.
    kind, _, tb = sys.exc_info(); last = traceback.extract_tb(tb)[-1]; print(f'error: {kind.__name__} at {os.path.basename(last.filename)}:{last.lineno}', flush=True)

class Handler(http.server.BaseHTTPRequestHandler):
    server_version = 'offgrid-atlas'; sys_version = ''; timeout = 30
    # (method, address, permission, what usage calls it, method below)
    ROUTES = [(m, re.compile(PREFIX + p), scope, kind, fn) for m, p, scope, kind, fn in (
        ('GET', r'/info', None, 'info', 'info'), ('GET', r'/openapi\.json', None, 'info', 'openapi'),
        ('GET', r'/tiles/(streets|terrain)/(\d{1,2})/(\d{1,8})/(\d{1,8})', 'tiles', 'tiles', 'tile'),
        ('GET', r'/styles/(light|dark)', 'tiles', 'styles', 'style'), ('GET', r'/fonts/([^/]+)/(\d{1,5})-(\d{1,5})\.pbf', 'tiles', 'fonts', 'font'),
        ('POST', r'/heights/points', 'heights', 'heights', 'points'), ('POST', r'/heights/line', 'heights', 'heights', 'line'))]

    def do_GET(self): self.answer('GET')
    def do_POST(self): self.answer('POST')
    def answer(self, method):
        self.who = None; self.unread = method == 'POST'
        try:
            try: url = urllib.parse.urlsplit(self.path)
            except ValueError: raise Problem(400, 'bad_request', 'This is not an address.') from None
            if method == 'GET' and url.path == PREFIX + '/health': return self.send(200, b'{"status": "ok"}', 'application/json', {'Cache-Control': 'no-store'})
            entry = self.key(); hits = [(r, m) for r in self.ROUTES for m in [r[1].fullmatch(url.path)] if m]
            if not hits: raise Problem(404, 'not_found', 'There is nothing at this address.')
            hits = [h for h in hits if h[0][0] == method]
            if not hits: raise Problem(405, 'wrong_method', 'This address answers to another method.', Allow='POST' if method == 'GET' else 'GET')
            (_, _, scope, kind, fn), m = hits[0]
            if scope and scope not in entry['scopes']: raise Problem(403, 'not_permitted', f'This key does not have the {scope} permission.')
            self.server.usage.add(self.who, kind); getattr(self, fn)(m, urllib.parse.parse_qs(url.query, keep_blank_values=True), entry)
        except Problem as p:
            if p.status in (401, 403): self.server.usage.add(self.who or 'no-key', 'refused')
            self.drain(); self.send(p.status, json.dumps({'error': {'code': p.code, 'message': p.message}}).encode(), 'application/json', {'Cache-Control': 'no-store', **p.headers})
        except (ConnectionError, socket.timeout): raise
        except Exception:
            log_fault(); self.send(500, b'{"error": {"code": "internal", "message": "Something went wrong here."}}', 'application/json', {'Cache-Control': 'no-store'})
    def key(self):
        """The list's entry for this request's key. Checked before anything else, so a stranger learns nothing."""
        with self.server.keylock: self.server.keys.refresh(); known = self.server.keys
        if not known.ok: raise Problem(503, 'no_keys', 'The list of keys cannot be read.')
        given = self.headers.get_all('Authorization') or []; m = re.fullmatch(r'(?i:bearer) +(\S+)', given[0].strip()) if len(given) == 1 else None
        entry = known.check(m.group(1)) if m else None
        if entry is None: raise Problem(401, 'unknown_key', 'This needs a key: Authorization: Bearer <key>.', **{'WWW-Authenticate': 'Bearer'})
        self.who = f"{entry['app']}/{entry['id']}"; return entry

    # ---- maps ----
    def base(self, query):
        """What addresses in an answer start with: an app that passes requests on gives its own address here."""
        base = query.get('base', [PREFIX])
        if len(base) != 1 or len(base[0]) > 200 or not re.fullmatch(r'(https?://[A-Za-z0-9.-]+(:\d{1,5})?)?(/[A-Za-z0-9._~/-]*)?', base[0]) or base[0].startswith('//'):
            raise Problem(400, 'bad_request', 'base must be a web address or a path, such as https://example.net/maps.')
        return base[0].rstrip('/')
    def info(self, m, query, entry):
        base = self.base(query)
        def about(name):
            layer = self.server.atlas.layer(name)
            return layer and {'version': layer.version, 'min_zoom': layer.min_zoom, 'max_zoom': layer.max_zoom, 'bounds': layer.bounds, 'tiles': self.tile_address(name, layer, base)}
        streets, terrain = about('streets'), about('terrain')
        if streets: streets['credit'] = STREET_CREDIT
        if terrain: terrain.update(credit=TERRAIN_CREDIT, encoding='terrarium', tile_size=512)
        self.send_json({'api': 'v1', 'key': {'app': entry['app'], 'id': entry['id'], 'permissions': entry['scopes']}, 'streets': streets, 'terrain': terrain,
                        'limits': {'points': MAX_POINTS, 'line_corners': MAX_CORNERS, 'line_m': MAX_LINE_M, 'step_m': [MIN_STEP_M, MAX_STEP_M]}})
    def openapi(self, m, query, entry): self.send(200, self.server.contract, 'application/json', {'Cache-Control': 'private, max-age=300'})
    @staticmethod
    def tile_address(name, layer, base): return f'{base}/tiles/{name}/{{z}}/{{x}}/{{y}}?v={layer.version}'
    def tile(self, m, query, entry):
        name = m.group(1); z, x, y = (int(m.group(i)) for i in (2, 3, 4)); layer = self.server.atlas.need(name)
        if not layer.min_zoom <= z <= layer.max_zoom or x >= 1 << z or y >= 1 << z: raise Problem(404, 'no_tile', 'There is no tile with these numbers.')
        # An address with the current version never changes its answer. Without one, or with an old one, ask again each time.
        head = {'Cache-Control': f'private, max-age={YEAR}, immutable' if query.get('v') == [layer.version] else 'private, no-cache', 'ETag': f'"{layer.version}"'}
        if self.headers.get('If-None-Match') == head['ETag']: return self.send(304, None, None, head)
        body, ctype, zipped = layer.tile(z, x, y)
        if body is None:
            # Street tiles are missing where the map is empty, which is an answer. Terrain tiles are images and cannot be empty.
            if name == 'streets': return self.send(204, None, None, head)
            raise Problem(404, 'no_tile', 'There is no terrain here at this zoom.')
        self.send(200, body, ctype, head, zipped=zipped)
    def style(self, m, query, entry):
        base = self.base(query); layer = self.server.atlas.need('streets')
        self.send_json({**self.server.styles[m.group(1)], 'glyphs': base + '/fonts/{fontstack}/{range}.pbf', 'sources': {'streets': {
            'type': 'vector', 'tiles': [self.tile_address('streets', layer, base)], 'minzoom': layer.min_zoom, 'maxzoom': layer.max_zoom, 'bounds': layer.bounds, 'attribution': STREET_CREDIT}}})
    def font(self, m, query, entry):
        folder = self.server.fonts.get(urllib.parse.unquote(m.group(1))); a, b = int(m.group(2)), int(m.group(3))     # a name off a list, so no path gets in
        try:
            if folder is None: raise FileNotFoundError
            with open(os.path.join(folder, f'{a}-{b}.pbf'), 'rb') as f: body = f.read()
        except OSError: raise Problem(404, 'no_font', 'There is no such font or range.') from None
        etag = '"' + hashlib.sha256(body).hexdigest()[:16] + '"'; head = {'Cache-Control': 'private, max-age=604800', 'ETag': etag}
        if self.headers.get('If-None-Match') == etag: return self.send(304, None, None, head)
        self.send(200, body, 'application/x-protobuf', head, shrink=True)

    # ---- heights ----
    def drain(self):
        # Closing a connection with part of a request unread can cost the caller the answer that says what was wrong.
        n = self.headers.get('Content-Length', '')
        if self.unread and re.fullmatch(r'\d{1,9}', n): self.unread = False; self.rfile.read(min(int(n), MAX_BODY))
    def body(self):
        n = self.headers.get('Content-Length', '')
        if self.headers.get('Transfer-Encoding') or not re.fullmatch(r'\d{1,9}', n): raise Problem(411, 'no_length', 'Send the request body with a Content-Length.')
        if int(n) > MAX_BODY: raise Problem(413, 'too_large', f'The request body is over {MAX_BODY} bytes.')
        self.unread = False; raw = self.rfile.read(int(n))
        try: got = json.loads(raw)
        except (ValueError, RecursionError): raise Problem(400, 'bad_request', 'The request body is not JSON.') from None
        if not isinstance(got, dict): raise Problem(400, 'bad_request', 'The request body must be a JSON object.')
        return got
    def only(self, body, *names):
        # A misspelled option must not be ignored in silence.
        extra = sorted(set(body) - set(names))
        if extra: raise Problem(400, 'bad_request', 'The request body may hold only: ' + ', '.join(names) + '.')
    def measure(self, work):
        terrain = self.server.atlas.need('terrain').heights
        if not self.server.images: raise Problem(503, 'no_heights', 'This server has no image library, so it cannot read heights.')
        if not self.server.heights.acquire(timeout=10): raise Problem(503, 'busy', 'Too many height requests at once.', **{'Retry-After': '5'})
        try: return work(terrain)
        finally: self.server.heights.release()
    def points(self, m, query, entry):
        body = self.body(); self.only(body, 'points'); at = places(body, 'points', 1, MAX_POINTS)
        got = self.measure(lambda t: [t.at(*p) for p in at]); r1 = lambda v: None if v is None else round(v, 1)
        self.send_json({'heights_m': [r1(h) for h, _ in got], 'resolution_m': r1(max((r for _, r in got if r is not None), default=None))})
    def line(self, m, query, entry):
        body = self.body(); self.only(body, 'line', 'step_m', 'max_points'); corners = places(body, 'line', 2, MAX_CORNERS)
        step = number(body.get('step_m', STEP_M), 'step_m', MIN_STEP_M, MAX_STEP_M); most = body.get('max_points')
        if most is not None and (type(most) is not int or most < MIN_KEPT): raise Problem(400, 'bad_request', f'max_points must be a whole number of at least {MIN_KEPT}.')
        length = sum(heights.distance(a, b) for a, b in zip(corners, corners[1:]))
        if length > MAX_LINE_M: raise Problem(400, 'too_long', f'The line is over {MAX_LINE_M // 1000} km.')
        dist, high, marks, worst = self.measure(lambda t: heights.line(t, corners, step)); r1 = lambda v: None if v is None else round(v, 1)
        kept = range(len(dist)) if most is None else heights.thin(high, marks, most)
        self.send_json({'length_m': r1(length), 'corners_m': [r1(dist[i]) for i in marks], 'distances_m': [r1(dist[i]) for i in kept], 'heights_m': [r1(high[i]) for i in kept],
                        'samples': len(dist), 'resolution_m': r1(worst)})

    # ---- answers ----
    def send_json(self, obj): self.send(200, json.dumps(obj, separators=(',', ':'), ensure_ascii=False).encode(), 'application/json', {'Cache-Control': 'no-store'}, shrink=True)
    def send(self, status, body, ctype, headers, zipped=False, shrink=False):
        """zipped: the body is gzip already (street tiles are stored that way). shrink: gzip it when the caller can read that."""
        takes = takes_gzip(self.headers.get('Accept-Encoding'))
        if zipped and not takes: body = gzip.decompress(body); zipped = False
        elif shrink and takes and len(body) > 1024: body = gzip.compress(body, 5, mtime=0); zipped = True
        self.send_response(status)
        for k, v in headers.items(): self.send_header(k, v)
        if ctype: self.send_header('Content-Type', ctype)
        if zipped: self.send_header('Content-Encoding', 'gzip')
        self.send_header('Vary', 'Accept-Encoding, Authorization'); self.send_header('X-Content-Type-Options', 'nosniff')
        if status not in (204, 304): self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if status not in (204, 304): self.wfile.write(body)
    def log_message(self, *a): pass         # the standard one writes the address of every request, and tile numbers are places

if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8766
    s = Server((os.environ.get('HOST', '127.0.0.1'), port), os.path.abspath(sys.argv[2] if len(sys.argv) > 2 else os.getcwd()),
               os.environ.get('ATLAS_KEYS_FILE', keylib.DEFAULT), float(os.environ.get('ATLAS_USAGE_SECONDS', '3600')))
    if not s.images: print('no heights: they need Pillow with WebP (pip install -r api/requirements.txt)', flush=True)
    s.keys.refresh(); threading.Thread(target=s.usage.run, daemon=True).start()
    def stop(*_): raise SystemExit
    signal.signal(signal.SIGTERM, stop)     # as a container's first process it would otherwise be ignored
    print(f'map API on http://localhost:{port}{PREFIX}/, maps from {s.atlas.folder}', flush=True)
    try: s.serve_forever()
    except KeyboardInterrupt: pass
    finally: s.usage.write()
