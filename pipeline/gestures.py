"""Draws a character's gestures from character_profile.json: a new body from their own art, with the original head put back.

    python gestures.py draw NAME GESTURE:SEED [...]   --look "the woman with ..." --head HEAD.json --tries DIR --engine URL
    python gestures.py cut  NAME GESTURE:SEED [...]   --head HEAD.json --tries DIR --family DIR      (writes FAMILY/poses/NAME_GESTURE.png)

NAME needs poses/NAME_idle.png already (or "from": another pose with free hands, in HEAD.json): every gesture starts from it, and the legs and feet always come from it, so nothing below
the waist moves between gestures. HEAD.json: {"NAME": {"look": "...", "head": [[x, y], ...], "face": [[x, y], ...], "legs": 0.7,
"cloth": 300, "step": 10, "legs_x": [160, 500], "pale": true}} (the last four only where needed) in cutout
pixels. "head" is kept whole; for gestures where hands touch the head only "face" is kept. Needs FLUX.2 klein and birefnet in ComfyUI.
"""
import argparse, io, json, sys, time, urllib.error, urllib.request, uuid
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE, PAD, W, H = Path(__file__).resolve().parent, 230, 1152, 1280
PROFILE = json.loads((HERE / 'character_profile.json').read_text('utf8'))


def call(url, data=None, kind='application/json'):
    return urllib.request.urlopen(urllib.request.Request(url, data, {'Content-Type': kind} if data else {}), timeout=120).read()


def send(url, name, im):
    b = io.BytesIO(); im.save(b, 'PNG'); mark = uuid.uuid4().hex
    body = f'--{mark}\r\nContent-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n--{mark}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\nContent-Type: image/png\r\n\r\n'.encode() + b.getvalue() + f'\r\n--{mark}--\r\n'.encode()
    call(url + '/upload/image', body, 'multipart/form-data; boundary=' + mark)


def shape(points, size, dx=0, dy=0):
    m = Image.new('L', size); ImageDraw.Draw(m).polygon([(x + dx, y + dy) for x, y in points], fill=255); return m


def kept(who, g):
    """The part of the head that stays: HEAD.json may have its own outline for one gesture, named after it."""
    return who.get(g) or who['face' if PROFILE['gestures'][g].get('head') == 'face' else 'head']


def start(a, who):
    im = Image.open(a.family / 'poses' / f"{a.name}_{who.get('from', 'idle')}.png").convert('RGBA'); return im.crop((PAD, 0, im.width - PAD, im.height)), im


def draw(a, who, jobs):
    art, _ = start(a, who); ox, oy = (W - art.width) // 2, 40; paper = Image.new('RGBA', (W, H), (255, 255, 255, 255)); paper.alpha_composite(art, (ox, oy)); send(a.engine, f'g_{a.name}.png', paper.convert('RGB')); ids, sent = [], set()
    for g, seed in jobs:
        spec = PROFILE['gestures'][g]; keep = kept(who, g); mask = Image.eval(shape(keep, (W, H), ox, oy), lambda v: 255 - v)
        if g not in sent: send(a.engine, f'g_{a.name}_{g}_mask.png', mask.convert('RGB')); sent.add(g)      # once: sending it again while the engine reads it spoils a drawing
        n = lambda t, **i: {'class_type': t, 'inputs': i}
        graph = {'1': n('UNETLoader', unet_name='flux-2-klein-4b.safetensors', weight_dtype='default'), '2': n('CLIPLoader', clip_name='qwen_3_4b.safetensors', type='flux2'), '3': n('VAELoader', vae_name='flux2-klein-vae.safetensors'),
                 '4': n('LoadImage', image=f'g_{a.name}.png'), '5': n('VAEEncode', pixels=['4', 0], vae=['3', 0]), '6': n('CLIPTextEncode', clip=['2', 0], text=f"Redraw {who['look']} in a new pose: {spec['say']} {PROFILE['style']}"),
                 '7': n('ReferenceLatent', conditioning=['6', 0], latent=['5', 0]), '8': n('LoadImageMask', image=f'g_{a.name}_{g}_mask.png', channel='red'), '9': n('SetLatentNoiseMask', samples=['5', 0], mask=['8', 0]),
                 '10': n('RandomNoise', noise_seed=seed), '11': n('BasicGuider', model=['1', 0], conditioning=['7', 0]), '12': n('KSamplerSelect', sampler_name='euler'), '13': n('Flux2Scheduler', steps=6, width=W, height=H),
                 '14': n('SamplerCustomAdvanced', noise=['10', 0], guider=['11', 0], sampler=['12', 0], sigmas=['13', 0], latent_image=['9', 0]), '15': n('VAEDecode', samples=['14', 0], vae=['3', 0]),
                 '16': n('LoadBackgroundRemovalModel', bg_removal_name='birefnet.safetensors'), '17': n('RemoveBackground', bg_removal_model=['16', 0], image=['15', 0]), '18': n('MaskToImage', mask=['17', 0]),
                 '19': n('SaveImage', images=['15', 0], filename_prefix='g/p'), '20': n('SaveImage', images=['18', 0], filename_prefix='g/m')}
        try: ids.append((g, seed, json.loads(call(a.engine + '/prompt', json.dumps({'prompt': graph}).encode()))['prompt_id']))
        except urllib.error.HTTPError as e: sys.exit(e.read().decode()[:1500])
    for g, seed, pid in ids:
        t = time.time()
        while True:
            h = json.loads(call(a.engine + '/history/' + pid)).get(pid)
            if h and h['status'].get('status_str') == 'error': sys.exit(str([m[1].get('exception_message') for m in h['status']['messages'] if m[0] == 'execution_error'])[:1500])
            if h and h['status'].get('completed'): break
            if time.time() - t > 600: sys.exit('the drawing engine stopped answering')
            time.sleep(1)
        for k, s in (('19', ''), ('20', '_m')): f = h['outputs'][k]['images'][0]; (a.tries / f'{a.name}_{g}_{seed}{s}.png').write_bytes(call(f"{a.engine}/view?filename={f['filename']}&subfolder={f['subfolder']}&type=output"))
        print(a.name, g, seed, flush=True)


