"""Green screen, transitions, finishes, places, own sounds and starter sounds: known pictures in, expected pictures out."""
from concurrent.futures import ThreadPoolExecutor
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
import studio_edit as edit
import studio_sounds

G, R, B = 'takes/green.mp4', 'takes/red.mp4', 'takes/blue.mp4'
PLACE = 'cast/backgrounds/palace.png'
KEY = {'key': [50, 177, 83], 'strength': .5, 'behind': PLACE}
W, H = 720, 1280


def clip(source, start, end, at, track='t', **more):
    return dict(source=source, start=start, end=end, volume=1, at=at, track=track, opacity=1, **more)


def plan(clips, tracks='t', **more):
    return edit.checked(dict(title='Christmas', format='vertical', clips=clips, schemaVersion=2, projectId=None,
                             tracks=[{'id': t, 'visible': True, 'mute': False, 'lock': False} for t in tracks], **more), {G, R, B})


def ffmpeg(*args):
    return subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', *args], capture_output=True, check=True).stdout


class Rules(unittest.TestCase):
    def test_limits(self):
        for bad in (dict(green={**KEY, 'key': [200, 90, 80]}), dict(green={**KEY, 'key': [10, 20, 10]}), dict(green={**KEY, 'key': [1, 2]}), dict(green={**KEY, 'strength': 2}),
                    dict(green={**KEY, 'behind': '../../secret.png'}), dict(green={**KEY, 'behind': 'cast/backgrounds/../x.png'}), dict(green={**KEY, 'behind': 'takes/a.mp4'}),
                    dict(green={**KEY, 'behind': 'cast/backgrounds/a:b.png'}), dict(green=[1]), dict(green={**KEY, 'more': 1}), dict(style='x;[0]'), dict(style=1),
                    dict(crossfade=1, join='spin'), dict(crossfade=1, join=['slide'])):
            with self.subTest(bad), self.assertRaises(ValueError):
                plan([clip(G, 0, 2, 0, **bad)])

    def test_nothing_is_stored_for_nothing(self):
        plain = plan([clip(G, 0, 2, 0)])
        self.assertEqual(plan([clip(G, 0, 2, 0, join='slide', style=None)]), plain)      # a transition needs a length
        self.assertEqual(edit.key_filter(plain['clips'][0]) + edit.finish(0, plain['clips'][0], W, H), '')


