#!/usr/bin/env python3
"""Local server for the offline map viewer.
  - static files with HTTP Range support (python's http.server lacks it; PMTiles needs byte ranges)
  - /search?q=...&lat=..&lon=..&limit=..   offline place/road/address search (search/places.sqlite)
  - /route?point=lat,lon&point=lat,lon&profile=car|foot   proxied to the local GraphHopper (http://localhost:8989)
  - /terrain/{z}/{x}/{y}   elevation tiles out of terrain.pmtiles (and terrain-z12.pmtiles, the optional detail
    pack beside it), for the viewer's Terrain mode
  - /status   which of the above are available, and whether us.pmtiles is in place
Usage: python3 range_server.py [port] [directory]   (default 8765, current directory)
Listens on 127.0.0.1 only. HOST=0.0.0.0 serves the folder to your whole network, with no authentication."""
import os, sys, re, json, sqlite3, http.server, socketserver, urllib.request, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import searchlib, pmtileslib

GH = os.environ.get('GRAPHHOPPER_URL', 'http://localhost:8989')
_db = None
def db():
    global _db
    if _db is None:
        p = os.path.join(os.getcwd(), 'search', 'places.sqlite')
        if os.path.exists(p):
            _db = sqlite3.connect(f'file:{p}?mode=ro', uri=True, check_same_thread=False)
    return _db

TERRAIN_FILES = ('terrain.pmtiles', 'terrain-z12.pmtiles')    # the base set, then the detail pack that adds zoom 12
_archives = {}
def archive(name):
    # Opened on first use, and again if the file is replaced; None while it is missing or unreadable.
    try: st = os.stat(name); key = (st.st_ino, st.st_size, st.st_mtime)
    except OSError: return None
    if _archives.get(name, (None, None))[0] != key:
        try: _archives[name] = (key, pmtileslib.Reader(name))
        except Exception as e: print(f'{name} is not readable: {e}'); _archives[name] = (key, None)
    return _archives[name][1]
def terrain():
    """The terrain archives in place, base first. Empty without the base: the detail pack alone is not a map."""
    readers = [r for r in map(archive, TERRAIN_FILES) if r]
    return readers if archive(TERRAIN_FILES[0]) else []

class H(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        u = urllib.parse.urlsplit(self.path); qs = urllib.parse.parse_qs(u.query)
        if u.path == '/search': return self.api_search(qs)
        if u.path == '/route': return self.api_route(u.query)
        if u.path == '/status': return self.api_status()
        if u.path.startswith('/terrain/'): return self.api_terrain(u.path)
        return super().do_GET()
    def send_json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
    def api_status(self):
        gh = False
        try:
            with urllib.request.urlopen(GH + '/info', timeout=2) as r: gh = r.status == 200
        except Exception: pass
        built = None
        if db() is not None:
            try: built = dict(db().execute('select k, v from meta').fetchall())
            except Exception: pass
        t = terrain()
        self.send_json(200, {'tiles': os.path.exists('us.pmtiles'), 'search': db() is not None, 'search_meta': built, 'routing': gh,
                             'terrain': {'maxzoom': max(r.header['max_zoom'] for r in t), 'bounds': t[0].header['bounds']} if t else None})
    def api_terrain(self, path):
        # The contour library fetches plain {z}/{x}/{y} URLs and cannot read a .pmtiles file itself, so tiles are served one by one.
        m = re.match(r'^/terrain/(\d+)/(\d+)/(\d+)(\.\w+)?$', path); body = None
        for r in terrain() if m else []:
            body = r.tile(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if body is not None: break
        if body is None: return self.send_json(404, {'error': 'no such terrain tile'})
        self.send_response(200); self.send_header('Content-Type', r.content_type); self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'max-age=86400'); self.end_headers(); self.wfile.write(body)
    def api_search(self, qs):
        if db() is None: return self.send_json(503, {'error': 'search index not built (scripts/build-search.sh)'})
        q = qs.get('q', [''])[0]
        f = lambda k: float(qs[k][0]) if k in qs else None
        try: res = searchlib.search(db(), q, f('lat'), f('lon'), int(qs.get('limit', ['15'])[0]))
        except Exception as e: return self.send_json(500, {'error': str(e)})
        self.send_json(200, res)
    def api_route(self, query):
        extra = '&points_encoded=false&instructions=true&locale=en&calc_points=true'
        try:
            with urllib.request.urlopen(GH + '/route?' + query + extra, timeout=60) as r: body = r.read()
            self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
        except urllib.error.HTTPError as e:
            body = e.read(); self.send_response(e.code); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
        except Exception as e:
            self.send_json(503, {'error': f'routing engine not reachable at {GH} (scripts/graphhopper.sh serve): {e}'})
    # ---- static files with Range ----
    def send_head(self):
        path = self.translate_path(self.path)
        if os.path.isdir(path) or not os.path.exists(path):
            return super().send_head()
        size = os.path.getsize(path); ctype = self.guess_type(path)
        m = re.match(r'bytes=(\d*)-(\d*)', self.headers.get('Range') or '')
        f = open(path, 'rb')
        if not m or not (m.group(1) or m.group(2)):     # no Range header, or one that cannot be read: the whole file
            self.send_response(200); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(size)); self.send_header('Accept-Ranges', 'bytes'); self.end_headers(); return f
        start = int(m.group(1)) if m.group(1) else max(0, size - int(m.group(2)))
        end = int(m.group(2)) if m.group(1) and m.group(2) else size - 1
        end = min(end, size - 1)
        if start > end or start >= size:
            self.send_response(416); self.send_header('Content-Range', f'bytes */{size}'); self.end_headers(); f.close(); return None
        self.send_response(206); self.send_header('Content-Type', ctype); self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        self.send_header('Content-Length', str(end - start + 1)); self.send_header('Accept-Ranges', 'bytes'); self.end_headers()
        f.seek(start); self._range_len = end - start + 1
        return f
    def copyfile(self, src, dst):
        n = getattr(self, '_range_len', None)
        if n is None: return super().copyfile(src, dst)
        while n > 0:
            chunk = src.read(min(1 << 20, n))
            if not chunk: break
            dst.write(chunk); n -= len(chunk)
        self._range_len = None
    def end_headers(self):
        self.send_header('Access-Control-Allow-Origin', '*'); super().end_headers()
    def log_message(self, *a): pass

if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    if len(sys.argv) > 2: os.chdir(sys.argv[2])
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    with socketserver.ThreadingTCPServer((os.environ.get('HOST', '127.0.0.1'), port), H) as s:
        print(f'serving {os.getcwd()} on http://localhost:{port}/ (Range, /search, /route, /terrain, /status)'); s.serve_forever()
