#!/usr/bin/env python3
"""Export raster PNG tiles from the local tileserver-gl into /tiles/{z}/{x}/{y}.png (+ zip).
Area: --bbox S W N E | --geojson file (first polygon) | --route routes.json --name <route> --halfwidth-km N
Zooms: --zooms ZMIN ZMAX.  Tile source: --url http://localhost:8080/styles/osm-bright/{z}/{x}/{y}.png (default)."""
import argparse, json, math, os, sys, time, zipfile, urllib.request, concurrent.futures as cf
ap=argparse.ArgumentParser()
ap.add_argument('--bbox', nargs=4, type=float, metavar=('S','W','N','E'))
ap.add_argument('--geojson'); ap.add_argument('--route'); ap.add_argument('--name'); ap.add_argument('--halfwidth-km', type=float, default=10)
ap.add_argument('--zooms', nargs=2, type=int, required=True); ap.add_argument('--out', required=True)
ap.add_argument('--url', default='http://localhost:8080/styles/osm-bright/{z}/{x}/{y}.png'); ap.add_argument('--threads', type=int, default=8)
ap.add_argument('--zip', action='store_true', help='also write <out>.zip with the z/x/y layout')
a=ap.parse_args()
def tile_xy(lat, lon, z):
    n=2**z; x=int((lon+180)/360*n); lat_r=math.radians(lat); y=int((1-math.log(math.tan(lat_r)+1/math.cos(lat_r))/math.pi)/2*n); return x,y
def tile_bounds(x,y,z):
    n=2**z; lon1=x/n*360-180; lon2=(x+1)/n*360-180
    lat1=math.degrees(math.atan(math.sinh(math.pi*(1-2*(y+1)/n)))); lat2=math.degrees(math.atan(math.sinh(math.pi*(1-2*y/n)))); return lat1,lon1,lat2,lon2
def point_in_poly(lon,lat,ring):
    c=False; n=len(ring)
    for i in range(n):
        x1,y1=ring[i]; x2,y2=ring[(i+1)%n]
        if ((y1>lat)!=(y2>lat)) and (lon < (x2-x1)*(lat-y1)/(y2-y1+1e-18)+x1): c=not c
    return c
def edge_hits_tile(p,q,x,y,z):
    s,w,n,e=tile_bounds(x,y,z)
    if any(w<=lo<=e and s<=la<=n for lo,la in (p,q)): return True
    c=((w,s),(e,s),(e,n),(w,n)); side=lambda a,b,pt: (b[0]-a[0])*(pt[1]-a[1])-(b[1]-a[1])*(pt[0]-a[0])>0
    return any(side(c[i],c[(i+1)%4],p)!=side(c[i],c[(i+1)%4],q) and side(p,q,c[i])!=side(p,q,c[(i+1)%4]) for i in range(4))
polys=[]
if a.bbox:
    S,W,N,E=a.bbox; polys=[[(W,S),(E,S),(E,N),(W,N)]]
elif a.geojson:
    g=json.load(open(a.geojson)); feats=g['features'] if g.get('type')=='FeatureCollection' else [g]
    for f in feats:
        geom=f['geometry'] if 'geometry' in f else f
        if geom['type']=='Polygon': polys.append([tuple(p) for p in geom['coordinates'][0]])
        elif geom['type']=='MultiPolygon': polys += [[tuple(p) for p in pg[0]] for pg in geom['coordinates']]