def edges(rgb, al, y, c):
    """Across one row: the coat's outer edges and the edges of the dress in the middle."""
    on = np.where(al[y] > .5)[0]; cloth = np.median(rgb[y, c - 15:c + 15], 0); same = np.abs(rgb[y] - cloth).max(-1) < 30; l = r = c
    while l > on[0] and same[l - 1]: l -= 1
    while r < on[-1] and same[r + 1]: r += 1
    return [float(on[0]), float(l), float(r), float(on[-1])]


def pale(im, al, o):
    """White or cream clothes drift most between drawings: brings theirs back to the reference's shade."""
    light = lambda rgb, a: np.median(rgb[(rgb.min(-1) > 215) & (a > .9)], 0); mine, theirs = light(im, al[..., 0]), light(o[..., :3], o[..., 3] / 255)
    near = np.clip(1.6 - np.abs(im - mine).max(-1) / 25, 0, 1); return (im + near[..., None] * (theirs - mine)).clip(0, 255)


def join(im, al, o, y, c, step, rise=150):
    """Makes the new body meet the idle legs at row y: the same cloth colour, and the outlines eased across over the rows above.
    c: a column in the middle of the cloth there. step: rows above the join that the idle drawing may have wrong."""
    a = al[..., 0]; mine, theirs = (np.median(x[y + 4:y + 40, c - 20:c + 20, :3].reshape(-1, 3), 0) for x in (im, o))
    near = np.clip(1 - np.abs(im - mine).max(-1) / 45, 0, 1); im = (im + np.minimum(near * 2.2, 1)[..., None] * (theirs - mine)).clip(0, 255)
    up = y - step; new, old = edges(im, a, up, c), edges(o[..., :3], o[..., 3] / 255, y + 1, c)      # from just above the join: an idle drawing can have a small step there, and the new one copies it; print('   edges moved', [round(q - p) for p, q in zip(new, old)])
    if max(abs(q - p) for p, q in zip(new, old)) > 30: print('   too far apart to ease: look at the join'); return im, al
    x, both = np.arange(im.shape[1], dtype=float), np.dstack((im * al, al)); out = both.copy()
    for row in range(y - rise, y + 6):
        k = min(1, max(0, (row - y + rise) / (rise - step))); k = k * k * (3 - 2 * k); to = [p + (q - p) * k for p, q in zip(new, old)]
        src = np.interp(x, [to[0] - 60, *to, to[3] + 60], [new[0] - 60, *new, new[3] + 60]); src = np.where((x < to[0] - 60) | (x > to[3] + 60), x, src)
        for n in range(4): out[row, :, n] = np.interp(src, x, both[min(row, up), :, n])
    return np.where(out[..., 3:] > .02, out[..., :3] / np.maximum(out[..., 3:], .02), 0).clip(0, 255), out[..., 3:]


def hands(im, o, spec):
    """Whole hands lying over the original face. spec: {"around": [[[x, y], ...] per hand, drawn loosely round it], "lines": [[[x, y], ...]],
    "solid": [[[x, y], ...]]}.
    Each hand is found by its own outline, so its edge is as crisp as the drawing; "lines" closes an outline the drawing left open;
    "solid" marks the inside of a hand where the old face would show through."""
    pic = Image.fromarray(im.round().astype('uint8')); big = Image.new('L', (pic.width * 4, pic.height * 4)); d = ImageDraw.Draw(big); r = spec.get('wide', 5) * 2
    for ln in spec.get('lines', []):
        q = [((x + PAD) * 4, y * 4) for x, y in ln]; d.line(q, fill=255, width=r * 2, joint='curve'); [d.ellipse([x - r, y - r, x + r, y + r], fill=255) for x, y in q]
    pic.paste(tuple(spec.get('ink', (90, 38, 22))), (0, 0), big.resize(pic.size, Image.LANCZOS))
    new = np.asarray(pic).astype(float); differs = Image.fromarray(((np.abs(new - o[..., :3]).max(-1) > 26) * 255).astype('uint8')).filter(ImageFilter.MaxFilter(3)); m = Image.new('L', pic.size)
    for around in spec['around']:
        one = Image.composite(differs, Image.new('L', pic.size), shape(around, pic.size, PAD)); ImageDraw.floodfill(one, (0, 0), 128); m = Image.composite(Image.new('L', pic.size, 255), m, one.point(lambda v: 0 if v == 128 else 255).filter(ImageFilter.MinFilter(3)))
    for inside in spec.get('solid', []): m = Image.composite(Image.new('L', pic.size, 255), m, shape(inside, pic.size, PAD))
    return new, np.asarray(m.filter(ImageFilter.GaussianBlur(.7))).astype(float) / 255


