"""Studio jobs: what the Self-Tape Studio page starts, run on the studio's home machine (the Ryzen).

Light jobs run here, one at a time, in a background thread of the studio (app.py):
    take check, put me in a set (asset + background swap), Blender set, new cartoon project, stitch.
Heavy jobs go to the ROG queue (rogqueue.py), and their results come home here when the ROG has finished.

Jobs are small JSON files in <root>\\studio-jobs\\{waiting,running,done,failed}. Only the kinds below are run, with
names and options checked against fixed patterns, both when a job is submitted and again when it is picked up.

    python studio_jobs.py submit bgswap --take test10 --background palace
    python studio_jobs.py list
"""
import glob, json, os, re, socket, subprocess, sys, threading, time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("VP_ROOT") or os.path.dirname(HERE)
JROOT = os.environ.get("VP_STUDIO_JOBS") or os.path.join(ROOT, "studio-jobs")
STATES = ("waiting", "running", "done", "failed")
PY = os.path.join(ROOT, "tools", "eval-venv", "Scripts", "python.exe")
sys.path.insert(0, HERE)
import rogqueue as Q  # noqa: E402  (same folder)

NAME, NUM = Q.NAME, Q.NUM
EXISTS = {  # what a name must point at in the projects
    "take": lambda v: os.path.isdir(os.path.join(HERE, "takes", v, "source")),
    "background": lambda v: os.path.exists(os.path.join(HERE, "backgrounds", v + ".png")),
    "project": lambda v: os.path.isdir(os.path.join(HERE, "animate", v)),
    "actor": lambda v: os.path.isdir(os.path.join(HERE, "actors", v)),
    "clip": lambda v: bool(glob.glob(os.path.join(HERE, "actors", "*", "takes", v + ".*"))),  # a take in her library
    "out": lambda v: True,
    "character": lambda v: bool(re.match(Q.KEY, v)) and os.path.isdir(os.path.join(HERE, "cast", "mine", v)),
    "drawn": lambda v: bool(re.match(Q.KEY, v)),
    "bgname": lambda v: bool(re.match(Q.KEY, v)),
    "edit": lambda v: bool(re.fullmatch(r"[a-f0-9]{32}", v)) and os.path.isdir(os.path.join(HERE,"edits",v)),
    "export": lambda v: bool(re.fullmatch(r"[a-f0-9]{32}", v)),
}
IMAGE = r"^[A-Za-z0-9][A-Za-z0-9_ -]{0,60}\.png$"
WHO = r"^[a-z][a-z0-9_]{0,30}(,[a-z][a-z0-9_]{0,30}){0,3}$"
# kind -> names it needs, allowed options, the commands (run with the pipeline python, in the pipeline folder),
# what it's called on the page, and where its result lands (relative to the pipeline folder)
LOCAL = {
    "editor_export": {"needs": ["edit", "export"], "opts": {},
                      "steps": [["studio_edit.py", "render", "{edit}", "{export}"]],
                      "what": "Creative rough cut", "result": "edits/{edit}/exports/{export}.mp4"},
    "take_check": {"needs": ["actor"], "opts": {"force": None},
                   "steps": [["actor.py", "check", "{actor}", "*opts"]],
                   "what": "take check", "result": "actors/{actor}/report.html"},
    "put_in_set": {"needs": ["take", "background"], "opts": {"harmonize": NUM},
                   "steps": [["vp.py", "asset", "--take", "{take}"],
                             ["vp.py", "bgswap", "--take", "{take}", "--background", "{background}", "*opts"]],
                   "what": "put me in a set", "result": "takes/{take}/bgswap/{take}_{background}.mp4"},
    "bgswap": {"needs": ["take", "background"], "opts": {"harmonize": NUM},
               "steps": [["vp.py", "bgswap", "--take", "{take}", "--background", "{background}", "*opts"]],
               "what": "background swap", "result": "takes/{take}/bgswap/{take}_{background}.mp4"},
    "asset_here": {"needs": ["take"], "opts": {},
                   "steps": [["vp.py", "asset", "--take", "{take}"]],
                   "what": "performance asset", "result": "takes/{take}/asset/performance_alpha.mov"},
    "set": {"needs": ["name", "take"], "opts": {"light": r"^(day|evening|night)$"},
            "steps": [["vp.py", "set", "--name", "{name}", "--take", "{take}", "*opts"]],
            "what": "Blender set", "result": "backgrounds/{name}.png"},
    "take_preview": {"needs": ["actor", "clip"], "opts": {},
                     "steps": [["actor.py", "preview", "{actor}", "{clip}"]],
                     "what": "playable copy", "result": "actors/{actor}/analysis/{clip}.preview.mp4"},
    "take_card": {"needs": ["actor", "clip"], "opts": {"force": None},
                  "steps": [["actor.py", "card", "{actor}", "{clip}", "*opts"]],
                  "what": "check card", "result": "actors/{actor}/stills/{clip}.jpg"},
    "casting_copy": {"needs": ["actor", "clip", "out"], "opts": {"start": NUM, "end": NUM},
                     "steps": [["actor.py", "export", "{actor}", "{clip}", "--out", "{out}", "*opts"]],
                     "what": "casting copy", "result": "actors/{actor}/casting/{out}.mp4"},
    "set_from_clip": {"needs": ["actor", "clip", "background"], "opts": {"harmonize": NUM},
                      "steps": [["actor.py", "prep", "{actor}", "{clip}"],
                                ["studio_jobs.py", "submit", "put_in_set", "--take", "{clip}", "--background", "{background}", "*opts"]],
                      "what": "get ready for a set", "result": None},
    "character_make": {"needs": ["character"], "opts": {"look": Q.TEXT, "seed": Q.INT, "mode": r"^(words|like|picture)$",
                                                       "from": r"^\d{1,3}-[123]$"},
                       "steps": [["library.py", "character", "{character}", "*opts"]],
                       "what": "new character designs", "result": None},
    "character_draw_here": {"needs": ["drawn"], "opts": Q.KINDS["character_draw"]["opts"],     # rogqueue's job, drawn on this computer
                            "steps": [["newchar_job.py", "{drawn}", "--here", "*opts"]],
                            "what": "talking character", "result": None},
    "character_finish": {"needs": ["character"], "opts": {"pick": r"^(\d{1,3}-)?[123]$"},
                         "steps": [["library.py", "character-finish", "{character}", "*opts"]],
                         "what": "finish character", "result": "cast/mine/{character}/cutout.png"},
    "background_make": {"needs": ["bgname"], "opts": {"look": Q.TEXT, "for": r"^(cartoon|set)$", "seed": Q.INT},
                        "steps": [["library.py", "background", "{bgname}", "*opts"]],
                        "what": "new background", "result": None},
    "place_shot": {"needs": ["project"], "opts": {"image": IMAGE, "who": WHO, "bg": Q.KEY, "draw": Q.TEXT,
                                                  "shot": r"^(full|bust)$", "seed": Q.INT, "again": None},
                   "steps": [["library.py", "shot", "{project}", "*opts"]],
                   "what": "shot picture", "result": None},
    "animate_new": {"needs": ["project"], "opts": {},
                    "steps": [["animate.py", "new", "{project}"]],
                    "what": "new cartoon project", "result": "animate/{project}/script.txt"},
    "animate_stitch": {"needs": ["project"], "opts": {},
                       "steps": [["animate.py", "stitch", "{project}"]],
                       "what": "finish cartoon", "result": "animate/{project}/{project}_final.mp4"},
    "animate_stage": {"needs": ["project"], "opts": {},
                      "steps": [["stage_job.py", "render", "{project}"]],
                      "what": "drawn cartoon", "result": "animate/{project}/work/stage/film.mp4"},
}
NEW_NAMES = {("animate_new", "project")}   # names that must NOT exist yet
ROG_KINDS = set(Q.KINDS)                   # animate_render, animate_voices, swap, asset (long ones)
import studio_rates
RYZEN_MAX_MIN = studio_rates.MAX_MIN  # asset jobs estimated over this go to the ROG