elif a.route:
    r=json.load(open(a.route))[a.name]['coords']; pts=[(c[0],c[1]) for c in r]
    # resample every 3 km then buffer
    d=[0.0]
    for i in range(1,len(pts)):
        p,q=pts[i-1],pts[i]; mlon=111.32*math.cos(math.radians((p[1]+q[1])/2)); d.append(d[-1]+math.hypot((q[0]-p[0])*mlon,(q[1]-p[1])*111.32))
    L=d[-1]; n=int(L/3)+2; rs=[]; j=0
    for k in range(n):
        t=min(L,L*k/(n-1))
        while j<len(d)-2 and d[j+1]<t: j+=1
        f=(t-d[j])/(d[j+1]-d[j]) if d[j+1]>d[j] else 0; rs.append((pts[j][0]+(pts[j+1][0]-pts[j][0])*f, pts[j][1]+(pts[j+1][1]-pts[j][1])*f))
    left=[];right=[]
    for i,p in enumerate(rs):
        mlon=111.32*math.cos(math.radians(p[1])); p0=rs[max(0,i-1)]; p1=rs[min(len(rs)-1,i+1)]
        dx=(p1[0]-p0[0])*mlon; dy=(p1[1]-p0[1])*111.32; nn=math.hypot(dx,dy) or 1; nx,ny=-dy/nn,dx/nn
        left.append((p[0]+nx*a.halfwidth_km/mlon, p[1]+ny*a.halfwidth_km/111.32)); right.append((p[0]-nx*a.halfwidth_km/mlon, p[1]-ny*a.halfwidth_km/111.32))
    polys=[left+right[::-1]]
else:
    sys.exit('give --bbox, --geojson or --route/--name')
# enumerate the tiles a polygon touches: those with their center or a corner inside it, and those its outline passes
# through, which is every tile there is when the area is smaller than one tile
tiles=set()
for ring in polys:
    lons=[p[0] for p in ring]; lats=[p[1] for p in ring]
    for z in range(a.zooms[0], a.zooms[1]+1):
        x1,y1=tile_xy(max(lats),min(lons),z); x2,y2=tile_xy(min(lats),max(lons),z)
        for x in range(x1,x2+1):
            for y in range(y1,y2+1):
                s,w,n_,e=tile_bounds(x,y,z); cx,cy=(w+e)/2,(s+n_)/2
                if point_in_poly(cx,cy,ring) or any(point_in_poly(lo,la,ring) for lo,la in ((w,s),(e,s),(e,n_),(w,n_))): tiles.add((z,x,y))
        for i,p in enumerate(ring):
            q=ring[(i+1)%len(ring)]; (xa,ya),(xb,yb)=tile_xy(p[1],p[0],z),tile_xy(q[1],q[0],z)
            tiles.update((z,x,y) for x in range(min(xa,xb),max(xa,xb)+1) for y in range(min(ya,yb),max(ya,yb)+1) if edge_hits_tile(p,q,x,y,z))
tiles=sorted(tiles); print(f"{len(tiles)} tiles, zooms {a.zooms[0]}-{a.zooms[1]}; ~{len(tiles)*5/1024:.0f} MB download, ~{len(tiles)*8/1024:.0f} MB on a 4 KB-cluster card")
out=os.path.join(a.out,'tiles'); os.makedirs(out,exist_ok=True)
def fetch(t):
    z,x,y=t; p=os.path.join(out,str(z),str(x)); fn=os.path.join(p,f"{y}.png")
    if os.path.exists(fn) and os.path.getsize(fn)>0: return 0
    os.makedirs(p,exist_ok=True); url=a.url.format(z=z,x=x,y=y)
    for k in range(4):
        try:
            with urllib.request.urlopen(url,timeout=60) as r: data=r.read()
            open(fn,'wb').write(data); return len(data)
        except Exception as e:
            time.sleep(1+k)
    print("FAILED", url, file=sys.stderr); return -1
t0=time.time(); total=0; done=0; failed=0
with cf.ThreadPoolExecutor(a.threads) as ex:
    for n_bytes in ex.map(fetch,tiles):
        done+=1; total+=max(0,n_bytes); failed+= (n_bytes<0)
        if done%2000==0: print(f"  {done}/{len(tiles)} tiles, {total/1e6:.0f} MB, {time.time()-t0:.0f}s")
print(f"done: {done} tiles, {failed} failed, {total/1e6:.0f} MB in {time.time()-t0:.0f}s -> {out}")
if a.zip:
    zp=a.out.rstrip('/')+'.zip'
    with zipfile.ZipFile(zp,'w',zipfile.ZIP_STORED) as zf:
        for z,x,y in tiles:
            fn=os.path.join(out,str(z),str(x),f"{y}.png")
            if os.path.exists(fn): zf.write(fn, f"{z}/{x}/{y}.png")
    print("zip:", zp)
