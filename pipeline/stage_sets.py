"""Sets for stage.py: layers at different depths, so a camera move shows real distance, plus things that move by themselves.

A layer is a picture of the starting view (1080x1920 plus a margin on every side), with a depth: 1 is where the characters
stand, more is further away, less is in front of them. A folder made by sets\\library_move.py (a Blender camera move) is a set too; there the characters stand at "spot": [x, y] in metres.
"""
import json, math
import numpy as np
import torch
import torch.nn.functional as F
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter

OW, OH, M, K = 1080, 1920, 320, 2          # M: margin, K: drawing scale before smoothing
tens = lambda im: torch.from_numpy(np.asarray(im.convert('RGBa')).copy()).permute(2, 0, 1).to(torch.get_default_device())
INK = (74, 56, 46, 255)


class Pen:
    """Draws in starting-view coordinates on a layer with a margin."""
    def __init__(self):
        self.im = Image.new('RGBA', ((OW + 2 * M) * K, (OH + 2 * M) * K)); self.d = ImageDraw.Draw(self.im)

    def at(self, pts): return [((x + M) * K, (y + M) * K) for x, y in pts]
    def poly(self, pts, fill, line=0, ink=INK):
        p = self.at(pts); self.d.polygon(p, fill=fill)
        if line: self.d.line(p + p[:2], fill=ink, width=line * K, joint='curve')
    def box(self, x0, y0, x1, y1, fill, line=0, r=0, ink=INK): self.d.rounded_rectangle(sum(map(list, self.at([(x0, y0), (x1, y1)])), []), r * K, fill=fill, outline=ink if line else None, width=line * K)
    def oval(self, x0, y0, x1, y1, fill, line=0, ink=INK): self.d.ellipse(sum(map(list, self.at([(x0, y0), (x1, y1)])), []), fill=fill, outline=ink if line else None, width=line * K)
    def line(self, pts, fill, w): self.d.line(self.at(pts), fill=fill, width=round(w * K), joint='curve')
    def done(self, blur=0):
        im = self.im.resize((OW + 2 * M, OH + 2 * M), Image.LANCZOS); return tens(im.filter(ImageFilter.GaussianBlur(blur)) if blur else im)


class Stage:
    def __init__(self, layers, tint=None):
        self.layers = layers; self._tint = tint
        for l in layers:                                         # where the layer has anything on it, with room for its own movement
            if 'art' in l and l.get('edge') != 'border' and 'move' not in l:
                a = l['art'][3] > 0; ys, xs = torch.where(a.any(1))[0], torch.where(a.any(0))[0]; l['box'] = (int(xs[0]) - M - 24, int(ys[0]) - M - 4, int(xs[-1]) - M + 24, int(ys[-1]) - M + 4)
    def tint(self, t): return self._tint(t) if self._tint else (1., 1., 1.)

    def sample(self, l, X, Y, t, i):
        if 'frames' in l:
            f = l['frames']; im = np.asarray(Image.open(f[min(len(f) - 1, i)]).convert('RGBa')); return torch.from_numpy(im.copy()).to(torch.get_default_device()).permute(2, 0, 1).float()
        a = l['art']; dx, dy = l['move'](t) if 'move' in l else (0, 0); h, w = a.shape[1:]
        if 'bend' in l: X = X - l['bend'](Y, t)
        g = torch.stack(((X + M - dx) / (w - 1) * 2 - 1, (Y + M - dy) / (h - 1) * 2 - 1), -1)[None]; y0, y1 = int(((Y.min() + M - dy).clamp(0, h - 1))), int(((Y.max() + M - dy).clamp(0, h - 1))) + 2; part = a[:, y0:y1 + 1].float(); g[..., 1] = ((Y + M - dy - y0) / (part.shape[1] - 1) * 2 - 1); out = F.grid_sample(part[None], g, align_corners=True, padding_mode=l.get('edge', 'zeros'))[0]
        return out * l['glow'](t) if 'glow' in l else out


