"""Draws a storyboard with stage.py: the family's own art, on this computer. stage.py uses the graphics card if it has room, and the processor if not.

    python stage_job.py render PROJECT        (the studio's animate_stage job; any Python 3)

Reads animate\\PROJECT\\scene.json. Everything it makes goes in work\\stage, which the ROG queue never copies:
    <shot id>.mp4 / .wav / .json    a finished shot, reused until its words, voices, place or art change
    film.mp4 / film.json            the whole cartoon with captions, and the storyboard version it was made from
The ROG's film (PROJECT_final.mp4) and its shots are never touched.
"""
import argparse, hashlib, json, os, re, shutil, subprocess, sys, time, wave

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("VP_ROOT") or os.path.dirname(HERE)
sys.path.insert(0, HERE)
import animate_script, release_guard, scene  # noqa: E402  (same folder, standard library only)

TTS_PY = os.path.join(os.environ.get("VP_TTS_DIR") or os.path.join(ROOT, "tts"), "venv", "Scripts", "python.exe")
SPEECH = os.environ.get("VP_SPEECH_DIR") or os.path.join(ROOT, "selftape")
FPS, RATE = 30, 24000


def at_once():
    """How many pieces to draw at once: each needs about 1.6 GB of memory and reserves 3.2, and the studio keeps some for itself."""
    if os.environ.get("VP_STAGE_PARTS"):
        return os.environ["VP_STAGE_PARTS"]
    try:
        import ctypes

        class Mem(ctypes.Structure):
            _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(k, ctypes.c_ulonglong) for k in ("ram", "ram_free", "total", "left", "v", "v_free", "x")]
        m = Mem()
        m.size = ctypes.sizeof(m)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            return "2"
        return str(max(1, min(4, int((m.ram_free / 2 ** 30 - 2) / 1.6), int((m.left / 2 ** 30 - 2.5) / 3.2))))
    except (AttributeError, OSError):
        return "2"


def say(text):
    print(text, flush=True)                          # the last line shows on the page as the job's progress


def fingerprint(plan, paths):
    h = hashlib.sha256(json.dumps(plan, sort_keys=True).encode())
    for p in paths:
        with open(p, "rb") as fh:
            h.update(hashlib.sha256(fh.read()).digest())
    return h.hexdigest()


