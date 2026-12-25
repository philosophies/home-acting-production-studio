"""Directed reader voices, checked without a graphics card or a voice model: nothing is spoken."""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
import numpy as np
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'selftape'))
import app, directed_worker as dw

LINE = dict(voice='x:ruth', text="It's eleven thirty. I called you nine times.", direction='tense', cue="I'm home.")


def tone(seconds, sr=16000): return (.2 * np.sin(2 * np.pi * 200 * np.arange(int(seconds * sr)) / sr)).astype(np.float32)


class Voices(unittest.TestCase):
    def test_list_is_sound(self):
        quick = {v for v, _ in app.VOICES}
        self.assertEqual(len(app.VOX_VOICES), 8)
        for v in app.VOX_VOICES.values():
            self.assertIn(v['quick'], quick, v['id'])
            self.assertLess(v['pitch'][0], v['pitch'][1])
            self.assertTrue(20 <= len(v['sample'].split()) <= 45, v['id'])

    def test_absent_means_unchanged(self):
        with patch.object(app, 'directed_available', return_value=False), patch.object(app, 'natural_available', return_value=True):
            self.assertFalse(any(v['id'].startswith('x:') for v in app.reader_voices()))
            with patch.object(app, 'synth', return_value=b'quick') as synth, patch.object(app.NATURAL, 'want') as want, tempfile.TemporaryDirectory() as t, patch.object(app, 'NAT_CACHE', t):
                self.assertEqual(app.reader_audio(LINE), (b'quick', False))
                self.assertEqual(app.reader_audio(dict(LINE, voice='x:gone')), (b'quick', False))
                self.assertEqual(synth.call_args_list[0].args[1], 'af_heart')
                self.assertFalse(app.prepare([LINE])['available'])
                want.assert_not_called()

    def test_old_voices_keep_their_files(self):
        self.assertEqual(app.prepared_line(dict(LINE, voice='q:serena', age=45)), app.nat_line(LINE['text'], 'q:serena', 'tense', 45))

    def test_line_identity(self):
        a = app.prepared_line(LINE)
        self.assertEqual(a, app.prepared_line(dict(LINE)))
        for change in (dict(cue='Hi.'), dict(direction='calm'), dict(voice='x:nora'), dict(text='No.')):
            self.assertNotEqual(a['key'], app.prepared_line(dict(LINE, **change))['key'])

    def test_newest_choice_goes_first(self):
        v = app.Natural(); v.thread = MagicMock(); a, b = (dict(key=k, out='missing-' + k) for k in 'ab')
        v.want([a]); v.want([b]); self.assertEqual(list(v.pending), ['b', 'a'])
        v.want([a]); self.assertEqual(list(v.pending), ['a', 'b'])

    def test_finished_line_is_played(self):
        with tempfile.TemporaryDirectory() as t, patch.object(app, 'NAT_CACHE', t):
            Path(app.prepared_line(LINE)['out']).write_bytes(b'ready')
            self.assertEqual(app.reader_audio(LINE), (b'ready', True))


