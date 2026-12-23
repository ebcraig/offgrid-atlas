"""Rules the repository keeps (AGENTS.md, "Invariants" and "Things that will bite you"), checked from the files themselves."""
import ast, fnmatch, glob, json, os, re, shutil, subprocess, sys, unittest
from helpers import REPO, read

def exists(*parts): return os.path.exists(os.path.join(REPO, *parts))
def urls(text): return set(re.findall(r'https?://[^\s\'"<>)\\`]+', text))
SHELL = ['bootstrap.sh', 'routing/entrypoint.sh'] + sorted(os.path.relpath(p, REPO) for p in glob.glob(os.path.join(REPO, 'scripts', '*.sh')))
PYTHON = sorted(os.path.relpath(p, REPO) for folder in ('scripts', 'api', 'tests') for p in glob.glob(os.path.join(REPO, folder, '*.py')))
API_DOCKERFILE = os.path.join('api', 'Dockerfile')

class Syntax(unittest.TestCase):
    @unittest.skipUnless(shutil.which('bash'), 'bash is not installed')
    def test_shell_scripts_parse(self):
        self.assertGreater(len(SHELL), 5)
        for path in SHELL:
            r = subprocess.run(['bash', '-n', os.path.join(REPO, path)], capture_output=True, text=True); self.assertEqual(r.returncode, 0, f'{path}: {r.stderr}')

    def test_python_parses_on_this_python(self):
        for path in PYTHON: compile(read(path), path, 'exec')

    @unittest.skipUnless(hasattr(sys, 'stdlib_module_names'), 'needs Python 3.10 to list the standard library')
    def test_only_the_index_builder_and_the_api_heights_need_packages(self):
        ours = {os.path.basename(p)[:-3] for p in PYTHON} | {'helpers'}
        for path in PYTHON:
            if path == os.path.join('scripts', 'build-search.py'): continue
            names = set()
            for node in ast.walk(ast.parse(read(path))):
                if isinstance(node, ast.Import): names |= {a.name.split('.')[0] for a in node.names}
                elif isinstance(node, ast.ImportFrom) and not node.level: names.add(node.module.split('.')[0])
            # The API may use Pillow, and nothing else may (AGENTS.md, invariant 3). The key tool runs on the host, so not there either.
            extra = {'PIL'} if path in (os.path.join('api', 'heights.py'), os.path.join('api', 'server.py')) else set()
            self.assertEqual(names - set(sys.stdlib_module_names) - ours, extra, path)

    def test_the_viewer_has_nothing_to_do_with_the_api(self):
        for path in ('Dockerfile', '.dockerignore', os.path.join('scripts', 'range_server.py')): self.assertNotRegex(read(path), r'(?i)pillow|requirements\.txt|pip install|\bapi/', path)

class Offline(unittest.TestCase):
    """Nothing the browser or the servers load may come from another machine."""
    def test_viewer_loads_only_its_own_files(self):
        page = read('viewer', 'index.html')
        loaded = re.findall(r'<(?:script|link|img|source|iframe)\b[^>]*?\b(?:src|href)="([^"]+)"', page)
        self.assertGreaterEqual(len(loaded), 4)
        for ref in loaded:
            self.assertNotRegex(ref, r'^(\w+:)?//', ref); self.assertTrue(exists('viewer', ref), ref)
        # The style's own address for fonts and icons (rewritten to the page's origin), and the link in the terrain credit.
        self.assertEqual(urls(page), {'http://localhost:8765', 'https://mapterhorn.com/attribution'})
        self.assertNotRegex(page, r'@import|url\(\s*[\'"]?(https?:)?//')

    def test_viewer_sends_the_style_addresses_to_its_own_origin(self):
        page = read('viewer', 'index.html')
        self.assertRegex(page, r"transformRequest[^\n]*'http://localhost:8765'[^\n]*location\.origin")

    def test_styles_point_at_local_files(self):
        def strings(node, key=''):
            if isinstance(node, dict):
                for k, v in node.items(): yield from strings(v, k)
            elif isinstance(node, list):
                for v in node: yield from strings(v, key)
            elif isinstance(node, str): yield key, node
        for name, local in (('osm-bright-viewer.json', 'http://localhost:8765/'), ('osm-bright-tileserver.json', None)):
            style = json.loads(read('style', name))
            for key, value in strings(style):
                if key == 'attribution': continue                           # links in the credit line: clicked, never loaded
                for url in urls(value): self.assertTrue(local and url.startswith(local), f'{name}: {key}: {url}')
        viewer = json.loads(read('style', 'osm-bright-viewer.json'))
        self.assertEqual({s['url'] for s in viewer['sources'].values()}, {'pmtiles://../us.pmtiles'})
        for ext in ('.json', '.png', '@2x.json', '@2x.png'): self.assertTrue(exists('style', 'sprites', 'sprite' + ext), ext)

    def test_vendored_libraries_are_recorded(self):
        notice = read('NOTICE.md'); vendored = os.listdir(os.path.join(REPO, 'viewer', 'vendor'))
        self.assertGreaterEqual(len(vendored), 4)
        for name in vendored: self.assertIn(name, notice)
        self.assertGreaterEqual(len([n for n in os.listdir(os.path.join(REPO, 'licenses')) if 'BSD-3-Clause' in n]), 3)

