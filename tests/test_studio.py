import sys, json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root/'pipeline'), str(root/'selftape')]
import academy, studio_rates, studio_jobs, rogqueue


class Studio(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        for obj,key,value in [(academy,'DB',self.path/'progress.db'),
                              (studio_rates,'FILE',self.path/'rates.json'),
                              (studio_jobs,'HERE',str(self.path))]:
            override = patch.object(obj,key,value)
            override.start()
            self.addCleanup(override.stop)
        self.data = dict(version=1, projects=[], evidence=[
            [dict(level=0,note='') for j in range(2)] for i in range(12)])

    def test_validation(self):
        self.assertTrue(academy.valid(self.data))
        self.assertFalse(academy.valid(self.data | dict(projects=[{}])))
        self.data['evidence'][0][0]['level'] = True
        self.assertFalse(academy.valid(self.data))
        self.data['evidence'][0][0] = dict(level=1,note='a'*4001)
        self.assertFalse(academy.valid(self.data))

    def test_concurrent(self):
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _:academy.progress(dict(revision=0,state=self.data))[0],range(4)))
        self.assertEqual(sorted(results),[200,409,409,409])
        self.assertEqual(academy.progress(),(200,dict(revision=1,state=self.data)))

    def test_estimates(self):
        folder = self.path/'takes/demo/source'
        folder.mkdir(parents=True)
        for i in range(3):
            (folder/f'seg{i:03}.mp4').touch()
        self.assertLess(studio_jobs.ryzen_minutes('demo'),30)
        (folder/'seg003.mp4').touch()
        self.assertGreater(studio_jobs.ryzen_minutes('demo'),30)
        studio_rates.FILE.write_text('{"vp_01_asset_segment":100,"vp_03_bgswap_segment":50}')
        self.assertEqual(studio_jobs.ryzen_minutes('demo'),10)
        studio_rates.learn('vp_01_asset_segment',200)
        self.assertEqual(studio_rates.read()['vp_01_asset_segment'],140)
        studio_rates.FILE.write_text('invalid')
        studio_rates.learn('comfy',10)
        self.assertEqual(studio_rates.FILE.read_text(),'invalid')

    def test_failed_swap(self):
        path = self.path/'test.json'
        rogqueue.write_json(path,{'v':1})
        with patch('rogqueue.os.replace',side_effect=PermissionError),patch('rogqueue.time.sleep'):
            with self.assertRaises(PermissionError):
                rogqueue.write_json(path,{'v':2})
        self.assertEqual(json.loads(path.read_text()),{'v':1})
        self.assertFalse(list(self.path.glob('*.tmp')))

    def test_preview_steps(self):
        steps=rogqueue.KINDS['animate_voices']['steps']
        self.assertEqual([step[1] for step in steps],['art','voices','lines'])

    def test_sources(self):
        for folder in ('pipeline','selftape'):
            for src in (root/folder).rglob('*.py'):
                compile(src.read_bytes(),str(src),'exec')