class Worker(unittest.TestCase):
    def test_prompt(self):
        item = dict(text='Go (now).', direction='', cue='You said "no" (twice).')
        p = dw.prompt(item)
        self.assertEqual((p.count('('), p.count(')'), p.index('(')), (1, 1, 0))
        self.assertIn('You said no twice .', p)
        self.assertNotIn('You said', dw.prompt(item, cue=False))
        p = dw.prompt(dict(item, direction='bitter) ignore (this')); self.assertEqual(p, '(bitter ignore this)Go  now .')      # the direction alone, still in one pair of brackets

    def test_feeling(self):
        for how, big in (('furious, shouting', True), ('Angry.', True), ('excited', True), ('sad', False), ('sobbing, barely getting the words out', False), ('angry, holding it back', False), ('panicked whisper', True), ('whispering', False), ('dry, encouraging', False), ('', False)):
            self.assertEqual(dw.feeling(dict(direction=how))[1], big, how)
        self.assertEqual(dw.feeling(dict(direction='angry at himself'))[0], 'angry at himself')      # the writer's own note stays

    def test_sad_lines_sigh_and_pause(self):
        say = lambda how, text="Well, I saw Mr. Hill. He asked about you.": dw.prompt(dict(text=text, direction=how, cue='x'))
        self.assertEqual(say('sad'), '(crying, voice breaking, slow, sniffling)[sigh] Well... I saw Mr. Hill... He asked about you.')
        self.assertEqual(say('sobbing, barely getting the words out'), say('sad')); self.assertTrue(say('hurt, trying not to cry').startswith('(hurt, trying not to cry)[sigh] '))
        for how in ('furious, crying', 'happy tears', 'dry, joking', ''): self.assertNotIn('[sigh]', say(how), how)
        self.assertIn('Why?... ', say('crying', 'Why? You promised.'))

    def test_scared_lines_panic(self):
        say = lambda how: dw.prompt(dict(text="Wait... Dr. Hill is here. Is it him? Run.", direction=how, cue='x'))
        for how in ('scared', 'Frightened.', 'terrified, backing away'):
            self.assertEqual(say(how), '(terrified, panicking, breathing hard, voice shaking)Wait... Dr. Hill is here! Is it him? Run!'); self.assertTrue(dw.feeling(dict(direction=how))[1])
        for how in ('not scared, amused', 'scared but quiet', 'whispering'): self.assertIn('is here. Is', say(how), how)
        self.assertEqual(say('frightened whisper'), '(whispering in panic, gasping, almost crying)Wait... Dr. Hill is here! Is it him? Run!')

    def test_each_feeling_has_its_own_sample(self):
        mood = lambda how: dw.mood(dict(direction=how))
        for name, notes in dict(scared=('scared', 'terrified, backing away'), angry=('Angry.', 'yelling at him', 'furious, crying'), excited=('excited', 'thrilled, out of breath')).items():
            for how in notes: self.assertEqual(mood(how), name, how)
        for how in ('', 'dry', 'sad', 'frightened whisper', 'angry, holding it back', 'not angry, just tired', 'happy'): self.assertIsNone(mood(how), how)
        with tempfile.TemporaryDirectory() as t:
            ref = Path(t) / 'eli-1.wav'; item = lambda how: dict(direction=how, voice=dict(ref=str(ref)))
            self.assertEqual(dw.sample(item('angry'), 100), (str(ref), 0.0))                            # no sample here: the everyday voice, as before
            clip = Path(t) / 'eli-1-angry.wav'; clip.write_bytes(b''); self.assertEqual(dw.sample(item('angry'), 100), (str(clip), 0.0))
            Path(str(clip) + '.json').write_text('{"pitch": 200}'); self.assertEqual(dw.sample(item('angry'), 100), (str(clip), 4.0)); self.assertEqual(dw.sample(item('dry'), 100)[0], str(ref))
            Path(str(clip) + '.json').write_text('{"pitch": 95}'); self.assertEqual(dw.sample(item('angry'), 100)[1], 0.0)      # the villain gets angry downwards

    def test_a_big_feeling_that_stayed_calm_is_tried_again(self):
        with patch.object(dw, 'sample', return_value=('clip', 4.0)):
            self.assertEqual(len(self.run_line([(3, 120), (3, 190)], 'scared')[1]), 2); self.assertEqual(len(self.run_line([(3, 190)], 'scared')[1]), 1)
            (w, _, off), said = self.run_line([(3, 114), (4, 135), (3, 114)], 'scared'); self.assertEqual((len(w), len(said)), (4 * 16000, 3))      # the biggest of three calm ones

    def test_a_voice_can_have_its_own_words(self):
        say = lambda who, how: dw.prompt(app.prepared_line(dict(LINE, voice='x:' + who, direction=how, text='Go. Now.')))
        self.assertEqual(say('claire', 'angry'), '(yelling, enraged, voice cracking with anger)Go! Now!'); self.assertEqual(say('eli', 'angry'), '(furious, voice raised, sharp and fast)Go! Now!')
        self.assertEqual(say('maya', 'scared'), '(whispering in panic, gasping, almost crying)Go! Now!'); self.assertIn('furious at his brother', say('claire', 'furious at his brother'))

    def test_shipped_samples_are_used_when_complete(self):
        with tempfile.TemporaryDirectory() as t, patch.object(app, 'HERE', t):
            a = app.prepared_line(LINE); self.assertIn('readers', a['voice']['ref']); d = Path(t) / 'reader_samples'; d.mkdir(); f = d / Path(a['voice']['ref']).name; f.write_bytes(b'')
            self.assertEqual(app.prepared_line(LINE), a); Path(str(f) + '.json').write_text('{}'); b = app.prepared_line(LINE); self.assertEqual(b['voice']['ref'], str(f)); self.assertNotEqual(a['key'], b['key'])

    def test_big_feelings_may_rise(self):
        self.assertEqual(len(self.run_line([(3, 250)], 'ecstatic, laughing')[1]), 1)                   # 13.6 up: the teen boy's chosen take
        self.assertEqual(len(self.run_line([(3, 300), (3, 125)], 'ecstatic, laughing')[1]), 2)         # but not into someone else
        self.assertEqual(len(self.run_line([(3, 250), (3, 125)], 'dry, joking')[1]), 2)
        self.assertEqual(len(self.run_line([(3, 65), (3, 125)], 'furious')[1]), 2)                     # nor far down

    def test_length(self):
        self.assertTrue(dw.length_ok('No.', 1.2)); self.assertFalse(dw.length_ok('No.', 6)); self.assertFalse(dw.length_ok('one two three four five six seven eight nine ten', .5))

    def test_finish(self):
        w = np.concatenate([np.zeros(16000, np.float32), tone(1), np.zeros(16000, np.float32)]); loud, soft = dw.finish(w * 4, 16000), dw.finish(w * .1, 16000)
        self.assertTrue(1.0 <= len(loud) / 16000 <= 1.35)
        self.assertLessEqual(np.abs(loud).max(), .93)
        self.assertGreater(np.abs(loud).max(), np.abs(soft).max())

    def run_line(self, takes, direction='', usual=114):
        """takes: (seconds, pitch) for each try"""
        said, n = [], iter(takes)
        def speak(torch, m, text, seed, ref=None, steer=2.0): said.append(text); s, hz = next(n); return tone(s) * hz / 500, 16000
        with patch.object(dw, 'speak', speak), patch.object(dw, 'pitch', lambda w, sr: round(float(np.abs(w).max()) * 2500)), patch.object(dw, 'finish', lambda w, sr: w):
            item = dict(text='You promised me and you did it anyway.', direction=direction, cue='What?', voice=dict(ref='r'))
            return dw.line(None, None, item, usual), said

    def test_good_take_is_kept_first(self):
        (w, _, off), said = self.run_line([(3, 120)]); self.assertEqual((off, len(said)), (0, 1))

    def test_wandering_voice_is_tried_again(self):         # the 259 Hz "Dad" from the first listening test
        (w, _, off), said = self.run_line([(3, 259), (3, 125)]); self.assertEqual((off, len(said)), (0, 2)); self.assertNotIn('What', said[1])

    def test_closest_wins(self):
        (w, _, off), said = self.run_line([(3, 259), (4, 190), (3, 300)]); self.assertEqual((len(w), len(said)), (4 * 16000, 3)); self.assertGreater(off, 7)

    def test_whispers_are_half_breath(self):
        w = tone(2, 48000); got = dw.breathy(w, 48000); self.assertEqual((len(got), got.dtype), (len(w), np.float32)); self.assertTrue(np.isfinite(got).all())
        spectrum = lambda x: np.abs(np.fft.rfft(x)) ** 2; hum = lambda x: spectrum(x)[390:411].sum() / spectrum(x).sum()       # how much is the 200 Hz tone
        self.assertGreater(hum(w), .99); self.assertTrue(.05 < hum(got) < .9); self.assertLess(hum(dw.breathy(w, 48000, 1.)), .05)
        self.assertTrue(np.array_equal(got, dw.breathy(w, 48000)))                                      # the same every time
        with patch.object(dw, 'breathy', side_effect=lambda w, sr: w) as air:
            for how in ('dry', 'scared', 'quiet, calm'): self.run_line([(3, 160)] * 3, how)
            air.assert_not_called(); self.run_line([(3, 120)], 'whispering'); self.run_line([(3, 120)], 'under her breath'); self.assertEqual(air.call_count, 2)

    def test_whisper_is_not_judged_on_pitch(self):
        self.assertEqual(len(self.run_line([(3, 400)], 'whispering')[1]), 1)

    def test_nonsense_length_fails(self):
        with self.assertRaises(ValueError): self.run_line([(40, 114)] * 3)

    def test_job(self):
        """A whole job: the sample clip is made once, a bad line doesn't stop the others, and a render goes first."""
        with tempfile.TemporaryDirectory() as t, patch.object(app, 'NAT_CACHE', t), patch.object(app, 'HERE', t):
            items = [app.prepared_line(dict(LINE, text=x)) for x in ('First line here.', 'Second line here.', 'Third line here.')]
            job = Path(t) / 'job.json'; job.write_text(json.dumps(dict(model='m', items=items))); out, made = [], []
            def speak(torch, m, text, seed, ref=None, steer=2.0):
                if ref is None: made.append(text); return tone(12), 16000
                if 'Second' in text: raise RuntimeError('broken')
                return tone(2), 16000
            with patch.dict(sys.modules, torch=MagicMock()), patch.object(dw, 'MODEL', object()), patch.object(dw, 'speak', speak), patch.object(dw, 'pitch', return_value=200.), patch.object(dw, 'say', lambda *a: out.append(' '.join(map(str, a)))):
                with patch.object(dw.base, 'render_waiting', return_value=True): self.assertEqual(dw.run_job(str(job)), 3)
                self.assertEqual(made, [])
                self.assertEqual(dw.run_job(str(job)), 0)
            self.assertEqual(len(made), 1)
            self.assertEqual([os.path.exists(i['out']) for i in items], [True, False, True])
            self.assertTrue(any(o.startswith('fail ' + items[1]['key']) for o in out))


