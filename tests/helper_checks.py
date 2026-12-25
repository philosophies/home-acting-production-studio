import sys, tempfile, unittest, json
from pathlib import Path
from unittest.mock import patch, MagicMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'selftape'))
import app


class Helper(unittest.TestCase):
    def test_timeout_metrics(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(app,'CACHE',temp), patch.object(app,'llm_start',side_effect=ValueError('warming')):
            with self.assertRaisesRegex(ValueError,'warming'):
                app.rewrite({'kind':'background','text':'synthetic private text'})
            record=json.loads((Path(temp)/'describe-timing.jsonl').read_text())
            self.assertEqual(record['result'],'startup-ValueError')
            self.assertEqual(record['inference'],0)
            self.assertNotIn('private',json.dumps(record))

    def test_voice_headroom(self):
        with patch.object(app,'available_memory_mb',return_value=(6000,512)):
            self.assertIn('memory',app.voice_load_wait())
        with patch.object(app,'available_memory_mb',return_value=(3071,2048)):
            self.assertIn('memory',app.voice_load_wait())
        with patch.object(app,'available_memory_mb',return_value=(3072,2048)):
            self.assertEqual(app.voice_load_wait(),'')
            with app._llm_lock:
                self.assertIn('description',app.voice_load_wait())

    @patch.object(app,'available_memory_mb',return_value=(8192,2048))
    def test_long_voice_script(self, _ram):
        voice=app.Natural()
        voice.pending={str(n):dict(key=str(n)) for n in range(21)}
        calls=[]
        completed=[]
        def simulate(job):
            keys=[item['key'] for item in json.loads(Path(job).read_text())['items']]
            calls.append(keys)
            if len(calls)==2:
                return 3, []  # renderer gets a turn
            for key in keys:
                completed.append(voice.pending.pop(key)['key'])
            return 0, []
        with tempfile.TemporaryDirectory() as tmp, patch.object(app,'NAT_CACHE',tmp), patch.object(voice,'send_job',side_effect=simulate), patch.object(app.time,'sleep') as delay:
            voice.run()
            delay.assert_called_once_with(voice.RETRY_BUSY)
        self.assertEqual([len(k) for k in calls],[8,8,8,5])
        self.assertEqual(calls[1],calls[2])
        self.assertEqual(completed,list(map(str,range(21))))
        self.assertEqual(voice.state,'idle')

    def test_no_duplicate(self):
        proc=MagicMock()
        proc.poll.return_value=None
        with tempfile.TemporaryDirectory() as tmp, patch.object(app,'LLM_PID',tmp+'/state'),patch.object(app,'LLM_MODEL',tmp),patch.object(app,'LLM_EXE',tmp),patch.dict(app._llm,loader=proc),patch.object(app,'llm_up',side_effect=[False,True]),patch.object(app.subprocess,'Popen') as start:
            app.llm_start()
            start.assert_not_called()


if __name__=='__main__':
    unittest.main()
