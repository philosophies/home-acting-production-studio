"""Cartoon scenes from the finished character art: talking, gestures, several characters, and sets with depth and camera moves.

    python stage.py SCENE.json OUT.mp4 [--parts 6] [--from S --to S] [--still S]        (tts\\venv python: torch and Pillow)

No internet. It draws on the graphics card when that has room, about 8 times faster, and on the processor when it hasn't or if the card
fails part way (--device cpu or cuda to choose). The words are timed by the Studio's own speech recognition, as in talk.py. Faces and
bodies are described in cast\\family\\talk_rig.json and body_rig.json, in cutout.png pixels; the art is never changed.

SCENE.json: {"set": "livingroom", "actors": [{"name": "dad", "x": 540, "foot": 1760, "size": 1.3}],
 "lines": [{"who": "dad", "wav": "a.wav", "text": "[wave] Hi there! [sip]", "gap": 0.4}],
 "camera": [[seconds, push, pan, tilt], ...]}     push 0 is the starting view; 0.3 is close
"motion": "solid" keeps every body its drawn shape: the head, hair and face move as one piece at the neck, the body leans as one piece
from the feet, and both hold still between moves. Without it, the older motion, which sways all the time and bends the drawing.
"path": [[seconds, x], ...] instead of x walks a character on or off ([seconds, x, y] on a Blender set).
[Feeling] or [feeling 3] in brackets (feelings.py; strength 1 to 3) changes the face until the next one; the first is there from the start.
[Pose] names in brackets snap to that drawing on the next word and hold it; [rest] goes back. Drawings are listed in body_rig.json
under "poses" and kept in cast\\family\\poses. "start": pose is the opening one, and the one they relax into after each line but the last. Characters without them use the jointed arms under "moves" instead.
"""
import argparse, json, math, os, random, re, subprocess, sys, tempfile, time
from pathlib import Path
import numpy as np
import soundfile as sf
import torch
import torch.nn.functional as F
from PIL import Image, ImageDraw, ImageFilter
from talk import TIMER, V, sounds
import card, feelings, scene as cutouts

HERE = Path(__file__).resolve().parent
FPS, S, Q, OW, OH, PAD = 30, 2, 2, 1080, 1920, 230       # S: art scale; Q: extra smoothing for faces and hands; PAD: room for arms
ease = lambda u: (lambda v: v * v * (3 - 2 * v))(min(1, max(0, u)))
smooth = lambda a, b, x: (lambda u: u * u * (3 - 2 * u))(((x - a) / (b - a)).clamp(0, 1))
DEVICE, NEED = 'cpu', 1.3            # NEED: graphics memory for one part, in GB


def raw(im): return torch.from_numpy(np.array(im)).to(DEVICE).permute(2, 0, 1)


def tens(im):
    """A picture as numbers, colour already multiplied by its transparency."""
    a = raw(im).float(); a[:3] *= a[3:] / 255; return a


def use(device):
    """Everything made after this lives on the graphics card (cuda) or in ordinary memory (cpu)."""
    global DEVICE
    DEVICE = device
    if device != 'cpu': torch.set_default_device(device)


def card_room(parts):
    """How many parts the graphics card can draw at once now, 0 if none. Asked from outside, so asking takes no graphics memory."""
    try:
        got = subprocess.run(['nvidia-smi', '--query-gpu=memory.free', '--format=csv,noheader,nounits', '-i', '0'], capture_output=True, text=True, timeout=20)
        free = float(got.stdout.split()[0]) / 1024
    except (OSError, ValueError, IndexError, subprocess.SubprocessError): return 0
    return max(0, min(parts, 3, int((free - .4) / NEED))) if got.returncode == 0 and torch.cuda.is_available() else 0


def track(keys, t):
    """Value at time t of [[time, a, b, ...], ...], easing between keys."""
    if t <= keys[0][0]:
        return np.array(keys[0][1:], float)
    for p, q in zip(keys, keys[1:]):
        if t < q[0]:
            u = ease((t - p[0]) / max(1e-6, q[0] - p[0]))
            return np.array(p[1:], float) * (1 - u) + np.array(q[1:], float) * u
    return np.array(keys[-1][1:], float)


def blob(d, shapes, fill, ink, w, k):
    """Circles and capsules joined into one outlined shape. shapes: (x0, y0, x1, y1, radius)"""
    for extra, colour in ((w, ink), (0, fill)):
        for x0, y0, x1, y1, r in shapes:
            r = (r + extra) * k
            d.line([(x0 * k, y0 * k), (x1 * k, y1 * k)], fill=colour, width=max(1, round(2 * r)))
            for x, y in ((x0, y0), (x1, y1)):
                d.ellipse([x * k - r, y * k - r, x * k + r, y * k + r], fill=colour)


HANDS = {   # wrist at 0,0, fingers up; for a hand of size 1
    'open': [(0, 0, 0, -20, 20), (0, -38, 0, -40, 31), (-20, -52, -33, -92, 11), (0, -58, -2, -104, 11.5), (20, -52, 29, -92, 11), (24, -26, 54, -50, 11)],
    'point': [(0, 0, 0, -20, 20), (0, -36, 0, -42, 29), (-14, -52, -20, -106, 11.5), (20, -30, 38, -52, 10)],
}


def smooth_t(a, b, x): u = ((x - a) / (b - a)).clamp(0, 1); return u * u * (3 - 2 * u)


def smooth_n(a, b, x): return (lambda u: u * u * (3 - 2 * u))(min(1., max(0., (x - a) / (b - a))))


