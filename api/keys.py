#!/usr/bin/env python3
"""Keys for the map API: one per app, each limited to the permissions it was given.
  python3 api/keys.py add my-app --scopes tiles,heights --out /path/to/the/app/secrets/atlas-key
  python3 api/keys.py list
  python3 api/keys.py revoke 1f3a9c02          one key, by the id that `list` shows
  python3 api/keys.py revoke my-app            every key of that app
The list is keys/keys.json in the checkout, or --keys FILE. It holds a SHA-256 of each key and never the key, so
`add` writes the key straight into the app's own secret file (mode 0600) and does not show it. The server reads the
list again whenever it changes: a new key works, and a revoked one stops, without a restart.
To replace a key, `add` a new one with --replace, let the app pick it up, then revoke the old id."""
import argparse, contextlib, fcntl, hashlib, hmac, json, os, re, secrets, sys, tempfile, time

SCOPES = ('tiles', 'heights')
APP, KEY = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?'), re.compile(r'atlas_([0-9a-f]{8})_[A-Za-z0-9_-]{43}')
DEFAULT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'keys', 'keys.json')

def digest(key):
    # A plain SHA-256 is enough here: a key is 256 random bits, so there is nothing to guess from its hash.
    return hashlib.sha256(key.encode('ascii')).hexdigest()

def new_key():
    """-> (id, key). The id is part of the key, so a list or a log can name a key without showing it."""
    kid = secrets.token_hex(4); return kid, f'atlas_{kid}_{secrets.token_urlsafe(32)}'

def parse(text):
    """The key list as {id: entry}. Raises ValueError for anything that is not exactly a key list."""
    out = {}; doc = json.loads(text)
    if not isinstance(doc, dict) or not isinstance(doc.get('keys'), list): raise ValueError('no list of keys')
    for k in doc['keys']:
        ok = (isinstance(k, dict) and re.fullmatch(r'[0-9a-f]{8}', str(k.get('id'))) and k['id'] not in out and APP.fullmatch(str(k.get('app')))
              and re.fullmatch(r'[0-9a-f]{64}', str(k.get('sha256'))) and isinstance(k.get('scopes'), list) and all(isinstance(s, str) for s in k['scopes']))
        if not ok: raise ValueError('an entry is damaged')
        out[k['id']] = k
    return out

class Keys:
    """The server's view of the list. The file is looked at on every request and read again when it has changed."""
    def __init__(self, path): self.path = path; self.seen = None; self.keys = {}; self.ok = True
    def refresh(self):
        try: st = os.stat(self.path); seen = (st.st_ino, st.st_size, st.st_mtime_ns)
        except FileNotFoundError: seen = 'missing'
        except OSError as e: seen = f'unreadable ({e.strerror})'
        if seen == self.seen: return
        keys = {}; ok = True
        if isinstance(seen, tuple):
            try:
                with open(self.path, encoding='utf-8') as f: keys = parse(f.read())
                print(f'keys: {len(keys)} in {self.path}', flush=True)
            except (OSError, ValueError) as e: ok = False; print(f'keys: {self.path} cannot be used, so every key is refused: {type(e).__name__}', flush=True)
        else:
            ok = seen == 'missing'; print(f'keys: {self.path} is {seen}, so every key is refused', flush=True)
        self.keys, self.ok, self.seen = keys, ok, seen
    def check(self, key):
        """The list's entry for a key, or None."""
        m = KEY.fullmatch(key); e = self.keys.get(m.group(1)) if m else None
        return e if e and hmac.compare_digest(e['sha256'], digest(key)) else None

# ---- the command line ----
@contextlib.contextmanager
def locked(path):
    """Two commands at once must not lose each other's change. The folder is locked, not the file, which gets replaced."""
    folder = os.path.dirname(os.path.abspath(path)); os.makedirs(folder, exist_ok=True); fd = os.open(folder, os.O_RDONLY)
    try: fcntl.flock(fd, fcntl.LOCK_EX); yield
    finally: os.close(fd)

def load(path):
    try:
        with open(path, encoding='utf-8') as f: return list(parse(f.read()).values())
    except FileNotFoundError: return []
    except ValueError as e: sys.exit(f'{path} is not a key list ({e}); nothing was changed')

