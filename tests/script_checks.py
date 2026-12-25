"""Integration tests with the studio interpreter and temporary project roots."""
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'selftape'))
import app
import script_import as scripts


class ImportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.enterContext(patch.multiple(app,ANIM=str(self.root),rog_queue=lambda:None,
            placing=lambda name:set(),library=lambda:dict(characters=[dict(key='river',voice='@river')])))
        self.data=dict(title='Test',text='INT. SHOP - DAY\nJO: Hi!\nSAM (softly): Hey.',
                       mapping={'JO':'performer','SAM':'river'})

    def create(self):
        return scripts.create(app,self.data,scripts.plan(app,self.data),{'performer','river'})['id']

    def test_docx(self):
        b=io.BytesIO()
        with zipfile.ZipFile(b,'w') as f:
            f.writestr('word/document.xml','''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
              <w:body><w:p><w:r><w:t>MA</w:t></w:r><w:r><w:t>YA</w:t></w:r></w:p>
              <w:p><w:r><w:t>One more time.</w:t></w:r></w:p></w:body></w:document>''')
        self.assertEqual(scripts.word(b.getvalue()),'MAYA\nOne more time.')
        with self.assertRaises(ValueError):
            scripts.word(b'bad file')

    def test_select_and_directions(self):
        self.data['text']='Title: Example\nAuthor: Writer\n\n'+self.data['text']+'\n\nEXT. PIER\n\n!A wave breaks.\n\n@Sam\n(whispering)\nWait.'
        p=scripts.plan(app,self.data)
        self.assertEqual(p['characters'],['JO','SAM'])
        self.assertEqual(p['shots'][1]['lines'],[dict(who='SAM',note='whispering',text='Wait.')])
        self.assertTrue(scripts.plan(app,self.data|{'section':2})['selected'].startswith('EXT.'))

    def test_split_and_limits(self):
        for text,n in [('A: a\nB: b\nC: c\nD: d\nE: e',2),('SAM: Go\n'*7,2),('SAM: Go\n'*360,60)]:
            p=scripts.plan(app,dict(text=text))
            self.assertEqual(len(p['shots']),n)
            self.assertFalse(p['issue'])
            self.assertEqual(sum(len(s['lines']) for s in p['shots']),len(text.splitlines()))
        for text in ['SAM: Go\n'*361,'SAM: '+'x'*401]:
            self.assertTrue(scripts.plan(app,dict(text=text))['issue'])
        with self.assertRaises(ValueError):
            scripts.checked('A'*200001)

    def test_rekey(self):
        name=self.create()
        project=self.root/name
        original=(project/'script.txt').read_bytes()
        self.assertNotEqual(name,self.create())
        self.assertEqual((project/'script.txt').read_bytes(),original)
        (project/'lines/001.mine.wav').write_bytes(b'synthetic-marker')
        lines=[dict(who='river',text='Before.'),dict(who='performer',text='Hi!'),dict(who='river',text='Hey.')]
        app.make_board(name,dict(shots=[dict(who=['river','performer'],lines=lines)]))
        self.assertEqual((project/'lines/002.mine.wav').read_bytes(),b'synthetic-marker')
        self.assertEqual(app.make_info(name)['source'],self.data['text'])
        with self.assertRaises(ValueError):
            app.make_board(name,dict(shots=[dict(lines=lines*14)]))

    def test_role_scoring(self):
        lines=app.parse_script(self.data['text'])['lines']
        result=app.check_take(None,lines,'SAM',heard=[('Hey',1.,1.4)])
        self.assertEqual(result['accuracy'],1)
        self.assertEqual(result['her_lines'],1)
        self.assertEqual(app.check_take(None,lines,'JO',heard=[('Hey',1.,1.4)])['accuracy'],0)

    def test_failed_draft(self):
        with patch.object(app,'make_board',side_effect=ValueError('stop')):
            with self.assertRaises(ValueError):
                self.create()
        self.data['mapping']['JO']='river'
        with self.assertRaises(ValueError):
            self.create()
        self.assertFalse(list(self.root.iterdir()))


if __name__=='__main__':
    unittest.main()