class Actor:
    def __init__(self, spec, rigs, bodies, cast, N, talk, env, loud, moves, looks, seed):
        n = spec['name']
        self.spec, self.c, self.b, self.N = spec, rigs[n], bodies[n], N
        self.talk, self.env, self.loud, self.moves, self.looks = talk, env, loud, moves, looks
        self.art = Image.open(cast / n / 'cutout.png' if (cast / n).is_dir() else cutouts.art(HERE, n)).convert('RGBA')
        self.W, self.H = self.art.size
        self.walking, self.turned, self.flat, self.skin = None, np.zeros(N), {}, {}
        self.feel = feelings.over_time(moves, N, FPS); self.moves = [m for m in moves if not feelings.mark(m[1])]
        self.prepare()
        self.timing(seed)

    # ---- once per scene -------------------------------------------------------------------------------------------
    def colour(self, v):
        return tuple(int(x) for x in np.asarray(self.art)[v[1], v[0], :3]) + (255,) if len(v) == 2 else tuple(v) + (255,)

    def prepare(self):
        c, art, k = self.c, self.art, 4
        def clean(art):                                          # paint the drawn mouth out with the skin either side
            px = np.asarray(art).astype(float).copy(); at = self.pad if art.width > self.W else 0
            m = Image.new('L', art.size); ImageDraw.Draw(m).polygon([(x + at, y) for x, y in c['erase']], fill=255); m = np.asarray(m) > 0
            for y in np.where(m.any(1))[0]:
                xs = np.where(m[y])[0]; a, b = xs[0] - 3, xs[-1] + 3
                if 'fill' in c: px[y, xs[0]:xs[-1] + 1, :3] = c['fill']
                else: u = np.linspace(0, 1, b - a + 1)[:, None]; px[y, a:b + 1] = px[y, a - 3:a + 1].mean(0) * (1 - u) + px[y, b:b + 4].mean(0) * u
            return Image.fromarray(px.round().clip(0, 255).astype('uint8'), 'RGBA')

        def head(body):                                          # the part of the picture that is redrawn every frame
            x0, y0, x1, y1 = c['roi']; return body.crop(((x0 + PAD) * S, y0 * S, (x1 + PAD) * S, y1 * S)).resize(((x1 - x0) * S * Q, (y1 - y0) * S * Q), Image.LANCZOS)
        self.pad = PAD; plate = clean(art)
        self.sprites = {}
        for name, s in self.b.get('sprites', {}).items():       # hands and what they hold, cut from the drawing
            m = Image.new('L', (self.W * k, self.H * k)); ImageDraw.Draw(m).polygon([(x * k, y * k) for x, y in s['cut']], fill=255)
            m = m.resize(art.size, Image.LANCZOS); im = art.copy(); a = np.asarray(im).copy(); a[..., 3] = (a[..., 3].astype(float) * np.asarray(m) / 255).astype('uint8')
            x, y = s['wrist']; R = int(s.get('reach', 210)); box = Image.new('RGBA', (2 * R, 2 * R)); box.paste(Image.fromarray(a, 'RGBA'), (R - x, R - y))
            self.sprites[name] = box.resize((2 * R * S, 2 * R * S), Image.LANCZOS)
        skin, ink = self.colour(self.b['skin']), self.colour(self.b['hand_ink'])
        for name, shape in HANDS.items():
            for side in (1, -1):
                R, z = 150, self.b.get('hand', 1); im = Image.new('RGBA', (2 * R * S * Q, 2 * R * S * Q))
                blob(ImageDraw.Draw(im), [(R + side * a * z, R + b * z, R + side * p * z, R + q * z, r * z) for a, b, p, q, r in shape], skin, ink, self.b.get('hand_line', 3), S * Q)
                self.sprites[name + ('' if side > 0 else '_l')] = im.resize((2 * R * S, 2 * R * S), Image.LANCZOS)
        big = plate.resize((self.W * k, self.H * k), Image.LANCZOS)
        for op in self.b.get('plate', []):                       # take the arms off, paint in what they covered
            pts = [(x * k, y * k) for x, y in op['at']]
            if op['do'] == 'clear':
                m = Image.new('L', big.size); ImageDraw.Draw(m).polygon(pts, fill=255); big.paste((0, 0, 0, 0), (0, 0), m)
            elif op['do'] == 'fill':
                ImageDraw.Draw(big).polygon(pts, fill=self.colour(op['colour']))
            elif op['do'] == 'line':
                d = ImageDraw.Draw(big); w = op['width'] * k; d.line(pts, fill=self.colour(op['colour']), width=round(w), joint='curve')
                for x, y in (pts[0], pts[-1]): d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=self.colour(op['colour']))
        self.body = Image.new('RGBA', ((self.W + 2 * PAD) * S, self.H * S)); self.body.paste(big.resize((self.W * S, self.H * S), Image.LANCZOS), (PAD * S, 0))
        x0, y0, x1, y1 = c['roi']; SF = S * Q
        self.face = head(self.body); self.bodies = {}
        names = self.b.get('poses', [])                          # whole drawings: the talking head stays, the body changes
        if names:                                                # the master drawing is "rest"
            rest = Image.new('RGBA', self.body.size); rest.paste(clean(art).resize((self.W * S, self.H * S), Image.LANCZOS), (PAD * S, 0)); self.bodies['rest'] = (rest, head(rest))
            for n in names: im = clean(Image.open(cutouts.art(HERE, self.spec['name'], n)).convert('RGBA')).resize(self.body.size, Image.LANCZOS); self.bodies[n] = (im, head(im))
        self.lid = tuple(c['lid']) if 'lid' in c else self.colour(c['lid_at'])[:3]
        gy, gx = torch.meshgrid(torch.arange((y1 - y0) * SF).float() / SF + y0, torch.arange((x1 - x0) * SF).float() / SF + x0, indexing='ij'); self.gx, self.gy = gx, gy
        self.brows = {k: self.lift(h) for k, h in ({n: b[1] for n, b in self.bodies.items()} or {None: self.face}).items()} if self.feel is not None and 'brows' in c else None
        jx, jw, ja, jb, jc, jd, self.js = c['jaw']; self.jaw = torch.exp(-((gx - jx) / jw) ** 4) * smooth(ja, jb, gy) * (1 - smooth(jc, jd, gy))
        bx, by, bw, bh = c['brow']; self.brow = torch.exp(-(((gx - bx) / bw) ** 4 + ((gy - by) / bh) ** 4))

    def lift(self, head):
        """The drawn eyebrows, lifted off the face so they can move: (the face without them, [each eyebrow, where it goes])."""
        SF = S * Q; x0, y0 = self.c['roi'][:2]; px = np.asarray(head).astype(float).copy(); out = []
        for poly in self.c['brows']:
            pts = [((x - x0) * SF, (y - y0) * SF) for x, y in poly]; a, b = (int(f(v)) for f, v in ((min, [p[0] for p in pts]), (min, [p[1] for p in pts]))); w, h = int(max(p[0] for p in pts)) + 1 - a, int(max(p[1] for p in pts)) + 1 - b
            m = Image.new('L', (w, h)); ImageDraw.Draw(m).polygon([(x - a, y - b) for x, y in pts], fill=255); inside = np.asarray(m) > 0; box = px[b:b + h, a:a + w]; grey = box[..., :3].mean(-1)
            ink, skin = (np.median(box[inside & sel][:, :3], 0) for sel in (grey <= np.percentile(grey[inside], 25), grey >= np.percentile(grey[inside], 85)))
            alpha = np.where(inside, np.clip((skin.mean() - grey) / max(1, skin.mean() - ink.mean()) * 1.15 - .08, 0, 1), 0)
            spr = np.concatenate((np.broadcast_to(ink, (h, w, 3)) * alpha[..., None], alpha[..., None] * 255), -1); g = 12 * SF; y, x = max(0, b - g), max(0, a - g); area = px[y:b + h + g, x:a + w + g]; there = np.zeros(area.shape[:2]); there[b - y:b - y + h, a - x:a - x + w] = alpha
            blur = lambda v, r: F.avg_pool2d(torch.tensor(v, dtype=torch.float32)[None, None], 2 * r + 1, 1, r)[0, 0].cpu().numpy(); cover = np.asarray(Image.fromarray((there * 255).astype('uint8')).filter(ImageFilter.MaxFilter(2 * SF + 1))) / 255.
            plain = (np.abs(area[..., :3] - skin).max(-1) < 16) & (cover < .02); near = blur(plain, g); fill = np.stack([blur(area[..., n] * plain, g) for n in range(3)], -1) / np.maximum(near, 1e-3)[..., None]; fill = np.where((near > .01)[..., None], fill, skin)
            hair = (area[..., :3].mean(-1) < 75) & (there < .02); hair[there.max(1).nonzero()[0].max(initial=0):] = False; keep = blur(np.clip(cover, 0, 1), SF // 2) * ~hair; area[..., :3] = area[..., :3] * (1 - keep[..., None]) + fill * keep[..., None]
            out.append((torch.from_numpy(spr).float().to(DEVICE).permute(2, 0, 1), a, b, 1 if sum(p[0] for p in poly) / len(poly) < self.c['mouth'][0] else -1))
        top = np.zeros(px.shape[:2]); low = max(b + s.shape[1] for s, a, b, _ in out); top[:low] = (px[:low, :, :3].mean(-1) < 75) & (px[:low, :, 3] > 0)      # hair hangs in front of raised eyebrows
        return Image.fromarray(px.round().clip(0, 255).astype('uint8'), 'RGBA'), out, torch.from_numpy(1 - top).float().to(DEVICE)

    def timing(self, seed):
        N, rnd = self.N, random.Random(seed); keys, stress = sounds(self.talk); self.keys, self.stress, self.seed, self.held = keys, stress, seed, None
        def mouth(i):
            t = i / FPS + .05; j = max([a for a, x in enumerate(keys) if x[0] <= t], default=-1); now = keys[j][1] if j >= 0 else 'rest'; shape = lambda v: np.array(V[v], float) if v != 'rest' or self.feel is None else self.feel[i][len(feelings.KEYS):]; cur = shape(now).copy()
            if j + 1 < len(keys) and (left := keys[j + 1][0] - t) < .045:
                u = 1 - left / .045; u = u * u * (3 - 2 * u) * .6; cur = cur * (1 - u) + shape(keys[j + 1][1]) * u
            if now not in ('rest', 'MBP'): cur[2] *= .75 + .4 * self.loud[i]
            if self.feel is not None and now not in ('rest', 'MBP'): k = 1 + self.feel[i][feelings.KEYS.index('open')]; cur[1] *= k; cur[2] *= k
            return cur
        P = [mouth(i) for i in range(N)] if self.talk or self.feel is not None else [np.array(V['rest'], float)] * N
        for i in range(1, N):
            e = .15 if P[i][2] < 1.5 else .3; P[i] = P[i] * (1 - e) + P[i - 1] * e
        self.P = P; self.blink = np.zeros(N); b = rnd.randint(14, 40)
        while b < N - 6:
            self.blink[b:b + 5] = (.5, 1, 1, .6, .2); b += rnd.randint(55, 110)
        self.beats = np.zeros(N)
        for s in stress[::2]:
            a = int(s * FPS)
            for i in range(max(0, a - 6), min(N, a + 10)): self.beats[i] = max(self.beats[i], math.exp(-((i - a) / 4) ** 2))
        self.look = np.zeros(N); cur = 0; nx = rnd.randint(25, 50)
        for i in range(N):
            if i == nx: cur = rnd.choice([-5, 0, 0, 4]); nx += rnd.randint(35, 80)
            self.look[i] = self.looks[i] if self.looks is not None else cur
        self.look = np.convolve(np.pad(self.look, 2, mode='edge'), np.ones(3) / 3, 'same')[2:-2]
        self.phase = seed * 1.7; w = np.hanning(75); self.calm = np.convolve(np.pad(self.env, 37, mode='edge'), w / w.sum(), 'valid')[:N]      # over 2.5 seconds
        starts = [x[0] for n, x in enumerate(keys) if x[1] != 'rest' and (n == 0 or x[0] - keys[n - 1][0] > .6)]
        nods = np.zeros(N)
        for s in stress[2::4]:                                   # a small, slow nod on a few words, never near the start of a line
            if all(not -.1 < s - q < .9 for q in starts): nods = np.maximum(nods, [math.exp(-((i / FPS - s) / .24) ** 2) for i in range(N)])
        self.nods = nods * .55; self.beats = self.nods.copy() if self.b.get('poses') else self.beats
        for t, name in self.moves:                              # drinking and big moves close or steady the face
            m = self.b['moves'].get(name)
            if name in self.b.get('poses', []) or name == 'rest':
                for j, v in enumerate((.5, 1, 1, 1, .6, .2), math.ceil(t * FPS) - 2):
                    if 0 <= j < N: self.blink[j] = max(self.blink[j], v)
            if m and 'shut' in m:
                a, b = (int((t + v) * FPS) for v in m['shut']); self.blink[max(0, a):min(N, b)] = 1

    def hold(self, spans):
        """Solid motion: still positions and quick moves between them, on a new pose, a new speaker or a stressed word."""
        rnd = random.Random(self.seed + 90); who = self.spec['name']; side = lambda t: float(self.turned[min(self.N - 1, max(0, int(t * FPS)))]); want = []
        for t, name in self.moves: want.append((0, t - .05, 'word'))
        for w, a, b in spans:
            if w == who: want += [(1, a + rnd.uniform(-.1, .5), 'word'), (1, b + rnd.uniform(.1, .6), 'rest')] + [(3, s - .1, 'word') for s in self.stress if a + .8 < s < b - .4]
            else: want.append((2, a + .25, 'listen'))
        kept = []
        for rank, t, kind in sorted(want):                       # the important ones first; never two moves on top of each other
            if t > 0 and all(abs(t - q) > (1.2 if rank == 3 else .55) for q, _ in kept): kept.append((t, kind))
        flip = rnd.choice((-1, 1)); now = [.003 * flip, .5 * flip, 0.]; keys = [[0, *now]]
        for t, kind in sorted(kept):
            s = side(t + .5); flip = -flip
            new = {'word': [flip * rnd.uniform(.004, .009), flip * rnd.uniform(.9, 1.7) + .5 * s, 3 * s], 'listen': [.005 * s, 1.5 * s, 5 * s], 'rest': [.002 * flip, .5 * s, 2 * s]}[kind]
            t = max(t, keys[-1][0] + .02); keys += [[t, *now], [t + .3, *new]]; now = new
        self.held = np.array([track(keys, i / FPS) for i in range(self.N)])      # lean (slope), head tilt (degrees), head shift (art pixels)

    def pose(self, i):
        """The drawing in use, the one before it, and how far the change has got."""
        t, now, was, at = i / FPS, 'rest', 'rest', -99.
        for t0, name in self.moves:
            if name in self.bodies and t >= t0 and name != now: was, now, at = now, name, t0
        return now, was, 1.                                      # a clean change behind a blink: see-through in-between arms looked like flicker

    # ---- every frame ----------------------------------------------------------------------------------------------
    def eye(self, im, spec, f, bk, i):
        """One eye with a feeling: the white, the pupil, and the lids at any slope."""
        c, SF = self.c, S * Q; x0, y0 = c['roi'][:2]; ex, ey, rx, ry, ix, iy, ir = spec; nose = 1 if ex < c['mouth'][0] else -1; z = 1 + f['wide']; up = c.get('lash_height', 0); lash = tuple(c.get('lash', c['ink'])) + (255,)
        rnd = random.Random(int(i / FPS * 4) * 7 + self.seed); X, Y = rx * z, ry * z; ring = c.get('rim', 0); pad = up + 6 + ring; L, T = ex - X - pad, ey - Y - pad; size = (round(2 * (X + pad) * SF), round(2 * (Y + pad) * SF))
        el = lambda x, y, a, b: [(x - a - L) * SF, (y - b - T) * SF, (x + a - L) * SF, (y + b - T) * SF]; pt = lambda x, y: ((x - L) * SF, (y - T) * SF)
        lay = Image.new('RGBA', size); d = ImageDraw.Draw(lay)
        if up: d.ellipse(el(ex, ey - up / 2, X, Y + up / 2), fill=lash); d.rectangle([0, pt(0, ey - Y * .3)[1], *size], fill=(0, 0, 0, 0))      # the thick drawn lash line
        d.ellipse(el(ex, ey, X, Y), fill=(252, 252, 250, 255)); white = Image.new('L', size); ImageDraw.Draw(white).ellipse(el(ex, ey, X, Y), fill=255)
        gx = self.look[i] * c.get('look', 1) + (f['gx'] + f['dart'] * rnd.uniform(-.13, .13)) * ry; gy = (f['gy'] + f['dart'] * rnd.uniform(-.05, .05)) * ry; r = ir * (1 + f['pupil'])
        ball = Image.new('RGBA', size, (252, 252, 250, 255)); d = ImageDraw.Draw(ball); d.ellipse(el(ix + gx, iy + gy, r, r), fill=tuple(c['iris']) + (255,))
        if 'glint' in c: a, b, g = c['glint']; d.ellipse(el(ix + gx + a, iy + gy + b, g, g), fill=(255, 255, 255, 255))
        lay.paste(ball, (0, 0), white); rim = Image.new('L', size); ImageDraw.Draw(rim).ellipse(el(ex, ey - up / 2, X + (1.5 if up else .5) + ring, Y + .5 + up / 2 + ring), fill=255)
        if f['tears'] > .05:                                     # water along the bottom of the eye
            m = rim.copy(); ImageDraw.Draw(m).ellipse(el(ex, ey - Y * .3 * f['tears'], X * 1.06, Y), fill=0); lay.paste((150, 208, 242, 255), (0, 0), m)
        if f['low'] > .02:
            m = rim.copy(); ImageDraw.Draw(m).ellipse(el(ex, ey - f['low'] * Y, X * 1.12, Y), fill=0); lay.paste(self.lid + (255,), (0, 0), m)
        shut = f['lid'] + (1 - f['lid']) * bk
        if bk == 1:
            lay.paste(self.lid + (255,), (0, 0), rim); ImageDraw.Draw(lay).arc(el(ex, ey - ry * .05, rx * .95, ry * .8), 15, 165, fill=lash, width=round(max(2.4, up * .8) * SF))
        elif shut > .02 or abs(f['slant']) > .02:
            mid, tip, bow = ey - Y + shut * 2 * Y, f['slant'] * Y * (1 - bk), Y * .2 * (1 - shut); w = max(2.4, up * .8) * SF      # a lid follows the round eye, so its edge is a shallow arch
            edge = [pt(ex + X * u, mid + nose * tip * u + bow * u * u - bow * .4) for u in np.linspace(-1.3, 1.3, 27)]
            m = rim.copy(); ImageDraw.Draw(m).polygon([*edge, (size[0] * 2, size[1] * 2), (-size[0], size[1] * 2)], fill=0); lay.paste(self.lid + (255,), (0, 0), m)
            m = Image.new('L', size); ImageDraw.Draw(m).line(edge, fill=255, width=round(w), joint='curve'); lay.paste(lash, (0, 0), Image.fromarray(np.minimum(np.asarray(m), np.asarray(rim))))
        im.alpha_composite(lay, (round((L - x0) * SF), round((T - y0) * SF)))

    def bare(self, at):
        """Where the face is bare: glasses frames, hair and beard are in front of blush and tears."""
        if at not in self.skin:
            px = np.asarray(self.bodies[at][1] if self.bodies else self.face)[..., :3].mean(-1); ok = px > .74 * np.mean(self.lid)
            plain = 'idle' if 'idle' in self.bodies else 'rest'
            if at in self.bodies and at != plain:                # and not behind a hand: its skin can match the face, so stop at its outline, starting from between the eyes and the mouth
                new = np.abs(np.asarray(self.bodies[at][1]).astype(int) - np.asarray(self.bodies[plain][1]))[..., :3].max(-1) >= 24; ok &= ~new; c, SF = self.c, S * Q; h, w = new.shape
                small = Image.fromarray((new[:h // SF * SF, :w // SF * SF].reshape(h // SF, SF, w // SF, SF).mean((1, 3)) > .3).astype('uint8') * 255).copy(); mid = (int(c['mouth'][0] - c['roi'][0]), int((np.mean([e[1] for e in c['eyes']]) + c['mouth'][1]) / 2 - c['roi'][1]))
                if small.getpixel(mid) == 0: ImageDraw.floodfill(small, mid, 128); ok &= np.asarray(small.point(lambda v: 255 if v == 128 else 0).resize((w, h), Image.NEAREST)) > 0
            self.skin[at] = Image.fromarray(np.where(ok, 255, 0).astype('uint8'))
        return self.skin[at]

    def drops(self, im, f, i, at_):
        """Blush under the eyes, tears down the cheeks (behind any glasses frame), and a drop of sweat."""
        c, SF, t = self.c, S * Q, i / FPS; x0, y0 = c['roi'][:2]; at = lambda x, y: ((x - x0) * SF, (y - y0) * SF); water, light = (126, 190, 232, 255), (206, 234, 250, 255)
        def drop(d, x, y, r):
            for k, col in ((1, water), (.5, light)): d.polygon([at(x, y - 2.3 * r * k), at(x + r * k * .86, y - .4 * r * k), at(x - r * k * .86, y - .4 * r * k)], fill=col); d.ellipse([*at(x - r * k, y - r * k), *at(x + r * k, y + r * k)], fill=col)
        if f['blush'] > .05:
            for ex, ey, rx, ry, *_ in c['eyes']:
                n = 1 if ex < c['mouth'][0] else -1; x, y = ex - n * rx * .5, ey + ry * 1.75; lay = Image.new('RGBA', (round(rx * 2.4 * SF), round(ry * 1.4 * SF)), (226, 84, 84, 0)); lay.putalpha(Image.new('L', lay.size)); q = Image.new('L', lay.size); ImageDraw.Draw(q).ellipse([lay.width * .14, lay.height * .14, lay.width * .86, lay.height * .86], fill=round(105 * f['blush'])); X, Y = at(x, y); X, Y = max(0, round(X - lay.width / 2)), round(Y - lay.height / 2)
                q = np.asarray(q.filter(ImageFilter.GaussianBlur(3 * SF))) * (np.asarray(self.bare(at_).crop((X, Y, X + lay.width, Y + lay.height))) / 255.); lay.putalpha(Image.fromarray(q.astype('uint8'))); im.alpha_composite(lay, (X, Y))
        if f['tears'] > .3:
            lay = Image.new('RGBA', im.size); d = ImageDraw.Draw(lay); full = min(1, (f['tears'] - .3) / .5)
            for n, (ex, ey, rx, ry, *_) in enumerate(c['eyes']):
                side = -1 if ex < c['mouth'][0] else 1; x, top = ex + side * rx * .3, ey + ry * .86; end = top + ry * 1.75 * full; w = ry * .115
                pts = [(x + side * 3 * math.sin((y - top) / ry * 1.5), y) for y in np.linspace(top, end, 24)]
                for k, col in ((1, water), (.42, light)):
                    for (x1, y1) in pts: r = w * k * (1 + .16 * math.sin(y1 / 5 - t * 11)); d.ellipse([*at(x1 - r, y1 - r), *at(x1 + r, y1 + r)], fill=col)
                u = (t * 1.15 + n * .45) % 1; drop(d, pts[-1][0], top + (end - top) * (.35 + .65 * u) + ry * .1, w * 1.75)
            im.paste(lay, (0, 0), Image.fromarray(np.minimum(np.asarray(lay.getchannel('A')), np.asarray(self.bare(at_)))))
        if f['sweat'] > .3 and 'sweat' in c: x, y = c['sweat']; u = (t * .5 + self.phase) % 1; drop(ImageDraw.Draw(im), x, y + c['eyes'][0][3] * .5 * u * u, c['eyes'][0][3] * .23 * min(1, (1 - u) * 6) * min(1, u * 8 + .2))

    def draw_face(self, i):
        c, p, SF = self.c, self.P[i], S * Q; x0, y0, x1, y1 = c['roi']; at = self.pose(i)[0] if self.bodies else None; self.time = i / FPS; f = self.f = None if self.feel is None else dict(zip(feelings.KEYS, self.feel[i]))
        im = (self.brows[at][0] if self.brows else self.bodies[at][1] if self.bodies else self.face).copy(); d = ImageDraw.Draw(im); rw, rh = im.size
        el = lambda x, y, rx, ry: [(x - rx - x0) * SF, (y - ry - y0) * SF, (x + rx - x0) * SF, (y + ry - y0) * SF]; ink = tuple(c['ink']) + (255,)
        lash, up, lw, look, bk = tuple(c.get('lash', c['ink'])) + (255,), c.get('lash_height', 0), c['line'], self.look[i] * c.get('look', 1), self.blink[i]
        for spec in c['eyes']:
            if f and any(abs(f[k]) > .01 for k in ('lid', 'slant', 'low', 'wide', 'pupil', 'gx', 'gy', 'dart', 'tears')): self.eye(im, spec, f, bk, i); continue
            ex, ey, erx, ery, ix, iy, ir = spec
            d.ellipse(el(ix, iy, ir + 2.6, ir + 2.6), fill=(252, 252, 250, 255)); d.ellipse(el(ix + look, iy, ir, ir), fill=tuple(c['iris']) + (255,))
            if 'glint' in c: a, b, r = c['glint']; d.ellipse(el(ix + look + a, iy + b, r, r), fill=(255, 255, 255, 255))
            if bk > 0:                                           # 'rim': an outline drawn round the eye, covered by the closing lid
                m = Image.new('L', im.size); q = ImageDraw.Draw(m); r = c.get('rim', 0); q.ellipse(el(ex, ey - up / 2, erx + (1.5 if up else .5) + r, ery + .5 + up / 2 + r), fill=255); low = ey - ery + bk * 2 * ery
                if bk < 1: q.rectangle([0, (low - y0) * SF, rw, rh], fill=0)
                im.paste(self.lid + (255,), (0, 0), m); h = erx * math.sqrt(max(0, 1 - ((low - ey) / ery) ** 2))
                if bk == 1: d.arc(el(ex, ey - ery * .05, erx * .95, ery * .8), 15, 165, fill=lash, width=round(max(2.4, up * .8) * SF))
                else: d.line([((ex - h - x0) * SF, (low - y0) * SF), ((ex + h - x0) * SF, (low - y0) * SF)], fill=lash, width=round(max(2, up * .7) * SF))
        if f: self.drops(im, f, i, at)
        raised = 4 * self.beats[i] + 2.5 * self.calm[i]; dy = self.jaw * max(0, p[2] * c['mouth'][3] - 4) * self.js - (0 if self.brows else self.brow * raised)
        a = F.grid_sample(tens(im)[None], torch.stack(((self.gx - x0) * SF / (rw - 1) * 2 - 1, (self.gy - dy - y0) * SF / (rh - 1) * 2 - 1), -1)[None], align_corners=True, padding_mode='border')[0]
        def over(o, X, Y): h, w = o.shape[1:]; a[:, Y:Y + h, X:X + w] = o + a[:, Y:Y + h, X:X + w] * (1 - o[3:] / 255)
        if self.brows:
            e = c['eyes'][0][3] * SF; room = int(e * 1.1)
            for spr, bx, by, nose in self.brows[at][1]:
                h, w = spr.shape[1:]; top, left = max(0, by - room), max(0, bx - 40); yy, xx = torch.meshgrid(torch.arange(top, min(rh, by + h + room)).float(), torch.arange(left, min(rw, bx + w + 40)).float(), indexing='ij')
                xx = xx - f['squeeze'] * e * nose - bx; u = (xx / w * 2 - 1).clamp(-1, 1) * nose; yy = yy - by + (f['brow_in'] * (1 + u) / 2 + f['brow_out'] * (1 - u) / 2) * e + raised * SF
                over(F.grid_sample(spr[None], torch.stack((xx / (w - 1) * 2 - 1, yy / (h - 1) * 2 - 1), -1)[None], align_corners=True)[0] * self.brows[at][2][top:top + xx.shape[0], left:left + xx.shape[1]], left, top)
        lay = Image.new('RGBA', im.size); self.lips(lay, p, ink, SF); box = lay.getbbox()
        if box: over(tens(lay.crop(box)), *box[:2])
        return F.avg_pool2d(a[None], Q)[0]

    def lips(self, im, p, ink, SF):
        c = self.c; x0, y0 = c['roi'][:2]; mx, my, ws, hs = c['mouth']; sm, lw = c['smile'], c['line']; d = ImageDraw.Draw(im); w, u, l, tt, tb, tg, rd = p; w *= ws; u *= hs; l *= hs; f = self.f or {'curve': 1, 'width': 0, 'wobble': 0}; more = (f['curve'] - 1) * max(sm, 8 * hs); w *= 1 + f['width']
        wave = lambda x: f['wobble'] * 1.7 * hs * math.sin(x * .24 / ws + self.time * 17)
        at = lambda x, y: ((x - x0) * SF, (y - y0) * SF)
        if u + l < 2.2 * hs:
            w = max(w, 20 * ws); q = (sm + more) * (1 if p[0] > 40 else .7); pts = [at(mx + x, my - min(0, q) * .6 + q * (1 - (x / w) ** 2) + wave(x)) for x in np.linspace(-w, w, 48)]; d.line(pts, fill=ink, width=round(lw * SF), joint='curve')
            for a, b in (pts[0], pts[-1]): d.ellipse([a - lw * SF / 2, b - lw * SF / 2, a + lw * SF / 2, b + lw * SF / 2], fill=ink)
            return
        pw = .55 if rd > .5 else .75; th = np.linspace(0, math.pi, 48); bend = (1 - rd) * ((3.2 if sm < 5 else sm * .5) + more * .5)
        top = [(mx + w * math.cos(a), my - u * math.sin(a) ** pw * (.45 if rd < .5 else 1) - bend * math.cos(a) ** 2 + bend * .6 + wave(w * math.cos(a)) * .5) for a in th]
        bot = [(mx - w * math.cos(a), my + l * math.sin(a) ** pw - bend * math.cos(a) ** 2 + bend * .6 + wave(-w * math.cos(a))) for a in th]
        poly = [at(*v) for v in top + bot]; mask = Image.new('L', im.size); ImageDraw.Draw(mask).polygon(poly, fill=255); lay = Image.new('RGBA', im.size, (46, 12, 14, 255)); q = ImageDraw.Draw(lay)
        band = lambda e, h: q.polygon([at(*v) for v in e] + [at(x, y + h) for x, y in e[::-1]], fill=(250, 248, 240, 255))
        if tg > .8: q.ellipse([*at(mx - w * .62, my + l - tg * hs), *at(mx + w * .62, my + l + tg * hs * 1.3)], fill=(214, 104, 104, 255))
        if tt > .8: band(top, tt * hs)
        if tb > .8: band(bot, -tb * hs); q.line([at(mx - w * .9, my + .5), at(mx + w * .9, my + .5)], fill=(176, 160, 150, 255), width=SF)
        im.paste(lay, (0, 0), mask); d.line(poly + poly[:2], fill=ink, width=round(min(lw, 4) * .85 * SF), joint='curve')

    def draw_arm(self, im, arm, t, i):
        a = self.b['arms'][arm]; l1, l2 = a['bones']; sx, sy = a['shoulder']
        def joints(x, y, bend, near=None):                       # wrist position to the angles of the two bones
            dx, dy = x - sx, y - sy; dist = max(abs(l1 - l2) + 1, min(math.hypot(dx, dy), l1 + l2 - 1))
            p = math.atan2(dy, dx) + bend * math.acos(max(-1, min(1, (l1 * l1 + dist * dist - l2 * l2) / (2 * l1 * dist)))); k = dist / max(1e-6, math.hypot(dx, dy))
            q = math.atan2(sy + dy * k - sy - l1 * math.sin(p), sx + dx * k - sx - l1 * math.cos(p))
            return [v if n is None else v + 2 * math.pi * round((n - v) / (2 * math.pi)) for v, n in zip((p, q), near or (None, None))]
        rest = [*joints(*a['wrist'], a['bend']), 0]; p, q, ang = rest; sprite = a['sprite']
        for t0, name in self.moves:                             # the latest move on this arm wins; joints turn, so hands travel in arcs
            m = self.b['moves'].get(name)
            if not m or m['arm'] != arm: continue
            keys = [[0, *rest]]
            for k in m['keys']:
                u, v = joints(k[1], k[2], m.get('bend', a['bend']), keys[-1][1:3]); out = -1 if a['bend'] < 0 else 1
                if m.get('out') and (v - rest[1]) * out < -.6: v += 2 * math.pi * out      # swing out to the side, not across the body
                keys.append([k[0], u, v, k[3]])
            keys.append([keys[-1][0] + m.get('back', .5), *rest])
            if t0 <= t < t0 + keys[-1][0]:
                p, q, ang = track([[t0 + k[0], *k[1:]] for k in keys], t)
                if 'sprite' in m and keys[1][0] * .45 < t - t0 < keys[-1][0] - m.get('back', .5) * .5: sprite = m['sprite']
        ph = self.phase + (0 if arm == 'left' else 1.3); beat = self.beats[i] * a.get('beat', 1); side = 1 if a['bend'] > 0 else -1      # never quite still
        p += .018 * math.sin(t * 1.3 + ph) + side * .03 * beat; q += .03 * math.sin(t * 1.7 + ph) + side * .07 * beat; ang += 2 * math.sin(t * 1.1 + ph)
        ex, ey = sx + l1 * math.cos(p), sy + l1 * math.sin(p); x, y = ex + l2 * math.cos(q), ey + l2 * math.sin(q)
        cx, cy = 2 * ex - (sx + x) / 2, 2 * ey - (sy + y) / 2; cx, cy = ex + (cx - ex) * .75, ey + (cy - ey) * .75
        us = np.linspace(0, 1, 60); r0, r1, r2 = a['width']; pts = [((1 - u) ** 2 * sx + 2 * u * (1 - u) * cx + u * u * x, (1 - u) ** 2 * sy + 2 * u * (1 - u) * cy + u * u * y) for u in us]
        rr = [r0 + (r1 - r0) * u * 2 if u < .5 else r1 + (r2 - r1) * (u - .5) * 2 for u in us]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]; m = max(rr) + 12; bx0, by0, bx1, by1 = min(xs) - m, min(ys) - m, max(xs) + m, max(ys) + m; k = S * Q
        lay = Image.new('RGBA', (int((bx1 - bx0) * k), int((by1 - by0) * k))); d = ImageDraw.Draw(lay); ink, fill, w = self.colour(a['ink']), self.colour(a['colour']), a['line']
        dot = lambda j, r, col: d.ellipse([((pts[j][0] - bx0) - r) * k, ((pts[j][1] - by0) - r) * k, ((pts[j][0] - bx0) + r) * k, ((pts[j][1] - by0) + r) * k], fill=col)
        for j in range(60): dot(j, rr[j] + w, ink)
        cuff = a.get('cuff')
        for j in range(60): dot(j, rr[j], self.colour(cuff['colour']) if cuff and us[j] > 1 - cuff['size'] else fill)
        if cuff:                                                 # the sleeve's edge over the cuff
            j = int(60 * (1 - cuff['size'])); dot(j, rr[j] + .2, ink); dot(max(0, j - 1), rr[j] + .2, fill)
            for v in range(max(0, j - 14), max(0, j - 1)): dot(v, rr[v], fill)
        for j in range(int(a.get('open', 14))): dot(j, rr[j] + (w + 1.5 if j < a.get('open', 14) * .6 else 0), fill)     # no outline where the sleeve meets the body
        if 'front' in a: d.polygon([((u - bx0) * k, (v - by0) * k) for u, v in a['front']], fill=(0, 0, 0, 0))     # what the arm goes behind, such as a bag strap
        lay = lay.resize((lay.width // Q, lay.height // Q), Image.LANCZOS)
        spr = self.sprites[sprite]; turn = ang + (math.degrees(q) + 90 if sprite in HANDS or sprite.endswith('_l') else a.get('follow', 0) * math.degrees(q - rest[1]))
        spr = spr.rotate(-turn, Image.BICUBIC); hand = (round((x + PAD) * S - spr.width / 2), round(y * S - spr.height / 2)); sleeve = (round((bx0 + PAD) * S), round(by0 * S))
        for layer, pos in ((spr, hand), (lay, sleeve)) if a.get('hand_under') and sprite == a['sprite'] or sprite != a['sprite'] else ((lay, sleeve), (spr, hand)):
            x_, y_ = pos; crop = layer.crop((max(0, -x_), max(0, -y_), min(layer.width, im.width - x_), min(layer.height, im.height - y_)))
            if crop.width > 0 and crop.height > 0: im.alpha_composite(crop, (max(0, x_), max(0, y_)))
        if 'steam' in a and sprite == a['sprite']:
            q = math.radians(turn); gx, gy = a['steam']; self.steam(im, x + gx * math.cos(q) - gy * math.sin(q), y + gx * math.sin(q) + gy * math.cos(q), t)

    def steam(self, im, x, y, t):
        lay = Image.new('RGBA', (120 * S, 130 * S)); d = ImageDraw.Draw(lay)
        for n, off in enumerate((-20, 4, 26)):
            u = (t * .45 + n * .37) % 1; a = int(150 * math.sin(math.pi * u)); base = 118 - 62 * u
            d.line([((60 + off + 5 * math.sin(v / 7 + t * 2.4 + n)) * S, (base - v) * S) for v in range(0, 34, 2)], fill=(255, 255, 255, a), width=round(4.5 * S), joint='curve')
        lay = lay.filter(ImageFilter.GaussianBlur(1.4 * S)); px, py = round((x + PAD - 60) * S), round((y - 118) * S)
        if px >= 0 and py >= 0 and px + lay.width <= im.width: im.alpha_composite(lay, (px, py))

    def legs(self, im):
        """Side-view walking legs behind the skirt: a planted foot stays put while the body passes over it, then lifts and swings through."""
        w, (ph, amp, d, _) = self.b['walk'], self.walking; cx, hy = w['hip']; K = S * 2; x0, y0, x1, y1 = 0, int(hy) - 60, self.W, self.H; step, sole, A, B = w['step'], w['sole'], *w['bones']
        im = im.copy(); px = np.asarray(im).copy(); xs = np.arange(im.width) / S - PAD; hem = np.interp(xs, *zip(*w['hem'])); px[(np.arange(im.height)[:, None] / S) > hem[None]] = 0; top = Image.fromarray(px, 'RGBA')
        lay = Image.new('RGBA', ((x1 - x0) * K, (y1 - y0) * K)); q = ImageDraw.Draw(lay); at = lambda x, y: ((x - x0) * K, (y - y0) * K); ink = tuple(w['ink']) + (255,); ln = w.get('line', 5)
        def tube(pts, rad, fill):
            for grow, col in ((ln / 2, ink), (-ln / 2, fill)):
                for (x, y), r in zip(pts, rad): X, Y = at(x, y); z = (r + grow) * K; q.ellipse([X - z, Y - z, X + z, Y + z], fill=col)
        for far in (1, 0):
            p = (ph + .5 * far) % 1; skin = tuple(int(c * (.9 if far else 1)) for c in w['skin']) + (255,); shoe = tuple(w['shoe']) + (255,)
            if p < .5: f, up, tip = .5 - 2 * p, 0., -.32 * smooth_n(.1, 0, p) + .5 * smooth_n(.38, .5, p)          # heel lands, foot flat, heel peels up
            else: u = (p - .5) * 2; e = u * u * (3 - 2 * u); f, up, tip = e - .5, math.sin(math.pi * u) ** .8 * w.get('lift', 46), .5 * (1 - smooth_n(0, .45, u)) - .32 * smooth_n(.6, 1, u)
            tip *= amp; hx = cx + d * (4 - 8 * far); ax, ay = cx + d * f * step * amp - d * 8, sole - w['ankle'] - up * amp - 26 * max(0, tip) - 6 * max(0, -tip)
            dx, dy = ax - hx, ay - hy; D = min(math.hypot(dx, dy), (A + B) * .999); g = math.acos(max(-1, min(1, (A * A + D * D - B * B) / (2 * A * D)))); th = math.atan2(dy, dx) - d * g; kx, ky = hx + A * math.cos(th), hy + A * math.sin(th)
            n = 36; line = []
            for j in range(n + 1):                               # a soft knee: the bend is rounded off, like the drawn legs
                u = j / n; a = (hx + (kx - hx) * min(1, u * 2), hy + (ky - hy) * min(1, u * 2)) if u < .5 else (kx + (ax - kx) * (u * 2 - 1), ky + (ay - ky) * (u * 2 - 1))
                c = ((1 - u) ** 2 * hx + 2 * u * (1 - u) * kx + u * u * ax, (1 - u) ** 2 * hy + 2 * u * (1 - u) * ky + u * u * ay); line.append((a[0] * .55 + c[0] * .45, a[1] * .55 + c[1] * .45))
            r0, r1 = w['thick']; tube(line, [r0 + (r1 - r0) * (j / n) ** .8 for j in range(n + 1)], skin)
            rot = lambda x, y: at(ax + d * (x * math.cos(tip) - y * math.sin(tip)), ay + x * math.sin(tip) + y * math.cos(tip)); z = w.get('foot', 1); o = w['ankle']
            shape = [(-27 * z, 4), (-31 * z, o * .55), (-29 * z, o), (-8 * z, o), (4 * z, o - 5), (34 * z, o), (62 * z, o), (69 * z, o - 7), (62 * z, o - 17), (40 * z, o - 25), (22 * z, 9), (0, 15)]
            smoothed = []
            for j in range(len(shape)):
                (a, b), (m, e), (c, h) = shape[j - 1], shape[j], shape[(j + 1) % len(shape)]
                for u in (0, .25, .5, .75): smoothed.append(rot(*[(1 - u) ** 2 * (v0 + v1) / 2 + 2 * u * (1 - u) * v1 + u * u * (v1 + v2) / 2 for v0, v1, v2 in ((a, m, c), (b, e, h))]))
            q.polygon(smoothed, fill=shoe); q.line(smoothed + smoothed[:2], fill=ink, width=round(ln * K), joint='curve')
        out = Image.new('RGBA', im.size); out.paste(lay.resize(((x1 - x0) * S, (y1 - y0) * S), Image.LANCZOS), ((x0 + PAD) * S, y0 * S)); return Image.alpha_composite(out, top)

    def arms(self, i, X, Y):
        """Small arm movement, art pixels right and down: a new gesture arrives a little low and settles; frightened hands tremble. The head never takes part."""
        t = i / FPS; since = min([t - t0 for t0, n in self.moves if n in self.bodies and 0 <= t - t0 and t0 > 0], default=9.); land = 13 * math.exp(-since * 9) * math.cos(since * 15) if since < .6 else 0.; shake = self.f['shake'] if self.f else 0.
        if abs(land) < .05 and shake < .02: return None
        cx, neck, off = self.c['pivot'][0], self.c['pivot'][1], (X - self.c['pivot'][0]).abs(); wide = self.b.get('head_half', .36 * self.W); belly = 1 - smooth_t(.58 * self.H, .7 * self.H, Y)
        w = torch.maximum(smooth_t(wide, wide + 45, off), smooth_t(.05 * self.W, .28 * self.W, off) * smooth_t(neck + 15, neck + 110, Y)) * belly
        side = torch.where(X < cx, 1., -1.); return w * shake * 1.5 * math.sin(t * 61) * side, w * (land + shake * 1.8 * math.sin(t * 53 + 1))

    def solid(self, i, X, Y):
        """Where each point of the picture comes from. Above the neck and below it nothing changes shape; the neck and shoulders take up the difference."""
        lean, tilt, shift = self.held[i]; low = 0.
        if self.f: f, t = self.f, i / FPS; tilt += f['tilt'] + f['shake'] * .5 * math.sin(t * 43); shift += f['shake'] * 1.5 * math.sin(t * 57 + 1); low = f['drop'] + f['shake'] * 1.1 * math.sin(t * 49 + 2)
        tilt = math.radians(tilt); px, py = self.c['pivot']; foot = self.H - 40.
        drop = 1 - smooth_t(py, py + .42 * self.H, Y)            # shoulders give a little with the head, over a long stretch so nothing pinches
        turn = 1 - smooth_t(py - 20, py + .3 * self.H, Y); above = 25 * F.softplus((py - Y) / 25)      # height above the neck, with a soft corner at the neck
        breath = 1.4 * math.sin(i / FPS * 1.9 + self.phase) * ((foot - Y) / foot).clamp(0, 1)
        a = self.arms(i, X, Y); dx, dy = a if a else (0., 0.)
        return X - above * tilt - turn * shift - (foot - Y).clamp(min=0) * lean - dx, Y - dy - drop * ((X - px) * tilt + 4 * self.beats[i] + low) + breath

    def frame(self, i, X, Y):
        """The character at time i, looked up at art positions X, Y (tensors). Returns colour with transparency."""
        c, t = self.c, i / FPS; now, _, _ = self.pose(i); x0, y0 = c['roi'][:2]; f = self.draw_face(i); under = self.b.get('under', [])
        if self.walking or not self.bodies:                      # legs and jointed arms are drawn on the picture itself
            im = (self.bodies[now][0] if self.bodies else self.body).copy()
            if self.walking and self.bodies: im = Image.blend(im.convert('RGBa'), self.legs(im).convert('RGBa'), self.walking[3]).convert('RGBA')
            face = Image.fromarray(f.permute(1, 2, 0).round().clamp(0, 255).byte().contiguous().cpu().numpy(), 'RGBa').convert('RGBA'); im.paste(face, ((x0 + PAD) * S, y0 * S))
            if not self.bodies:
                for n in self.b['arms']:
                    if n not in under: self.draw_arm(im, n, t, i)
            im = tens(im)
        else:
            if now not in self.flat: self.flat[now] = tens(self.bodies[now][0]).round().byte()
            im = self.flat[now].float(); X0, Y0 = (x0 + PAD) * S, y0 * S; im[:, Y0:Y0 + f.shape[1], X0:X0 + f.shape[2]] = f
        if self.held is not None:
            a = im; h, w = a.shape[1:]; sx, sy = self.solid(i, X, Y)
            return F.grid_sample(a[None], torch.stack(((sx + PAD) * S / (w - 1) * 2 - 1, sy * S / (h - 1) * 2 - 1), -1)[None], align_corners=True)[0]
        env, beat, ph = self.calm[i], self.beats[i], self.phase
        rot = (1.5 * math.sin(t * 1.5 + ph) + .8 * math.sin(t * 3.7 + 1)) * (.35 + .8 * env) * math.pi / 180; nod = 4.5 * beat + 1.5 * env; turn = 5 * math.sin(t * .95 + .5 + ph) * (.5 + .6 * env) + self.look[i] * .9
        hw = 1 - smooth_t(*(self.b['settle'] if self.bodies else c['fade']), Y)
        if 'neck' in c and not self.bodies: q, na, nb, ny = c['neck']; hw = hw * (1 - smooth(na, nb, (X - q).abs()) * smooth(ny - 8, ny + 8, Y))
        RX, RY = X - c['pivot'][0], Y - c['pivot'][1]
        cx, a0, a1, b0, b1, b2, b3, far = self.b['turn']; T = float(self.turned[i])      # a turned head: the whole face moves as one piece, unstretched; only the hair, ears and neck around it give
        face = (1 - smooth_t(a0, a1, (X - cx).abs())) * smooth_t(b0, b1, Y) * (1 - smooth_t(b2, b3, Y))
        foot = self.H - 40.; up = ((foot - Y) / foot).clamp(0, 1); hip = torch.exp(-((Y - self.b.get('hip', .66) * self.H) / (.2 * self.H)) ** 2)   # feet stay planted; weight moves over them
        sway = 11 * math.sin(t * .8 + ph) + 4 * math.sin(t * 1.9 + ph * 2); lean = 10 * math.sin(t * .55 + ph * 1.3) * (.4 + env); br = 2.2 * math.sin(t * 1.9 + ph); chest = up ** .8
        sx = X - hw * (-RY * rot) - face * (turn * .6 + T * far) - hw * turn * .35 - lean * up ** 1.5 - sway * hip * .55; sy = Y - hw * (RX * rot + nod) - chest * (br + 1.2 * beat) - 2 * hip * math.sin(t * 1.6 + ph)
        a = im; h, w = a.shape[1:]
        return F.grid_sample(a[None], torch.stack(((sx + PAD) * S / (w - 1) * 2 - 1, sy * S / (h - 1) * 2 - 1), -1)[None], align_corners=True)[0]


# -------------------------------------------------------------------------------------------------- the scene
def timeline(scene, folder, tmp, speech):
    """One soundtrack, and for each character the words and moves with their times."""
    rate = 24000; track_, said, moves, spans, t = [], {}, {}, [], scene.get('lead', .5); track_.append(np.zeros(int(t * rate), 'float32'))
    for n, line in enumerate(scene['lines']):
        who = line['who']; text = line.get('text', ''); plain = re.sub(r'\[[^\]]*\]', ' ', text); marks, count = [], 0
        for tok in re.findall(r'\[[^\]]*\]|[^\s\[\]]+', text):
            if tok[0] == '[': marks.append((count, tok[1:-1].strip()))
            elif re.search(r'\w', tok): count += 1
        t += line.get('gap', .35) if n else 0; track_.append(np.zeros(max(0, int(t * rate) - sum(map(len, track_))), 'float32'))
        if 'wav' in line:
            wav = tmp / f'line{n}.wav'; subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str((folder / line['wav']).resolve()), '-ac', '1', '-ar', '16000', str(wav)], check=True)
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str((folder / line['wav']).resolve()), '-ac', '1', '-ar', str(rate), str(tmp / f'full{n}.wav')], check=True)
            subprocess.run([str(speech / 'venv/Scripts/python.exe'), str(tmp / 'timer.py'), str(wav), ' '.join(plain.split()), str(tmp / 'w.json'), str(speech / 'models/whisper')], check=True)
            got = json.loads((tmp / 'w.json').read_text(encoding='utf8')); words = got['words']; a, _ = sf.read(tmp / f'full{n}.wav', dtype='float32'); track_.append(a); length = len(a) / rate
        else: words, length = [], line.get('hold', 1.); track_.append(np.zeros(int(length * rate), 'float32'))
        for k, name in marks:                                    # by position in the line, so one misheard word does not matter
            j = round(k * len(words) / max(1, count)); at = words[j]['start'] if j < len(words) else (words[-1]['end'] if words else 0); moves.setdefault(who, []).append([t + max(0, at - .15), name])
        said.setdefault(who, []).extend({**w, 'start': w['start'] + t, 'end': w['end'] + t} for w in words); spans.append([who, t, t + length]); t += length
    t += scene.get('tail', .8); a = np.concatenate(track_); a = np.concatenate([a, np.zeros(max(0, int(t * rate) - len(a)), 'float32')]); sf.write(tmp / 'scene.wav', a, rate)
    return {'len': t, 'said': said, 'moves': moves, 'spans': spans}


def relax(tl, who, start):
    """When someone goes back to their opening pose after a line: at a different moment each time, not as the next person starts. A gesture
    is held if they speak again soon."""
    mine, out = [(p, q) for w, p, q in tl['spans'] if w == who], []; own = [t for t, n in tl['moves'].get(who, []) if not feelings.mark(n)]
    for k, (p, q) in enumerate(mine):
        if q >= tl['spans'][-1][2]: break                        # the last line's gesture stays to the end
        t = q + random.Random(round(q * 100) + k).uniform(.8, 2.); nxt = mine[k + 1][0] if k + 1 < len(mine) else 1e9
        if t > nxt - .4: t = nxt + 1.6                            # held into their next line, and past it if that brings its own gesture
        if not any(q < x < t + 1.5 for x in own): out.append([t, start])
    return out


def loudness(wav, N, spans, who):
    snd, r = sf.read(wav); n = r // FPS; v = np.array([np.sqrt((snd[i * n:(i + 1) * n] ** 2).mean()) if (i + 1) * n <= len(snd) else 0 for i in range(N)])
    v = np.clip(v / max(1e-6, np.percentile(v[v > 1e-4] if (v > 1e-4).any() else v, 95)), 0, 1)
    v = v * np.array([any(w == who and a <= i / FPS <= b for w, a, b in spans) for i in range(N)]); return v, np.convolve(v, np.hanning(13) / np.hanning(13).sum(), 'same')[:N]


def strides(s, act, t):
    """Where someone on a path is in their walk: how far through the two steps, how fast, and which way."""
    act.walking = None; w = act.b.get('walk')
    if not w or len(s['path'][0]) < 3: return
    pos = lambda v: np.asarray(track(s['path'], v), float); speed = float(np.hypot(*(pos(t + .05) - pos(t - .05)))) / .1; m = act.H / s.get('tall', 1.8)      # art pixels in a metre
    if speed < .1: s['step'] = 0; return
    ts = np.linspace(t, s['path'][-1][0], 60);                   # counted back from the end, so the last step lands in the standing pose
    gone = float(np.hypot(*np.diff([pos(v) for v in ts], axis=0).T).sum()) * m; ph = -gone / (2 * w['step']) % 1
    act.walking = ph, max(w.get('rest', .55), min(1., (speed - .1) / .45)), 1 if pos(t + .05)[0] > pos(t - .05)[0] else -1, 1.; s['step'] = 0; s['lift'] = w.get('bob', 9) * act.walking[1] * (.5 - .5 * math.cos(4 * math.pi * ph))


def facing(s, scene, tl, N, side):
    """How far this head is turned, -1 left to 1 right: listeners face the speaker; a speaker starts on the other person and opens out to us for the end of the line."""
    want = np.zeros(N); mine = [(p, q) for w, p, q in tl['spans'] if w == s['name']]; amount = s.get('turn', 1)
    for i in range(N):
        t = i / FPS; now = next((w for w, p, q in tl['spans'] if p - .25 <= t <= q + .3), None); own = next(((p, q) for p, q in mine if p <= t <= q + .3), None)
        other = next((o for o in scene['actors'] if o['name'] == now and o is not s), None) or next(o for o in scene['actors'] if o is not s)
        want[i] = (1 if side(other) > side(s) else -1) * (1 if not own or t < own[0] + .62 * (own[1] - own[0]) else .15)
        if 'path' in s and abs(d := track(s['path'], t + .1)[0] - track(s['path'], t - .1)[0]) > .02: want[i] = 1 if d > 0 else -1
    w = np.hanning(17); return np.convolve(np.pad(want, 8, mode='edge'), w / w.sum(), 'valid')[:N] * amount      # about half a second to turn


def render(scene, tl, a):
    import stage_sets as sets
    torch.set_num_threads(2); side = lambda o: o['path'][-1][1] if 'path' in o else o['spot'][0] if 'spot' in o else o['x']; N = int(tl['len'] * FPS); rig = lambda f: json.loads((HERE / 'cast/family' / f).read_text(encoding='utf8')); rigs, bodies = rig('talk_rig.json'), rig('body_rig.json'); actors = []
    for k, (r, _) in cutouts.drawn(HERE, waiting=True).items(): rigs[k], bodies[k] = r['talk'], r['body']
    for n, s in enumerate(scene['actors']):
        loud, env = loudness(a.work / 'scene.wav', N, tl['spans'], s['name']); looks = None
        if len(scene['actors']) > 1:                             # look at whoever is talking; the speaker looks at the others, and sometimes out
            looks = np.zeros(N)
            for i in range(N):
                now = next((w for w, p, q in tl['spans'] if p - .25 <= i / FPS <= q), None); other = next((o for o in scene['actors'] if o['name'] == now), None) if now and now != s['name'] else next(o for o in scene['actors'] if o is not s)
                if now and now != s['name'] or (i // 45) % 3 != 1: looks[i] = 6 * (1 if side(other) > side(s) else -1)
        nods = [q - .5 for w, p, q in tl['spans'] if w != s['name']]
        actors.append(Actor(s, rigs, bodies, a.cast, N, tl['said'].get(s['name'], []), env, loud, sorted(tl['moves'].get(s['name'], []) + ([[-9, s['start']]] + relax(tl, s['name'], s['start']) if 'start' in s else [])), looks, n * 3 + 5))
        if len(scene['actors']) > 1: actors[-1].turned = facing(s, scene, tl, N, side)
        for q in nods:                                           # listeners nod as a line lands
            for i in range(N): actors[-1].beats[i] = max(actors[-1].beats[i], .6 * math.exp(-((i / FPS - q) / .26) ** 2))
    if scene.get('motion') == 'solid':
        for act in actors:
            if act.bodies: act.hold(tl['spans'])
    for s in scene['actors']: s.setdefault('x', 0)
    stage = sets.load(scene, HERE, tl['len']); cam = scene.get('camera', [[0, 0, 0, 0]]); oy, ox = torch.meshgrid(torch.arange(OH).float(), torch.arange(OW).float(), indexing='ij'); eye = scene.get('eye', 800)

    def look(depth, t):
        """Where each screen pixel was in the starting view, for something at this depth (characters: 1)."""
        push, pan, tilt = track(cam, t); r = depth / (depth - push); return (ox - OW / 2) / r + OW / 2 + pan / depth, (oy - eye) / r + eye + tilt / depth

    def picture(i):
        t = i / FPS; out = torch.zeros(3, OH, OW)
        for s in scene['actors']:                                # walking on or off: a cut-out walk, rocking from foot to foot
            if 'path' in s:
                at, near = track(s['path'], t), track(s['path'], t - .05); go = min(1, float(np.abs(track(s['path'], t + .05) - near).sum()) * s.get('stride', 9 if len(at) > 1 else .02)); s['step'] = go * math.sin(t * 9); strides(s, next(a for a in actors if a.spec is s), t)
                if len(at) > 1: s['spot'] = at
                else: s['x'] = at[0]
        for s, act in zip(scene['actors'], actors):              # on a Blender set, the camera record says where each character stands
            if 'spot' in s: s['x'], s['foot'], k, s['depth'] = stage.spot(*s['spot'], i); s['size'] = k * s.get('tall', 1.8) / act.H
        layers = [(l['depth'], n, l, None) for n, l in enumerate(stage.layers)] + [(s.get('depth', 1.), 1000 + n, None, act) for n, (s, act) in enumerate(zip(scene['actors'], actors))]
        for depth, _, l, act in sorted(layers, key=lambda v: (-v[0], v[1])):
            X, Y = look(depth, t) if not hasattr(stage, 'spot') else (ox, oy)                                # only the part of the screen this layer can touch
            if l: x0, y0, x1, y1 = l.get('box', (-1e9, -1e9, 1e9, 1e9))
            else: s = act.spec; k = s['size']; x0, x1, y0, y1 = s['x'] - (act.W / 2 + PAD) * k, s['x'] + (act.W / 2 + PAD) * k, s['foot'] - (act.H + 20) * k, s['foot'] + 60 * k
            cols, rows = torch.where((X[0] >= x0) & (X[0] <= x1))[0], torch.where((Y[:, 0] >= y0) & (Y[:, 0] <= y1))[0]
            if not len(cols) or not len(rows): continue
            view = slice(int(rows[0]), int(rows[-1]) + 1), slice(int(cols[0]), int(cols[-1]) + 1); X, Y, full, out = X[view], Y[view], out, out[(slice(None), *view)]
            if l: rgba = stage.sample(l, X, Y, t, i)
            else:
                q = s.get('step', 0); bob = 7 * q * q + (s.get('lift', 0) if act.walking else 0); u, v = (X - s['x']) / k, (Y - s['foot']) / k + bob; px, py = u * math.cos(.03 * q) + v * math.sin(.03 * q) + act.W / 2, v * math.cos(.03 * q) - u * math.sin(.03 * q) + act.H - 14; sh = torch.exp(-(((X - s['x']) / (act.W * k * .46)) ** 2 + ((Y - s['foot']) / (26 * k)) ** 2) ** 1.5) * .34; out = out * (1 - sh)
                rgba = act.frame(i, px, py); tint = torch.tensor(stage.tint(t)).view(3, 1, 1); rgba = torch.cat((rgba[:3] * tint, rgba[3:]))
            full[(slice(None), *view)] = rgba[:3] + out * (1 - rgba[3:] / 255); out = full
        return out.clamp(0, 255).byte().permute(1, 2, 0).contiguous().cpu().numpy()

    if a.still is not None: return [Image.fromarray(picture(min(N - 1, int(s * FPS)))).save(a.out.with_name(f'{a.out.stem}_{s:g}.png')) for s in a.still]
    A, B = int(a.start * FPS), min(N, int(a.to * FPS)) if a.to else N; A, B = A + (B - A) * a.part // a.parts, A + (B - A) * (a.part + 1) // a.parts
    ff = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{OW}x{OH}', '-r', str(FPS), '-i', '-', '-c:v', 'libx264', '-threads', '3', '-crf', '17', '-pix_fmt', 'yuv420p', str(a.out)], stdin=subprocess.PIPE)
    for i in range(A, B): ff.stdin.write(picture(i).tobytes())
    ff.stdin.close(); sys.exit(ff.wait())


def main():
    p = argparse.ArgumentParser(); p.add_argument('scene', type=Path); p.add_argument('out', type=Path); p.add_argument('--parts', type=int, default=6); p.add_argument('--part', type=int); p.add_argument('--work', type=Path)
    p.add_argument('--from', dest='start', type=float, default=0); p.add_argument('--to', type=float, default=0); p.add_argument('--still', type=float, nargs='*')
    p.add_argument('--cast', type=Path, default=HERE / 'cast/family'); p.add_argument('--speech', type=Path, default=HERE.parent / 'selftape'); p.add_argument('--device', choices=['auto', 'cpu', 'cuda'], default=os.environ.get('VP_STAGE_DEVICE', 'auto')); a = p.parse_args(); a.out = a.out.resolve()
    scene = json.loads(a.scene.read_text(encoding='utf8'))
    if a.part is not None: use('cpu' if a.device == 'auto' else a.device); return render(scene, json.loads((a.work / 'timeline.json').read_text(encoding='utf8')), a)
    t = time.time(); a.work = a.work or Path(tempfile.mkdtemp(prefix='stage-')); a.work.mkdir(exist_ok=True); (a.work / 'timer.py').write_text(TIMER, encoding='utf8')
    if not (a.work / 'timeline.json').is_file(): (a.work / 'timeline.json').write_text(json.dumps(timeline(scene, a.scene.resolve().parent, a.work, a.speech), ensure_ascii=False), encoding='utf8')
    tl = json.loads((a.work / 'timeline.json').read_text(encoding='utf8')); print('length %.1f s;' % tl['len'], 'moves:', {k: [(round(x, 1), n) for x, n in v] for k, v in tl['moves'].items()})
    turn = card.Turn(card.queue(HERE)); mine = a.device != 'cpu' and turn.__enter__()      # voices and renders wait while this has the card; if they have it, the processor draws
    room = 0 if not mine else card_room(a.parts) if a.device == 'auto' else a.parts; a.parts = room or a.parts; device = 'cuda' if room else 'cpu'
    if not room: turn.release()
    if a.still is not None: a.part = 0; use(device); return render(scene, tl, a)
    print('drawing on the', 'graphics card' if room else 'processor', 'in', a.parts, 'parts', flush=True)
    same = ['--cast', str(a.cast), '--speech', str(a.speech), '--work', str(a.work), '--parts', str(a.parts), '--from', str(a.start), '--to', str(a.to)]
    begin = lambda k, on: subprocess.Popen([sys.executable, __file__, str(a.scene), str(a.work / f'{k}.mp4'), '--part', str(k), '--device', on, *same], stderr=subprocess.PIPE if on != 'cpu' else None)
    ps = [begin(k, device) for k in range(a.parts)]; said = [x.communicate()[1] for x in ps]; turn.release(); bad = [k for k, x in enumerate(ps) if x.returncode]
    if bad and room and a.device == 'auto':                      # the card filled up or stopped: those parts again on the processor, one after another
        print('the graphics card could not finish', len(bad), 'of', a.parts, 'parts; using the processor:', said[bad[0]].decode('utf8', 'replace').strip()[-300:], flush=True); bad = [k for k in bad if begin(k, 'cpu').wait()]
    if bad: sys.exit('A part failed; see above' + ''.join((said[k] or b'').decode('utf8', 'replace')[-800:] for k in bad))
    (a.work / 'list.txt').write_text(''.join(f"file '{k}.mp4'\n" for k in range(a.parts)))
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', str(a.work / 'list.txt'), '-ss', str(a.start), '-i', str(a.work / 'scene.wav'), '-c:v', 'copy', '-c:a', 'aac', '-b:a', '160k', '-shortest', '-movflags', '+faststart', str(a.out)], check=True)
    print('done in', round(time.time() - t), 's')


if __name__ == '__main__': main()
