"""Her library: cartoon characters, backgrounds and voices she makes from a description or a picture.

    library.py character KEY --look "TEXT" [--mode words|like|picture] [--from R-K] [--seed N]
                                                            3 designs -> cast\\mine\\KEY\\rounds\\NNN\\1-3.png
                                                            words: from the description; like: 3 close variations of
                                                            design R-K; picture: her picture.png redrawn in studio style
    library.py character-finish KEY [--pick R-K]            the chosen design (or her own drawing, already saved as
                                                            model_full.png) -> cutout.png + bust.png, ready to place
    library.py background NAME --look "TEXT" --for cartoon|set [--seed N]
                                                            cartoon: cast\\backgrounds\\NAME.png (tall, painted)
                                                            set:     backgrounds\\NAME.png (wide, for Put me in a set)
    library.py shot PROJECT --image IMAGE --who a,b [--bg NAME | --draw "TEXT"] [--shot full|bust]
                                                            characters placed into a background as a cartoon shot's
                                                            picture: animate\\PROJECT\\art\\IMAGE (+ speaker masks)
    library.py voice NAME --describe "TEXT" [--seed N]      3 voices to choose from -> voicebank\\_choices\\NAME_1-3.wav

Characters keep the family's drawing style (cast\\family\\cast.py STYLE, minus the family's colours, so hers keep
the colours she asks for) so hers and the family can share a shot. Every round of designs is kept, so she can go back. Their
details live in cast\\mine\\KEY\\character.json and are collected in cast\\mine\\cast.json for place.py.
Images run on the Ryzen's ComfyUI (via the render worker); voice design needs the ROG (the VoiceDesign model).
"""
import argparse, json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("VP_DATA") or HERE
FAMILY = os.path.join(HERE, "cast", "family")
MINE = os.path.join(DATA, "cast", "mine")
CARTOON_BGS = os.path.join(DATA, "cast", "backgrounds")
SET_BGS = os.path.join(DATA, "backgrounds")
CHOICES = os.path.join(DATA, "voicebank", "_choices")
KEY = re.compile(r"^[a-z][a-z0-9_]{0,30}$")
W, H = 768, 1344          # cartoon frames (9:16)
SAMPLE = ("Hi there! It's so nice to finally meet you. You know what? I think today is going to be amazing... "
          "Are you ready? Let's go!")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def style():
    """The family's drawing style without the family's colours: her characters get the colours she describes."""
    sys.path.insert(0, FAMILY)
    from cast import STYLE
    return re.sub(r"\s*warm forest-green and cream family palette,", "", STYLE)


TAIL = "full body, standing, front view, facing the viewer, mouth visible, plain light warm-grey background"
LIKE = (0.42, 0.52, 0.62)      # "more like this one": how far each of the 3 may wander from the design
PICTURE = (0.70, 0.79, 0.88)   # "from my picture": close to her picture ... freer


def gen_image_from(prompt, src, denoise, seed, prefix):
    """Z-Image redrawing a picture (same size as the output) with a prompt: img2img."""
    import vp
    g = vp.wf("vp_02_generate_image.api.json")
    g["57:27"]["inputs"]["text"] = prompt
    g["90"] = {"class_type": "LoadImage", "inputs": {"image": vp.stage(src, os.path.basename(prefix) + "_src.png")}}
    g["91"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["90", 0], "vae": ["57:29", 0]}}
    g.pop("57:13", None)
    g["57:3"]["inputs"].update(seed=seed, denoise=denoise, latent_image=["91", 0])
    g["9"]["inputs"]["filename_prefix"] = prefix
    return vp.comfy(g, "image")["9"][0]


def fit_canvas(src, dst, w=None, h=None):
    """Her picture centred at the cartoon frame size, padded with its own edge colour (so paper doesn't show as a box)."""
    import cv2, numpy as np
    w, h = w or W, h or H
    img = cv2.imread(src)
    if img is None:
        sys.exit("can't read that picture")
    s = min(w * 0.92 / img.shape[1], h * 0.92 / img.shape[0])
    img = cv2.resize(img, (max(1, int(img.shape[1] * s)), max(1, int(img.shape[0] * s))), interpolation=cv2.INTER_AREA)
    edge = np.concatenate([img[0], img[-1], img[:, 0], img[:, -1]])
    out = np.full((h, w, 3), np.median(edge, axis=0).astype(np.uint8), np.uint8)
    y, x = (h - img.shape[0]) // 2, (w - img.shape[1]) // 2
    out[y:y + img.shape[0], x:x + img.shape[1]] = img
    cv2.imwrite(dst, out)


