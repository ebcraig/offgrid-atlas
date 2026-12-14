#!/usr/bin/env python3
"""Build the offline place/road/address search index (SQLite FTS5) from search/filtered.osm.pbf.

Pipeline (all local):
  osmium tags-filter us-latest.osm.pbf -e search/tags-filter.clean -o search/filtered.osm.pbf   (scripts/build-search.sh does this)
  python3 scripts/build-search.py [--addr-states NC,IL,...] [--out search/places.sqlite]

What goes in: every named place, road, trail, water body, POI and admin boundary in the US, plus house-number
addresses in the states listed with --addr-states (default "all"; a short list such as NC,VA is several times
faster and smaller).
Roads are collapsed to one row per (name, city/county) with the mean position of their segments.
Every row gets state / county / city from the OSM admin boundaries (admin_level 4 / 6 / 8) by point-in-polygon.

Run with the python that has pyosmium + shapely (./bootstrap.sh venv; scripts/build-search.sh does both steps).
"""
import argparse, os, re, sqlite3, sys, time, math
import osmium, shapely
from shapely import STRtree

ap = argparse.ArgumentParser()
ap.add_argument('--pbf', default='search/filtered.osm.pbf')
ap.add_argument('--out', default='search/places.sqlite')
ap.add_argument('--addr-states', default='all', help='comma list of state codes, or "all"')
a = ap.parse_args()

STATE_CODES = {'Alabama':'AL','Alaska':'AK','Arizona':'AZ','Arkansas':'AR','California':'CA','Colorado':'CO','Connecticut':'CT','Delaware':'DE','District of Columbia':'DC','Florida':'FL','Georgia':'GA','Hawaii':'HI','Idaho':'ID','Illinois':'IL','Indiana':'IN','Iowa':'IA','Kansas':'KS','Kentucky':'KY','Louisiana':'LA','Maine':'ME','Maryland':'MD','Massachusetts':'MA','Michigan':'MI','Minnesota':'MN','Mississippi':'MS','Missouri':'MO','Montana':'MT','Nebraska':'NE','Nevada':'NV','New Hampshire':'NH','New Jersey':'NJ','New Mexico':'NM','New York':'NY','North Carolina':'NC','North Dakota':'ND','Ohio':'OH','Oklahoma':'OK','Oregon':'OR','Pennsylvania':'PA','Rhode Island':'RI','South Carolina':'SC','South Dakota':'SD','Tennessee':'TN','Texas':'TX','Utah':'UT','Vermont':'VT','Virginia':'VA','Washington':'WA','West Virginia':'WV','Wisconsin':'WI','Wyoming':'WY','Puerto Rico':'PR'}
ABBR = {'road':'rd','street':'st','drive':'dr','avenue':'ave','lane':'ln','court':'ct','boulevard':'blvd','parkway':'pkwy','highway':'hwy','circle':'cir','place':'pl','terrace':'ter','trail':'trl','way':'way','north':'n','south':'s','east':'e','west':'w','northeast':'ne','northwest':'nw','southeast':'se','southwest':'sw','route':'rte','mount':'mt','mountain':'mtn','saint':'st','fort':'ft','creek':'crk','township':'twp','county':'co','state route':'sr','us highway':'us'}
def norm(s):
    s = s.lower().replace('&', ' and ')
    s = re.sub(r"[^a-z0-9' ]+", ' ', s)
    s = re.sub(r"'", '', s)
    return ' '.join(ABBR.get(w, w) for w in s.split())

# class and importance (lower = more important in ranking)
PLACE_RANK = {'country':0,'state':1,'county':2,'city':3,'town':4,'village':5,'hamlet':6,'suburb':6,'neighbourhood':7,'locality':7,'island':6,'isolated_dwelling':8}
ROAD_TYPES = {'motorway','trunk','primary','secondary','tertiary','unclassified','residential','living_street','motorway_link','trunk_link','primary_link','secondary_link','tertiary_link','path','pedestrian'}