class Films(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = root = Path(cls.tmp.name).resolve()
        (root / 'takes').mkdir(); (root / 'cast/backgrounds').mkdir(parents=True)
        # an uneven green screen with a skin-colored box in the middle, as a phone tags it (BT.709)
        ffmpeg('-f', 'lavfi', '-i', 'gradients=s=720x1280:c0=0x1e9a3c:c1=0x46c86a:x0=0:y0=0:x1=720:y1=1280:d=4:r=30:speed=0.00001', '-f', 'lavfi', '-i', 'sine=330:d=4', '-vf',
               'drawbox=x=210:y=400:w=300:h=600:color=0xc98a6a:t=fill,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p', '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709',
               '-c:v', 'libx264', '-crf', '12', '-preset', 'veryfast', '-c:a', 'aac', str(root / G))
        for name, color in ((R, '0xc03030'), (B, '0x3030c0')):
            ffmpeg('-f', 'lavfi', '-i', f'color=c={color}:s=720x1280:r=30:d=4', '-f', 'lavfi', '-i', 'sine=440:d=4', '-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(root / name))
        ffmpeg('-f', 'lavfi', '-i', 'color=c=0x8020c0:s=900x900', '-frames:v', '1', str(root / PLACE))
        cls.out = {}
        cases = {
            'place': plan([clip(G, 0, 1, 0, green=KEY)]),
            'small': plan([clip(G, 0, 1, 0, green=KEY, view=[.5, .2, 0])]),
            'through': plan([clip(G, 0, 1, 0, 'a', green={**KEY, 'behind': ''}), clip(B, 0, 1, 0, 'b')], 'ab'),
            'color': plan([clip(G, 0, 1, 0, green=KEY, color={'look': 'mono', 'brightness': 0, 'contrast': 0, 'saturation': 0, 'warmth': 0})]),
            **{j: plan([clip(R, 0, 1.5, 0), clip(B, 0, 1.5, 1.5, crossfade=1, join=j)]) for j in edit.JOINS},
            'greenslide': plan([clip(R, 0, 1.5, 0), clip(G, 0, 1.5, 1.5, crossfade=1, join='slide', green=KEY)]),
            'chain': plan([clip(R, 0, 1.5, 0), clip(B, 0, 1.5, 1.5, crossfade=1, join='white'), clip(G, 0, 1.5, 3, crossfade=1, join='whip', green=KEY, style='film')]),
            'dream': plan([clip(G, 0, 1, 0, style='dream')]), 'film': plan([clip(B, 0, 1, 0, style='film')]),
            'dreamthrough': plan([clip(G, 0, 1, 0, 'a', style='dream', green={**KEY, 'behind': ''}), clip(B, 0, 1, 0, 'b')], 'ab')}

        def export(item):
            name, made = item
            work = root / name; work.mkdir()
            snapshot = {'sources': {c['source']: edit.fingerprint(root / c['source']) for c in made['clips']}, 'pictures': {n: edit.fingerprint(edit.place_file(root, n)) for n in edit.behind(made)}}
            return name, made, edit.render_layers(root, made, snapshot, work)
        with ThreadPoolExecutor(4) as pool:
            for name, made, file in pool.map(export, cases.items()):
                cls.out[name] = made, file

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def pixel(self, name, t, x, y):
        raw = ffmpeg('-ss', f'{t:.3f}', '-i', str(self.out[name][1]), '-frames:v', '1', '-vf', f'format=rgb24,crop=8:8:{x - 4}:{y - 4},scale=1:1:flags=area', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-')
        return tuple(raw[:3])

    def near(self, got, want, by=14):
        self.assertTrue(all(abs(a - b) <= by for a, b in zip(got, want)), f'{got} is not {want}')

    def test_lengths(self):
        for name, (made, file) in self.out.items():
            with self.subTest(name):
                self.assertAlmostEqual(edit.probe(file)[0], edit.plan_duration(made), delta=.05)

    def test_green(self):
        purple, skin = (128, 32, 192), (201, 138, 106)
        for x, y in ((40, 40), (680, 40), (40, 1240), (680, 1240), (360, 300)):      # dark and light green alike
            self.near(self.pixel('place', .5, x, y), purple)
        self.near(self.pixel('place', .5, 360, 700), skin)
        self.near(self.pixel('small', .5, 504, 660), skin)                            # she is half as big and to the right
        self.near(self.pixel('small', .5, 200, 640), purple)
        self.near(self.pixel('through', .5, 60, 640), (48, 48, 192)); self.near(self.pixel('through', .5, 360, 700), skin)
        grey = self.pixel('color', .5, 360, 700); self.assertLess(max(grey) - min(grey), 8)
        self.near(self.pixel('color', .5, 60, 640), purple)                           # her color changes, the place keeps its own

    def test_transitions(self):
        red, blue = (192, 48, 48), (48, 48, 192)
        for j in ('slide', 'whip'):
            self.near(self.pixel(j, 1.4, 360, 640), red); self.near(self.pixel(j, 2.6, 360, 640), blue)
            if j == 'slide':                                                            # halfway they share the frame
                self.near(self.pixel(j, 2.0, 100, 640), red); self.near(self.pixel(j, 2.0, 620, 640), blue)
        self.assertGreater(min(self.pixel('white', 2.0, 360, 640)), 225)
        self.near(self.pixel('white', 1.4, 360, 640), red); self.near(self.pixel('white', 2.6, 360, 640), blue)
        self.near(self.pixel('greenslide', 2.7, 60, 640), (128, 32, 192)); self.near(self.pixel('greenslide', 2.0, 100, 640), red)
        self.assertGreater(min(self.pixel('chain', 2.0, 360, 640)), 225)

    def test_finishes(self):
        middle, corner = self.pixel('film', .5, 360, 640), self.pixel('film', .5, 30, 30)
        self.assertGreater(middle[0], middle[2]); self.assertLess(sum(corner), .75 * sum(middle))    # brown, and darker at the edge
        self.assertGreater(sum(self.pixel('dream', .5, 360, 700)), 201 + 138 + 106 + 40)               # brighter
        self.near(self.pixel('dreamthrough', .5, 20, 200), (48, 48, 192), 20)                          # no green ghost where the green was


class Library(unittest.TestCase):
    def test_places_and_sounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(); (root / 'cast/backgrounds').mkdir(parents=True); (root / 'backgrounds').mkdir()
            for n in ('cast/backgrounds/the_pantry.png', 'cast/backgrounds/old.png', 'backgrounds/palace.png'):
                (root / n).write_bytes(b'x')
            (root / 'cast/backgrounds/_places.json').write_text('{"old": {"star": true, "away": true, "title": "Old barn"}}')
            got = edit.places(root)
            self.assertEqual([(p['title'], p['away']) for p in got], [('Old barn', True), ('the pantry', False), ('palace', False)])
            with self.assertRaises(ValueError):
                edit.place_file(root, 'backgrounds/gone.png')
            made = studio_sounds.ensure(root)
            self.assertEqual(len(made), 12); self.assertEqual(studio_sounds.ensure(root), [])
            sounds = edit.audio_catalog(root); self.assertEqual(len(sounds), 12)
            for s in sounds:
                file = edit.audio_file(root, s['source']); self.assertTrue(.1 < edit.audio_duration(file) < 6)
                level = subprocess.run(['ffmpeg', '-nostdin', '-i', str(file), '-af', 'volumedetect', '-f', 'null', '-'], capture_output=True, text=True).stderr
                self.assertAlmostEqual(float(level.split('max_volume: ')[1].split()[0]), -3.1, delta=.4)
            edit.audio_file(root, 'edits/audio/effects/Pop.wav').unlink()
            self.assertEqual(studio_sounds.ensure(root), []); self.assertEqual(len(edit.audio_catalog(root)), 11)      # deleted stays deleted
            tune = root / 'tune.mp3'; ffmpeg('-f', 'lavfi', '-i', 'sine=500:d=2', str(tune))
            add = lambda kind, name, data: edit.add_sound(root, kind, name, io.BytesIO(data))
            first = add('music', 'My: tune/..\\..\\"song".mp3', tune.read_bytes()); self.assertEqual(first, ('edits/audio/music/song.m4a', False))
            self.assertEqual(add('music', 'song.mp3', tune.read_bytes()), ('edits/audio/music/song.m4a', True))       # the same one again
            other = root / 'other.wav'; ffmpeg('-f', 'lavfi', '-i', 'sine=900:d=1', str(other))
            self.assertEqual(add('music', 'song.wav', other.read_bytes()), ('edits/audio/music/song 2.m4a', False))
            self.assertAlmostEqual(edit.audio_duration(edit.audio_file(root, first[0])), 2, delta=.1)
            lists = [f"ffconcat version 1.0\nfile '{tune.as_posix()}'\n".encode(), f'#EXTM3U\n#EXT-X-TARGETDURATION:9\n#EXTINF:2,\n{tune.as_posix()}\n#EXT-X-ENDLIST\n'.encode()]      # these name another file on the computer
            for ext in ('ogg', 'flac', 'mp4', 'webm', 'aac', 'aiff'):
                other = root / f'try.{ext}'; ffmpeg('-f', 'lavfi', '-i', f'sine={600 + len(ext) * 10 + ord(ext[0])}:d=1', str(other))
                self.assertEqual(add('effects', f'as {ext}.{ext}', other.read_bytes())[1], False)
            for kind, name, data in (*(('music', 'a.mp3', x) for x in lists), ('music', 'a.mp3', b'not a sound'), ('voices', 'a.mp3', tune.read_bytes()), ('music', 'a.mp3', b'')):
                with self.subTest(name + kind), self.assertRaises(ValueError):
                    add(kind, name, data)
            self.assertEqual([p.name for p in (root / 'edits/audio').iterdir() if p.name.startswith('sound-')], [])
            self.assertTrue(add('effects', 'CON.wav', other.read_bytes())[0].endswith('/My CON.m4a'))


if __name__ == '__main__':
    unittest.main()
