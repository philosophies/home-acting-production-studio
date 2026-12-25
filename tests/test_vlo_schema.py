"""Vlo schema, legacy copy, project isolation and independent restore rehearsal."""
import json
from pathlib import Path
import shutil
import sqlite3
from contextlib import closing
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pipeline'))
import studio_edit as edit

class Schema(unittest.TestCase):
    def test_import_scope_and_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/'pipeline';(root/'takes').mkdir(parents=True);(base/'data').mkdir()
            source='takes/a.mp4';other='takes/b.mp4';(root/source).write_bytes(b'synthetic A');(root/other).write_bytes(b'synthetic B')
            items=[{'source':source,'take':'a'},{'source':other,'take':'b'}]
            project='1'*32;wrong='2'*32
            with closing(sqlite3.connect(base/'data'/'productions.sqlite3')) as db:
                db.execute('CREATE TABLE productions(id TEXT, record TEXT, archived INTEGER)')
                db.execute('INSERT INTO productions VALUES(?,?,0)',(project,json.dumps({'workspace':'friends','links':[{'kind':'take','ref':'a'}]})))
                db.execute('INSERT INTO productions VALUES(?,?,0)',(wrong,json.dumps({'workspace':'casting','links':[]})))
                db.execute('CREATE TABLE casting_refs(kind TEXT, ref TEXT)');db.commit()
            plan={'title':'Earlier','format':'vertical','clips':[{'source':source,'start':0,'end':1,'volume':1}]}
            with patch.object(edit,'probe',return_value=(2,True)):
                _,old=edit.save_plan(root,{'id':None,'revision':0,'plan':plan},{source,other})
                original=edit.edit_dir(root,old['id'])/'plan.json';before=original.read_bytes()
                request={'id':old['id'],'revision':old['revision'],'projectId':project}
                code,new=edit.import_legacy(root,request,items,set());self.assertEqual(code,200);self.assertNotEqual(old['id'],new['id'])
                self.assertEqual(new['importedFrom'],{'id':old['id'],'revision':1});self.assertEqual(original.read_bytes(),before)
                self.assertEqual(edit.import_legacy(root,request,items,set())[1]['id'],new['id'])
                self.assertEqual(edit.project_sources(root,new['plan'],items),{source})
                with self.assertRaises(ValueError):edit.project_sources(root,{'projectId':wrong},items)
                altered={**new['plan'],'projectId':None}
                with self.assertRaises(ValueError):edit.save_plan(root,{'id':new['id'],'revision':1,'plan':altered},{source})
                export=edit.prepare_export(root,new['id'],new['revision'],{source})
                restored=base/'restore';shutil.copytree(root,restored/'pipeline');shutil.copytree(base/'data',restored/'data')
                copy=restored/'pipeline';self.assertEqual(edit.read_json(edit.edit_dir(copy,new['id'])/'plan.json'),new)
                self.assertEqual(edit.read_json(edit.edit_dir(copy,new['id'])/'exports'/f'{export}.json'),edit.read_json(edit.edit_dir(root,new['id'])/'exports'/f'{export}.json'))
                self.assertEqual(edit.project_sources(copy,new['plan'],items),{source})

if __name__=='__main__':unittest.main()