DRAWING = ("diffusion_models/flux-2-klein-4b.safetensors", "vae/flux2-klein-vae.safetensors",
           "text_encoders/qwen_3_4b.safetensors", "checkpoints/sam3.1_multiplex_fp16.safetensors")


def can_draw_here():
    """Whether new talking characters are drawn on this computer (the Ryzen, once it has the models). Otherwise the ROG draws them."""
    models = os.path.join(ROOT, "ComfyUI-v0.46.0", "ComfyUI", "models")
    return os.path.isdir(os.path.join(ROOT, "render-queue")) and all(os.path.isfile(os.path.join(models, m)) for m in DRAWING)


RENDER_KINDS = {"put_in_set", "bgswap", "set", "asset_here", "character_make", "character_finish", "background_make",
                "place_shot"}   # these need the Ryzen's render worker
RENDER_TASK = "Studio Render Worker"


def render_worker_age():
    """Seconds since the Ryzen render worker's last heartbeat (None if it has never run)."""
    base = ROOT if os.path.isdir(os.path.join(ROOT, "render-queue")) else os.path.dirname(Q.QROOT)  # the Ryzen's root
    rq = os.path.join(base, "render-queue")
    try:
        with open(os.path.join(rq, "worker.json"), encoding="utf-8-sig") as fh:
            t = json.load(fh)["time"]
        return time.time() - datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp()
    except (OSError, ValueError, KeyError):
        return None