def classify(tags):
    """return (cls, rank) or None"""
    if 'place' in tags and tags['place'] in PLACE_RANK: return ('place:'+tags['place'], 10+PLACE_RANK[tags['place']])
    if tags.get('boundary') == 'administrative' and tags.get('admin_level') in ('4','6','8'):
        return ('admin:'+tags['admin_level'], {'4':1,'6':2,'8':3}[tags['admin_level']])
    hw = tags.get('highway')
    if hw in ROAD_TYPES: return ('road:'+hw, 30 if hw in ('motorway','trunk','primary') else 32 if hw in ('secondary','tertiary') else 35 if hw != 'path' else 38)
    for k in ('natural','waterway','aeroway','railway','man_made','power','historic','landuse','leisure','tourism','amenity','shop','office','healthcare','building','emergency'):
        if k in tags: return (k+':'+tags[k], 40 if k in ('natural','waterway','aeroway','leisure','tourism') else 45)
    return None

wkbf = osmium.geom.WKBFactory()
t0 = time.time()
if os.path.exists(a.out): os.remove(a.out)
db = sqlite3.connect(a.out); db.execute('pragma journal_mode=off'); db.execute('pragma synchronous=off')
db.execute('create table raw(osm_type text, osm_id integer, cls text, rank integer, name text, lat real, lon real, housenumber text, street text, city_tag text, postcode text, state_tag text)')
db.execute('create table admin(level integer, name text, state_code text, wkb blob)')
ins = []; admins = 0; n = 0
def flush():
    global ins
    if ins: db.executemany('insert into raw values(?,?,?,?,?,?,?,?,?,?,?,?)', ins); ins = []

def add(osm_type, osm_id, tags, lat, lon):
    global n
    name = tags.get('name'); hn = tags.get('addr:housenumber'); street = tags.get('addr:street')
    c = classify(tags)
    if name and c:
        ins.append((osm_type, osm_id, c[0], c[1], name, lat, lon, None, None, tags.get('addr:city'), tags.get('addr:postcode'), tags.get('addr:state')))
        n += 1
    if hn and street:
        ins.append((osm_type, osm_id, 'address', 60, (name or ''), lat, lon, hn, street, tags.get('addr:city'), tags.get('addr:postcode'), tags.get('addr:state')))
        n += 1
    if len(ins) >= 20000: flush()

fp = osmium.FileProcessor(a.pbf).with_locations().with_areas().with_filter(osmium.filter.EmptyTagFilter())
for o in fp:
    if o.is_node():
        add('n', o.id, dict(o.tags), o.location.lat, o.location.lon)
    elif o.is_way():
        tags = o.tags
        if 'highway' in tags or 'waterway' in tags or (not o.is_closed()):
            if not ('name' in tags or ('addr:housenumber' in tags and not o.is_closed())): continue
            locs = [nd.location for nd in o.nodes if nd.location.valid()]
            if not locs: continue
            m = locs[len(locs)//2]
            add('w', o.id, dict(tags), m.lat, m.lon)
    elif o.is_area():
        tags = o.tags
        if 'highway' in tags or 'waterway' in tags: continue   # handled as ways
        if tags.get('boundary') == 'administrative' and tags.get('admin_level') in ('4','6','8') and 'name' in tags:
            try:
                wkb = wkbf.create_multipolygon(o)
                db.execute('insert into admin values(?,?,?,?)', (int(tags['admin_level']), tags['name'], STATE_CODES.get(tags['name']) if tags['admin_level']=='4' else None, bytes.fromhex(wkb)))
                admins += 1
            except Exception as e:
                pass
            continue
        if not ('name' in tags or 'addr:housenumber' in tags): continue
        try:
            g = shapely.from_wkb(bytes.fromhex(wkbf.create_multipolygon(o)))
            p = g.representative_point()
        except Exception:
            continue
        add('a', o.orig_id(), dict(tags), p.y, p.x)
    if n and n % 1000000 == 0 and len(ins) == 0:
        print(f'{n/1e6:.0f}M rows, {admins} admin polygons, {time.time()-t0:.0f}s', flush=True)
flush(); db.commit()
print(f'pass 1 done: {n} rows, {admins} admin polygons, {time.time()-t0:.0f}s', flush=True)

# ---- admin resolution ----
print('loading admin polygons', flush=True)
levels = {}
for lvl in (4, 6, 8):
    rows = db.execute('select rowid, name, state_code, wkb from admin where level=?', (lvl,)).fetchall()
    geoms = [shapely.from_wkb(r[3]) for r in rows]
    levels[lvl] = (rows, STRtree(geoms))
    print(f'  level {lvl}: {len(rows)} polygons', flush=True)
db.execute('create table feat(id integer primary key, osm_type text, osm_id integer, cls text, rank integer, name text, lat real, lon real, housenumber text, street text, city text, county text, state text, postcode text)')
addr_states = None if a.addr_states.lower() == 'all' else set(s.strip().upper() for s in a.addr_states.split(','))
total = db.execute('select count(*) from raw').fetchone()[0]; done = 0
cur = db.execute('select rowid, osm_type, osm_id, cls, rank, name, lat, lon, housenumber, street, city_tag, postcode, state_tag from raw')
while True:
    chunk = cur.fetchmany(500000)
    if not chunk: break
    pts = shapely.points([(r[7], r[6]) for r in chunk])
    res = {}
    for lvl, (rows, tree) in levels.items():
        qi, ti = tree.query(pts, predicate='within')
        d = {}
        for q, t in zip(qi, ti):
            if q not in d: d[q] = rows[t]
        res[lvl] = d
    out = []
    for i, r in enumerate(chunk):
        st = res[4].get(i); co = res[6].get(i); ci = res[8].get(i)
        state = (st[2] or st[1]) if st else (r[12] or None)
        if r[3] == 'address' and addr_states is not None and (state or '').upper() not in addr_states: continue
        out.append((r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10] or (ci[1] if ci else None), co[1] if co else None, state, r[11]))
    db.executemany('insert into feat(osm_type,osm_id,cls,rank,name,lat,lon,housenumber,street,city,county,state,postcode) values(?,?,?,?,?,?,?,?,?,?,?,?,?)', out)
    done += len(chunk)
    print(f'resolved {done}/{total} ({time.time()-t0:.0f}s)', flush=True)
