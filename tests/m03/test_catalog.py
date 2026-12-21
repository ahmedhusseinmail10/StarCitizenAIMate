import sys, tempfile, unittest, sqlite3, json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'game-data/m03'))
import catalog
class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'test.db'; self.data=json.loads((ROOT/'game-data/m03/synthetic.json').read_text()); catalog.create(self.path,self.data)
    def test_roundtrip(self):
        self.assertEqual({t:sorted(map(str, [sorted(r.items()) for r in rows])) for t,rows in catalog.export(self.path).items()}, {t:sorted(map(str, [sorted(r.items()) for r in rows])) for t,rows in self.data.items()})
    def test_no_overwrite(self):
        with self.assertRaises(FileExistsError): catalog.create(self.path,self.data)
    def reject(self,table,row):
        self.data[table].append(row); p=self.path.with_name('bad.db')
        with self.assertRaises(sqlite3.IntegrityError): catalog.create(p,self.data)
        self.assertFalse(p.exists())
    def test_wrong_size(self):
        self.reject('compatibility',dict(self.data['compatibility'][0],size=9))
    def test_wrong_kind(self):
        self.reject('compatibility',dict(self.data['compatibility'][0],kind='TORPEDO'))
    def test_cross_build(self):
        self.reject('ships',dict(self.data['ships'][0],build='missing'))
    def test_cross_station(self):
        self.reject('group_members',dict(self.data['group_members'][0],station='missing'))
    def test_null_key(self):
        self.reject('ships',dict(self.data['ships'][0],id=None))
    def test_unlisted_bespoke(self):
        self.reject('equipped',dict(self.data['equipped'][0],weapon='special'))
    def test_multiple_groups(self):
        self.assertEqual(len(catalog.export(self.path)['firing_groups']),2)
    def test_channels(self):
        self.assertEqual({r['channel'] for r in catalog.export(self.path)['builds']},{'LIVE','PTU','EPTU'})
