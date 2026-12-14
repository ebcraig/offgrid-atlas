#!/usr/bin/env python3
"""Write a .torrent for a set of files without copying them (standard library only).

  scripts/make-torrent.py --name offgrid-atlas-us-2026-11-tiles --out torrents/tiles.torrent \\
      us.pmtiles=./us.pmtiles ATTRIBUTION.txt=dist/ATTRIBUTION.txt

Each argument is PATH_IN_TORRENT=FILE_OR_DIRECTORY_ON_DISK; directories are walked. Files are laid out in the
order given (directories sorted), under one top folder called --name. Also prints SHA-256 per file."""
import argparse, hashlib, os, sys, time

def benc(x):
    if isinstance(x, int): return b'i%de' % x
    if isinstance(x, bytes): return b'%d:%s' % (len(x), x)
    if isinstance(x, str): return benc(x.encode())
    if isinstance(x, list): return b'l' + b''.join(benc(i) for i in x) + b'e'
    if isinstance(x, dict): return b'd' + b''.join(benc(k) + benc(v) for k, v in sorted((k.encode() if isinstance(k, str) else k, v) for k, v in x.items())) + b'e'
    raise TypeError(type(x))

ap = argparse.ArgumentParser()
ap.add_argument('--name', required=True); ap.add_argument('--out', required=True)
ap.add_argument('--piece-mib', type=int, default=4); ap.add_argument('--comment', default='')
ap.add_argument('--tracker', action='append', default=[]); ap.add_argument('--webseed', action='append', default=[])
ap.add_argument('--sums', help='append "sha256  name/path" lines to this file')
ap.add_argument('items', nargs='+')
a = ap.parse_args()

files = []
for it in a.items:
    rel, src = it.split('=', 1)
    if os.path.isdir(src):
        for d, _, fs in sorted(os.walk(src)):
            for f in sorted(fs):
                full = os.path.join(d, f)
                files.append((os.path.join(rel, os.path.relpath(full, src)), full))
    else:
        files.append((rel, src))

plen = a.piece_mib << 20
pieces, buf, sums, total, t0 = [], b'', [], 0, time.time()
for rel, src in files:
    h = hashlib.sha256(); n = 0
    with open(src, 'rb') as f:
        while True:
            chunk = f.read(plen - len(buf))
            if not chunk: break
            h.update(chunk); n += len(chunk); buf += chunk
            if len(buf) == plen:
                pieces.append(hashlib.sha1(buf).digest()); buf = b''
    sums.append((h.hexdigest(), rel, n)); total += n
    print(f'{h.hexdigest()}  {a.name}/{rel}  ({n:,} bytes)', flush=True)
if buf: pieces.append(hashlib.sha1(buf).digest())

info = {'name': a.name, 'piece length': plen, 'pieces': b''.join(pieces),
        'files': [{'length': n, 'path': rel.split(os.sep)} for _, rel, n in sums]}
meta = {'info': info, 'creation date': int(time.time()), 'created by': 'offgrid-atlas make-torrent.py'}
if a.comment: meta['comment'] = a.comment
if a.tracker:
    meta['announce'] = a.tracker[0]; meta['announce-list'] = [[t] for t in a.tracker]
if a.webseed: meta['url-list'] = a.webseed
os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
open(a.out, 'wb').write(benc(meta))
ih = hashlib.sha1(benc(info)).hexdigest()
if a.sums:
    with open(a.sums, 'a') as f:
        for s, rel, n in sums: f.write(f'{s}  {a.name}/{rel}\n')
print(f'{a.out}: {len(files)} files, {total:,} bytes, {len(pieces)} pieces of {a.piece_mib} MiB, info hash {ih}, {time.time()-t0:.0f} s')
print(f'magnet:?xt=urn:btih:{ih}&dn={a.name}' + ''.join(f'&tr={t}' for t in a.tracker))
