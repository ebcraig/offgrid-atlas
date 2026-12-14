"""Shared text normalisation and query logic for the offline place search (build-search.py writes, range_server.py reads)."""
import math, re, sqlite3

ABBR = {'road':'rd','street':'st','drive':'dr','avenue':'ave','lane':'ln','court':'ct','boulevard':'blvd','parkway':'pkwy','highway':'hwy','circle':'cir','place':'pl','terrace':'ter','trail':'trl','north':'n','south':'s','east':'e','west':'w','northeast':'ne','northwest':'nw','southeast':'se','southwest':'sw','route':'rte','mount':'mt','mountain':'mtn','saint':'st','fort':'ft','creek':'crk','township':'twp','county':'co'}
STATE_CODES = {'alabama':'al','alaska':'ak','arizona':'az','arkansas':'ar','california':'ca','colorado':'co','connecticut':'ct','delaware':'de','florida':'fl','georgia':'ga','hawaii':'hi','idaho':'id','illinois':'il','indiana':'in','iowa':'ia','kansas':'ks','kentucky':'ky','louisiana':'la','maine':'me','maryland':'md','massachusetts':'ma','michigan':'mi','minnesota':'mn','mississippi':'ms','missouri':'mo','montana':'mt','nebraska':'ne','nevada':'nv','ohio':'oh','oklahoma':'ok','oregon':'or','pennsylvania':'pa','tennessee':'tn','texas':'tx','utah':'ut','vermont':'vt','virginia':'va','washington':'wa','wisconsin':'wi','wyoming':'wy'}

def norm(s):
    s = s.lower().replace('&', ' and ')
    s = re.sub(r"[^a-z0-9' ]+", ' ', s)
    s = s.replace("'", '')
    words = [ABBR.get(w, w) for w in s.split()]
    return ' '.join(words)

def _dist_km(lat1, lon1, lat2, lon2):
    p = math.pi / 180
    a = 0.5 - math.cos((lat2 - lat1) * p) / 2 + math.cos(lat1 * p) * math.cos(lat2 * p) * (1 - math.cos((lon2 - lon1) * p)) / 2
    return 12742 * math.asin(math.sqrt(max(0, a)))

def search(db, q, lat=None, lon=None, limit=15):
    """db: sqlite3 connection to places.sqlite. Returns list of dicts sorted best first."""
    m = re.match(r'^\s*(-?\d+\.\d+)\s*,\s*(-?\d+\.\d+)\s*$', q)
    if m:
        return [{'label': f'{m.group(1)}, {m.group(2)}', 'cls': 'coordinate', 'lat': float(m.group(1)), 'lon': float(m.group(2))}]
    toks = norm(q).split()
    if not toks: return []
    def fts_expr(ts):
        return ' '.join(f'"{t}"' for t in ts[:-1]) + (' ' if len(ts) > 1 else '') + f'"{ts[-1]}"*'
    rows = []
    sql = """select f.id, f.name, f.label, f.cls, f.rank, f.lat, f.lon, f.housenumber, bm25(fts) as score
             from fts join feat f on f.id = fts.rowid where fts match ? {extra} order by score limit 300"""
    if toks[0].isdigit() and len(toks) > 1:
        # "1600 pennsylvania ave washington": addresses with that house number, then the street itself
        rows += [r + ('addr',) for r in db.execute(sql.format(extra="and f.cls='address' and f.housenumber=?"), (fts_expr(toks[1:]), toks[0])).fetchall()]
        rows += [r + ('street',) for r in db.execute(sql.format(extra="and f.cls like 'road:%'"), (fts_expr(toks[1:]),)).fetchall()]
    rows += [r + ('any',) for r in db.execute(sql.format(extra=''), (fts_expr(toks),)).fetchall()]
    nq = ' '.join(toks); seen = set(); out = []
    for fid, name, label, cls, rank, flat, flon, hn, score, mode in rows:
        if fid in seen: continue
        seen.add(fid)
        s = score + rank * 0.25
        if mode == 'addr': s -= 8
        nn = norm(name or '')
        if nn == nq or (label and norm(label).startswith(nq)): s -= 4
        if lat is not None and lon is not None:
            s += 1.2 * math.log10(1 + _dist_km(lat, lon, flat, flon))
        out.append((s, {'id': fid, 'label': label, 'cls': cls, 'lat': flat, 'lon': flon}))
    out.sort(key=lambda x: x[0])
    return [o[1] for o in out[:limit]]
