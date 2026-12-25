"""New drawn characters: measuring a face, and adding someone to the family folder safely. No drawing engine (tts venv: numpy, Pillow, scipy)."""
import json, subprocess, sys, tempfile, types, unittest
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
import newchar


def person(brows=True, mouth=True, whites=True):
    im = Image.new('RGB', (600, 1000), (0, 255, 0)); d = ImageDraw.Draw(im); d.rectangle([180, 380, 420, 900], fill=(60, 90, 200)); d.ellipse([150, 60, 450, 420], fill=(225, 170, 130), outline=(10, 10, 10), width=5)
    for x in (235, 365):
        if whites: d.ellipse([x - 32, 200, x + 32, 264], fill='white', outline=(10, 10, 10), width=3)
        d.ellipse([x - 16, 216, x + 16, 248], fill=(10, 10, 10)); d.ellipse([x + 3, 222, x + 9, 228], fill='white')
        if brows: d.arc([x - 34, 160, x + 34, 200], 200, 340, fill=(60, 30, 20), width=9)
    d.arc([290, 270, 310, 290], 0, 180, fill=(10, 10, 10), width=4)
    if mouth: d.arc([250, 290, 350, 350], 20, 160, fill=(10, 10, 10), width=6)
    face = Image.new('L', im.size); ImageDraw.Draw(face).ellipse([150, 60, 450, 420], fill=255); return np.asarray(im).astype(float), np.asarray(face) > 127


class Measure(unittest.TestCase):
    def test_finds_the_drawn_face(self):
        r = newchar.measure(*person())
        for e, x in zip(r['eyes'], (235, 365)):
            for got, want in zip(e, (x, 232, 30, 30, x, 232, 16)): self.assertAlmostEqual(got, want, delta=2.5)
        self.assertAlmostEqual(r['mouth'][0], 300, delta=2); self.assertTrue(325 < r['mouth'][1] < 345 and 8 < r['smile'] < 25); self.assertEqual(len(r['brows']), 2)

    def test_refuses_what_it_cannot_animate(self):
        for missing, word in (('brows', 'eyebrow'), ('mouth', 'mouth'), ('whites', 'eyes')):
            with self.assertRaisesRegex(newchar.Unmeasured, word): newchar.measure(*person(**{missing: False}))

    def test_an_eyebrow_half_under_the_hair_is_refused(self):
        im, face = person(); im[150:190, 180:222] = im[300, 200]
        with self.assertRaisesRegex(newchar.Unmeasured, 'eyebrow'): newchar.measure(im, face)

    def test_the_outline_round_the_eye_is_measured(self): self.assertTrue(3 <= newchar.measure(*person())['rim'] <= 6)

    def test_cropping_moves_every_number(self):
        im, face = person(); a = newchar.shifted(newchar.measure(im, face), 40, 30); b = newchar.measure(im[30:, 40:], face[30:, 40:])
        for k in ('mouth', 'eyes', 'brow', 'jaw', 'face', 'fade', 'pivot', 'brows', 'sweat'): np.testing.assert_allclose(np.hstack([np.ravel(x) for x in a[k]]), np.hstack([np.ravel(x) for x in b[k]]), atol=1.1, err_msg=k)


class Doubt(unittest.TestCase):
    """The checks that pick out a drawing a person should look at."""
    def look(self, change=lambda im, hands: None, prop=False, skin=(230, 170, 130)):
        H, W = 1000, 700; M = np.zeros((H, W, 3)); M[:] = (30, 30, 90); hands0 = np.zeros((H, W), bool); hands0[600:660, 60:110] = True; M[hands0] = skin; a = np.ones((H, W)); none = np.zeros((H, W), bool)
        D, hands = M.copy(), hands0.copy(); change(D, hands); rig = {'erase': [(300, 250), (400, 270)], 'eyes': [(300, 150, 20, 25), (400, 150, 20, 25)], 'fade': [300, 320]}
        return newchar.doubt(D, a, hands, none, M, a, hands0, none, rig, prop)

    def test_the_same_drawing_is_fine(self): self.assertEqual(self.look()[0], 0)

    def test_a_hand_on_the_mouth_or_an_eye(self):
        def on(x0, y0, x1, y1): return lambda im, h: h.__setitem__((slice(y0, y1), slice(x0, x1)), True)
        self.assertGreaterEqual(self.look(on(290, 230, 400, 290))[0], 1); self.assertIn('mouth', self.look(on(290, 230, 400, 290))[1])
        self.assertIn('eye', self.look(on(280, 125, 320, 175))[1]); self.assertLess(self.look(on(200, 230, 306, 290))[0], 1)      # beside the mouth is fine

    def test_a_new_pocket_is_noticed_and_a_bare_arm_is_not(self):
        def pocket(im, h):
            for y, x in ((slice(500, 505), slice(300, 420)), (slice(615, 620), slice(300, 420)), (slice(500, 620), slice(300, 305)), (slice(500, 620), slice(415, 420))): im[y, x] = 0
        def arm(im, h): im[450:500, 150:500] = (230, 170, 130)
        def shirt(im, h): im[450:560, 250:450] = (200, 40, 40)
        self.assertGreaterEqual(self.look(pocket)[0], 1); self.assertIn('new on them', self.look(pocket)[1]); self.assertLess(self.look(arm)[0], 1); self.assertGreaterEqual(self.look(shirt)[0], 1)
        self.assertEqual(self.look(shirt, prop=True)[0], 0)      # what they carry is new on purpose