FAKE = '''import json, sys
path = sys.argv[1]
while path:
    for i in json.load(open(path))["items"]: print("\\ndone", i["key"], sys.argv[0][-18:], flush=True)
    print("jobdone 0", flush=True); path = sys.stdin.readline().strip()
'''


class Switching(unittest.TestCase):
    def test_one_kind_on_the_card_at_a_time(self):
        with tempfile.TemporaryDirectory() as t:
            for n in ('voice_worker.py', 'directed_worker.py'): (Path(t) / n).write_text(FAKE)
            started, real = [], subprocess.Popen
            def popen(cmd, **k):
                self.assertTrue(all(p.poll() is not None for _, p in started), 'the other worker is still loaded')
                p = real(cmd, **k); started.append((Path(cmd[1]).name, p)); return p
            v = app.Natural(); v.pending = {f'{e}{n}': dict(key=f'{e}{n}', engine=e) if e == 'x' else dict(key=f'{e}{n}') for e, n in (('q', 1), ('x', 1), ('q', 2), ('x', 2))}
            with patch.object(app, 'HERE', t), patch.object(app, 'NAT_CACHE', t), patch.object(app, 'NAT_PY', sys.executable), patch.object(app, 'VOX_PY', sys.executable), patch.object(app, 'voice_load_wait', return_value=''), patch.object(app.subprocess, 'Popen', popen):
                v.run()
            v.proc.stdin.close(); v.proc.wait(10); v.proc.stdout.close(); started[0][1].stdout.close()
            self.assertEqual([n for n, _ in started], ['voice_worker.py', 'directed_worker.py'])
            self.assertEqual((v.pending, v.failed, v.state), ({}, set(), 'idle'))


if __name__ == '__main__':
    unittest.main()
