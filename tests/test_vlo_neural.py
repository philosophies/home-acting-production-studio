"""Mock isolated worker receipt, actual codec/asset verification; no production queue."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pipeline'))
import studio_edit as edit
import studio_neural as neural

class Neural(unittest.TestCase):
    def test_result_lifecycle(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);root=base/'pipeline';root.mkdir();worker=base/'Vlo-Neural';worker.mkdir()
            (worker/'models-verified.json').write_text('{}');(worker/'heartbeat').touch()
            source='animate/fiction/fiction_final.mp4';path=root/source;path.parent.mkdir(parents=True)
            subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=red:s=1080x1920:r=30:d=.5'.replace('d=.5','d=0.5'),'-f','lavfi','-i','sine=frequency=440:duration=0.5','-c:v','libx264','-threads','2','-c:a','aac','-shortest',str(path)],check=True)
            image=root/'reference.png';subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=blue:s=480x832','-frames:v','1','-threads','1',str(image)],check=True)
            plan={'title':'Invented','schemaVersion':2,'projectId':None,'format':'vertical','clips':[{'source':source,'start':0,'end':.5,'volume':1}]}
            code,saved=edit.save_plan(root,{'id':None,'revision':0,'plan':plan},{source});self.assertEqual(code,200)
            with patch.dict(os.environ,{'VP_VLO_DEV_RUNTIME':'fixture','VP_VLO_NEURAL_QUEUE':str(worker)}):
                api=SimpleNamespace(library=lambda:{'characters':[{'key':'fixture','ready':True,'image':'reference.png'}],'backgrounds':[]});items=[{'source':source,'make':'fiction'}]
                payload={'id':saved['id'],'revision':saved['revision'],'index':0,'character':'fixture','background':''}
                started=edit.neural_action(api,root,'start',payload,items);job=neural.read(neural.folder(root,started['id'])/'job.json')
                again=edit.neural_action(api,root,'start',payload,items);self.assertEqual(job['id'],again['id'])
                remote=worker/('job-'+job['id']);shutil.copyfile(path,remote/'out.mp4')
                receipt={'host':'STUDIO-HOST','inputs':job['inputs'],'frames':15,'output':'0'*64};neural.write(remote/'done.json',receipt)
                with self.assertRaisesRegex(ValueError,'hash mismatch'):neural.status(root,job['id'])
                receipt['output']=neural.digest(remote/'out.mp4');neural.write(remote/'done.json',receipt)
                self.assertEqual(edit.neural_action(api,root,'status',{'job':job['id']},items)['state'],'review')
                name=f"edits/neural/{job['id']}/result.mp4"
                with self.assertRaises(ValueError):edit.source_file(root,name)
                self.assertEqual(edit.neural_action(api,root,'accept',{'job':job['id']},items)['state'],'accepted')
                self.assertEqual(neural.digest(edit.source_file(root,name)),receipt['output'])
                changed={**plan,'clips':[{'source':name,'start':0,'end':.5,'volume':1}]}
                code,saved2=edit.save_plan(root,{'id':saved['id'],'revision':saved['revision'],'plan':changed},{name});self.assertEqual(code,200)
                export=edit.prepare_export(root,saved2['id'],saved2['revision'],{name});out=edit.render(root,saved2['id'],export)
                self.assertGreater(out.stat().st_size,0)
            self.assertTrue(path.is_file())

    def test_busy_worker_and_waiting_job(self):
        with tempfile.TemporaryDirectory() as temp:
            worker=Path(temp)/'Vlo-Neural';worker.mkdir();(worker/'models-verified.json').write_text('{}')
            beat=worker/'heartbeat';beat.touch();old=time.time()-3600;os.utime(beat,(old,old))
            job=worker/('job-'+'a'*24);job.mkdir();(job/'status.json').write_text('{"label":"Working"}')
            with patch.dict(os.environ,{'VP_VLO_DEV_RUNTIME':'fixture','VP_VLO_NEURAL_QUEUE':str(worker)}):
                self.assertFalse(neural.online())                       # not picked up: proves nothing
                (job/'started').touch();self.assertTrue(neural.online())
                for end in ('done.json','error','cancel'):
                    (job/end).touch();self.assertFalse(neural.online());(job/end).unlink()
                os.utime(job/'status.json',(old,old));self.assertFalse(neural.online())
                root=Path(temp)/'pipeline';key='b'*24;local=neural.folder(root,key);local.mkdir(parents=True)
                mine=worker/('job-'+key);mine.mkdir()
                record={'id':key,'state':'queued','created':time.time()-2*3600};neural.write(local/'job.json',record)
                self.assertEqual(neural.status(root,key)['state'],'queued')   # two hours behind another job
                (mine/'started').touch();self.assertEqual(neural.status(root,key)['state'],'queued')
                late=neural.read(local/'job.json');late['started']-=neural.RUN_SECONDS+1;neural.write(local/'job.json',late)
                self.assertEqual(neural.status(root,key)['state'],'failed');self.assertTrue((mine/'cancel').is_file())

if __name__=='__main__':unittest.main()