class Finish(unittest.TestCase):
    def test_the_folder_the_studio_shows_is_complete(self):
        """Through to the faces, which once failed for every new character: only the family's measurements had been tried."""
        with tempfile.TemporaryDirectory() as t:
            out = Path(t) / 'zed'; work = out / 'work'; (work / 'poses').mkdir(parents=True); im, face = person(); art = Image.fromarray(np.dstack((im, np.where(np.abs(im - (0, 255, 0)).max(-1) > 40, 255, 0))).astype('uint8'), 'RGBA')
            art.save(work / 'cutout.png'); art.save(work / 'master.png'); wide = Image.new('RGBA', (art.width + 2 * newchar.PAD, art.height)); wide.paste(art, (newchar.PAD, 0)); [wide.save(work / 'poses' / f'zed_{g}.png') for g in ('talk', 'chin')]
            rig = newchar.measure(im, face); self.assertEqual(newchar.finish('zed', work, out, {'rig': rig, 'raw': {}, 'doubts': {'chin': 'x'}, 'holding': [], 'talk': 1, 'chin': 1}), ['chin', 'talk'])
            r = subprocess.run([sys.executable, '-B', newchar.__file__.replace('newchar.py', 'faces.py'), '--drawn', str(out)], capture_output=True, text=True); self.assertEqual(r.returncode, 0, r.stderr[-900:])
            self.assertTrue(all((out / f).stat().st_size > 1000 for f in ('faces.jpg', 'bust.png', 'model_full.png', 'looks/rest.jpg', 'looks/chin.jpg'))); self.assertNotIn('chin', json.loads((out / 'rig.json').read_text('utf8'))['missing'])


class Add(unittest.TestCase):
    def test_adds_once_and_never_replaces(self):
        with tempfile.TemporaryDirectory() as t:
            out, fam = Path(t) / 'out', Path(t) / 'family'; (out / 'poses').mkdir(parents=True); fam.mkdir()
            for f, d in (('talk_rig.json', {'mom': {}}), ('body_rig.json', {'mom': {}}), ('cast.json', {'style': 's', 'characters': {'mom': {}}})): (fam / f).write_text(json.dumps(d))
            Image.new('RGBA', (600, 1000), 'red').save(out / 'cutout.png'); [Image.new('RGBA', (1060, 1000)).save(out / 'poses' / f'zed_{g}.png') for g in ('hold', 'talk', 'chin')]
            report = {'rig': newchar.measure(*person()), 'holding': ['hold'], 'hold': 1, 'talk': 2, 'chin': 0}; a = types.SimpleNamespace(look='x', voice='', role='', height=.9)
            self.assertEqual(newchar.add('zed', out, fam, report, a), ['hold', 'talk'])      # chin never passed: its old file is not used
            import scene; (Path(t) / 'pipe/cast').mkdir(parents=True); fam.rename(Path(t) / 'pipe/cast/family'); fam = Path(t) / 'pipe/cast/family'
            self.assertEqual(scene.cast(str(Path(t) / 'pipe'))['zed']['holding'], ['hold']); before = {p: p.read_bytes() for p in fam.rglob('*') if p.is_file()}
            for name in ('zed', 'mom'):
                with self.assertRaises(SystemExit): newchar.add(name, out, fam, report, a)
            self.assertEqual(before, {p: p.read_bytes() for p in fam.rglob('*') if p.is_file()})

    def test_what_they_hold_never_pops_in(self):
        import scene
        people = {'zed': {'poses': ['hold', 'talk', 'crossed'], 'holding': ['hold']}}; shot = lambda *l: {'id': 's_1', 'who': ['zed'], 'lines': [{'who': 'zed', 'text': 'Here is the thing I told you about today.', **x} for x in l]}
        self.assertEqual(scene.resting(shot({'pose': 'hold'}), 'zed', people), 'hold')      # from the first frame
        self.assertEqual(scene.resting(shot({}), 'zed', people), 'rest'); self.assertEqual(scene.resting(shot({'pose': 'talk'}), 'zed', people), 'rest')
        both = shot({'pose': 'hold'}, {'feel': [[0, 'angry', 3]]}); self.assertEqual({p for m in scene.gestures(both, people) for _, p in m} - {'hold'}, set())      # no empty-handed gesture in between


if __name__ == '__main__': unittest.main()
