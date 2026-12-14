"""scripts/make-torrent.py, and the .torrent files checked in under torrents/."""
import glob, hashlib, os, re, tempfile, unittest
from helpers import REPO, bdecode, read, run_script

class MakeTorrent(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = tmp.name
        self.files = {'big.bin': os.urandom((1 << 20) + 4321), 'folder/b.txt': b'second\n', 'folder/a.txt': b'first\n', 'folder/deep/c.bin': os.urandom(700000), 'notes.txt': b''}
        for name, body in self.files.items():
            os.makedirs(os.path.dirname(os.path.join(self.dir, 'src', name)), exist_ok=True)
            with open(os.path.join(self.dir, 'src', name), 'wb') as f: f.write(body)

    def make(self, *extra):
        r = run_script('make-torrent.py', '--name', 'test-set', '--out', 'out/test.torrent', '--piece-mib', 1, *extra,
                       'map.bin=src/big.bin', 'extras=src/folder', 'NOTES.txt=src/notes.txt', cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.dir, 'out', 'test.torrent'), 'rb') as f: raw = f.read()
        meta, end = bdecode(raw); self.assertEqual(end, len(raw)); return r, meta

    def test_layout_and_hashes(self):
        r, meta = self.make()
        info = meta[b'info']; order = [('map.bin', 'big.bin'), ('extras/a.txt', 'folder/a.txt'), ('extras/b.txt', 'folder/b.txt'), ('extras/deep/c.bin', 'folder/deep/c.bin'), ('NOTES.txt', 'notes.txt')]
        self.assertEqual(info[b'name'], b'test-set'); self.assertEqual(info[b'piece length'], 1 << 20)
        self.assertEqual([(b'/'.join(f[b'path']).decode(), f[b'length']) for f in info[b'files']], [(inside, len(self.files[src])) for inside, src in order])
        stream = b''.join(self.files[src] for _, src in order)          # pieces run across file boundaries
        self.assertEqual(info[b'pieces'], b''.join(hashlib.sha1(stream[i:i + (1 << 20)]).digest() for i in range(0, len(stream), 1 << 20)))
        self.assertEqual(len(info[b'pieces']), 2 * 20)
        ih = hashlib.sha1(meta[b'__raw_info']).hexdigest()
        self.assertIn(f'info hash {ih}', r.stdout); self.assertIn(f'magnet:?xt=urn:btih:{ih}&dn=test-set', r.stdout)
        for inside, src in order: self.assertIn(f'{hashlib.sha256(self.files[src]).hexdigest()}  test-set/{inside}  ({len(self.files[src]):,} bytes)', r.stdout)
        for key in (b'announce', b'announce-list', b'url-list', b'comment'): self.assertNotIn(key, meta)

    def test_the_same_files_give_the_same_info_hash(self):
        first = self.make()[1][b'__raw_info']; second = self.make('--tracker', 'udp://tracker.example:1337/announce', '--comment', 'again')[1][b'__raw_info']
        self.assertEqual(first, second)

    def test_trackers_comment_webseed_and_sums(self):
        r, meta = self.make('--tracker', 'udp://one.example:1337/announce', '--tracker', 'udp://two.example:451/announce', '--comment', 'a test set',
                            '--webseed', 'https://files.example/sets/', '--sums', 'SUMS')
        self.assertEqual(meta[b'announce'], b'udp://one.example:1337/announce'); self.assertEqual(meta[b'announce-list'], [[b'udp://one.example:1337/announce'], [b'udp://two.example:451/announce']])
        self.assertEqual((meta[b'comment'], meta[b'url-list']), (b'a test set', [b'https://files.example/sets/']))
        self.assertTrue(r.stdout.strip().endswith('&tr=udp://one.example:1337/announce&tr=udp://two.example:451/announce'))
        with open(os.path.join(self.dir, 'SUMS')) as f: lines = f.read().splitlines()
        self.assertEqual(lines[0], f"{hashlib.sha256(self.files['big.bin']).hexdigest()}  test-set/map.bin"); self.assertEqual(len(lines), 5)
        self.make('--sums', 'SUMS')                                       # a second set appends to the same list
        with open(os.path.join(self.dir, 'SUMS')) as f: self.assertEqual(len(f.read().splitlines()), 10)

class CheckedInTorrents(unittest.TestCase):
    """The published sets. Their data is far too big for a test, but the torrents, the checksum list and the docs must agree."""
    @classmethod
    def setUpClass(cls):
        cls.torrents = {}
        for path in sorted(glob.glob(os.path.join(REPO, 'torrents', '*.torrent'))):
            with open(path, 'rb') as f: raw = f.read()
            meta, end = bdecode(raw); assert end == len(raw), path; cls.torrents[os.path.basename(path)] = meta
        cls.sums = dict(reversed(line.split('  ', 1)) for line in read('torrents', 'SHA256SUMS').splitlines())
        cls.docs = {name: read(name) for name in ('README.md', 'DATA.md')}

    def test_there_are_torrents(self):
        self.assertGreaterEqual(len(self.torrents), 4)

    def test_each_torrent_is_named_for_its_set(self):
        for name, meta in self.torrents.items():
            self.assertEqual(meta[b'info'][b'name'].decode() + '.torrent', name)

    def test_checksum_list_and_torrents_name_the_same_files(self):
        listed = set()
        for name, meta in self.torrents.items():
            info = meta[b'info']; total = 0
            for f in info[b'files']:
                listed.add(info[b'name'].decode() + '/' + b'/'.join(f[b'path']).decode()); total += f[b'length']
            self.assertEqual(len(info[b'pieces']), 20 * -(-total // info[b'piece length']), name)
        self.assertEqual(listed, set(self.sums))
        for digest in self.sums.values(): self.assertRegex(digest, r'^[0-9a-f]{64}$')

    def test_trackers(self):
        for name, meta in self.torrents.items():
            self.assertGreaterEqual(len(meta[b'announce-list']), 2, name); self.assertEqual(meta[b'announce'], meta[b'announce-list'][0][0], name)

    def test_info_hashes_and_magnet_links_in_the_docs_are_these_torrents(self):
        hashes = {hashlib.sha1(meta[b'__raw_info']).hexdigest(): meta[b'info'][b'name'].decode() for meta in self.torrents.values()}
        text = self.docs['DATA.md'] + self.docs['README.md']
        self.assertEqual(set(re.findall(r'\b[0-9a-f]{40}\b', text.lower())), set(hashes))          # every one written out, and no other
        magnets = re.findall(r'magnet:\?xt=urn:btih:([0-9a-f]{40})&dn=([\w.-]+)', text)
        self.assertEqual(dict(magnets), hashes)                                                    # and each magnet link names its own set

    def test_docs_link_to_every_torrent(self):
        for name in self.torrents: self.assertIn(f'torrents/{name}', self.docs['README.md'] + self.docs['DATA.md'], name)

    def test_the_terrain_credit_file_is_the_one_the_torrents_hash(self):
        body = read('torrents', 'ATTRIBUTION-terrain.txt', mode='rb')
        mine = [digest for path, digest in self.sums.items() if 'terrain' in path and path.endswith('/ATTRIBUTION.txt')]
        self.assertEqual(mine, [hashlib.sha256(body).hexdigest()] * 2)
        for name, meta in self.torrents.items():
            if 'terrain' in name: self.assertIn(len(body), [f[b'length'] for f in meta[b'info'][b'files']], name)

if __name__ == '__main__':
    unittest.main()