class Credit(unittest.TestCase):
    def test_map_credit(self):
        credit = json.loads(read('style', 'osm-bright-viewer.json'))['sources']['openmaptiles']['attribution']
        self.assertIn('&copy; OpenMapTiles', credit); self.assertIn('&copy; OpenStreetMap contributors', credit)
        page = read('viewer', 'index.html')
        self.assertIn('© OpenStreetMap contributors', page)               # shown when the street map itself is absent
        self.assertIn('© Mapterhorn', page)                               # shown with Terrain on

class Downloads(unittest.TestCase):
    """Every download carries a version and a SHA-256, and the Dockerfiles fetch the same bytes as bootstrap.sh."""
    def setUp(self):
        self.pinned = dict(re.findall(r'fetch (https://\S+) \S+ \\\n\s+([0-9a-f]{64})\b', read('bootstrap.sh')))

    def test_bootstrap_pins_what_it_fetches(self):
        script = read('bootstrap.sh')
        self.assertGreaterEqual(len(self.pinned), 3)
        self.assertEqual(len(self.pinned), len(re.findall(r'^\s*fetch https://', script, re.M)), 'a fetch without a SHA-256')
        for url in self.pinned: self.assertRegex(url, r'/v?\d+\.\d+', url)

    def test_dockerfiles_use_the_same_pins(self):
        for path in ('Dockerfile', os.path.join('routing', 'Dockerfile'), API_DOCKERFILE):
            adds = re.findall(r'ADD --checksum=sha256:([0-9a-f]{64}) \\\n\s+(https://\S+)', read(path))
            self.assertEqual(len(adds), 1, path)
            for digest, url in adds: self.assertEqual(self.pinned.get(url), digest, f'{path}: {url}')

    def test_base_images_name_a_version(self):
        for path in ('Dockerfile', os.path.join('routing', 'Dockerfile'), API_DOCKERFILE):
            images = re.findall(r'^FROM (\S+)', read(path), re.M); self.assertEqual(len(images), 2, path)
            for image in images: self.assertRegex(image, r':\d', f'{path}: {image}')

    def test_the_api_package_is_pinned_and_checked(self):
        lines = ' '.join(line for line in read('api', 'requirements.txt').replace('\\\n', ' ').splitlines() if line and not line.startswith('#'))
        self.assertRegex(lines, r'^pillow==\d+\.\d+\.\d+( +--hash=sha256:[0-9a-f]{64}){2}$')
        self.assertRegex(read(API_DOCKERFILE), r'pip install [^\n]*--no-deps [^\n]*--only-binary :all: --require-hashes -r api/requirements\.txt'); self.assertEqual(read(API_DOCKERFILE).count('pip install'), 1)

