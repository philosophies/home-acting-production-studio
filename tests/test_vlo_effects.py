"""Clip effects in the saved plan and the export: limits, lengths, clean storage and unchanged plain edits."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
import studio_edit as edit

A, B = 'takes/a.mp4', 'takes/b.mp4'
TRACK = [{'id': 't', 'visible': True, 'mute': False, 'lock': False}]
GREY = {'look': 'mono', 'brightness': 0, 'contrast': 0, 'saturation': 0, 'warmth': 0}


def clip(source, start, end, at, **more):
    return dict(source=source, start=start, end=end, volume=1, at=at, track='t', opacity=1, **more)


def plan(clips, **more):
    return edit.checked(dict(title='Effects', format='vertical', clips=clips, schemaVersion=2, projectId=None, tracks=TRACK, **more), {A, B})


class Effects(unittest.TestCase):
    def test_limits(self):
        for bad in (dict(speed=5), dict(speed='2'), dict(speed=float('nan')), dict(crossfade=3), dict(crop=[.5, 0, .5, 0]), dict(crop=[0, 0, 0]),
                    dict(view=[9, 0, 0]), dict(viewEnd=[1, 2, 0]), dict(color={**GREY, 'look': 'x;[0]'}), dict(color={'look': 'warm'}),
                    dict(markers=[-1]), dict(markers=list(range(51))), dict(blur=1)):
            with self.subTest(bad), self.assertRaises(ValueError):
                plan([clip(A, 0, 2, 0, **bad)])
        with self.assertRaises(ValueError):      # overlap is measured in edit time
            plan([clip(A, 0, 2, 0, speed=.5), clip(B, 0, 1, 3)])
        with self.assertRaises(ValueError):
            plan([clip(A, 0, 400, 0, speed=.5)])
        with self.assertRaises(ValueError):      # effects need a placed clip
            edit.checked(dict(title='x', format='vertical', clips=[dict(source=A, start=0, end=1, volume=1, speed=2)]), {A})
        with self.assertRaises(ValueError):
            plan([clip(A, 0, 2, 0)], text=[dict(role='title', text='Hi', at=0, duration=1, position='top', size='small', move='spin')])

    def test_switched_off_effects_are_not_stored(self):
        plain = plan([clip(A, 0, 2, 0)])
        self.assertEqual(plan([clip(A, 0, 2, 0, speed=1, crossfade=0, crop=[0, 0, 0, 0], view=[1, 0, 0], viewEnd=[1, 0, 0], color={**GREY, 'look': 'none'}, markers=[])]), plain)
        self.assertEqual(edit.color_filter(plain['clips'][0]), '')

    def test_exports(self):
        cases = {
            'crop': [clip(A, 0, 1, 0, crop=[.3, 0, .3, 0], view=[3, 0, 0])], 'move': [clip(A, 0, 2, 0, view=[1, 0, 0], viewEnd=[1.4, .1, 0])],
            'outside': [clip(A, 0, 1, 0, view=[.2, 1, 1])], 'speed': [clip(A, 0, .5, 0, speed=.25), clip(B, 0, 4, 2, speed=4)],
            # the second pair starts from a video that has nothing left after its Out point
            'crossfade': [clip(A, 0, 2, 0), clip(B, 0, 4, 2, crossfade=1), clip(A, 0, 1, 6, crossfade=1)],
            'color': [clip(A, 0, 1, 0, color=GREY, markers=[.5])]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / 'takes').mkdir()
            for name, size in ((A, '640x360'), (B, '360x640')):
                subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'color=c=0x3060c0:s={size}:r=30:d=4', '-f', 'lavfi', '-i', 'sine=440:d=4', '-c:v', 'libx264',
                                '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(root / name)], check=True)
            snapshot = {'sources': {s: edit.fingerprint(root / s) for s in (A, B)}}

            def export(item):
                name, clips = item
                made = plan(clips); work = root / name; work.mkdir()
                out = edit.render_layers(root, made, snapshot, work)
                pixel = subprocess.run(['ffmpeg', '-v', 'error', '-ss', '0.5', '-i', str(out), '-vf', 'format=rgb24,crop=2:2:360:640', '-frames:v', '1', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'], capture_output=True, check=True).stdout[:3]
                return name, edit.plan_duration(made), edit.probe(out)[0], pixel
            with ThreadPoolExecutor(3) as pool:
                for name, want, got, pixel in pool.map(export, cases.items()):
                    with self.subTest(name):
                        self.assertAlmostEqual(want, got, delta=.05)
                        if name == 'color':
                            self.assertLess(max(pixel) - min(pixel), 8)
                        if name == 'outside':
                            self.assertLess(max(pixel), 24)


if __name__ == '__main__':
    unittest.main()
