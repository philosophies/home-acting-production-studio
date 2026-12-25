"""Draws the little faces the Studio page shows beside the emotion menu: every feeling at every strength, on the character's own art.

    python faces.py --drawn FOLDER  a new character's own folder (newchar_job.py): writes FOLDER/faces.jpg
    python faces.py [NAME ...]      writes cast/family/faces/NAME.jpg (everyone by default); run it again after changing a face

One sheet per character: a column for each feeling in scene.FEELS, a row for each strength from 1 to 3. The processor is enough.
"""
import json, sys
from pathlib import Path
import numpy as np, torch
from PIL import Image
import scene, stage

HERE, SIZE, EACH = Path(__file__).resolve().parent, 144, 2         # pixels across one face; seconds given to one feeling


def sheet(name, rigs, bodies, family):
    marks = [(f, s) for s in (1, 2, 3) for f in scene.FEELS]; N = len(marks) * EACH * stage.FPS; first = 'idle' if 'idle' in bodies[name].get('poses', []) else 'rest'
    bodies = {**bodies, name: {**bodies[name], 'poses': [p for p in bodies[name].get('poses', []) if p == 'idle'] or bodies[name].get('poses', [])[:1]}}
    a = stage.Actor({'name': name, 'size': 1}, rigs, bodies, family, N, [], np.zeros(N), np.ones(N), [[-9, first]] + [[k * EACH, f'{f} {s}'] for k, (f, s) in enumerate(marks)], None, 5); a.blink[:] = 0
    if 'settle' not in a.b: a.hold([])                             # a new character moves only the way films move it
    eyes, mouth = rigs[name]['eyes'], rigs[name]['mouth']; x = sum(e[0] for e in eyes) / 2; y = (sum(e[1] for e in eyes) / 2 + mouth[1]) / 2; r = abs(eyes[0][0] - eyes[1][0]) * 1.45
    Y, X = torch.meshgrid(torch.arange(int(y - r), int(y + r)).float(), torch.arange(int(x - r), int(x + r)).float(), indexing='ij'); out = Image.new('RGB', (SIZE * len(scene.FEELS), SIZE * 3)); back = torch.tensor([238., 232., 224.])[:, None, None]
    for k in range(len(marks)):
        f = a.frame(int((k * EACH + 1) * stage.FPS), X, Y).cpu(); f = (f[:3] + back * (1 - f[3:] / 255)).clamp(0, 255).byte().permute(1, 2, 0).contiguous().numpy()
        out.paste(Image.fromarray(f).resize((SIZE, SIZE), Image.LANCZOS), (k % len(scene.FEELS) * SIZE, k // len(scene.FEELS) * SIZE))
    return out


if __name__ == '__main__':
    if sys.argv[1:2] == ['--drawn']:
        stage.use('cpu'); out = Path(sys.argv[2]).resolve(); rig = json.loads((out / 'rig.json').read_text('utf8')); n = out.name; stage.cutouts.art = lambda pipe, k, pose=None: out / ('poses/%s_%s.png' % (k, pose) if pose else 'cutout.png')
        sheet(n, {n: rig['talk']}, {n: rig['body']}, out.parent).save(out / 'faces.jpg', quality=88); print('faces drawn', flush=True); sys.exit()
    stage.use('cpu'); family = HERE / 'cast/family'; rigs, bodies = (json.loads((family / f).read_text('utf8')) for f in ('talk_rig.json', 'body_rig.json')); (family / 'faces').mkdir(exist_ok=True)
    for name in sys.argv[1:] or scene.cast(str(HERE)):
        sheet(name, rigs, bodies, family).save(family / 'faces' / f'{name}.jpg', quality=88); print(name, flush=True)