class Containers(unittest.TestCase):
    def setUp(self):
        self.workflow = read('.github', 'workflows', 'container.yml')
        self.triggers = [[p.strip().strip('"') for p in line.split(',')] for line in re.findall(r'^\s+paths: \[(.+)\]$', self.workflow, re.M)]

    def watched(self, path):
        return all(any(fnmatch.fnmatch(path, pattern.replace('/**', '/*')) for pattern in paths) for paths in self.triggers)

    def test_workflow_runs_on_push_and_on_pull_request(self):
        self.assertEqual(len(self.triggers), 2); self.assertEqual(*self.triggers)

    def test_viewer_image_files_are_in_all_three_lists(self):
        copied = [src for line in re.findall(r'^COPY (?!--from)(.+)$', read('Dockerfile'), re.M) for src in line.split()[:-1]]
        allowed = [line[1:] for line in read('.dockerignore').splitlines() if line.startswith('!')]
        self.assertGreaterEqual(len(copied), 8)
        for src in copied:
            self.assertTrue(exists(src), src)
            self.assertIn(src, allowed, f'{src} is not let through by .dockerignore')
            if src not in ('LICENSE', 'NOTICE.md', 'DATA.md', 'licenses/'):      # text files that do not change what the image does
                self.assertTrue(self.watched(src + 'x' if src.endswith('/') else src), f'{src} does not trigger the workflow')
        for path in ('Dockerfile', '.dockerignore', 'compose.yaml', '.github/workflows/container.yml'): self.assertTrue(self.watched(path), path)

    def test_api_image_files_are_in_all_three_lists(self):
        copied = [src for line in re.findall(r'^COPY (?!--from)(.+)$', read(API_DOCKERFILE), re.M) for src in line.split()[:-1]]
        allowed = [line[1:] for line in read('api', 'Dockerfile.dockerignore').splitlines() if line.startswith('!')]
        self.assertEqual(sorted(copied), sorted(allowed)); self.assertEqual(read('api', 'Dockerfile.dockerignore').splitlines()[1], '*')
        for src in copied:
            self.assertTrue(exists(src), src)
            if src not in ('LICENSE', 'NOTICE.md', 'DATA.md', 'licenses/'): self.assertTrue(self.watched(src), f'{src} does not trigger the workflow')
        for path in (API_DOCKERFILE, 'api/Dockerfile.dockerignore', 'tests/test_api.py', 'tests/helpers.py'): self.assertTrue(self.watched(path), path)

    def test_routing_image_files_are_in_all_three_lists(self):
        copied = [src for line in re.findall(r'^COPY (?!--from)(.+)$', read('routing', 'Dockerfile'), re.M) for src in line.split()[:-1]]
        allowed = [line[1:] for line in read('routing', '.dockerignore').splitlines() if line.startswith('!')]
        self.assertEqual(sorted(copied), ['config.yml', 'entrypoint.sh']); self.assertEqual(sorted(allowed), sorted(copied))
        self.assertEqual(read('routing', '.dockerignore').splitlines()[1], '*')
        for src in copied + ['Dockerfile', '.dockerignore']: self.assertTrue(self.watched('routing/' + src), src)

    def test_viewer_image_links_every_data_file_the_server_reads(self):
        server = read('scripts', 'range_server.py'); dockerfile = read('Dockerfile')
        terrain = ast.literal_eval(re.search(r'^TERRAIN_FILES = (\(.+?\))', server, re.M).group(1))
        self.assertEqual(terrain, ('terrain.pmtiles', 'terrain-z12.pmtiles'))      # the published torrents carry these exact names
        for name in terrain + ('us.pmtiles',): self.assertIn(f'ln -s /data/{name} {name}', dockerfile)
        self.assertIn('/data/search/places.sqlite', dockerfile)

    def test_nothing_is_published_beyond_this_machine(self):
        compose = read('compose.yaml'); ports = re.findall(r'^\s+- "([^"]*:\d+)"$', compose, re.M); mounts = re.findall(r'^\s+- "([^"]*:/data[^"]*)"$', compose, re.M)
        self.assertEqual(len(ports), 2); self.assertTrue(all(p.startswith('127.0.0.1:') for p in ports), ports)
        self.assertEqual(len(mounts), 3); self.assertTrue(all(m.endswith(':/data:ro') for m in mounts), mounts)
        for path in (('scripts', 'range_server.py'), ('api', 'server.py')): self.assertIn("os.environ.get('HOST', '127.0.0.1')", read(*path))
        for path in ('Dockerfile', os.path.join('routing', 'Dockerfile'), API_DOCKERFILE): self.assertRegex(read(path), r'(?m)^USER nobody$')

    def test_the_api_is_opt_in_and_gets_the_key_folder_read_only(self):
        service = re.search(r'(?ms)^  api:\n(.+?)(?=^  \w|\Z)', read('compose.yaml')).group(1)
        for line in ('profiles: [api]', '- "${ATLAS_KEYS:-./keys}:/keys:ro"', 'read_only: true', 'cap_drop: [ALL]'): self.assertIn(line, service)

