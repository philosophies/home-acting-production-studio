"""Makes a new drawn character, ready to act and talk, from a written description. No outlining and no hand clean-up.

    python newchar.py NAME --look "a cheerful woman baker with ..." [--holds "She holds a rolling pin in one hand"] [--voice "Warm woman"]
                      [--height .88] [--family DIR] [--work DIR] [--engine URL] [--comfy DIR]        (tts\\venv python, on the ROG)

* The master is drawn with both hands empty. Whatever the character holds is its own drawing (hold), so it can't pop in and out by accident.
* Everything is drawn on coloured paper that the character doesn't wear, so white clothes and white props cut out as well as anything else.
* Gestures are redrawn freely from the master. Freezing the face while drawing is what used to cut fingers off (gestures.py does that).
* SAM 3.1 counts hands and sleeves and finds the face. A drawing that fails is thrown away and drawn again with another seed.
* The master's own face is put back behind the hands, so eyes and mouth sit in exactly the same place in every drawing.
* measure() finds the eyes, eyebrows and mouth for talk_rig.json. A master whose face can't be measured is drawn again.

* A hand over the mouth or eyes, or clothes that changed (an extra pocket, belt or bag), also means another try. If every try has
  such a doubt, the best one is kept and its doubt is written down, so the page can say "look closely".

It adds NAME to talk_rig.json, body_rig.json and cast.json in the family folder, and never replaces someone who is already there.
With --drawn FOLDER (the Studio page, through newchar_job.py) everything goes in that folder instead: rig.json, cutout.png, poses,
looks (small pictures for the page). --again GESTURE draws one of them again. Someone still has to look before it is used.
"""
import argparse, contextlib, io, json, os, re, shutil, subprocess, sys, tempfile, time, urllib.request, uuid
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy import ndimage

HERE, PAD, W, H = Path(__file__).resolve().parent, 230, 1152, 1280
PROFILE = json.loads((HERE / 'character_profile.json').read_text('utf8')); ENGINE = {'url': 'http://127.0.0.1:8198'}
GESTURES = ['headhold', 'cheeks', 'plead', 'crossed', 'slump', 'cheer', 'fists', 'chin', 'neck', 'talk']
FACE = 'Large round white eyes, each with one big solid black round pupil. Two separate thick short eyebrows on bare skin above the eyes, the hair kept off the forehead. A small nose. A small closed mouth drawn as one single thin curved smiling line, nothing covering it.'


# A finished design learns to act: only its eyes and mouth change, into ones that can blink, feel and talk.
OPEN = 'Change the eyes: two big perfectly round wide-open white circles, the whole circle visible all the way round, no eyelids, each with one big round solid black pupil in its center. Clear bare skin between the eyes and the two separate thick eyebrows, which sit higher on the forehead. Change the mouth: one single short thin curved smiling line, nothing under it.'


class Unmeasured(ValueError): pass


