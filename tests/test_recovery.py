"""Temporary trees only. Set VP_TEST_PARENT to an owner-only SMB sandbox for the transfer check."""
import os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pipeline'))
import studio_jobs as sj
import rogqueue as q


class Recovery(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory(dir=os.getenv('VP_TEST_PARENT')) as work, tempfile.TemporaryDirectory() as local:
            root=Path(work)
            data=Path(local)
            project=data/'animate/synthetic'
            project.mkdir(parents=True)
            (project/'script.txt').write_text('[shot1.png | RIVER center]\nRIVER: Is this the last bus?\n')
            with patch.multiple(q,QROOT=str(root),DATA=str(data)):
                names={'project':'synthetic'}
                jid=q.submit('animate_voices',names,{})
                self.assertEqual(jid,q.submit('animate_voices',names,{}))
                jd=root/'waiting'/jid
                self.assertEqual((jd/'in/animate/synthetic/script.txt').read_bytes(),(project/'script.txt').read_bytes())
                jd.rename(root/'failed'/jid)
                job=q.load_job(str(root/'failed'/jid))
                job.update(steps_done=['art'],error='simulated interruption')
                q.save_job(job)
                q.retry(jid)
                job=q.load_job(str(jd))
                self.assertEqual(job['steps_done'],['art'])
                self.assertNotIn('error',job)
                out=jd/'out/animate/synthetic'
                out.mkdir(parents=True)
                (out/'marker.txt').write_text('synthetic result')
                jd.rename(root/'done'/jid)
                q.collect()
                self.assertEqual((project/'marker.txt').read_text(),'synthetic result')
                self.assertTrue((root/'archive'/jid).exists())

    def test_restart(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(sj,'JROOT',folder), patch.object(sj.threading.Thread,'start'):
            Path(folder,'running').mkdir()
            sj.write(sj.path('running','resume'),{'id':'resume','kind':'asset_here'})
            bad=Path(folder,'running/broken.json')
            bad.write_text('{')
            sj.Runner(log=lambda *args:None).start()
            self.assertEqual(sj.read(sj.path('waiting','resume'))['history'][-1][1],'restarted')
            self.assertEqual(Path(folder,'failed/broken.json.unreadable').read_text(),'{')