def rounds(d):
    """Round numbers of a character's designs, oldest first (moving an old choices\\ folder into round 1)."""
    old = os.path.join(d, "choices")
    rd = os.path.join(d, "rounds")
    if os.path.isdir(old) and not os.path.isdir(rd):
        c = read_json(os.path.join(d, "character.json"), {}) or {}
        os.makedirs(rd, exist_ok=True)
        shutil.move(old, os.path.join(rd, "001"))
        write_json(os.path.join(rd, "001", "round.json"), {"look": c.get("look", ""), "mode": "words", "seed": c.get("seed")})
    return sorted(int(n) for n in os.listdir(rd) if n.isdigit()) if os.path.isdir(rd) else []


def design(d, pick):
    """'R-K' (or just 'K' for the newest round) -> (round folder, k, path), or exit."""
    m = re.match(r"^(?:(\d{1,3})-)?([123])$", str(pick))
    rs = rounds(d)
    if not m or not rs:
        sys.exit(f"there is no design {pick}")
    r = int(m.group(1) or rs[-1])
    path = os.path.join(d, "rounds", f"{r:03d}", f"{m.group(2)}.png")
    if not os.path.exists(path):
        sys.exit(f"there is no design {pick}")
    return os.path.join(d, "rounds", f"{r:03d}"), int(m.group(2)), path


def char_dir(key, *sub):
    if not KEY.match(key):
        sys.exit(f"bad character name {key}")
    return os.path.join(MINE, key, *sub)


def read_json(p, default=None):
    try:
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def write_json(p, data):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, p)


def rebuild_cast():
    """cast\\mine\\cast.json: every finished character of hers, in place.py's format."""
    chars = {}
    for key in sorted(os.listdir(MINE)) if os.path.isdir(MINE) else []:
        c = read_json(os.path.join(MINE, key, "character.json"))
        if c and KEY.match(key) and os.path.exists(os.path.join(MINE, key, "cutout.png")):
            chars[key] = {"name": c["name"], "look": c.get("drawn_look", c.get("look", "")), "voice": c.get("voice", ""),
                          "height": float(c.get("height", 0.85)),
                          "files": {k: f"{key}/{k}.png" for k in ("model_full", "cutout", "bust")}}
    top = os.path.join(DATA, "cast", "drawn")                # talking characters (newchar.py) can be placed in pictures too
    for key in sorted(os.listdir(top)) if os.path.isdir(top) else []:
        c = read_json(os.path.join(top, key, "character.json"))
        if c and c.get("kept") and KEY.match(key) and key not in chars and os.path.exists(os.path.join(top, key, "rig.json")):
            chars[key] = {"name": c["name"], "look": c.get("look", ""), "voice": c.get("voice", ""), "height": float(c.get("height", 0.85)),
                          "files": {k: f"../drawn/{key}/{k}.png" for k in ("model_full", "cutout", "bust")}}
    write_json(os.path.join(MINE, "cast.json"), {"characters": chars})