db.commit(); db.execute('drop table raw'); db.commit()

# ---- collapse roads: one row per (name, city or county, state) ----
print('collapsing road segments', flush=True)
db.execute("""create table roads as select min(id) id, osm_type, min(osm_id) osm_id, cls, rank, name, avg(lat) lat, avg(lon) lon, null housenumber, null street, city, county, state, null postcode, count(*) segs
              from feat where cls like 'road:%' group by name, coalesce(city, county), state, cls""")
db.execute("delete from feat where cls like 'road:%'")
db.execute("insert into feat(osm_type,osm_id,cls,rank,name,lat,lon,city,county,state) select osm_type,osm_id,cls,rank,name,lat,lon,city,county,state from roads")
db.execute('drop table roads'); db.commit()

# ---- search text + FTS ----
print('building FTS index', flush=True)
db.execute('alter table feat add column norm text')
db.execute('alter table feat add column label text')
rows = db.execute('select id, name, housenumber, street, city, county, state, postcode, cls from feat').fetchall()
upd = []
for i, name, hn, street, city, county, state, pc, cls in rows:
    if cls == 'address':
        label = f"{hn} {street}" + (f", {city}" if city else '') + (f", {state}" if state else '') + (f" {pc}" if pc else '')
        text = norm(f"{hn} {street} {city or ''} {county or ''} {state or ''} {pc or ''}")
    else:
        label = name + (f", {city}" if city and cls not in ('admin:8',) and not cls.startswith('place:') else '') + (f", {county}" if county and (cls.startswith('place:') or cls.startswith('road:')) else '') + (f", {state}" if state else '')
        text = norm(f"{name} {city or ''} {county or ''} {state or ''}")
    upd.append((text, label, i))
    if len(upd) >= 100000: db.executemany('update feat set norm=?, label=? where id=?', upd); upd = []
db.executemany('update feat set norm=?, label=? where id=?', upd); db.commit()
db.execute("create virtual table fts using fts5(norm, content='feat', content_rowid='id', tokenize='unicode61')")
db.execute("insert into fts(rowid, norm) select id, norm from feat")
db.execute('create index feat_rank on feat(rank)')
db.execute('create virtual table pos using rtree(id, minlat, maxlat, minlon, maxlon)')
db.execute('insert into pos select id, lat, lat, lon, lon from feat')
db.execute('create table meta(k text, v text)'); db.execute("insert into meta values('built', datetime('now')), ('source', ?), ('addr_states', ?)", (a.pbf, a.addr_states))
db.commit(); db.execute('vacuum'); db.close()
print(f'done: {a.out} {os.path.getsize(a.out)/1e9:.2f} GB in {time.time()-t0:.0f}s')