@unittest.skipUnless(shutil.which('git') and exists('.git'), 'not a git checkout')
class Git(unittest.TestCase):
    def git(self, *args): return subprocess.run(['git', '-C', REPO, *args], capture_output=True, text=True)

    def test_map_data_cannot_be_committed_by_accident(self):
        # Folders are named themselves, not a file inside: in a working checkout they are often links to another disk.
        for path in ('us.pmtiles', 'us-latest.osm.pbf', 'terrain.pmtiles', 'terrain-z12.pmtiles', 'terrain.pmtiles.part', 'terrain-z12.pmtiles.part.json', 'search/places.sqlite',
                     'routing/graph-us', 'tools', 'data', 'dist', 'keys', 'keys/keys.json', 'style/fonts', 'style/fonts.zip', 'scripts/__pycache__/x.pyc'):
            r = self.git('check-ignore', '-q', '--no-index', path); self.assertEqual(r.returncode, 0, f'{path} is not ignored {r.stderr}')

    def test_no_data_or_tools_are_tracked(self):
        tracked = self.git('ls-files').stdout.splitlines(); self.assertGreater(len(tracked), 30)
        for path in tracked:
            self.assertNotRegex(path, r'\.(pmtiles|pbf|sqlite|jar|mbtiles|zip)$|^(tools|data|dist|keys)/|^style/fonts/|^routing/graph-us/', path)
            self.assertLess(os.path.getsize(os.path.join(REPO, path)), 2 << 20, f'{path} is over 2 MB')

class Docs(unittest.TestCase):
    """Links between the documents, and from them to files and images, lead somewhere."""
    PAGES = ['README.md', 'AGENTS.md', 'CONTRIBUTING.md', 'DATA.md', 'NOTICE.md', 'SECURITY.md', os.path.join('docs', 'reference.md'), os.path.join('docs', 'api.md')]

    @staticmethod
    def anchors(text):
        text = re.sub(r'```.*?```', '', text, flags=re.S); out = set(re.findall(r'<a (?:name|id)="([^"]+)"', text))
        for title in re.findall(r'^#{1,6} +(.+?) *$', text, re.M):
            title = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', title).replace('`', '').replace('*', '')
            out.add(re.sub(r'[^\w\- ]', '', title.lower()).replace(' ', '-'))
        return out

    def test_links_and_images(self):
        checked = 0
        for page in self.PAGES:
            text = read(page); here = os.path.dirname(page); prose = re.sub(r'```.*?```', '', text, flags=re.S)
            targets = re.findall(r'\]\(([^)\s]+)\)', prose) + re.findall(r'<(?:img|a|source)\b[^>]*?\b(?:src|href|srcset)="([^"]+)"', prose)
            for target in targets:
                if re.match(r'^(https?|mailto|magnet):', target): continue
                path, _, anchor = target.partition('#'); checked += 1
                dest = os.path.normpath(os.path.join(here, path)) if path else page
                self.assertTrue(exists(dest), f'{page}: {target}')
                if anchor and dest.endswith('.md'): self.assertIn(anchor, self.anchors(read(dest)), f'{page}: {target}')
        self.assertGreater(checked, 40)

if __name__ == '__main__':
    unittest.main()