def write(path, text, mode, owner=None, replace=True):
    """Put a file in place whole or not at all: a reader never sees half of it."""
    path = os.path.abspath(path); fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix='.' + os.path.basename(path) + '.')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(text); f.flush(); os.fchmod(f.fileno(), mode)
            if owner: os.fchown(f.fileno(), *owner)
            os.fsync(f.fileno())
        if replace: os.replace(tmp, path)
        else: os.link(tmp, path); os.unlink(tmp)            # link, unlike rename, fails when the name is taken
    except BaseException:
        with contextlib.suppress(FileNotFoundError): os.unlink(tmp)
        raise

def save(path, keys): write(path, json.dumps({'keys': keys}, indent=1) + '\n', 0o644)   # hashes only; the container's user must read it

def owner(text):
    m = re.fullmatch(r'(\d+):(\d+)', text)
    if not m: raise argparse.ArgumentTypeError('give numbers, as in 1000:1000')
    return int(m.group(1)), int(m.group(2))
def app(text):
    if not APP.fullmatch(text): raise argparse.ArgumentTypeError('use lower-case letters, digits and hyphens, at most 40')
    return text
def scopes(text):
    got = sorted(set(text.split(',')), key=lambda s: SCOPES.index(s) if s in SCOPES else -1)
    if not set(got) <= set(SCOPES): raise argparse.ArgumentTypeError('choose from ' + ', '.join(SCOPES))
    return got

def main(argv=None):
    p = argparse.ArgumentParser(description='Make, list and revoke keys for the map API.')
    p.add_argument('--keys', default=os.environ.get('ATLAS_KEYS_FILE', DEFAULT), metavar='FILE', help='the key list (default: keys/keys.json in the checkout)')
    sub = p.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('add', help='make a key'); a.add_argument('app', type=app)
    a.add_argument('--scopes', type=scopes, required=True, help='comma-separated: ' + ', '.join(SCOPES))
    a.add_argument('--out', required=True, metavar='FILE', help="the app's secret file, which gets the key; - prints it instead")
    a.add_argument('--replace', action='store_true', help='allow --out to replace a file that exists')
    a.add_argument('--owner', type=owner, metavar='UID:GID', help='who may read the secret file (default: you)')
    sub.add_parser('list', help='show the keys: id, app, permissions, date')
    r = sub.add_parser('revoke', help='stop one key (by id) or all keys of an app (by name)'); r.add_argument('which')
    o = p.parse_args(argv)
    if o.cmd == 'list':
        for k in load(o.keys): print(f"{k['id']}  {k['app']:<24} {','.join(k['scopes']):<16} {k.get('created', '')}")
        return
    with locked(o.keys):
        keys = load(o.keys)
        if o.cmd == 'revoke':
            gone = [k for k in keys if o.which in (k['id'], k['app'])]
            if not gone: sys.exit(f'no key or app is called {o.which}')
            save(o.keys, [k for k in keys if k not in gone])
            for k in gone: print(f"revoked {k['id']} ({k['app']})")
            return
        kid, key = new_key()
        while kid in {k['id'] for k in keys}: kid, key = new_key()
        entry = {'id': kid, 'app': o.app, 'scopes': o.scopes, 'sha256': digest(key), 'created': time.strftime('%Y-%m-%d', time.gmtime())}
        # The list first: if the secret file then cannot be written, the entry is taken back and no unknown key is left.
        save(o.keys, keys + [entry])
        try:
            if o.out == '-': print(key)
            else: write(o.out, key + '\n', 0o600, o.owner, o.replace)
        except OSError as e:
            save(o.keys, keys)
            sys.exit(f'{o.out} exists; add --replace to put the new key in its place' if isinstance(e, FileExistsError) else f'cannot write {o.out}: {e.strerror}')
        print(f"made {kid} for {o.app} ({','.join(o.scopes)})" + ('' if o.out == '-' else f', key in {o.out}'), file=sys.stderr)
        others = [k['id'] for k in keys if k['app'] == o.app]
        if others: print(f"still working for {o.app}: {', '.join(others)}. Revoke when the app uses the new key.", file=sys.stderr)

if __name__ == '__main__': main()
