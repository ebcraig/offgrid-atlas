"""Shared pieces for the tests. Everything a test writes goes into a temporary folder, never into the checkout:
a checkout can hold tens of gigabytes of real map data under the very names the scripts write to."""
import contextlib, hashlib, http.server, json, os, random, socket, subprocess, sys, threading, time, urllib.error, urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(REPO, 'scripts')
API = os.path.join(REPO, 'api')
sys.path[:0] = [SCRIPTS, API]
import pmtileslib as pm  # noqa: E402

def read(*parts, mode='r'):
    """The contents of a file in the repository."""
    with open(os.path.join(REPO, *parts), mode, **({} if 'b' in mode else {'encoding': 'utf-8'})) as f: return f.read()

def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0)); return s.getsockname()[1]

def get(url, headers=None, timeout=10, data=None, method=None):
    """-> (status, headers, body); HTTP errors are returned, not raised. With data it is a POST."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers or {}, method=method), timeout=timeout) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        with e: return e.code, e.headers, e.read()

def get_json(url, **kw):
    status, _, body = get(url, **kw)
    return status, json.loads(body)

@contextlib.contextmanager
def _running(script, directory, stdout=subprocess.DEVNULL, **env):
    """Run a server script on a free port with `directory` as its folder. Yields its base URL."""
    port = free_port(); name = os.path.basename(script); env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', **env); env.pop('HOST', None)
    p = subprocess.Popen([sys.executable, script, str(port), directory], env=env, stdout=stdout, stderr=subprocess.PIPE)
    try:
        for _ in range(100):
            if p.poll() is not None: raise RuntimeError(f'{name} exited: ' + p.stderr.read().decode())
            try:
                with socket.create_connection(('127.0.0.1', port), timeout=0.2): break
            except OSError: time.sleep(0.05)
        else: raise RuntimeError(f'{name} did not start')
        yield f'http://127.0.0.1:{port}'
    finally:
        p.terminate(); p.wait(timeout=10); p.stderr.close()

def atlas_server(directory, graphhopper=None):
    """scripts/range_server.py. The routing engine address defaults to a closed port, so a GraphHopper running on this
    machine is never touched."""
    return _running(os.path.join(SCRIPTS, 'range_server.py'), directory, GRAPHHOPPER_URL=graphhopper or f'http://127.0.0.1:{free_port()}')

def api_server(directory, keyfile, log=subprocess.DEVNULL, **env):
    """api/server.py with its own key list; `log` is an open file for what it prints."""
    return _running(os.path.join(API, 'server.py'), directory, stdout=log, ATLAS_KEYS_FILE=keyfile, **env)

@contextlib.contextmanager
def http_stub(handler):
    """A throwaway HTTP server in a thread. handler(path) -> (status, content_type, body). Yields (base URL, list of paths seen)."""
    seen = []
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path); status, ctype, body = handler(self.path)
            self.send_response(status); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
        def log_message(self, *a): pass
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try: yield f'http://127.0.0.1:{srv.server_address[1]}', seen
    finally: srv.shutdown(); srv.server_close()

def run_script(name, *args, cwd, timeout=120):
    """Run a script from scripts/ with cwd set to a temporary folder. -> CompletedProcess with text output."""
    return subprocess.run([sys.executable, os.path.join(SCRIPTS, name), *map(str, args)], cwd=cwd, timeout=timeout,
                          capture_output=True, text=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))

def write_archive(path, tiles, minzoom, maxzoom, bounds=(-180, -85, 180, 85), metadata=None, leaf_size=4096, **header):
    """Write a PMTiles archive from {(z, x, y): bytes}. Equal bodies are stored once, as real archives do."""
    with open(path, 'w+b') as f:
        f.write(b'\0' * pm.ROOT_MAX); entries = []; pos = 0; where = {}
        for tid, body in sorted((pm.tile_id(*zxy), body) for zxy, body in tiles.items()):
            if body not in where:
                where[body] = pos; f.write(body); pos += len(body)
            entries.append((tid, 1, where[body], len(body)))
        return pm.finish(f, entries, {'tile_type': 4, 'min_zoom': minzoom, 'max_zoom': maxzoom, 'bounds': list(bounds), **header},
                         metadata or {'encoding': 'terrarium'}, leaf_size=leaf_size)

def fake_tile(z, x, y, size=64, mark=''):
    """Deterministic bytes that start like a WebP file and differ for every tile (and for every mark)."""
    head = b'RIFF' + f'{z}/{x}/{y}{mark}'.encode()
    return (head + random.Random(head).randbytes(max(0, size - len(head))))[:max(size, len(head))]

def bdecode(b, i=0):
    """Decode bencoded bytes. A dict also carries b'__raw_<key>' with the undecoded bytes of each value."""
    c = b[i:i + 1]
    if c == b'i':
        j = b.index(b'e', i); return int(b[i + 1:j]), j + 1
    if c == b'l':
        i += 1; out = []
        while b[i:i + 1] != b'e':
            v, i = bdecode(b, i); out.append(v)
        return out, i + 1
    if c == b'd':
        i += 1; out = {}
        while b[i:i + 1] != b'e':
            k, i = bdecode(b, i); start = i; v, i = bdecode(b, i); out[k] = v; out[b'__raw_' + k] = b[start:i]
        return out, i + 1
    j = b.index(b':', i); n = int(b[i:j]); return b[j + 1:j + 1 + n], j + 1 + n

def write_places(path, rows):
    """A small places.sqlite with the tables scripts/build-search.py writes and scripts/searchlib.py reads.
    rows: (name, label, cls, rank, lat, lon, housenumber, text to index)."""
    import sqlite3, searchlib
    os.makedirs(os.path.dirname(path), exist_ok=True)
    db = sqlite3.connect(path)
    db.execute('create table feat(id integer primary key, cls text, rank integer, name text, lat real, lon real, housenumber text, norm text, label text)')
    for name, label, cls, rank, lat, lon, hn, text in rows:
        db.execute('insert into feat(cls, rank, name, lat, lon, housenumber, norm, label) values(?,?,?,?,?,?,?,?)', (cls, rank, name, lat, lon, hn, searchlib.norm(text), label))
    db.execute("create virtual table fts using fts5(norm, content='feat', content_rowid='id', tokenize='unicode61')")
    db.execute('insert into fts(rowid, norm) select id, norm from feat')
    db.execute('create table meta(k text, v text)'); db.execute("insert into meta values('built', '2026-01-02 03:04:05')")
    db.commit(); db.close()

# Ranks are the ones build-search.py gives each class (lower is more important).
PLACES = [
    ('Georgia', 'Georgia', 'admin:4', 1, 32.7, -83.4, None, 'Georgia'),
    ('Georgia Avenue', 'Georgia Avenue, Washington, DC', 'road:primary', 30, 38.93, -77.02, None, 'Georgia Avenue Washington DC'),
    ('Asheville', 'Asheville, Buncombe County, NC', 'place:city', 13, 35.595, -82.551, None, 'Asheville Buncombe County NC'),
    ('North Main Street', 'North Main Street, Asheville, Buncombe County, NC', 'road:residential', 35, 35.60, -82.55, None, 'North Main Street Asheville Buncombe County NC'),
    ('Springfield', 'Springfield, Sangamon County, IL', 'place:city', 13, 39.80, -89.64, None, 'Springfield Sangamon County IL'),
    ('Springfield', 'Springfield, Greene County, MO', 'place:city', 13, 37.21, -93.29, None, 'Springfield Greene County MO'),
    ('Springfield Gardens Apartments', 'Springfield Gardens Apartments, Springfield, MO', 'building:apartments', 45, 37.20, -93.30, None, 'Springfield Gardens Apartments Springfield Greene County MO'),
    ('Pennsylvania Avenue Northwest', 'Pennsylvania Avenue Northwest, Washington, DC', 'road:primary', 30, 38.895, -77.03, None, 'Pennsylvania Avenue Northwest Washington DC'),
    (None, '1600 Pennsylvania Avenue Northwest, Washington, DC 20500', 'address', 60, 38.8977, -77.0365, '1600', '1600 Pennsylvania Avenue Northwest Washington DC 20500'),
    (None, '1700 Pennsylvania Avenue Northwest, Washington, DC 20006', 'address', 60, 38.8990, -77.0400, '1700', '1700 Pennsylvania Avenue Northwest Washington DC 20006'),
    ("O'Hare International Airport", "O'Hare International Airport, Chicago, IL", 'aeroway:aerodrome', 40, 41.98, -87.90, None, "O'Hare International Airport Chicago Cook County IL"),
    ('Barnes & Noble', 'Barnes & Noble, Asheville, NC', 'shop:books', 45, 35.57, -82.54, None, 'Barnes & Noble Asheville Buncombe County NC'),
    ('New Lebanon', 'New Lebanon, Columbia County, NY', 'place:city', 13, 42.46, -73.40, None, 'New Lebanon Columbia County NY'),
    ('Lebanon', 'Lebanon, Grafton County, NH', 'place:hamlet', 16, 43.64, -72.25, None, 'Lebanon Grafton County NH'),
    ('East Lebanon', 'East Lebanon, Grafton County, NH', 'admin:8', 3, 43.65, -72.20, None, 'East Lebanon Grafton County NH'),
]