# ---------------------------------------------------------------- characters
def cmd_character(a):
    import vp
    d = char_dir(a.key)
    c = read_json(os.path.join(d, "character.json"), {})
    look = a.look or c.get("look") or ""
    if not look and a.mode == "words":
        sys.exit("describe the character first")
    rs = rounds(d)
    r = (rs[-1] if rs else 0) + 1
    out = os.path.join(d, "rounds", f"{r:03d}")
    os.makedirs(out, exist_ok=True)
    prompt = f"{style()}. {look or 'a friendly original cartoon character'}. {TAIL}"
    vp.use("vp_02_generate_image", 3)
    if a.mode == "like":
        _, _, src = design(d, a.src)
        jobs = [(src, LIKE[i]) for i in range(3)]
    elif a.mode == "picture":
        pic = os.path.join(d, "picture.png")
        if not os.path.exists(pic):
            sys.exit("upload a picture first")
        src = os.path.join(out, "_picture.png")
        fit_canvas(pic, src)
        jobs = [(src, PICTURE[i]) for i in range(3)]
    else:
        jobs = [(None, 1.0)] * 3
    for i, (src, dn) in enumerate(jobs):
        log(f"design {i + 1} of 3")
        pre = f"vp/library/{a.key}_r{r}"
        got = vp.gen_image(prompt, W, H, a.seed + i, pre) if src is None else gen_image_from(prompt, src, dn, a.seed + i, pre)
        shutil.copyfile(got, os.path.join(out, f"{i + 1}.png"))
    write_json(os.path.join(out, "round.json"), {"look": look, "mode": a.mode, "from": a.src, "seed": a.seed,
                                                 "made": time.strftime("%Y-%m-%dT%H:%M:%S")})
    c = read_json(os.path.join(d, "character.json"), {}) or c     # the page may have changed it meanwhile
    c.update(seed=a.seed)
    if os.path.exists(os.path.join(d, "cutout.png")):
        c.update(state="ready", changing="choosing")               # stays in use until she picks a new one
    else:
        c.update(state="choosing")
    write_json(os.path.join(d, "character.json"), c)
    log("3 designs ready to choose from")


def matte(src, key):
    import vp, cv2
    g = {"1": {"class_type": "LoadImage", "inputs": {"image": vp.stage(src, f"vp_lib_{key}.png")}},
         "2": {"class_type": "LoadBackgroundRemovalModel", "inputs": {"bg_removal_name": "birefnet.safetensors"}},
         "3": {"class_type": "RemoveBackground", "inputs": {"bg_removal_model": ["2", 0], "image": ["1", 0]}},
         "4": {"class_type": "MaskToImage", "inputs": {"mask": ["3", 0]}},
         "5": {"class_type": "SaveImage", "inputs": {"images": ["4", 0], "filename_prefix": f"vp/library/{key}_mask"}}}
    return cv2.imread(vp.comfy(g, f"cut out {key}")["5"][0], cv2.IMREAD_GRAYSCALE)


def cmd_character_finish(a):
    import vp, cv2, numpy as np
    d = char_dir(a.key)
    c = read_json(os.path.join(d, "character.json"), {})
    full = os.path.join(d, "model_full.png")
    drawn = c.get("look", "")
    if a.pick:
        rdir, k, src = design(d, a.pick)
        shutil.copyfile(src, full)
        drawn = (read_json(os.path.join(rdir, "round.json"), {}) or {}).get("look") or drawn
        a.pick = f"{int(os.path.basename(rdir))}-{k}"
    if not os.path.exists(full):
        sys.exit("pick a design or upload a drawing first")
    vp.use("vp_02_generate_image", 0)          # the cut-out runs on the Ryzen's ComfyUI too
    img = cv2.imread(full)
    if img is None:
        sys.exit("can't read the picture")
    log("cutting the character out of its background")
    m = matte(full, a.key)
    if m.shape != img.shape[:2]:
        m = cv2.resize(m, img.shape[1::-1])
    ys, xs = np.where(m > 20)
    if not len(ys):
        sys.exit("couldn't find a character in that picture: try one with a plain background")
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    cv2.imwrite(os.path.join(d, "cutout.png"), np.dstack([img, m])[y0:y1 + 1, x0:x1 + 1])
    h = y1 - y0
    by1 = y0 + int(h * 0.55)
    cx = (x0 + x1) // 2
    half = int((by1 - y0) * 0.5)
    cv2.imwrite(os.path.join(d, "bust.png"), img[max(0, y0 - 20):by1, max(0, cx - half):min(img.shape[1], cx + half)])
    c = read_json(os.path.join(d, "character.json"), {}) or c
    c.pop("changing", None)
    write_json(os.path.join(d, "character.json"), {**c, "state": "ready", "picked": a.pick or "drawing", "drawn_look": drawn})
    rebuild_cast()
    log("character ready")