def helper(*args):
    """The two small picture steps below need Pillow, which only the voice environment has."""
    r = subprocess.run([TTS_PY, "-B", os.path.join(HERE, "stage_job.py"), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        sys.exit(r.stderr[-1500:])
    return r.stdout


def reach(names):
    """How far each drawing goes left and right of the character's middle, in art pixels: {"performer/tada": [431, 450]}."""
    from PIL import Image
    out = {}
    for n in names:
        who, pose = n.split("/")
        im = Image.open(scene.art(HERE, who, None if pose == "rest" else pose)).convert("RGBA")
        box = im.getchannel("A").point(lambda v: 255 * (v > 128)).getbbox()
        out[n] = [im.width / 2 - box[0], box[2] - im.width / 2]
    return out


def place(src, dst, close):
    """The Library picture on the canvas stage.py expects. stage.py keeps a wide margin for big camera moves and would show
    only the middle of the picture; these shots barely move, so nearly all of it can be seen. Closer shots see less of it."""
    import numpy as np
    from PIL import Image
    im = Image.open(src).convert("RGB")
    w, h = (1380, 2400) if close else (1110, 1950)
    k = max(w / im.width, h / im.height)
    im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
    x, y = (im.width - w) // 2, (im.height - h) // 2 if not close else (im.height - h) // 3
    a = np.asarray(im.crop((x, y, x + w, y + h)))
    l, t = (1720 - w) // 2, (2560 - h) // 2
    Image.fromarray(np.pad(a, ((t, 2560 - h - t), (l, 1720 - w - l), (0, 0)), mode="edge")).save(dst)


def plan(project):
    """[(shot, stage.py's scene, fingerprint)] for the whole cartoon, or a clear reason why not."""
    d = os.path.join(HERE, "animate", project)
    _, shots = animate_script.parse(d)
    if not shots:
        sys.exit("Add a shot first.")
    doc = scene.read(d)
    if not scene.matches(doc, shots):
        sys.exit("The storyboard needs saving again. Open it, change anything, and let it save.")
    doc = scene.with_places(doc, d, HERE)
    people, out, bad = scene.cast(HERE), [], []
    used = sorted({f"{k}/{p}" for s in doc["shots"] if all(c in people for c in s["who"]) for k, ps in scene.drawings(s, people).items() for p in ps})
    sizes = json.loads(helper("reach", *used)) if used else {}
    for n, (s, sh) in enumerate(zip(doc["shots"], shots), 1):
        wavs = [l["wav"] for l in sh["lines"]]
        why = scene.problems(s, wavs, people, HERE)
        if why:
            bad.append(f"Shot {n}: {'; '.join(why)}.")
            continue
        far = {k: [max(sizes[f"{k}/{v}"][n] for v in ps) for n in (0, 1)] for k, ps in scene.drawings(s, people).items()}
        p = scene.compile_shot(s, wavs, people, animate_script.shot_seconds(sh), far)
        # the audio's place on disk doesn't matter, its sound does: moving a line renumbers its file
        look = p | {"lines": [{k: v for k, v in l.items() if k != "wav"} for l in p["lines"]]}
        art = os.path.join(HERE, "cast", "backgrounds", p["set"])
        out.append((s, p, fingerprint(look, wavs + [art] + scene.files(HERE, s["who"]) + [__file__])))
    if bad:
        sys.exit(" ".join(bad))
    return d, out


def draw(work, shot, p, key):
    """One shot. Finished files appear together, the record last, so a stopped job never leaves half a shot in use."""
    base = os.path.join(work, shot["id"])
    tmp = base + ".making"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    with open(os.path.join(tmp, "scene.json"), "w", encoding="utf-8") as fh:
        json.dump(p | {"set": os.path.join(tmp, "place.png")}, fh, ensure_ascii=False)
    helper("place", os.path.join(HERE, "cast", "backgrounds", p["set"]), os.path.join(tmp, "place.png"), "close" if scene.closer(shot["who"], shot["framing"]) else "full")
    r = subprocess.run([TTS_PY, "-B", os.path.join(HERE, "stage.py"), os.path.join(tmp, "scene.json"), os.path.join(tmp, "out.mp4"),
                        "--cast", os.path.join(HERE, "cast", "family"), "--speech", SPEECH, "--parts", at_once(), "--work", tmp],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    if r.returncode or not os.path.isfile(os.path.join(tmp, "out.mp4")):
        sys.exit((r.stdout + r.stderr)[-1500:] or "stage.py stopped")
    with open(os.path.join(tmp, "timeline.json"), encoding="utf-8") as fh:
        tl = json.load(fh)
    frames = int(tl["len"] * FPS)
    if os.path.exists(base + ".json"):
        os.remove(base + ".json")
    os.replace(os.path.join(tmp, "out.mp4"), base + ".mp4")
    os.replace(os.path.join(tmp, "scene.wav"), base + ".wav")
    record = {"key": key, "frames": frames, "spans": [[a, b] for _, a, b in tl["spans"]],
              "words": [[w["start"] for w in tl["said"].get(who, []) if a - .01 <= w["start"] <= b + .01] for who, a, b in tl["spans"]]}
    on = re.search(r"drawing on the ([a-z ]+) in (\d+) parts", r.stdout)
    if on:
        record["on"] = "processor" if "could not finish" in r.stdout else on[1]
    with open(base + ".json", "w", encoding="utf-8") as fh:
        json.dump(record, fh)
    shutil.rmtree(tmp, ignore_errors=True)
    return record


def finished(work, shot, key):
    try:
        with open(os.path.join(work, shot["id"] + ".json"), encoding="utf-8") as fh:
            r = json.load(fh)
    except (OSError, ValueError):
        return None
    return r if r.get("key") == key and all(os.path.isfile(os.path.join(work, shot["id"] + e)) for e in (".mp4", ".wav")) else None


def clock(t):
    cs = round(t * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def join(work, done):
    """Every shot in order, with one continuous soundtrack cut to exact frames, and captions a phrase at a time."""
    tmp = os.path.join(work, "film.making")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    subs, t = [], 0.0
    with wave.open(os.path.join(tmp, "film.wav"), "wb") as out, open(os.path.join(tmp, "list.txt"), "w", encoding="utf-8") as lst:
        out.setnchannels(1), out.setsampwidth(2), out.setframerate(RATE)
        for shot, r in done:
            with wave.open(os.path.join(work, shot["id"] + ".wav"), "rb") as w:
                if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, RATE):
                    sys.exit("A shot's sound is in an unexpected format.")
                want = r["frames"] * RATE // FPS
                snd = w.readframes(want)
            out.writeframes(snd + b"\0" * (want * 2 - len(snd)))
            lst.write(f"file '../{shot['id']}.mp4'\n")
            for n, ((a, b), l) in enumerate(zip(r["spans"], shot["lines"])):
                subs += [(t + x, t + y, words) for x, y, words in animate_script.captions(l["text"], a, b, (r.get("words") or {n: ()})[n])]
            t += r["frames"] / FPS
    with open(os.path.join(tmp, "captions.ass"), "w", encoding="utf-8") as f:
        f.write("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n\n"
                "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
                "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
                "Alignment, MarginL, MarginR, MarginV, Encoding\n"
                "Style: Cap,Arial Black,64,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,6,2,"
                "2,80,80,330,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
        for a, b, text in subs:                      # braces and backslashes are commands in this format
            f.write(f"Dialogue: 0,{clock(a)},{clock(b)},Cap,,0,0,0,,{text.replace(chr(92), '/').replace('{', '(').replace('}', ')')}\n")
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", "list.txt", "-i", "film.wav", "-map", "0:v", "-map", "1:a",
                        "-vf", f"setpts=N/{FPS}/TB,subtitles=captions.ass", "-r", str(FPS), "-c:v", "libx264", "-crf", "17", "-preset", "medium", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "film.mp4"], cwd=tmp, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        sys.exit(r.stderr[-1500:])
    return tmp, t


ROUNDS, SETTLE = 4, float(os.environ.get("VP_STAGE_SETTLE", "8"))      # changes are saved a moment after she makes them


def render(project):
    """Draw it. When the cartoon is changed meanwhile, only the shots that changed are drawn again."""
    begun, base, made = time.time(), os.path.join(HERE, "animate", project), 0
    job = json.loads(os.environ.get("VP_STAGE_JOB", "{}")) or \
        {"kind": "animate_stage", "project": project, "source_revision": release_guard.revision(base)}
    if job.get("project") != project:
        raise ValueError("The request does not match this storyboard")
    release_guard.check(HERE, job)
    for left in range(ROUNDS, 0, -1):
        result = attempt(project, job, begun, made, left > 1)
        if isinstance(result, dict):
            return say(f"Finished: {result['seconds']:.1f} s of cartoon, {result['drawn']} shots drawn, in {result['took']:.0f} s")
        made = result
        say("The cartoon was changed. Drawing the changes")
        time.sleep(SETTLE)
        job = job | {"source_revision": release_guard.revision(base)}
        release_guard.check(HERE, job)          # the project it belongs to may have been put away


def attempt(project, job, begun, made, again):
    """The film's record, or (while there is another round) how many shots have been drawn so far when the cartoon was changed."""
    inputs = {"inputs": release_guard.input_files(HERE, project)}
    d, shots = plan(project)
    work, done = os.path.join(d, "work", "stage"), []
    os.makedirs(work, exist_ok=True)
    for n, (shot, p, key) in enumerate(shots, 1):
        r = finished(work, shot, key)
        if not r:
            say(f"Drawing shot {n} of {len(shots)}")
            r, made = draw(work, shot, p, key), made + 1
        done.append((shot, r))
    say("Putting it together")
    tmp, length = join(work, done)
    # nothing she changed meanwhile may be hidden by a film made from the older version (finished shots are kept)
    try:
        if release_guard.revision(os.path.join(HERE, "animate", project)) != job["source_revision"]:
            raise ValueError("The cartoon kept changing while it was drawn. The finished shots are kept: make the drawn version again when you are done.")
        release_guard.check_inputs(HERE, inputs)
    except ValueError:
        if again:
            return made
        raise
    release_guard.check(HERE, job)
    record = {"revision": job["source_revision"], "seconds": round(length, 2), "drawn": made, "took": round(time.time() - begun, 1)}
    if os.path.exists(os.path.join(work, "film.json")):
        os.remove(os.path.join(work, "film.json"))
    os.replace(os.path.join(tmp, "film.mp4"), os.path.join(work, "film.mp4"))
    with open(os.path.join(work, "film.json"), "w", encoding="utf-8") as fh:
        json.dump(record, fh)
    shutil.rmtree(tmp, ignore_errors=True)
    return record


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["render", "reach", "place"])      # reach and place: this program's own helpers
    ap.add_argument("what", nargs="+")
    a = ap.parse_args()
    try:
        if a.cmd == "render":
            render(a.what[0])
        elif a.cmd == "reach":
            print(json.dumps(reach(a.what)))
        else:
            place(a.what[0], a.what[1], a.what[2] == "close")
    except ValueError as e:
        sys.exit(str(e))