def measure(rgb, face):
    """talk_rig.json's numbers for this face, in the picture's own pixels. rgb: the drawing; face: where SAM found the face."""
    rgb = rgb.astype(float); lum = rgb.mean(-1); skin = np.median(rgb[face], 0); base = skin.mean(); ys, xs = np.where(face); top, chin, left, right = (int(v) for v in (ys.min(), ys.max(), np.percentile(xs, 1), np.percentile(xs, 99))); wide = right - left; inside = ndimage.binary_erosion(ndimage.binary_fill_holes(face), iterations=5)
    def parts(m, least):
        lab, n = ndimage.label(m); return [(s, lab == i + 1) for i, s in enumerate(ndimage.find_objects(lab)) if (lab[s] == i + 1).sum() >= least]
    box = lambda s: (s[1].start, s[0].start, s[1].stop - 1, s[0].stop - 1)
    white = (rgb.min(-1) > 222) & (np.abs(rgb - skin).max(-1) > 30) & ndimage.binary_fill_holes(face); eyes = []
    for s, m in parts(ndimage.binary_closing(white, iterations=2) & (np.arange(len(rgb))[:, None] < top + .75 * (chin - top)), 90):
        x0, y0, x1, y1 = box(s); eyes.append((x0, y0, x1, y1, m.sum()))
    if len(eyes) < 2: raise Unmeasured('no two white eyes')
    # the white can be split by the pupil: gather what belongs to each side of the face
    mid = (min(e[0] for e in eyes) + max(e[2] for e in eyes)) / 2; sides = []
    for ok in (lambda e: (e[0] + e[2]) / 2 < mid, lambda e: (e[0] + e[2]) / 2 >= mid):
        g = [e for e in eyes if ok(e)]
        if not g: raise Unmeasured('no two white eyes')
        big = max(g, key=lambda e: e[4]); g = [e for e in g if abs((e[1] + e[3]) - (big[1] + big[3])) < 2 * (big[3] - big[1]) and abs((e[0] + e[2]) - (big[0] + big[2])) < 3 * (big[3] - big[1])]
        sides.append((min(e[0] for e in g), min(e[1] for e in g), max(e[2] for e in g), max(e[3] for e in g)))
    out, iris, rims = [], [], []
    for x0, y0, x1, y1 in sides:
        ex, ey, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2 + .5, (y1 - y0) / 2 + .5
        if min(rx, ry) < 12 or not .55 < rx / ry < 1.7: raise Unmeasured(f'an eye of the wrong size or shape ({rx:.0f} by {ry:.0f})')
        Y, X = np.ogrid[:len(rgb), :rgb.shape[1]]; dark = (((X - ex) / (rx * .93)) ** 2 + ((Y - ey) / (ry * .93)) ** 2 < 1) & (lum < 120); lab, n = ndimage.label(dark)
        if not n: raise Unmeasured('an eye without a pupil')
        blob = ndimage.binary_fill_holes(lab == 1 + np.argmax(ndimage.sum(dark, lab, range(1, n + 1)))); py, px = np.where(blob); r = (blob.sum() / np.pi) ** .5
        if not .25 * ry < r < .92 * ry: raise Unmeasured(f'a pupil of the wrong size ({r:.0f} in {ry:.0f})')
        for k in np.arange(0, 2 * np.pi, .4):                # the drawn outline round the eye: a blink has to cover it too
            walk = [lum[int(round(ey + (ry + d) * np.sin(k))), int(round(ex + (rx + d) * np.cos(k)))] < .5 * base for d in range(1, 15)]; rims.append(max([d + 1 for d in range(14) if walk[d] and all(walk[2:d + 1])], default=0))
        out.append([round(float(v), 1) for v in (ex, ey, rx, ry, px.mean(), py.mean(), r)]); iris.append(np.median(rgb[blob], 0))
    (ax, ay, _, ar, *_), (bx, by, _, br, *_) = out
    if abs(ay - by) > .5 * ar or abs(ar - br) > .35 * max(ar, br): raise Unmeasured('eyes that do not match')
    cx, ey, ry = (ax + bx) / 2, (ay + by) / 2, (ar + br) / 2; line = (lum < .6 * base) & inside; mouths = []
    for s, m in parts(line, 40):
        x0, y0, x1, y1 = box(s)
        if y0 > ey + ry * 1.3 and x0 < cx - .04 * wide and x1 > cx + .04 * wide and x1 - x0 > .13 * wide and y1 < chin - 4: mouths.append((x0, y0, x1, y1, m))
    if not mouths: raise Unmeasured('no mouth line')
    x0, y0, x1, y1, m = max(mouths, key=lambda q: q[2] - q[0]); cols = np.arange(x0 + 1, x1); mids = np.array([np.where(m[:, x])[0].mean() for x in cols]); thick = float(np.median([m[:, x].sum() for x in cols]))
    if thick > 11 or y1 - y0 > .6 * (x1 - x0): raise Unmeasured('a mouth that is not one thin line')
    k = max(2, len(cols) // 10); ends, low = float((mids[:k].mean() + mids[-k:].mean()) / 2), float(mids[len(mids) // 2 - k:len(mids) // 2 + k].mean()); mx, half = (x0 + x1) / 2, (x1 - x0) / 2
    size = min(1.3, half / 43 * 1.25)      # a little wider than drawn, like the family's: a talking mouth needs the room
    edge = lambda f, d: [[int(x), int(f(np.where(m[:, x])[0]) + d)] for x in np.linspace(x0, x1, 9).round().astype(int)]
    erase = [[x0 - 5, y0 - 4]] + edge(np.min, -5) + [[x1 + 5, y0 - 4], [x1 + 5, edge(np.max, 5)[-1][1]]] + edge(np.max, 6)[::-1] + [[x0 - 5, edge(np.max, 5)[0][1]]]
    brows = []
    for ex, eyy, rx, eyr, *_ in out:
        best = []
        for s, b in parts((lum < .66 * base) & ndimage.binary_dilation(inside, iterations=3) & (np.arange(len(rgb))[:, None] < eyy - .5 * eyr), 45):
            bx0, by0, bx1, by1 = box(s)
            if abs((bx0 + bx1) / 2 - ex) < rx * .9 and .8 * rx < bx1 - bx0 < 3.4 * rx and by1 - by0 < 1.5 * eyr and eyy - 3.6 * eyr < by1 < eyy - .5 * eyr - 2: best.append((b.sum(), bx0, by0, bx1, by1, b))
        if not best: raise Unmeasured('an eyebrow that is hidden or missing')
        _, bx0, by0, bx1, by1, b = max(best, key=lambda q: q[0]); at = np.linspace(bx0, bx1, 8).round().astype(int); low_, up = ([[int(x), int(f(np.where(b[:, x])[0]) + d)] for x in at] for f, d in ((np.max, 3), (np.min, -3)))
        brows.append([[bx0 - 3, up[0][1] + 3]] + up + [[bx1 + 3, up[-1][1] + 3]] + low_[::-1])
    a, b = (b[-1][0] - b[0][0] for b in ([sorted(q) for q in brows]))
    if min(a, b) < .8 * max(a, b): raise Unmeasured('an eyebrow partly under the hair')
    btop = min(p[1] for b in brows for p in b); bend = max(p[1] for b in brows for p in b); ink = np.median(rgb[m], 0); ints = lambda v: [int(round(float(x))) for x in v]
    fx, fw = (left + right) / 2, wide / 2; roi = [int(max(0, left - 12)), int(max(0, btop - 1.6 * ry)), int(min(rgb.shape[1], right + 12)), int(min(len(rgb), chin + 10))]
    return {'mouth': [round(mx, 1), round(ends, 1), round(size, 2), round(max(.75, min(1.45, size * 1.18)), 2)], 'smile': round(max(3., low - ends), 1), 'line': round(max(2.4, thick * .72), 1), 'ink': ints(ink), 'erase': [[int(a), int(b)] for a, b in erase],
            'eyes': out, 'rim': int(min(12, np.median(rims) + 1)) if np.median(rims) else 0, 'iris': ints(np.mean(iris, 0)), 'lid': ints(skin), 'brow': ints([cx, (btop + bend) / 2, (bx - ax) / 2 + 2 * ry, (bend - btop) / 2 + 6]), 'jaw': ints([fx, fw, ends, ends + .3 * (chin - ends), chin, chin + 25]) + [0],
            'face': ints([fx, (top + chin) / 2, fw, (chin - top) / 2]), 'fade': [chin - 10, chin + 95], 'pivot': ints([fx, chin + 5]), 'frame': [round(300 / max(1, wide), 2), int(fx), 300], 'roi': roi, 'brows': brows, 'sweat': ints([fx + .06 * wide, btop - .35 * ry])}


def marked(im, rig):
    """The measurements drawn over the face, to look at."""
    im = im.convert('RGB').copy(); d = ImageDraw.Draw(im)
    for x, y, a, b, px, py, r in rig['eyes']: d.ellipse([x - a, y - b, x + a, y + b], outline=(255, 0, 255)); d.ellipse([px - r, py - r, px + r, py + r], outline=(0, 255, 0))
    for p in rig['brows'] + [rig['erase']]: d.polygon([tuple(q) for q in p], outline=(255, 0, 0))
    return im.crop(rig['roi'])


def call(path,data=None,kind='application/json'): return urllib.request.urlopen(urllib.request.Request(ENGINE['url']+path,data,{'Content-Type':kind} if data else {}),timeout=120).read()
_sent={}
def send(im):
    b=io.BytesIO(); im.save(b,'PNG'); raw=b.getvalue(); key=hash(raw)
    if key in _sent: return _sent[key]
    name=f'x_{uuid.uuid4().hex[:10]}.png'; mark=uuid.uuid4().hex
    call('/upload/image',f'--{mark}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\nContent-Type: image/png\r\n\r\n'.encode()+raw+f'\r\n--{mark}--\r\n'.encode(),'multipart/form-data; boundary='+mark); _sent[key]=name; return name
def N(t,**i): return {'class_type':t,'inputs':i}
def queue(g): return json.loads(call('/prompt',json.dumps({'prompt':g}).encode()))['prompt_id']
def get(pid):
    t=time.time()
    while True:
        h=json.loads(call('/history/'+pid)).get(pid)
        if h and h['status'].get('status_str')=='error': raise RuntimeError(str([m[1].get('exception_message') for m in h['status']['messages'] if m[0]=='execution_error'])[:1500])
        if h and h['status'].get('completed'): return h['outputs']
        if time.time()-t>900: raise RuntimeError('engine stopped answering')
        time.sleep(.4)
def pics(out,k): return [Image.open(io.BytesIO(call(f"/view?filename={f['filename']}&subfolder={f['subfolder']}&type=output"))).copy() for f in out.get(k,{}).get('images',[])]
def draw(text,seed,refs=(),keep=None,steps=6):
    """refs: pictures the drawing is based on, the first is the starting picture. keep: white where the first picture must stay."""
    g={'1':N('UNETLoader',unet_name='flux-2-klein-4b.safetensors',weight_dtype='default'),'2':N('CLIPLoader',clip_name='qwen_3_4b.safetensors',type='flux2'),'3':N('VAELoader',vae_name='flux2-klein-vae.safetensors'),'6':N('CLIPTextEncode',clip=['2',0],text=text)}; c=['6',0]
    for i,r in enumerate(refs): g[f'a{i}']=N('LoadImage',image=send(r)); g[f'b{i}']=N('VAEEncode',pixels=[f'a{i}',0],vae=['3',0]); g[f'c{i}']=N('ReferenceLatent',conditioning=c,latent=[f'b{i}',0]); c=[f'c{i}',0]
    if keep is not None: g['m']=N('LoadImageMask',image=send(Image.eval(keep.convert('L'),lambda v:255-v).convert('RGB')),channel='red'); g['l']=N('SetLatentNoiseMask',samples=['b0',0],mask=['m',0])
    else: g['l']=N('EmptyFlux2LatentImage',width=W,height=H,batch_size=1)
    g|={'10':N('RandomNoise',noise_seed=seed),'11':N('BasicGuider',model=['1',0],conditioning=c),'12':N('KSamplerSelect',sampler_name='euler'),'13':N('Flux2Scheduler',steps=steps,width=W,height=H),'14':N('SamplerCustomAdvanced',noise=['10',0],guider=['11',0],sampler=['12',0],sigmas=['13',0],latent_image=['l',0]),'15':N('VAEDecode',samples=['14',0],vae=['3',0]),'19':N('SaveImage',images=['15',0],filename_prefix='p')}
    return queue(g)
def find(im,words,threshold=.5):
    """queues a search; result(pid) is a list of masks"""
    return queue({'1':N('CheckpointLoaderSimple',ckpt_name='sam3.1_multiplex_fp16.safetensors'),'2':N('CLIPTextEncode',clip=['1',1],text=words+':8'),'3':N('LoadImage',image=send(im)),'4':N('SAM3_Detect',model=['1',0],image=['3',0],conditioning=['2',0],threshold=threshold,refine_iterations=2,individual_masks=True),'5':N('MaskToImage',mask=['4',0]),'19':N('SaveImage',images=['5',0],filename_prefix='m')})
def result(pid):
    try: return [m.convert('L') for m in pics(get(pid),'19')]
    except RuntimeError as e:
        print('  search:',str(e)[:160],flush=True); return []


FLAT='Flat 2D cartoon, thick dark outlines, simple flat colors.'
PAPER='The background is one plain flat solid bright {} color, no shadow, no floor.'
SAME='Keep exactly the same head, face, hair, outfit, colors, proportions, thick dark outlines and flat cartoon style as the reference. Full body, standing, facing the viewer. Two arms, two hands, five fingers on each hand, natural elbows.'
MOUTH,EYE,EXTRA,LINES=.36,.25,2500,500       # too much: hand over the mouth or an eye, pixels of changed colour, pixels of new lines (set on 6 characters, 66 drawings)
HIDDEN={'neck':(1,2),'crossed':(1,2),'hold':(1,2)}       # a hand may be out of sight here; everywhere else there must be two
def arr(im): return np.asarray(im).astype(float)
def pic(m): return Image.fromarray((m*255).astype('uint8'))
def grow(m,n): return np.asarray(pic(m).filter(ImageFilter.MaxFilter(2*n+1)))>127
def shrink(m,n): return np.asarray(pic(m).filter(ImageFilter.MinFilter(2*n+1)))>127
def soft(m,r): return arr(pic(m).filter(ImageFilter.GaussianBlur(r)))/255
def paper_of(P): return np.median(np.concatenate([P[:16].reshape(-1,3),P[:,:16].reshape(-1,3),P[:,-16:].reshape(-1,3)]),0)
def cut_out(P):
    """colours and see-through of a drawing on coloured paper; also clears the paper between an arm and the body"""
    paper=paper_of(P); a=np.clip((np.abs(P-paper).max(-1)-24)/90,0,1); k=(P@paper)/(paper@paper); shade=(k>.5)&(k<1.1)&(np.abs(P-k[...,None]*paper).max(-1)<26); a[shade&shrink(grow(shade,1),2)]=0      # and a shadow on the floor
    a=np.where(shrink(a>.5,3),1,a); a=a*grow(shrink(a>.3,2),4); lab,n=ndimage.label(a>.05); a=a*np.isin(lab,1+np.flatnonzero(ndimage.sum(a>.05,lab,range(1,n+1))>900)); al=a[...,None]      # no specks
    c=np.where(al>.04,(P-(1-al)*paper)/np.maximum(al,.04),0).clip(0,255); rim=(a>0)&~shrink(a>.97,2)&(np.abs(c-paper).max(-1)<110)
    return np.where(rim[...,None],arr(Image.fromarray(c.astype('uint8')).filter(ImageFilter.MinFilter(5))),c),a          # lines at the rim are dark: no coloured glow
def moved(D,M,where):
    """how far the drawing slid from the master: (difference left, dx, dy)"""
    ys,xs=np.where(where); y0,y1,x0,x1=max(14,ys.min()),min(H-14,ys.max()),max(14,xs.min()),min(W-14,xs.max()); m=M[y0:y1:2,x0:x1:2].mean(-1); w=where[y0:y1:2,x0:x1:2]
    return min((np.minimum(np.abs(D[y0+dy:y1+dy:2,x0+dx:x1+dx:2].mean(-1)-m),80)[w].mean(),dx,dy) for dy in range(-12,13) for dx in range(-12,13))
def same_colours(D,aD,M,where):
    """every flat colour of the drawing brought back to the master's: found where the two still show the same thing"""
    ok=where&(np.abs(D-M).max(-1)<70); d,m=D[ok][::7],M[ok][::7]; key=(m//24).astype(int); key=key[:,0]*400+key[:,1]*20+key[:,2]; found=[]
    for k in np.unique(key):
        q=key==k
        if q.sum()>150: found.append((np.median(d[q],0),np.median(m[q],0)-np.median(d[q],0),np.sqrt(q.sum())))
    if not found: return D
    P=D.reshape(-1,3); out=P.copy(); on=np.flatnonzero(aD.reshape(-1)>.02); c=np.array([f[0] for f in found]); by=np.array([f[1] for f in found]).clip(-45,45); n=np.array([f[2] for f in found])
    for i in range(0,len(on),200000):
        x=P[on[i:i+200000]]; far=((x[:,None]-c[None])**2).sum(-1); w=np.exp(-far/(2*16**2))*n; near=np.clip(1.6-np.sqrt(far.min(1))/40,0,1); out[on[i:i+200000]]=x+near[:,None]*(w@by)/np.maximum(w.sum(1),1e-9)[:,None]
    return out.reshape(D.shape).clip(0,255)
def together(D,aD,hands,face2,M,face):
    d,dx,dy=moved(D,M,face&~grow(hands,8)); D,aD,hands,face2=(np.roll(x,(-dy,-dx),(0,1)) for x in (D,aD,hands,face2)); D=same_colours(D,aD,M,shrink(aD>.99,3)&~hands)
    see=~grow(hands,8); fits=(face&face2&see).sum()/max(1,((face|face2)&see).sum()); k=soft(shrink(face,2)&~grow(hands,3),1.2)[...,None]
    return Image.fromarray(np.dstack((D*(1-k)+M*k,aD*255)).clip(0,255).round().astype('uint8'),'RGBA'),max(abs(dx),abs(dy)),float(fits),(dx,dy)
def look_at(im):
    ids=[find(im,w) for w in ('hand','sleeve','face')]; h,s,f=([arr(x)>127 for x in result(i)] for i in ids); f=[x for x in f if x.sum()>3000]; return h,s,f

def doubt(D, aD, hands, sleeves, M, aM, hands0, sleeves0, rig, prop=False):
    """What a person should look at in a drawing already laid over the master: (how bad from 0, in words). Under 1 is fine."""
    def share(x0, y0, x1, y1): b = hands[max(0, int(y0)):int(y1), max(0, int(x0)):int(x1)]; return float(b.mean()) if b.size else 0.
    ex, ey = zip(*rig['erase']); found = [(share(min(ex) - 4, min(ey) - 6, max(ex) + 4, max(ey) + 18) / MOUTH, 'a hand covers the mouth')]
    found += [(share(x - a, y - b, x + a, y + b) / EYE, 'a hand covers an eye') for x, y, a, b, *_ in rig['eyes']]
    if not prop:                                             # what they hold is new on purpose
        chin = rig['fade'][0] + 40; skin = np.median(M[hands0 & (aM > .97)], 0) if hands0.any() else np.full(3, -999.)
        bare = ndimage.binary_opening((np.abs(D - skin).max(-1) < 45) | (np.abs(M - skin).max(-1) < 45), iterations=4)        # an arm without a sleeve moves too
        same = shrink((aD > .97) & (aM > .97), 6) & ~grow(hands | hands0, 16) & ~grow(sleeves | sleeves0, 12) & ~grow(bare, 14); same[:chin] = False
        def most(what, spread=0):                            # the biggest patch
            lab, n = ndimage.label(ndimage.binary_dilation(what, iterations=spread) if spread else what); return float(max(ndimage.sum(what, lab, range(1, n + 1)), default=0)) if n else 0.
        def calm(P): return arr(Image.fromarray(P.clip(0, 255).astype('uint8')).filter(ImageFilter.MedianFilter(5)))
        def lines(P): g = P.max(-1); return ndimage.grey_closing(g, size=(11, 11)) - g                                       # thin dark strokes, on any cloth
        found.append((most(ndimage.binary_opening((np.abs(calm(D) - calm(M)).max(-1) > 55) & same, iterations=3)) / EXTRA, 'the clothes look different'))
        found.append((most((lines(D) > 40) & ~grow(lines(M) > 12, 7) & same, 2) / LINES, 'the clothes have something new on them'))
    return max(found)


class Paused(Exception): pass
def pause():
    """The queue asks for the PC back between two drawings; what is finished stays on disk."""
    if os.path.exists(os.environ.get('VP_PAUSE_FILE') or '|'): raise Paused


class Engine:
    """A private drawing engine for this run only, unless --engine names one that is already open."""
    def __init__(self, comfy, work): self.comfy, self.work, self.e = comfy, work, None
    def __enter__(self):
        for d in ('in', 'out', 'user'): (self.work / 'engine' / d).mkdir(parents=True, exist_ok=True)
        port = ENGINE['url'].rsplit(':', 1)[1]; w = self.work / 'engine'; t = time.time()
        self.e = subprocess.Popen([str(self.comfy / 'python_embeded/python.exe'), '-s', str(self.comfy / 'ComfyUI/main.py'), '--listen', '127.0.0.1', '--port', port, '--disable-all-custom-nodes', '--offline', '--disable-pinned-memory', '--disable-auto-launch', '--input-directory', str(w / 'in'), '--output-directory', str(w / 'out'), '--user-directory', str(w / 'user'), '--database-url', 'sqlite:///:memory:'], stdout=open(w / 'log.txt', 'w'), stderr=subprocess.STDOUT, creationflags=0x08000000)
        while True:
            try: call('/queue'); return self
            except Exception:
                if self.e.poll() is not None or time.time() - t > 300: self.e.terminate(); sys.exit(f'the drawing engine did not start; see {w / "log.txt"}')
                time.sleep(1)
    def __exit__(self, *_): self.e.terminate(); self.e.wait(30)


def shifted(rig, x, y):
    """The same measurements once the picture is cropped at x, y."""
    r = json.loads(json.dumps(rig)); mv = lambda p: [round(p[0] - x, 1), round(p[1] - y, 1)]
    for k in ('mouth', 'brow', 'face', 'pivot', 'sweat'): r[k][:2] = mv(r[k])
    r['eyes'] = [mv(e[:2]) + e[2:4] + mv(e[4:6]) + e[6:] for e in r['eyes']]; r['brows'] = [[mv(p) for p in b] for b in r['brows']]; r['erase'] = [[int(v) for v in mv(p)] for p in r['erase']]
    r['jaw'] = [r['jaw'][0] - x, r['jaw'][1]] + [v - y for v in r['jaw'][2:6]] + r['jaw'][6:]; r['fade'] = [v - y for v in r['fade']]; r['frame'][1] -= x; a, b, c, d = r['roi']; r['roi'] = [max(0, a - x), max(0, b - y), c - x, d - y]
    return r


def sheet(out, names):
    o = Image.new('RGB', (6 * 233, 308 * -(-len(names) // 6)), (150, 195, 235))
    for i, g in enumerate(names): im = Image.open(out / 'tries' / f'finished_{g}.png').crop((110, 0, 1042, 1232)).resize((233, 308), Image.LANCZOS); o.paste(im, (i % 6 * 233, i // 6 * 308), im)
    o.save(out / 'sheet.png')


def talkable(look):
    """The description without words that hide what has to move: a character who talks needs a mouth, eyes and eyebrows."""
    hide=r'\b(no|without|hidden|covered|invisible|not visible|obscured)\b[^.,;]*\b(mouth|lips|eyes?|eyebrows?|face)\b|\b(mouth|lips|eyes?|eyebrows?|face)\b[^.,;]*\b(hidden|covered|invisible|not visible|obscured)\b'
    return re.sub(r'\s+',' ',''.join(s for s in re.split(r'(?<=[.;])',look) if not re.search(hide,s,re.I))).strip() or look


def on_paper(path,colour):
    """A finished design (its cut-out), standing on a sheet of coloured paper the size everything is drawn at."""
    im=Image.open(path).convert('RGBA'); im=im.crop(im.getbbox()); k=min(1190/im.height,(W-240)/im.width); im=im.resize((round(im.width*k),round(im.height*k)),Image.LANCZOS)
    back=Image.new('RGBA',(W,H),{'green':(0,200,60),'magenta':(235,0,200)}[colour]); back.alpha_composite(im,((W-im.width)//2,(H-im.height)//2)); return back.convert('RGB')


def make(name,look,holds,out,gestures=GESTURES,tries=6,log=print,seed0=0,again=None,like=None):
    """Draws everything into out. Returns the report, with the face's measurements, or None if no master was good enough.
    again: (the master's picture, its paper colour, its measurements): only the gestures asked for are drawn.
    like: a finished design's cut-out. The master is redrawn from it, so the character keeps its look."""
    look=talkable(look); t=time.time(); out.mkdir(parents=True,exist_ok=True); raw=out/'tries'; raw.mkdir(exist_ok=True); report={'look':look}; done={}; m=None; bare=bool(re.search('sleeveless|short.sleeve|bare arms',look))      # the sleeve count misfires on bare arms
    def drawn(f,text,seed,refs=()):
        pause()
        if not (raw/f).exists(): pics(get(draw(text,seed,refs)),'19')[0].convert('RGB').save(raw/f)
        return Image.open(raw/f).convert('RGB')
    if again: im,colour,rig=again; h,s,f=look_at(im); C,a=cut_out(arr(im)); n=-1; m=len(h)==2 and bool(f)
    for n in range(0 if again else tries):               # the master
        colour='magenta' if n%2 or ' green ' in f' {look} ' else 'green'; seed=201+seed0+n
        arms='Both arms hang relaxed, a little away from the body, both hands empty and open, the whole shape of each hand visible. No bag, no objects.'
        im=drawn(f'master_{seed}.png',f'{OPEN} Keep the same head shape, hair, hat, skin, outfit and colors as the reference. {arms} {FLAT} Full body, standing, facing the viewer, the same size and place on the sheet. {PAPER.format(colour)}',seed,[on_paper(like,colour)]) if like else drawn(f'master_{seed}.png',f'Cartoon character design of {look}. Both arms hang relaxed, a little away from the body, both hands empty and open, the whole shape of each hand visible. No bag, no objects. {FACE} {FLAT} Big round head, short body. Full body, standing, facing the viewer. {PAPER.format(colour)}',seed); h,s,f=look_at(im); C,a=cut_out(arr(im)); body=a>.5; ys,xs=np.where(body)
        worn=(np.abs(arr(im)-paper_of(arr(im))).max(-1)<60)&shrink(grow(body,14),16)&~body
        why=f'{len(h)} hands' if len(h)!=2 else f'{len(s)} sleeves' if len(s)>2 and not bare else 'no face' if not f else 'not all on the sheet' if ys.min()<8 or ys.max()>H-8 or xs.min()<40 or xs.max()>W-40 else ''
        if not why:
            try: rig=measure(arr(im),f[0])
            except Unmeasured as e: why=str(e)
        log(f'{name} master, try {n+1}:',why or 'kept',flush=True)
        if not why: m=True; break
    if not m: return None
    face=f[0]; size=np.mean([x.sum() for x in h]); hands0,sleeves0=np.max(h,0),np.max(s,0) if s else np.zeros_like(face); report['doubts']={}; report['master']=[n+1,colour]; done['rest']=Image.fromarray(np.dstack((C,a*255)).round().astype('uint8'),'RGBA'); M=C
    jobs={g:PROFILE['gestures'][g]['say'] for g in gestures if g!='hold'}|({'hold':holds.rstrip('.')+'.'} if holds and (not again or 'hold' in gestures) else {})
    for at,(g,say) in enumerate(jobs.items(),1):
        if not again: log(f'Drawing {at+1} of {len(jobs)+1}',flush=True)      # the page's progress bar reads this
        second=None                                      # the least doubtful one so far
        for n in range(tries):
            seed=301+seed0+n; new=drawn(f'{g}_{seed}.png',f'Redraw {look} in a new pose: {say} {SAME} {PAPER.format(colour)}',seed,[im]); h,s,f=look_at(new); why=''
            if len(h) not in HIDDEN.get(g,(2,)): why=f'{len(h)} hands'
            elif len(s)>(3 if g=='hold' else 2) and not bare:      # a bowl or a box can hide the middle of a sleeve; a real third arm shows in the hands
                why=f'{len(s)} sleeves'
            elif not f: why='no face'
            elif max(x.sum() for x in h)>3*size or min(x.sum() for x in h)<.25*size: why='a hand of the wrong size'
            elif g=='fists' and len(result(find(new,'fist')))<2: why='the hands are open'
            else:
                D,aD=cut_out(arr(new)); p,slid,fits,by=together(D,aD,np.max(h,0),f[0],M,face)
                if slid>10 or fits<.88: why=f'the head moved ({slid} px, fits {fits:.2f})'
                else:
                    q=arr(p); bad,what=doubt(q[...,:3],q[...,3]/255,*(np.roll(x,(-by[1],-by[0]),(0,1)) for x in (np.max(h,0),np.max(s,0) if s else np.zeros_like(face))),M,a,hands0,sleeves0,rig,g=='hold')
                    if bad>=1:
                        why=f'{what} ({bad:.1f})'
                        if second is None or bad<second[0]: second=(bad,what,p,n)
            if not why: done[g]=p; report[g]=n+1; log(f'{name} {g}: try {n+1} kept (slid {slid}, face fits {fits:.2f}), {time.time()-t:.0f} s',flush=True); break
            log(f'{name} {g}: try {n+1} thrown away: {why}',flush=True)
        else:
            report[g]=0
            if second: report['doubts'][g],done[g],report[g]=second[1],second[2],second[3]+1
            log(f'{name} {g}:',f'kept try {report[g]}, look closely: {second[1]}' if second else 'NOT MADE',flush=True)
    if again: return report|{'done':done}
    x0,y0,x1,y1=done['rest'].getbbox(); marked(im,rig).resize((600,600)).save(out/'measured.png'); report['rig']=shifted(rig,x0,y0); report['raw']={'crop':[int(v) for v in (x0,y0,x1,y1)],'colour':colour,'rig':rig}; im.save(out/'master.png'); (out/'poses').mkdir(exist_ok=True); done['rest'].crop((x0,y0,x1,y1)).save(out/'cutout.png')         # same shape as cast/family: poses have 230 px more on each side
    for g,p in done.items():
        if g!='rest': p.crop((x0-PAD,y0,x1+PAD,y1)).save(out/'poses'/f'{name}_{g}.png')
        p.save(raw/f'finished_{g}.png')
    sheet(out,list(done)); report['holding']=['hold'] if 'hold' in done else []; report['seconds']=round(time.time()-t); (out/'report.json').write_text(json.dumps(report,indent=1)); return report

def add(name, out, family, report, a):
    """Puts the finished character in the family folder. The three lists are written last, so a stop halfway leaves nobody half added."""
    rigs = {f: json.loads((family / f).read_text('utf8')) for f in ('talk_rig.json', 'body_rig.json', 'cast.json')}
    if any(name in d for d in (rigs['talk_rig.json'], rigs['body_rig.json'], rigs['cast.json']['characters'])) or (family / name).exists(): sys.exit(f'{name} is already there; nothing was changed.')
    poses = sorted(p.stem[len(name) + 1:] for p in (out / 'poses').glob(f'{name}_*.png') if report.get(p.stem[len(name) + 1:])); art = Image.open(out / 'cutout.png'); (family / name).mkdir(); (family / 'poses').mkdir(exist_ok=True); art.save(family / name / 'cutout.png')
    x, y = report['rig']['pivot']; half = min(x, art.width - x, 260); bust = Image.new('RGBA', art.size, 'white'); bust.alpha_composite(art); bust.convert('RGB').crop((int(x - half), 0, int(x + half), int(min(art.height, 2 * half)))).save(family / name / 'bust.png'); bust.convert('RGB').save(family / name / 'model_full.png')
    for p in poses: (family / 'poses' / f'{name}_{p}.png').write_bytes((out / 'poses' / f'{name}_{p}.png').read_bytes())
    rigs['talk_rig.json'][name] = report['rig']; rigs['body_rig.json'][name] = {'skin': report['rig']['lid'], 'hand_ink': report['rig']['ink'], 'moves': {}, 'poses': poses, 'holding': [p for p in report['holding'] if p in poses]}
    rigs['cast.json']['characters'][name] = {'name': name.replace('_', ' ').title(), 'role': a.role, 'look': a.look, 'voice': a.voice, 'height': a.height, 'files': {k: f'{name}/{k}.png' for k in ('model_full', 'cutout', 'bust')}}
    for f, d in rigs.items(): t = family / (f + '.tmp'); t.write_text(json.dumps(d, ensure_ascii=False, indent=1), 'utf8'); os.replace(t, family / f)
    return poses


def small(im, to):
    """A drawing on a plain sky, for the page."""
    im = im.convert('RGBA'); im = im.resize((round(im.width * 420 / im.height), 420), Image.LANCZOS); back = Image.new('RGBA', im.size, (206, 226, 240, 255)); back.alpha_composite(im); to.parent.mkdir(parents=True, exist_ok=True); back.convert('RGB').save(to, quality=86)


def save_rig(out, rig): t = out / 'rig.json.tmp'; t.write_text(json.dumps(rig, ensure_ascii=False, indent=1), 'utf8'); os.replace(t, out / 'rig.json')


def finish(name, work, out, report):
    """The Studio page's own folder for a new character. rig.json is written last: without it nobody sees a half-made one."""
    poses = sorted(p.stem[len(name) + 1:] for p in (work / 'poses').glob(f'{name}_*.png') if report.get(p.stem[len(name) + 1:])); (out / 'poses').mkdir(parents=True, exist_ok=True); rig = report['rig']
    art = Image.open(work / 'cutout.png'); art.save(out / 'cutout.png'); shutil.copyfile(work / 'master.png', out / 'master.png'); x = rig['pivot'][0]; half = min(x, art.width - x, 260)
    full = Image.new('RGBA', art.size, 'white'); full.alpha_composite(art); full.convert('RGB').save(out / 'model_full.png'); full.convert('RGB').crop((int(x - half), 0, int(x + half), int(min(art.height, 2 * half)))).save(out / 'bust.png')
    wide = Image.new('RGBA', (art.width + 2 * PAD, art.height)); wide.paste(art, (PAD, 0)); small(wide, out / 'looks/rest.jpg')
    for g in poses: shutil.copyfile(work / 'poses' / f'{name}_{g}.png', out / 'poses' / f'{name}_{g}.png'); small(Image.open(out / 'poses' / f'{name}_{g}.png'), out / 'looks' / f'{g}.jpg')
    save_rig(out, {'talk': rig, 'body': {'skin': rig['lid'], 'hand_ink': rig['ink'], 'moves': {}, 'poses': poses, 'holding': [g for g in report['holding'] if g in poses]}, 'raw': report['raw'], 'doubts': report['doubts'], 'missing': [g for g in GESTURES if g not in poses]})
    return poses


def redraw(name, look, holds, out, g, seed0):
    """One gesture again. The drawing already there is only replaced once a new one has passed."""
    if g not in GESTURES + (['hold'] if holds else []): sys.exit(f'there is no drawing called {g}')
    rig = json.loads((out / 'rig.json').read_text('utf8')); raw = rig['raw']; work = out / 'work'
    report = make(name, look, holds, work, [g], seed0=seed0, again=(Image.open(out / 'master.png').convert('RGB'), raw['colour'], raw['rig']))
    if not report or not report[g]: sys.exit('None of the new drawings passed the checks. The one you had is still there.')
    x0, y0, x1, y1 = raw['crop']; p = out / 'poses' / f'{name}_{g}.png'; report['done'][g].crop((x0 - PAD, y0, x1 + PAD, y1)).save(p); small(Image.open(p), out / 'looks' / f'{g}.jpg')
    rig['doubts'] = {k: v for k, v in rig['doubts'].items() if k != g} | report['doubts']; rig['missing'] = [k for k in rig['missing'] if k != g]; rig['body']['poses'] = sorted({*rig['body']['poses'], g})
    if g == 'hold': rig['body']['holding'] = ['hold']
    save_rig(out, rig); return report


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); p.add_argument('name'); p.add_argument('--look', required=True); p.add_argument('--holds', default=''); p.add_argument('--voice', default=''); p.add_argument('--role', default=''); p.add_argument('--height', type=float, default=.88)
    p.add_argument('--family', type=Path, default=HERE / 'cast/family'); p.add_argument('--work', type=Path); p.add_argument('--engine'); p.add_argument('--drawn', type=Path); p.add_argument('--again', default=''); p.add_argument('--like', type=Path, help='a finished design (cut-out PNG) to keep the look of'); p.add_argument('--seed', type=int, default=0); p.add_argument('--comfy', type=Path, default=Path('C:/HomeActingStudio/ComfyUI-v0.46.0')); a = p.parse_args()
    if not re.fullmatch('[a-z][a-z0-9_]{0,30}', a.name): sys.exit('NAME: small letters, numbers and _ only, starting with a letter')
    if a.drawn:
        try:
            if a.engine: ENGINE['url'] = a.engine.rstrip('/')
            with contextlib.nullcontext() if a.engine else Engine(a.comfy, a.drawn / 'work'):
                if a.again: redraw(a.name, a.look, a.holds, a.drawn, a.again, a.seed); print('drawn again:', a.again); sys.exit()
                report = make(a.name, a.look, a.holds, a.drawn / 'work', seed0=a.seed, like=a.like)
            if not report: sys.exit('No drawing of this character passed the checks. Try simpler words for the hair and face, without glasses, a hat over the forehead or a moustache.')
            print('drawn:', ', '.join(finish(a.name, a.drawn / 'work', a.drawn, report))); sys.exit()
        except Paused: print('paused'); sys.exit(75)
    if (a.family / a.name).exists(): sys.exit(f'{a.name} is already there; nothing was changed.')
    work = a.work or Path(tempfile.mkdtemp(prefix='newchar-')); work.mkdir(parents=True, exist_ok=True)
    if a.engine: ENGINE['url'] = a.engine.rstrip('/'); report = make(a.name, a.look, a.holds, work)
    else:
        with Engine(a.comfy, work): report = make(a.name, a.look, a.holds, work)
    if not report: sys.exit('No drawing of this character passed the checks. Nothing was added; try simpler words for the hair and face.')
    print('added with', ', '.join(add(a.name, work, a.family, report, a)), '| look at', work / 'sheet.png')