# ---------------------------------------------------------------- backgrounds
def keep_earlier(dst):
    """Before a background is painted again, its current picture goes to _earlier\\ so she can go back to it."""
    if os.path.exists(dst):
        e = os.path.join(os.path.dirname(dst), "_earlier")
        os.makedirs(e, exist_ok=True)
        for ext in (".png", ".json"):
            if os.path.exists(dst[:-4] + ext):
                shutil.copyfile(dst[:-4] + ext, os.path.join(e, os.path.basename(dst)[:-4] + ext))


def cmd_background(a):
    import vp
    if not KEY.match(a.name):
        sys.exit(f"bad background name {a.name}")
    vp.use("vp_02_generate_image", 1)
    if a.kind == "cartoon":
        os.makedirs(CARTOON_BGS, exist_ok=True)
        dst = os.path.join(CARTOON_BGS, a.name + ".png")
        prompt = f"2D cartoon background painting, {a.look}, empty scene, no people, flat colors, clean line art, vertical"
        src = vp.gen_image(prompt, W, H, a.seed, "vp/library/bg_" + a.name)
    else:
        os.makedirs(SET_BGS, exist_ok=True)
        dst = os.path.join(SET_BGS, a.name + ".png")
        src = vp.gen_image(a.look + ", empty scene, no people", 1152, 640, a.seed, "vp/backgrounds/" + a.name)
    keep_earlier(dst)
    shutil.copyfile(src, dst)
    write_json(dst[:-4] + ".json", {"look": a.look, "seed": a.seed, "made": time.strftime("%Y-%m-%dT%H:%M:%S"), "by": "performer"})
    log("background ready")


PLAIN_WORDS = set("a an the in of on at to and or with by for from full very extra large big small room place it its is are that this all over up".split())


def room(look, seed, again=False):
    """(name, seed) of the described place, painted into her backgrounds, so it can be picked for any other shot. A place she
    already has with the same words is used again; `again` paints another version and keeps the one she had."""
    have = []
    for f in sorted(os.listdir(CARTOON_BGS)) if os.path.isdir(CARTOON_BGS) else []:
        m = read_json(os.path.join(CARTOON_BGS, f), {}) if f.endswith(".json") else {}
        if m and m.get("look") == look and os.path.exists(os.path.join(CARTOON_BGS, f[:-5] + ".png")):
            have.append((f[:-5], int(m.get("seed", 7))))
    if have and not again:
        return max(have, key=lambda h: h[1])
    seed = max([seed] + [s + 1 for _, s in have])
    words = re.findall(r"[a-z]+", look.lower())
    base = ""
    for w in [w for w in words if w not in PLAIN_WORDS][:4]:         # whole words only: "weathered_wooden_front_porch"
        if len(base) + len(w) > 27:
            break
        base = f"{base}_{w}".strip("_")
    base = base or "my_place"
    name, k = base, 2
    while os.path.exists(os.path.join(CARTOON_BGS, name + ".png")) or os.path.exists(os.path.join(CARTOON_BGS, name + ".json")):
        name, k = f"{base}_{k}", k + 1
    cmd_background(argparse.Namespace(name=name, look=look, kind="cartoon", seed=seed))
    return name, seed