def ensure_render_worker(wait=90):
    """On the Ryzen: start the render worker's sign-in task if its heartbeat has stopped. True when it's alive."""
    age = render_worker_age()
    if age is not None and age < 60:
        return True
    if not os.path.isdir(os.path.join(ROOT, "render-queue")):
        return False                               # not on the Ryzen: nothing to start from here
    subprocess.run(["schtasks", "/Run", "/TN", RENDER_TASK], capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    for _ in range(wait // 5):
        time.sleep(5)
        age = render_worker_age()
        if age is not None and age < 60:
            return True
    return False


def now():
    return datetime.now().isoformat(timespec="seconds")


def validate(j):
    kind = j.get("kind")
    if kind not in LOCAL:
        raise ValueError(f"unknown job kind {kind!r}")
    spec = LOCAL[kind]
    for n in spec["needs"]:
        v = j.get(n)
        if not isinstance(v, str) or not re.match(NAME, v):
            raise ValueError(f"{n} must be letters, numbers, - or _")
        check = EXISTS.get(n)
        if (kind, n) in NEW_NAMES:
            if check and check(v):
                raise ValueError(f"{v} already exists")
        elif check and not check(v):
            raise ValueError(f"no {n} called {v}")
    if kind == "editor_export" and not os.path.isfile(os.path.join(HERE,"edits",j["edit"],"exports",j["export"]+".json")):
        raise ValueError("Edit export snapshot unavailable")
    opts = j.get("opts") or {}
    if not isinstance(opts, dict):
        raise ValueError("bad options")
    for k, v in opts.items():
        if k not in spec["opts"]:
            raise ValueError(f"option {k} isn't allowed for {kind}")
        pat = spec["opts"][k]
        if pat is None:
            if v is not True:
                raise ValueError(f"{k} is a yes/no option")
        elif not isinstance(v, str) or not re.match(pat, v):
            raise ValueError(f"bad value for {k}")
    return spec


def commands(j):
    spec = validate(j)
    out = []
    for step in spec["steps"]:
        cmd = []
        for part in step:
            if part == "*opts":
                for k, v in (j.get("opts") or {}).items():
                    cmd += [f"--{k}"] + ([] if v is True else [v])
            else:
                cmd.append(part.format(**{n: j[n] for n in spec["needs"]}))
        out.append(cmd)
    return out


def label(j):
    if j.get("kind") == "casting_copy" and str(j.get("out", "")).endswith("_Slate"):
        return "Slate file: " + str(j.get("clip", "?"))
    if j.get("kind") == "character_draw_here":
        return Q.label(j | {"kind": "character_draw"})      # the page looks for one name, wherever it is drawn
    if j.get("kind") in LOCAL:
        spec = LOCAL[j["kind"]]
        shown = [n for n in spec["needs"] if n not in ("actor", "out")]
        return spec["what"].capitalize() + ": " + ", ".join(str(j.get(n, "?")) for n in shown)
    return Q.label(j)


def home_names(t):
    """The computers by the names the family uses, in anything shown on a page. File names and settings keep the real ones."""
    t = re.sub(r"\b(?:[Tt]he )?ROG\b", "Dad\u2019s Laptop", str(t or ""))
    return re.sub(r"\b([Tt]he )?Ryzen\b", lambda m: (m.group(1) or "") + "Family Desktop", t)


# Seconds each kind of job usually takes here, until this computer has done a few of its own.
USUAL = {"place_shot": 8, "place_shot paint": 150, "background_make": 150, "character_make": 300, "character_finish": 60, "character_draw_here": 560,
         "character_draw_here again": 90, "take_card": 60, "take_preview": 60, "casting_copy": 60, "editor_export": 120, "animate_stage": 120,
         "animate_stitch": 60, "bgswap": 900, "asset_here": 900, "set": 600, "set_from_clip": 60}
_took = {}      # finished job file -> (what it was, seconds): they never change


def _what(j):
    o = j.get("opts") or {}
    return j.get("kind", "") + (" paint" if j.get("kind") == "place_shot" and o.get("draw") else " again" if j.get("kind") == "character_draw_here" and o.get("again") else "")


def usual(j):
    """About how many seconds this job takes: the middle of the last five like it, or a first guess."""
    for p in jobs("done")[-60:]:
        if p not in _took:
            d = read(p) or {}
            _took[p] = (_what(d), d.get("duration_s"), d.get("size_s"))
    if j.get("size_s"):                                   # a long cartoon takes longer than a short one
        r = sorted([s / z for k, s, z in _took.values() if k == _what(j) and s and z][-5:])
        return round(j["size_s"] * (r[len(r) // 2] if r else 1))
    mine = sorted([s for k, s, _ in _took.values() if k == _what(j) and s and not (k == "place_shot paint" and s < 20)][-5:])   # a place she already had is quick
    return mine[len(mine) // 2] if mine else USUAL.get(_what(j), 60)


def gone_by(iso):
    try:
        t = datetime.fromisoformat(iso)
        return max(0, round((datetime.now(t.tzinfo) - t).total_seconds()))
    except (TypeError, ValueError):
        return 0


def page(j):
    """Where on the site to carry on with what a job made."""
    if j.get("project"):
        return "/#project/" + j["project"]
    if j.get("clip") or j.get("take"):
        return "/#take/" + (j.get("clip") or j["take"])
    if j.get("edit"):
        return "/edit?edit=" + j["edit"] + ("&film=1" if j.get("export") else "")
    return "/#library" if any(j.get(n) for n in ("drawn", "character", "bgname", "voice")) else ""


def titled(j, text):
    """A job's label with the cartoon's or the edit's own title in place of its folder name."""
    if j.get("export"):
        plan = os.path.join(Q.DATA, "edits", str(j.get("edit")), "plan.json")
        return "Film: " + str((((read(plan) if os.path.isfile(plan) else None) or {}).get("plan") or {}).get("title") or "your edit")
    name = str(j.get("project") or "")
    meta = os.path.join(Q.DATA, "animate", name, "make.json")
    title = (read(meta) or {}).get("title") if name and os.path.isfile(meta) else ""
    return text.replace(name, title) if title else text.replace("_", " ")


def part(note):
    """How far a job says it is: "Drawing shot 2 of 5" is [0.2, 0.2], what is finished and how big one piece is."""
    m = re.search(r"\b(\d{1,3}) of (\d{1,3})\s*$", re.sub(r"^step \d+/\d+:\s*", "", str(note or "")).strip())
    n, all_ = (int(m[1]), int(m[2])) if m else (0, 0)
    return [round((n - 1) / all_, 4), round(1 / all_, 4)] if 1 <= n <= all_ else None


def progress(note):
    """A running job's last printed line, without the step counter, clock and folder names."""
    t = re.sub(r"^step \d+/\d+:\s*", "", str(note or ""))
    t = re.sub(r"^\[?\d\d:\d\d:\d\d\]?\s*", "", t).strip()
    return "" if re.search(r"[A-Za-z]:\\|/[a-z_]+/|\\\\|Error|^\W|==", t) else home_names(t)


# {pc} is the computer the job ran on.
PLAIN = (
    (r"out of memory|OutOfMemoryError|Allocation on device|CUBLAS_STATUS_ALLOC_FAILED|cudaMalloc",
     "The graphics card ran out of memory.",
     "Close games, videos and other AI apps on {pc}, then press Try again. Anything already finished is kept."),
    (r"paging file is too small|MemoryError|Unable to allocate|DefaultCPUAllocator|not enough memory",
     "The computer ran out of memory.",
     "Close other programs on {pc} (games, browsers with lots of tabs), then press Try again."),
    (r"not enough space on the disk|No space left on device|Errno 28\b",
     "The disk is full.",
     "Ask a grown-up to free some space on {pc}, then press Try again."),
    (r"render worker isn't running|ComfyUI is not running|ComfyUI did not start",
     "The renderer wasn't running and wouldn't start.",
     "Press Try again in a minute. If it still won't start, ask a grown-up to check {pc}."),
    (r"ComfyUI lost|ComfyUI stopped answering|ComfyUI exited|no heartbeat from the Ryzen worker",
     "The renderer stopped partway through.",
     "Press Try again: it starts the renderer again. Anything already finished is kept."),
    (r"was given up after running|timed out waiting for the Ryzen",
     "This ran far too long, so it was stopped.",
     "Press Try again once. If it happens again, ask a grown-up to check {pc}."),
    (r"cancelled in ComfyUI|execution_interrupted",
     "Someone cancelled this on {pc}.",
     "Press Try again to run it."),
    (r"FileNotFoundError|No such file or directory|cannot find the (file|path) specified",
     "A file it needed is missing.",
     "If a take or picture was deleted or renamed, put it back, or start again from the take."),
)
TECHNICAL = r"Traceback|Error\b|Exception|exited with code|\(exit -?\d+\)|in node |File \"|VP_ON="   # not plain words


def explain(error, detail="", where="here"):
    """{"plain", "hint", "detail"} for a failed job. detail is the end of the job's log; where is "here" (the Ryzen,
    where the studio runs) or "rog". An error already in plain words is shown as it is."""
    error, detail = (error or "").strip(), (detail or "").strip()
    raw = "\n".join(x for x in (error, detail) if x)
    pc = home_names("the ROG" if where == "rog" else "the Ryzen")
    error, detail = home_names(error), home_names(detail)
    for pattern, what, todo in PLAIN:
        if re.search(pattern, raw, re.I):
            return {"plain": what.format(pc=pc), "hint": todo.format(pc=pc), "detail": raw[-1500:]}
    if re.search(TECHNICAL, raw):
        return {"plain": "Something went wrong partway through.",
                "hint": "Press Try again. If it fails again, show a grown-up the details.", "detail": raw[-1500:]}
    said = error or detail     # a sentence, as the other rows read
    if said:
        said = said[0].upper() + said[1:] + ("" if said[-1] in ".!?" else ".")
    return {"plain": said, "hint": "", "detail": detail if error else ""}


def log_tail(jid, n=1500):
    """What the last step of a job printed (its log keeps every try; the runner starts each step with ===)."""
    try:
        with open(os.path.join(JROOT, "logs", jid + ".log"), "rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 8000))
            t = fh.read().decode("utf-8", "replace").replace("\r\n", "\n")
    except OSError:
        return ""
    if "\n=== " in t:
        t = t.rsplit("\n=== ", 1)[1].partition("\n")[2]
    return t.strip()[-n:]


def result_path(j):
    spec = LOCAL.get(j.get("kind"))
    if not spec or not spec.get("result"):
        return None
    return spec["result"].format(**{n: j.get(n, "") for n in spec["needs"]})


def path(state, jid=""):
    return os.path.join(JROOT, state, jid + ".json" if jid else "")


def read(p):
    for _ in range(4):
        try:
            with open(p, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            time.sleep(0.2)
    return None


def write(p, j):
    """Windows won't replace a record while a page is reading it: like the laptop's queue, this waits a moment and tries again."""
    Q.write_json(p, j)


def patiently(do, *a):
    """Windows won't move or remove a record while a page is reading it: wait a moment and try again, up to half a second."""
    for wait in (.05, .1, .15, .2, None):
        try:
            return do(*a)
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def jobs(state):
    return sorted(glob.glob(os.path.join(JROOT, state, "*.json")))


def asset_ready(take):
    """Every segment of the take has its plate and matte, so a background swap can run."""
    d = os.path.join(HERE, "takes", take)
    segs = glob.glob(os.path.join(d, "source", "seg[0-9][0-9][0-9].mp4"))
    if glob.glob(os.path.join(d, "work", "asset", "plate*.mp4.incomplete")):
        return False
    return bool(segs) and all(os.path.exists(os.path.join(d, "work", "asset", f"{k}{i:03d}.mp4"))
                              for i in range(len(segs)) for k in ("plate", "matte"))


def ryzen_minutes(take):
    """How long preparing and swapping this take would take here, from the Ryzen's own measured times."""
    segs = len(glob.glob(os.path.join(HERE, "takes", take, "source", "seg[0-9][0-9][0-9].mp4")))
    r = studio_rates.read()
    return segs * (r["vp_01_asset_segment"] + r["vp_03_bgswap_segment"]) / 60


def submit(kind, names, opts=None, who="page", wait_for=None, size_s=None):
    """Start a job: a light one here, a heavy one on the ROG. Returns {"id", "where", "label"}.
    A take too long to prepare here (over RYZEN_MAX_MIN) is prepared on the ROG first, and its background swap
    waits here until those results have come home."""
    opts = {k: v for k, v in (opts or {}).items() if v not in (None, False, "")}
    if kind == "put_in_set" and not EXISTS["take"](names.get("take", "")) and re.match(NAME, names.get("take", "")) \
            and EXISTS["clip"](names["take"]):
        # a take from her library that isn't a pipeline take yet: cut it to the performance first, then come back here
        actor = os.path.basename(os.path.dirname(os.path.dirname(glob.glob(os.path.join(HERE, "actors", "*", "takes", names["take"] + ".*"))[0])))
        return submit("set_from_clip", {"actor": actor, "clip": names["take"], "background": names.get("background", "")}, opts, who)
    if kind in ("asset", "put_in_set"):
        take = names.get("take", "")
        if not re.match(NAME, take) or not EXISTS["take"](take):
            raise ValueError(f"no take called {take}")
        long = ryzen_minutes(take) > RYZEN_MAX_MIN
        if kind == "asset":
            if long:
                return {"id": Q.submit("asset", {"take": take}, {}), "where": "rog", "label": f"Performance asset: {take}"}
            kind = "asset_here"
        elif asset_ready(take):
            kind = "bgswap"
        elif long:
            rid = Q.submit("asset", {"take": take}, {})
            return submit("bgswap", names, opts, who, wait_for=rid) | {"rog_id": rid}
    elif kind in ROG_KINDS:
        jid = Q.submit(kind, names, opts)
        return {"id": jid, "where": "rog", "label": Q.label({"kind": kind, **names})}
    j = {"kind": kind, **names, "opts": opts}
    if wait_for:
        j["wait_for"] = wait_for
    if size_s:
        j["size_s"] = int(size_s)
    validate(j)
    if kind.startswith("animate_"):
        j.setdefault("source_revision", Q.release_guard().revision(os.path.join(HERE, "animate", j["project"])))
    Q.release_guard().check(HERE, j)
    for st in STATES:
        os.makedirs(path(st), exist_ok=True)
    for p in jobs("waiting") + jobs("running"):
        o = read(p)
        if o and o.get("kind") == kind and o.get("source_revision") == j.get("source_revision") and all(o.get(n) == v for n, v in names.items()) and o.get("opts") == opts:
            return {"id": o["id"], "where": "here", "label": label(o), "already": True}
    jid = datetime.now().strftime("%Y%m%d-%H%M%S-") + kind.replace("_", "-") + "-" + "-".join(v for k, v in names.items() if k not in ("production_id", "source_revision")) + "-" + os.urandom(4).hex()
    j.update(id=jid, created=now(), by=who, history=[[now(), "submitted", who]])
    write(path("waiting", jid), j)
    return {"id": jid, "where": "here", "label": label(j)}


def cancel(jid):
    p = path("waiting", jid)
    if os.path.exists(p):
        os.remove(p)
        return True
    return False


def retry(jid):
    """A failed job goes back in the line (the scripts resume what they finished)."""
    p = path("failed", jid)
    j = read(p) if os.path.exists(p) else None
    if not j:
        return False
    for k in ("error", "finished", "started", "note", "dismissed", "stopped", "log_tail"):
        j.pop(k, None)
    j.setdefault("history", []).append([now(), "retry", "from the studio page"])
    write(path("waiting", jid), j)
    os.remove(p)
    return True


def dismiss(jid):
    """Clear a finished or failed job off the list (its record and log stay)."""
    for st in ("done", "failed"):
        p = path(st, jid)
        j = read(p) if os.path.exists(p) else None
        if j:
            j["dismissed"] = now()
            write(p, j)
            return True
    return False


def summary(recent=8):
    def rows(state, n=None):
        out = []
        for p in jobs(state)[::-1][:n]:
            j = read(p)
            if not j or j.get("dismissed"):
                continue
            out.append({"id": j.get("id"), "kind": j.get("kind"), "clip": j.get("clip") or j.get("take"), "label": label(j), "state": state, "created": j.get("created"),
                        "finished": j.get("finished"), "note": progress(j.get("note")) if state == "running" else home_names(j.get("note")), "result": j.get("result"),
                        "show": titled(j, label(j)), "open": page(j), "error": home_names(j.get("error"))})
            if state in ("waiting", "running"):
                out[-1].update(usual_s=usual(j), gone_s=gone_by(j.get("started")) if state == "running" else 0, held=j.get("wait_for") or False, part=j.get("part"))
            if state == "failed":
                out[-1].update(explain(j.get("error", ""), j.get("log_tail", "")))
        return out
    return {"waiting": rows("waiting")[::-1], "running": rows("running"), "done": rows("done", recent),
            "failed": rows("failed", recent)}


class Runner:
    """Runs light jobs one at a time and brings finished ROG jobs home. Lives inside the studio (app.py)."""
    TICK, COLLECT_EVERY = 3, 60

    def __init__(self, log=print):
        self.log = log
        self.proc = None
        self.current = None
        self.stop = False
        self.last_collect = 0

    def busy(self):
        return self.current is not None

    def stop_job(self, jid):
        """Stop the job that is running now (and everything it started). It is cleared off the list."""
        j, p = self.current, self.proc
        if not j or j.get("id") != jid:
            return False
        j["stopped"] = True
        if p and p.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return True

    def start(self):
        for st in STATES:
            os.makedirs(path(st), exist_ok=True)
        os.makedirs(os.path.join(JROOT, "logs"), exist_ok=True)
        for p in jobs("running"):  # the studio stopped while a job ran: start it again (the scripts resume)
            j = read(p)
            jid = os.path.basename(p)[:-5]
            if not isinstance(j, dict) or j.get('id') != jid or not isinstance(j.get('history', []), list):
                # Keep unreadable input for diagnosis, outside the active job glob.
                target = path("failed", jid) + ".unreadable"
                if os.path.exists(target):
                    target += "." + str(time.time_ns())
                try:
                    os.rename(p, target)
                except OSError:
                    self.log("An interrupted record could not be isolated.")
                continue
            if os.path.exists(path("waiting", jid)):
                self.log("An interrupted record already has a waiting copy. Retained both.")
                continue
            j.setdefault("history", []).append([now(), "restarted", "the studio restarted"])
            write(p, j)
            os.rename(p, path("waiting", jid))
        threading.Thread(target=self.loop, daemon=True).start()
        return self

    def loop(self):
        while not self.stop:
            try:
                if time.time() - self.last_collect > self.COLLECT_EVERY:
                    self.last_collect = time.time()
                    self.collect()
                    if os.path.isdir(os.path.join(ROOT, "render-queue")) and not ensure_render_worker(wait=0):
                        pass  # asked Windows to start it; checked again next minute
                for wp in sorted(jobs("waiting"), key=lambda p: "-character-draw-here-" in os.path.basename(p)):   # the long one goes last
                    if self.ready(wp):
                        self.run(wp)
                        break
            except Exception as e:
                self.log(f"studio jobs: {type(e).__name__}: {e}")
            time.sleep(self.TICK)

    def ready(self, wp):
        """A job waiting on a ROG job runs once that job's results are home; if the ROG job failed, so does it."""
        j = read(wp)
        rid = j and j.get("wait_for")
        if not rid:
            return True
        st, _ = Q.find(rid)
        if st == "archive":
            return True
        if st in ("failed", None):
            j.setdefault("history", [])
            jid = os.path.basename(wp)[:-5]
            os.replace(wp, path("running", jid))
            drawing = j.get("kind") == "animate_stage"
            self.finish(j, path("running", jid), "failed",
                        ("the voices weren't made, so it couldn't be drawn" if drawing else "the ROG couldn't prepare the take") if st else
                        "the voices were cancelled, so it wasn't drawn" if drawing else "the ROG job it waited for is gone")
            return False
        note = "waiting for the ROG to make the voices" if j.get("kind") == "animate_stage" else "waiting for the ROG to prepare the take"
        if j.get("note") != note:
            j["note"] = note
            write(wp, j)
        return False

    def collect(self):
        import contextlib, io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            n = Q.collect()
        if n:
            self.log("studio jobs: brought home finished ROG jobs: " + buf.getvalue().strip().replace("\n", " | "))

    def run(self, wp):
        j = read(wp)
        jid = os.path.basename(wp)[:-5]
        rp = path("running", jid)
        try:
            os.replace(wp, rp)
        except OSError:
            return
        if not j:
            os.replace(rp, path("failed", jid))
            return
        j.setdefault("history", [])
        self.current = j
        logp = os.path.join(JROOT, "logs", jid + ".log")
        try:
            cmds = commands(j)
            if j.get("kind") == "animate_stage":            # it draws the cartoon as it is now, not as it was when it got in line
                j["source_revision"] = Q.release_guard().revision(os.path.join(HERE, "animate", j["project"]))
            Q.release_guard().check(HERE, j)
        except Exception as e:
            return self.finish(j, rp, "failed", str(e))
        if j.get("kind") in RENDER_KINDS and not ensure_render_worker():
            return self.finish(j, rp, "failed", "the Ryzen's render worker isn't running and wouldn't start")
        j["started"] = now()
        j["history"].append([now(), "started", ""])
        write(rp, j)
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        env.pop("VP_DATA", None)
        if j.get("kind") == "animate_stitch":
            env["VP_STITCH_JOB"] = json.dumps({key: j.get(key) for key in
                ("kind", "project", "production_id", "source_revision")})
        if j.get("kind") == "animate_stage":
            env["VP_STAGE_JOB"] = json.dumps({key: j[key] for key in
                ("kind", "project", "production_id", "source_revision") if j.get(key)})
        if os.path.isdir(os.path.join(ROOT, "render-queue")):   # this is the Ryzen: its render worker is local
            env["VP_RYZEN_ROOT"] = ROOT
        env["VP_ON"] = "ryzen"
        t0, said = time.time(), 0
        with open(logp, "a", encoding="utf-8") as log:
            for i, cmd in enumerate(cmds, 1):
                log.write(f"\n=== {now()} step {i}/{len(cmds)}: {' '.join(cmd)}\n")
                log.flush()
                # below-normal priority (inherited by the ffmpeg it starts): the describe helper, reader and line
                # checker Performer is waiting on get the processor first (2026-12-14 stress test)
                self.proc = subprocess.Popen([PY] + cmd, cwd=HERE, env=env, stdout=subprocess.PIPE,
                                             stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                                             | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
                for ln in self.proc.stdout:
                    log.write(ln)
                    log.flush()
                    if ln.strip():
                        j["note"] = f"step {i}/{len(cmds)}: " + ln.strip()[:160]
                        far = part(j["note"])
                        if far:
                            j["part"] = far + [round(time.time() - t0)]
                        if time.time() - said > 2:                 # the pages read it from the file
                            said = time.time()
                            write(rp, j)
                rc = self.proc.wait()
                self.proc = None
                if rc == 75 and not j.get("stopped"):       # it stepped aside for another job: back in the line, finished parts kept
                    j["note"] = "paused for another job"
                    j["history"].append([now(), "paused", "for another job"])
                    write(rp, j)
                    patiently(os.replace, rp, wp)
                    self.current = None
                    return
                if rc != 0 or j.get("stopped"):
                    j["duration_s"] = round(time.time() - t0)
                    if j.get("stopped"):
                        j["dismissed"] = now()
                        return self.finish(j, rp, "failed", "stopped from the studio page")
                    return self.finish(j, rp, "failed", f"step {i} stopped (exit {rc}): {j.get('note', '')}")
        j["duration_s"] = round(time.time() - t0)
        res = result_path(j)
        if res and os.path.exists(os.path.join(HERE, *res.split("/"))):
            j["result"] = res
        self.finish(j, rp, "done", "")

    def finish(self, j, rp, state, error):
        j["finished"] = now()
        j["error"] = error
        if state == "failed":
            j["log_tail"] = log_tail(j.get("id", ""))
        j["history"].append([now(), state, error])
        write(path(state, j["id"]), j)
        try:
            patiently(os.remove, rp)
        except OSError:
            pass
        self.current = None
        self.log(f"studio jobs: {label(j)}: {state}{' - ' + error if error else ''}")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["submit", "list", "cancel"])
    ap.add_argument("kind", nargs="?")
    for n in ("take", "background", "project", "actor", "name", "ref"):
        ap.add_argument("--" + n)
    a, rest = ap.parse_known_args()
    if a.cmd == "list":
        print(json.dumps(summary(), indent=1))
    elif a.cmd == "cancel":
        print("cancelled" if cancel(a.kind) else "not waiting")
    else:
        names = {n: getattr(a, n) for n in ("take", "background", "project", "actor", "name", "ref") if getattr(a, n)}
        opts, k = {}, 0
        while k < len(rest):
            key = rest[k].lstrip("-")
            if k + 1 < len(rest) and not rest[k + 1].startswith("--"):
                opts[key], k = rest[k + 1], k + 2
            else:
                opts[key], k = True, k + 1
        print(json.dumps(submit(a.kind, names, opts, who="cli")))
