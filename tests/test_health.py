import hashlib, sqlite3, json, tempfile, unittest, sys
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'selftape'))
import studio_health as h


class Health(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.enterContext(patch.multiple(h,ROOT=root,OPS=root/'_maintenance'))
        h.OPS.mkdir()
        (root/'data').mkdir()
        self.path=root/'data/academy.sqlite3'

    def test_backup(self):
        self.assertIn('No progress',h.backup()['state'])
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('create table learner (id integer, revision integer, payload text)')
            db.execute("insert into learner values (1,3,'synthetic')")
        self.assertEqual(h.backup()['revision'],3)
        self.assertEqual(h.backup()['state'],'Verified')
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('update learner set revision=4')
        self.assertEqual(h.backup()['revision'],4)
        self.path.write_bytes(b'damaged')
        with self.assertRaises(sqlite3.DatabaseError):
            h.backup()
        with closing(sqlite3.connect(next((h.OPS/'academy').glob('*.sqlite3')))) as db:
            self.assertEqual(h.check(db),4)

    def test_gates(self):
        with self.assertRaises(ValueError):h.launch('other')
        for q in h.QUEUES:(h.ROOT/q).mkdir(parents=True)
        busy=h.ROOT/h.QUEUES[0]/'busy'
        busy.touch()
        with self.assertRaisesRegex(ValueError,'busy'):h.launch('full')
        busy.unlink()
        (h.ROOT/'render-queue/worker.json').write_text('{"state":"idle"}')
        (h.ROOT/'Test-RyzenStudio.ps1').write_text('invalid')
        with self.assertRaisesRegex(ValueError,'version'):h.launch('quick')
        self.assertEqual(hashlib.sha256((Path(__file__).resolve().parents[1]/'Test-RyzenStudio.ps1').read_bytes()).hexdigest(),h.TEST_HASH)