# ---------------------------------------------------------------- a cartoon shot from library pieces
def cmd_shot(a):
    import animate_script
    pdir = os.path.join(DATA, "animate", a.project)
    if not os.path.isfile(os.path.join(pdir, "script.txt")):
        sys.exit(f"no cartoon project {a.project}")
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_ -]{0,60}\.png$", a.image):
        sys.exit("the shot's picture name must end in .png")
    who = [w for w in a.who.split(",") if w]
    if not who:
        sys.exit("pick at least one character")
    cmd = [sys.executable, os.path.join(FAMILY, "place.py"), os.path.join(pdir, "art", a.image)] + who + ["--shot", a.shot,
                                                                                                         "--seed", str(a.seed)]
    place, seed = a.bg or "", a.seed
    if a.draw and not a.bg:
        place, seed = room(a.draw, a.seed, a.again)
    if place:
        bg = os.path.join(CARTOON_BGS, place + ".png")
        if not KEY.match(place) or not os.path.exists(bg):
            sys.exit(f"no cartoon background {place}")
        cmd += ["--bg", bg]
    art = os.path.join(pdir, "art")
    stem = os.path.splitext(a.image)[0]
    made = os.path.join(art, stem + ".made.json")
    keep = os.path.join(pdir, "work", "_old", time.strftime("%Y%m%d-%H%M%S"), "art")
    # the old picture, its record and its speaker masks (art\STEM_KEY.png) go to _old: masks of characters
    # no longer in the shot would otherwise be left behind
    olds = [a.image, stem + ".made.json"] + [f for f in (os.listdir(art) if os.path.isdir(art) else [])
                                             if f.startswith(stem + "_") and re.match(r"^[A-Z][A-Z0-9_]*\.png$", f[len(stem) + 1:])]
    for f in olds:
        if os.path.exists(os.path.join(art, f)):
            os.makedirs(keep, exist_ok=True)
            shutil.copy2(os.path.join(art, f), os.path.join(keep, f))
            if f != a.image:
                os.remove(os.path.join(art, f))
    log("placing " + ", ".join(who))
    r = subprocess.run(cmd, cwd=FAMILY, env=dict(os.environ))
    if r.returncode:
        sys.exit("placing the characters failed")
    write_json(made, {"who": who, "bg": a.bg or "", "draw": a.draw or "", "shot": a.shot, "place": place, "seed": seed,
                      "made": time.strftime("%Y-%m-%dT%H:%M:%S")})
    _, shots = animate_script.parse(pdir)
    animate_script.redo_shots(pdir, [i for i, sh in enumerate(shots, 1) if sh["image"] == a.image])
    log("shot picture ready")


# ---------------------------------------------------------------- voices
def cmd_voice(a):
    if not KEY.match(a.name):
        sys.exit(f"bad voice name {a.name}")
    import animate
    os.makedirs(CHOICES, exist_ok=True)
    outs = [os.path.join(CHOICES, f"{a.name}_{k}.wav") for k in (1, 2, 3)]
    job = {"instruct": a.describe, "text": SAMPLE, "outs": outs, "seed": a.seed}
    path = os.path.join(CHOICES, f"_{a.name}.json")
    write_json(path, job)
    r = subprocess.run([animate.TTS_PY, os.path.join(HERE, "tts_helper.py"), "design", path], capture_output=True, text=True)
    os.remove(path)
    if r.returncode:
        sys.exit("voice design failed:\n" + r.stderr[-2000:])
    for o in outs:
        with open(o[:-4] + ".txt", "w", encoding="utf-8") as fh:
            fh.write(SAMPLE)
    write_json(os.path.join(CHOICES, f"{a.name}.json"), {"describe": a.describe, "seed": a.seed})
    log("3 voices ready to choose from")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("character"); p.add_argument("key"); p.add_argument("--look"); p.add_argument("--seed", type=int, default=101)
    p.add_argument("--mode", choices=["words", "like", "picture"], default="words"); p.add_argument("--from", dest="src")
    p = sp.add_parser("character-finish"); p.add_argument("key"); p.add_argument("--pick")
    p = sp.add_parser("background"); p.add_argument("name"); p.add_argument("--look", required=True)
    p.add_argument("--for", dest="kind", choices=["cartoon", "set"], default="cartoon"); p.add_argument("--seed", type=int, default=7)
    p = sp.add_parser("shot"); p.add_argument("project"); p.add_argument("--image", required=True); p.add_argument("--who", required=True)
    p.add_argument("--bg"); p.add_argument("--draw"); p.add_argument("--shot", choices=["full", "bust"], default="full")
    p.add_argument("--seed", type=int, default=7); p.add_argument("--again", action="store_true")
    p = sp.add_parser("voice"); p.add_argument("name"); p.add_argument("--describe", required=True); p.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    {"character": cmd_character, "character-finish": cmd_character_finish, "background": cmd_background,
     "shot": cmd_shot, "voice": cmd_voice}[a.cmd](a)


if __name__ == "__main__":
    main()
