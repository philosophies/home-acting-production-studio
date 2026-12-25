"""Synthetic Vlo layered export, with mixed frame rates, orientations, opacity and a gap."""
from pathlib import Path
import hashlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
import studio_edit as edit


def ff(*args):
    return subprocess.check_output(['ffmpeg', '-v', 'error', '-nostdin', '-y', *map(str,args)])


def frame(path, at):
    return ff('-ss', at, '-i', path, '-frames:v','1','-vf','crop=2:2:(iw-2)/2:(ih-2)/2,scale=1:1','-pix_fmt','rgb24','-f','rawvideo','-')[:3]


class Layered(unittest.TestCase):
    def test_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'takes').mkdir()
            a='takes/a.mp4';b='takes/b.mp4'
            ff('-f','lavfi','-i','color=red:s=320x480:r=24:d=2','-f','lavfi','-i','sine=frequency=440:duration=2','-c:v','libx264','-c:a','aac','-shortest',root/a)
            ff('-f','lavfi','-i','color=blue:s=480x320:r=25:d=1','-c:v','libx264',root/b)
            hashes={name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in (a,b)}
            plan={'title':'Layered fixture','format':'vertical','schemaVersion':2,'projectId':None,'tracks':[
                {'id':'top','visible':True,'mute':False,'lock':False}, {'id':'bottom','visible':True,'mute':False,'lock':True}],
                'clips':[{'source':a,'start':0,'end':2,'volume':1,'at':.5,'track':'bottom','opacity':1},
                         {'source':b,'start':0,'end':1,'volume':1,'at':1,'track':'top','opacity':.5}]}
            code,saved=edit.save_plan(root,{'id':None,'revision':0,'plan':plan},{a,b});self.assertEqual(code,200)
            export=edit.prepare_export(root,saved['id'],saved['revision'],{a,b});out=edit.render(root,saved['id'],export)
            self.assertAlmostEqual(edit.probe(out)[0],2.5,places=1)
            self.assertTrue(edit.probe(out)[1])
            dark,red,purple=frame(out,.2),frame(out,.8),frame(out,1.3)
            self.assertLess(max(dark),15);self.assertGreater(red[0],200);self.assertLess(red[2],25)
            self.assertGreater(purple[0],75);self.assertGreater(purple[2],75)
            self.assertEqual(hashes,{name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in (a,b)})
            plan['clips'][1]['track']='bottom'
            with self.assertRaisesRegex(ValueError,'same track'):
                edit.checked(plan,{a,b})

class Length(unittest.TestCase):
    """An edit can be 10 minutes long, and every pass of its export is allowed time to match."""
    def plan(self, seconds, layered):
        clip={'source':'takes/a.mp4','start':0,'end':seconds,'volume':1}
        extra={}
        if layered:
            extra={'tracks':[{'id':'t','visible':True,'mute':False,'lock':False}]};clip.update(at=0,track='t',opacity=1)
        return {'title':'Long','format':'vertical','schemaVersion':2,'projectId':None,'clips':[clip],**extra}

    def test_limit(self):
        for layered in (False,True):
            self.assertEqual(edit.plan_duration(edit.checked(self.plan(600,layered),{'takes/a.mp4'})),600)
            with self.assertRaisesRegex(ValueError,'10 minutes'):
                edit.checked(self.plan(600.1,layered),{'takes/a.mp4'})

    def test_page_has_the_same_limit(self):
        page=(Path(__file__).resolve().parents[1]/'selftape'/'editor.html').read_text(encoding='utf-8')
        self.assertIn(f'const CUT_LIMIT={edit.MAX_SECONDS};',page)

    def test_time_allowed(self):
        for layered in (False,True):
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);(root/'takes').mkdir();(root/'takes'/'a.mp4').write_bytes(b'x')
                plan=self.plan(600,layered)
                plan['text']=[{'role':'title','text':'Long','at':1,'duration':3,'position':'middle','size':'large'}]
                plan['audio']={'dialogue':.5,'music':[],'effects':[]}
                allowed={}
                def fake(args,cwd=None,timeout=300):
                    out=Path(cwd or '.')/args[-1];allowed[out.name]=timeout;out.write_bytes(b'x');return ''
                with mock.patch.object(edit,'probe',return_value=(600,True)),mock.patch.object(edit,'command',fake):
                    _,saved=edit.save_plan(root,{'id':None,'revision':0,'plan':plan},{'takes/a.mp4'})
                    edit.render(root,saved['id'],edit.prepare_export(root,saved['id'],saved['revision'],{'takes/a.mp4'}))
                passes={'layered.mp4','titled.mp4','mixed.mp4'} if layered else {'clip00.mp4','titled.mp4','mixed.mp4'}
                self.assertLessEqual(passes,set(allowed))
                for name in passes:self.assertGreaterEqual(allowed[name],2400,name)

if __name__=='__main__': unittest.main()
