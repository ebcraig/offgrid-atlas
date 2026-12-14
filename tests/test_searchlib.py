"""scripts/searchlib.py: query normalization and ranking, and its agreement with the index builder."""
import ast, os, re, sqlite3, tempfile, unittest
from helpers import SCRIPTS, PLACES, write_places
import searchlib

class Norm(unittest.TestCase):
    def test_cases(self):
        for raw, want in {'N. Main St.': 'n main st', 'North Main Street': 'n main st', 'Barnes & Noble': 'barnes and noble',
                          "O'Hare": 'ohare', '  Blue   Ridge\tParkway ': 'blue ridge pkwy', 'I-40 / US-70': 'i 40 us 70',
                          'Café Olé': 'caf ol', '': '', '!!!': ''}.items():
            self.assertEqual(searchlib.norm(raw), want, raw)

    def test_normalizing_twice_changes_nothing(self):
        for _, _, _, _, _, _, _, text in PLACES:
            once = searchlib.norm(text); self.assertEqual(searchlib.norm(once), once)

class InStepWithTheIndexBuilder(unittest.TestCase):
    """build-search.py keeps its own copy of ABBR and norm (it cannot be imported without pyosmium and shapely).
    The index is written with one and queried with the other, so they must not drift apart."""
    def setUp(self):
        with open(os.path.join(SCRIPTS, 'build-search.py')) as f: tree = ast.parse(f.read())
        self.theirs = {'re': re}
        for node in tree.body:
            if (isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', None) == 'ABBR') or (isinstance(node, ast.FunctionDef) and node.name == 'norm'):
                exec(compile(ast.Module(body=[node], type_ignores=[]), 'build-search.py', 'exec'), self.theirs)
        self.assertIn('ABBR', self.theirs); self.assertIn('norm', self.theirs)

    def test_same_abbreviations(self):
        # Only entries that can change a word count: norm looks words up one at a time, so a key with a space in it
        # never matches, and an entry that maps a word to itself does nothing.
        live = lambda table: {k: v for k, v in table.items() if ' ' not in k and k != v}
        self.assertEqual(live(self.theirs['ABBR']), live(searchlib.ABBR))

    def test_same_normalization(self):
        samples = [text for *_, text in PLACES] + ["N. Main St. & 3rd Ave", "Martin Luther King Jr. Boulevard", "D'Angelo's   Place", 'Route 66 (Historic)', 'ÀÉÎ road', "rock 'n' roll highway"]
        words = sorted(set(searchlib.ABBR) | set(self.theirs['ABBR']) | {w for k in self.theirs['ABBR'] for w in k.split()})
        samples += words + [f'{a} {b}' for a in words for b in words]
        for s in samples: self.assertEqual(self.theirs['norm'](s), searchlib.norm(s), s)

class Search(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(); path = os.path.join(cls.tmp.name, 'search', 'places.sqlite')
        write_places(path, PLACES); cls.db = sqlite3.connect(path)
    @classmethod
    def tearDownClass(cls):
        cls.db.close(); cls.tmp.cleanup()
    def labels(self, q, **kw): return [r['label'] for r in searchlib.search(self.db, q, **kw)]

    def test_coordinates_pass_straight_through(self):
        self.assertEqual(searchlib.search(self.db, ' 35.5951, -82.5515 '), [{'label': '35.5951, -82.5515', 'cls': 'coordinate', 'lat': 35.5951, 'lon': -82.5515}])

    def test_nothing_to_search_for(self):
        for q in ('', '   ', '!!!', '"'): self.assertEqual(searchlib.search(self.db, q), [], q)

    def test_result_shape(self):
        r = searchlib.search(self.db, 'asheville')[0]
        self.assertEqual(set(r), {'id', 'label', 'cls', 'lat', 'lon'}); self.assertEqual((r['cls'], r['lat'], r['lon']), ('place:city', 35.595, -82.551))

    def test_last_word_matches_as_a_prefix(self):
        self.assertEqual(self.labels('ashev')[0], 'Asheville, Buncombe County, NC')
        self.assertEqual(self.labels('springfield gard'), ['Springfield Gardens Apartments, Springfield, MO'])
        self.assertEqual(self.labels('ashev buncombe'), [])                      # only the last word may be cut short

    def test_abbreviations_meet_in_the_middle(self):
        for q in ('north main street asheville', 'n main st asheville', 'N. Main St., Asheville'):
            self.assertEqual(self.labels(q)[0], 'North Main Street, Asheville, Buncombe County, NC', q)

    def test_punctuation_in_names(self):
        self.assertEqual(self.labels('ohare')[0], "O'Hare International Airport, Chicago, IL")
        self.assertEqual(self.labels("o'hare airport")[0], "O'Hare International Airport, Chicago, IL")
        self.assertEqual(self.labels('barnes & noble')[0], 'Barnes & Noble, Asheville, NC')

    def test_query_syntax_is_not_interpreted(self):
        for q in ('asheville OR georgia', 'asheville*', '"asheville', 'asheville) AND (', 'NEAR(asheville)', 'norm:asheville'):
            searchlib.search(self.db, q)                                         # must not raise

    def test_a_state_outranks_a_street_of_the_same_name(self):
        self.assertEqual(self.labels('georgia')[:2], ['Georgia', 'Georgia Avenue, Washington, DC'])

    def test_the_exact_name_outranks_a_longer_one(self):
        got = self.labels('springfield')
        self.assertEqual(set(got[:2]), {'Springfield, Sangamon County, IL', 'Springfield, Greene County, MO'}); self.assertEqual(got[2], 'Springfield Gardens Apartments, Springfield, MO')

    def test_a_name_that_is_the_whole_query_outranks_a_bigger_place_that_contains_it(self):
        self.assertEqual(self.labels('lebanon'), ['Lebanon, Grafton County, NH', 'East Lebanon, Grafton County, NH', 'New Lebanon, Columbia County, NY'])
        self.assertEqual(self.labels('new lebanon'), ['New Lebanon, Columbia County, NY'])

    def test_so_does_a_label_that_begins_with_the_query(self):
        self.assertEqual(self.labels('lebanon grafton'), ['Lebanon, Grafton County, NH', 'East Lebanon, Grafton County, NH'])

    def test_nearer_wins_between_equals(self):
        self.assertEqual(self.labels('springfield', lat=37.0, lon=-93.0)[0], 'Springfield, Greene County, MO')
        self.assertEqual(self.labels('springfield', lat=40.0, lon=-89.0)[0], 'Springfield, Sangamon County, IL')

    def test_a_leading_number_means_an_address(self):
        got = self.labels('1600 pennsylvania ave washington')
        self.assertEqual(got[0], '1600 Pennsylvania Avenue Northwest, Washington, DC 20500')
        self.assertIn('Pennsylvania Avenue Northwest, Washington, DC', got)      # the street itself is offered too
        self.assertNotIn('1700 Pennsylvania Avenue Northwest, Washington, DC 20006', got)
        self.assertEqual(self.labels('1700 pennsylvania avenue northwest')[0], '1700 Pennsylvania Avenue Northwest, Washington, DC 20006')

    def test_limit(self):
        self.assertEqual(len(self.labels('springfield', limit=2)), 2); self.assertEqual(len(self.labels('springfield', limit=1)), 1)

    def test_no_duplicates(self):
        ids = [r['id'] for r in searchlib.search(self.db, '1600 pennsylvania avenue northwest washington')]
        self.assertEqual(len(ids), len(set(ids)))

if __name__ == '__main__':
    unittest.main()