def livingroom(day=True):
    sky, hill, tree = Pen(), Pen(), Pen()
    sky.box(-M, -M, OW + M, OH + M, (164, 212, 236, 255)); clouds = Pen()
    for x, y, s in ((60, 330, 1.), (420, 260, .8), (760, 380, 1.1), (1150, 300, .9), (-220, 290, .9)):
        for a, b, r in ((0, 0, 46), (52, -20, 58), (112, 2, 44), (56, 16, 50)): clouds.oval(x + (a - r) * s, y + (b - r * .8) * s, x + (a + r) * s, y + (b + r * .8) * s, (250, 252, 252, 255))
    hill.poly([(-M, 760), (100, 690), (420, 740), (760, 680), (1100, 735), (OW + M, 700), (OW + M, 1200), (-M, 1200)], (142, 184, 124, 255), 4, (92, 126, 84, 255))
    tree.box(196, 560, 226, 900, (122, 88, 66, 255), 4)
    for x, y, r in ((150, 520, 74), (262, 510, 80), (206, 440, 84), (210, 540, 82)): tree.oval(x - r, y - r, x + r, y + r, (106, 160, 104, 255))
    wall = Pen(); wall.box(-M, -M, OW + M, 1330, (238, 224, 196, 255))
    for x in range(-M, OW + M, 74): wall.line([(x, -M), (x, 1100)], (230, 213, 182, 255), 10)
    wall.box(-M, 1090, OW + M, 1330, (214, 190, 156, 255)); wall.line([(-M, 1090), (OW + M, 1090)], INK, 6)
    for x in range(-M, OW + M, 180): wall.box(x + 18, 1124, x + 162, 1300, (222, 200, 168, 255), 3, 6, (176, 148, 116, 255))
    wall.box(-M, 1318, OW + M, 1350, (250, 242, 226, 255), 5)
    wall.box(-M, 1350, OW + M, OH + M, (176, 128, 92, 255))
    for y, g in ((1400, 5), (1476, 6), (1580, 7), (1720, 8), (1900, 9)): wall.line([(-M, y), (OW + M, y)], (150, 104, 74, 255), g)
    for n, x in enumerate(range(-900, 2100, 210)): wall.line([(540 + (x - 540) * .62, 1350), (540 + (x - 540) * 1.9, OH + M)], (150, 104, 74, 255), 4)
    hole = wall.at([(66, 300), (372, 820)]); wall.d.rectangle(hole[0] + hole[1], fill=(0, 0, 0, 0))              # the window is a real opening
    for b in ((40, 274, 398, 300), (40, 820, 398, 852), (40, 274, 66, 852), (372, 274, 398, 852), (210, 300, 228, 820), (66, 548, 372, 564)): wall.box(*b, (252, 248, 238, 255), 4, 3)
    for side in (0, 1):
        x = 14 if side == 0 else 424
        wall.poly([(x - 34, 250), (x + 34, 250), (x + (26 if side else 40), 560), (x + (48 if side else 14), 900), (x - (14 if side else 48), 900), (x - (40 if side else 26), 560)], (74, 122, 98, 255), 5)
        for q in (-14, 6): wall.line([(x + q, 262), (x + q + 3, 560), (x + q - 2, 890)], (56, 98, 78, 255), 4)
    wall.line([(-60, 246), (500, 246)], (120, 86, 60, 255), 14)
    for x0, y0, x1, y1, c in ((800, 330, 990, 560, (120, 168, 190)), (640, 400, 760, 540, (232, 178, 120))):
        wall.box(x0, y0, x1, y1, (120, 84, 58, 255), 5, 4); wall.box(x0 + 18, y0 + 18, x1 - 18, y1 - 18, c + (255,), 3)
    wall.oval(862, 390, 922, 450, (252, 236, 170, 255)); wall.poly([(820, 540), (870, 470), (900, 505), (930, 460), (970, 540)], (88, 128, 112, 255))
    wall.oval(676, 436, 724, 484, (206, 96, 84, 255)); wall.poly([(660, 520), (700, 474), (742, 520)], (110, 142, 96, 255))
    back = Pen()                                                                                                   # sofa, lamp, shelf
    back.box(690, 1040, 1330, 1400, (96, 134, 150, 255), 6, 60); back.box(660, 1190, 1360, 1460, (112, 152, 168, 255), 6, 46); back.box(640, 1130, 740, 1470, (102, 142, 158, 255), 6, 44)
    back.box(760, 1090, 900, 1220, (232, 178, 120, 255), 5, 26); back.box(680, 1460, 710, 1510, (92, 64, 48, 255), 4); back.line([(1010, 1200), (1010, 1400)], (78, 112, 128, 255), 5)
    back.box(-70, 1090, 210, 1120, (150, 104, 74, 255), 5, 4); back.box(-60, 1120, -34, 1480, (134, 92, 66, 255), 5); back.box(170, 1120, 196, 1480, (134, 92, 66, 255), 5)
    back.box(96, 1000, 126, 1092, (226, 214, 190, 255), 5, 8); back.poly([(56, 1004), (166, 1004), (142, 896), (80, 896)], (250, 218, 142, 255), 5)
    for x, h, c in ((-50, 74, (176, 74, 66)), (-26, 88, (74, 122, 98)), (-4, 66, (226, 178, 92)), (18, 80, (86, 110, 150))): back.box(x, 1090 - h, x + 22, 1090, c + (255,), 4, 2)
    rug = Pen(); rug.oval(120, 1600, 960, 1860, (196, 92, 80, 255), 6); rug.oval(180, 1630, 900, 1830, (232, 196, 150, 255), 4); rug.oval(260, 1660, 820, 1800, (196, 92, 80, 255), 4)
    front = Pen()                                                                                                  # a plant close to the camera, out of focus
    front.poly([(-150, 1760), (110, 1760), (80, 2080), (-120, 2080)], (188, 104, 74, 255), 6)
    for a, l in ((-1.05, 420), (-.7, 520), (-.38, 560), (-.08, 500), (.2, 430), (.5, 330)):
        x, y = -20 + l * math.sin(a + .25), 1770 - l * math.cos(a + .25); nx, ny = math.cos(a + .25) * 44, math.sin(a + .25) * 44; mx, my = (-20 + x) / 2, (1770 + y) / 2; front.poly([(-20, 1770), (mx - nx, my - ny), (x, y), (mx + nx, my + ny)], (70, 128, 88, 255), 5, (44, 86, 60, 255))
    glow = Pen(); glow.poly([(80, 900), (142, 900), (330, 1330), (-120, 1330)], (255, 226, 150, 46)); glow.oval(-60, 780, 280, 1090, (255, 226, 150, 60))
    beam = Pen(); beam.poly([(150, 1350), (420, 1350), (760, OH + M), (380, OH + M)], (255, 244, 206, 58))
    return Stage([
        {'depth': 40, 'art': sky.done()}, {'depth': 30, 'art': clouds.done(2), 'move': lambda t: (t * 9, 0)}, {'depth': 12, 'art': hill.done()},
        {'depth': 7, 'art': tree.done(), 'bend': lambda Y, t: ((900 - Y).clamp(0, 600) / 600) ** 2 * (9 * math.sin(t * 1.1) + 4 * math.sin(t * 2.3))},
        {'depth': 2.4, 'art': wall.done()}, {'depth': 2.4, 'art': beam.done(14), 'glow': lambda t: .8 + .2 * math.sin(t * .6)}, {'depth': 1.75, 'art': back.done()}, {'depth': 1.75, 'art': glow.done(26), 'glow': lambda t: .9 + .1 * math.sin(t * 5.1) * math.sin(t * 1.7)},
        {'depth': 1.02, 'art': rug.done()}, {'depth': .62, 'art': front.done(5), 'bend': lambda Y, t: ((1770 - Y).clamp(0, 600) / 600) ** 2 * 8 * math.sin(t * .9)}], lambda t: (1.0, .99, .965))