def cut(a, who, jobs):
    art, idle = start(a, who); ox, oy = (W - art.width) // 2, 40; box = (ox - PAD, oy, ox + art.width + PAD, oy + art.height); o = np.asarray(idle).astype(float); yl = int(who.get('legs', .7) * idle.height); lo, hi = who.get('legs_x', [-PAD, art.width + PAD]); o[yl:, :lo + PAD] = 0; o[yl:, hi + PAD:] = 0      # not the idle hands beside a skirt
    for g, seed in jobs:
        im = np.asarray(Image.open(a.tries / f'{a.name}_{g}_{seed}.png').convert('RGB').crop(box)).astype(float); al = np.asarray(Image.open(a.tries / f'{a.name}_{g}_{seed}_m.png').convert('L').crop(box)).astype(float) / 255
        al = np.clip((al - .25) / .6, 0, 1)[..., None]; im = np.where(al > .02, (im - (1 - al) * 254) / np.maximum(al, .02), 0).clip(0, 255)      # take the white paper out of soft edges
        white = lambda x: (x.min(-1) > 246) & (x.max(-1) - x.min(-1) < 5)
        paper = white(im) if g in who.get('paper', []) else None                         # before pale() tints it like the clothes; for drawings where only the paper is this white
        if who.get('pale'): im = pale(im, al, o)
        im, al = join(im, al, o, int(who.get('legs', .7) * idle.height), who.get('cloth', art.width // 2) + PAD, who.get('step', 10))
        over = who.get('hands', {}).get(g); keep = who['face'] if over else kept(who, g); m = np.asarray(shape(keep, idle.size, PAD).filter(ImageFilter.MinFilter(9)).filter(ImageFilter.GaussianBlur(3))).astype(float) / 255
        if over: im, top = hands(im, o, over); m = m * (1 - top); al = np.maximum(al, top[..., None] * (al > .5))
        low = Image.new('L', idle.size); ImageDraw.Draw(low).rectangle([max(0, lo + PAD), yl, min(idle.width, hi + PAD), idle.height], fill=255); m = np.maximum(m, np.asarray(low.filter(ImageFilter.GaussianBlur(1))).astype(float) / 255)[..., None]
        gap = Image.fromarray(((white(im) if paper is None else paper) & (al[..., 0] > .5) & (m[..., 0] < .5)).astype('uint8') * 255).filter(ImageFilter.MedianFilter(5)); gap = np.asarray(gap.filter(ImageFilter.MaxFilter(5))).astype(float) / 255
        gap[int(.45 * idle.height) if who.get('gaps', True) and PROFILE['gestures'][g].get('head') == 'face' else 0:] = 0; al = al * (1 - np.asarray(Image.fromarray((gap * 255).astype('uint8')).filter(ImageFilter.GaussianBlur(.8))).astype(float)[..., None] / 255)      # paper showing between an arm and the head
        A = al * 255 * (1 - m) + o[..., 3:] * m; C = (im * al * 255 * (1 - m) + o[..., :3] * o[..., 3:] * m) / np.maximum(A, 1); out = a.out / f'{a.name}_{g}.png'
        Image.fromarray(np.dstack((C, A)).round().clip(0, 255).astype('uint8'), 'RGBA').save(out if len({x for x, _ in jobs}) == len(jobs) else a.out / f'{a.name}_{g}_{seed}.png')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); p.add_argument('do', choices=['draw', 'cut']); p.add_argument('name'); p.add_argument('jobs', nargs='+')
    p.add_argument('--head', type=Path, required=True); p.add_argument('--tries', type=Path, required=True); p.add_argument('--family', type=Path, default=HERE / 'cast/family'); p.add_argument('--out', type=Path); p.add_argument('--engine', default='http://127.0.0.1:8188')
    a = p.parse_args(); a.out = a.out or a.family / 'poses'; who = json.loads(a.head.read_text('utf8'))[a.name]; jobs = [(j.split(':')[0], int(j.split(':')[1])) for j in a.jobs]
    bad = [g for g, _ in jobs if g not in PROFILE['gestures']]
    if bad: sys.exit(f"not in character_profile.json: {', '.join(bad)}")
    if a.do == 'draw': draw(a, who, jobs)
    for g in sorted({g for g, _ in jobs}) if a.do == 'cut' else []: cut(a, {**who, **who.get('for', {}).get(g, {})}, [j for j in jobs if j[0] == g])      # "for" in HEAD.json: {gesture: what differs for it}