def load(scene, here, length):
    s = scene['set']
    if s == 'livingroom': return livingroom()
    p = Path(s) if Path(s).is_absolute() else (here / s if (here / s / 'set.json').is_file() else here / 'cast/backgrounds' / s)
    if p.is_dir():                                               # a rendered camera move: the characters are placed by its own camera record
        info = json.loads((p / 'set.json').read_text()); st = Stage([{'depth': 99, 'frames': sorted((p / 'back').glob('*.*'))}] + ([{'depth': .01, 'frames': sorted((p / 'front').glob('*.png'))}] if (p / 'front').is_dir() else []), lambda t: tuple(info['tint'])); f = info['focal'] * OH

        def spot(x, y, i, tall=1.8):                             # a place on the floor, in metres, to screen position, pixels per metre and distance
            at, turn = info['camera'][min(len(info['camera']) - 1, i)]; v = np.array(turn).T @ (np.array([x, y, 0.]) - at); u = np.array(turn).T @ (np.array([x, y, tall]) - at)
            q = lambda w: (OW / 2 + f * w[0] / -w[2], OH / 2 - f * w[1] / -w[2]); a, b = q(v), q(u); return a[0], a[1], math.hypot(a[0] - b[0], a[1] - b[1]) / tall, -v[2]
        st.spot = spot; return st
    im = Image.open(p).convert('RGBA'); k = max((OW + 2 * M) / im.width, (OH + 2 * M) / im.height); im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
    x, y = (im.width - OW - 2 * M) // 2, (im.height - OH - 2 * M) // 2; return Stage([{'depth': scene.get('set_depth', 1.8), 'art': tens(im.crop((x, y, x + OW + 2 * M, y + OH + 2 * M))), 'edge': 'border'}])
