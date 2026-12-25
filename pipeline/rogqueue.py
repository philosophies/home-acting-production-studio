"""ROG job queue: heavy studio jobs wait on the Ryzen until the ROG is home, plugged in and idle.

The Ryzen is always on and hosts the studio; the ROG is a laptop that comes and goes and accepts no connections. So
the queue lives on the Ryzen's D drive and the ROG *pulls* from it (rog_puller.py). Nothing can push work onto the
ROG, and a job file can only ask for one of the job kinds below, with plain names and allowlisted options: the ROG
never runs a command that came from the queue.

    D:\\HomeActingStudio\\rog-queue\\
        waiting\\<id>\\job.json + in\\...     submitted, or paused because someone came back to the ROG
        running\\<id>\\                       claimed by the ROG
        done\\<id>\\  job.json + out\\... + log.txt   results, waiting to be collected by the machine that asked
        failed\\<id>\\                        with the error and log (rogqueue.py retry ID puts it back)
        archive\\<id>\\job.json + log.txt     collected (inputs and outputs deleted, so footage doesn't pile up)
        status.json                         the ROG puller's heartbeat: what it is doing and why

Commands (run with tools\\eval-venv python from the pipeline folder):
    rogqueue.py submit animate_render --project xmas_ep1 [--shot 3 --force]
    rogqueue.py submit animate_voices --project xmas_ep1
    rogqueue.py submit swap  --take test10 --ref raincoat --prompt "..." [--max-aspect 1.55 ...]
    rogqueue.py submit asset --take hallway_3B-7
    rogqueue.py list                 waiting / running / done / failed, and what the ROG is doing
    rogqueue.py collect              copy finished results back into this machine's projects, archive the jobs
    rogqueue.py cancel ID | retry ID
    rogqueue.py run-now [--jobs N]   start now instead of after 10 idle minutes (until the queue is empty, or N jobs);
                                     someone using the ROG doesn't pause it, the charger still does. --end: back to normal

This file uses only the standard library at import time: the studio page (selftape\\app.py) reads summary() from it.
"""
import argparse, json, math, os, re, shutil, socket, sys, time, uuid
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
RYZEN_HOST = "STUDIO-HOST"
RYZEN_LOCAL = r"D:\HomeActingStudio"


def queue_root():
    if os.environ.get("VP_ROG_QUEUE"):
        return os.environ["VP_ROG_QUEUE"]
    if socket.gethostname().upper() == RYZEN_HOST and os.path.isdir(RYZEN_LOCAL):
        return os.path.join(RYZEN_LOCAL, "rog-queue")
    return os.path.join(r"\\" + RYZEN_HOST, "D", "HomeActingStudio", "rog-queue")


QROOT = queue_root()
STATES = ("waiting", "running", "done", "failed", "archive")
DATA = os.environ.get("VP_DATA") or HERE          # this machine's projects (takes\, animate\, refs\, voicebank\)

NAME = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"
TEXT = r"^[^\r\n\x00-][^\r\n\x00]{0,899}$"       # free text (a description): one line, can't look like an option
KEY = r"^[a-z][a-z0-9_]{0,30}$"                       # library names (characters, backgrounds, voices)
INT = r"^\d{1,9}$"
NUM = r"^\d{1,4}(\.\d{1,3})?$"
FLAG = None
# kind -> required names, allowed options (name -> value pattern, None = flag), the commands run on the ROG
KINDS = {
    "animate_render": {
        "needs": ["project"], "opts": {"shot": INT, "seed": INT, "force": FLAG},
        "steps": [["animate.py", "render", "{project}", "*opts"], ["animate.py", "stitch", "{project}"]],
        "what": "cartoon render"},
    "animate_voices": {
        "needs": ["project"], "opts": {"seed": INT},
        "steps": [["animate.py", "art", "{project}"], ["animate.py", "voices", "{project}"],
                  ["animate.py", "lines", "{project}"]],
        "what": "voices and lines"},
    "animate_make": {             # the Make page's one button: everything still to do, in order
        "needs": ["project"], "opts": {"seed": INT},
        "steps": [["animate.py", "art", "{project}"], ["animate.py", "voices", "{project}"],
                  ["animate.py", "lines", "{project}"], ["animate.py", "render", "{project}"],
                  ["animate.py", "stitch", "{project}"]],
        "what": "whole cartoon"},
    "swap": {
        "needs": ["take", "ref"],
        "opts": {"prompt": r"^[^\r\n\x00]{1,400}$", "start": NUM, "duration": NUM, "seed": INT, "out": NAME,
                 "max-aspect": NUM, "height": INT, "force": FLAG},
        "steps": [["vp.py", "swap", "--take", "{take}", "--ref", "{ref}", "*opts"]],
        "what": "character swap"},
    "voice_design": {
        "needs": ["voice"], "opts": {"describe": TEXT, "seed": INT},
        "steps": [["library.py", "voice", "{voice}", "*opts"]],
        "what": "voice design"},
    "character_draw": {           # a new character who can act and talk (newchar.py); "again" redraws one gesture
        "needs": ["drawn"], "opts": {"look": TEXT, "holds": r"^[^\r\n\x00-][^\r\n\x00]{0,299}$", "seed": INT, "again": r"^[a-z]{2,12}$"},
        "steps": [["newchar_job.py", "{drawn}", "*opts"]],
        "what": "talking character"},
    "asset": {
        "needs": ["take"], "opts": {"force": FLAG},
        "steps": [["vp.py", "asset", "--take", "{take}", "*opts"]],
        "what": "performance asset"},
}
# results may only land in these data folders when collected
OUT_PREFIXES = ("animate/", "takes/", "refs/", "voicebank/", "cast/drawn/")


# ---------------------------------------------------------------- helpers
def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def age_s(iso):
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds()
    except (TypeError, ValueError):
        return None


def nice_age(s):
    if s is None:
        return "?"
    if s < 90:
        return f"{s:.0f} s"
    if s < 5400:
        return f"{s / 60:.0f} min"
    if s < 172800:
        return f"{s / 3600:.1f} h"
    return f"{s / 86400:.0f} days"


def nice_min(m):
    if m is None:
        return "unknown length"
    return f"about {m:.0f} min" if m < 90 else f"about {m / 60:.1f} h"


def read_json(path, tries=4):
    for _ in range(tries):          # a writer on the other machine may be mid-replace
        try:
            with open(path, encoding="utf-8-sig") as f:
                return json.load(f)
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            time.sleep(0.3)
    return None


def write_json(path, obj):
    tmp = f"{path}.{uuid.uuid4().hex[:6]}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=1)
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(.05 * (attempt + 1))
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def job_dirs(state):
    d = os.path.join(QROOT, state)
    try:
        names = sorted(n for n in os.listdir(d) if re.match(r"^[A-Za-z0-9][A-Za-z0-9_-]*$", n))   # "_x" = still copying
    except OSError:
        return []
    return [os.path.join(d, n) for n in names]


def load_job(jd):
    j = read_json(os.path.join(jd, "job.json"))
    if j is not None:
        j["_dir"] = jd
    return j


def save_job(j):
    jd = j.pop("_dir")
    try:
        write_json(os.path.join(jd, "job.json"), j)
    finally:
        j["_dir"] = jd


def history(j, event, note=""):
    j.setdefault("history", []).append({"time": now(), "event": event, "note": note})


def find(jid):
    for st in STATES:
        jd = os.path.join(QROOT, st, jid)
        if os.path.isdir(jd):
            return st, jd
    return None, None


def validate(j):
    """Return the list of commands for a job, or raise ValueError. The ROG runs this on every job it claims."""
    k = KINDS.get(j.get("kind"))
    if not k:
        raise ValueError(f"unknown job kind {j.get('kind')!r}")
    names = {}
    for n in k["needs"]:
        v = str(j.get(n, ""))
        if not re.match(NAME, v):
            raise ValueError(f"bad {n} name {v!r}")
        names[n] = v
    opts = []
    for o, v in (j.get("opts") or {}).items():
        if o not in k["opts"]:
            raise ValueError(f"option not allowed for {j['kind']}: {o}")
        pat = k["opts"][o]
        if pat is None:
            if v is True:
                opts.append(f"--{o}")
            elif v not in (False, None):
                raise ValueError(f"--{o} is a flag")
        else:
            if not re.match(pat, str(v)):
                raise ValueError(f"bad value for --{o}")
            opts += [f"--{o}", str(v)]
    steps = []
    for s in k["steps"]:
        cmd = []
        for part in s:
            if part == "*opts":
                cmd += opts
            else:
                cmd.append(part.format(**names))
        steps.append(cmd)
    return steps


def label(j):
    k = KINDS.get(j.get("kind"), {})
    what = j.get("project") or j.get("take") or j.get("voice") or j.get("drawn") or "?"
    extra = f" shot {j['opts']['shot']}" if (j.get("opts") or {}).get("shot") else ""
    return f"{what}{extra} {k.get('what', j.get('kind'))}"


# ---------------------------------------------------------------- estimates (minutes on the ROG)
ROG_RATES = {"talk_s_per_film_s": 130, "swap_chunk_min": 6.2, "asset_seg_min": 3.3, "voice_min": 1.0, "character_min": 12, "drawing_min": 1.5}


def estimate(kind, names, opts):
    try:
        if kind == "animate_render":
            sys.path.insert(0, HERE)
            import animate_script   # standard library only, so the studio page can estimate too
            pdir = os.path.join(DATA, "animate", names["project"])
            _, shots = animate_script.parse(pdir)
            todo = [opts["shot"]] if opts.get("shot") else range(1, len(shots) + 1)
            film = 0.0
            for i in todo:
                if os.path.exists(os.path.join(pdir, "shots", f"shot_{int(i):02d}.mp4")) and not opts.get("force"):
                    continue
                film += animate_script.shot_seconds(shots[int(i) - 1])
            return round(film * ROG_RATES["talk_s_per_film_s"] / 60 + 2, 1)
        if kind == "animate_make":
            # voices for lines not spoken yet, plus the shots not rendered yet (unspoken lines guessed from their words)
            sys.path.insert(0, HERE)
            import animate_script
            pdir = os.path.join(DATA, "animate", names["project"])
            chars, shots = animate_script.parse(pdir)
            film, todo = 0.0, 0
            for i, sh in enumerate(shots, 1):
                missing = [ln for ln in sh["lines"] if not os.path.exists(ln["wav"])]
                todo += len(missing)
                if not os.path.exists(os.path.join(pdir, "shots", f"shot_{i:02d}.mp4")):
                    film += animate_script.shot_seconds(sh) + sum(len(ln["text"].split()) / 2.6 + 0.35 for ln in missing)
            new_voices = sum(1 for c in chars if not os.path.exists(os.path.join(pdir, "voices", f"{c}.wav")))
            return round(film * ROG_RATES["talk_s_per_film_s"] / 60 + new_voices * ROG_RATES["voice_min"] + todo * 0.2 + 2, 1)
        if kind == "voice_design":
            return round(ROG_RATES["voice_min"] + 2, 1)
        if kind == "character_draw":
            return ROG_RATES["drawing_min" if opts.get("again") else "character_min"]
        if kind == "animate_voices":
            with open(os.path.join(DATA, "animate", names["project"], "script.txt"), encoding="utf-8") as source:
                script = source.read()
            chars = len(re.findall(r"^\s*[A-Z][A-Z0-9_]*\s*=", script, re.M))
            lines = len(re.findall(r"^\s*[A-Z][A-Z0-9_ ]*(\([^)]*\))?\s*:", script, re.M))
            return round(chars * ROG_RATES["voice_min"] + lines * 0.2 + 2, 1)
        m = json.load(open(os.path.join(DATA, "takes", names["take"], "manifest.json"), encoding="utf-8"))
        if kind == "asset":
            return round(len(m["segments"]) * ROG_RATES["asset_seg_min"] + 1, 1)
        if kind == "swap":
            frames = m["frames"] if not opts.get("duration") else float(opts["duration"]) * m["fps"]
            chunks = max(1, math.ceil((frames - 5) / (81 - 5)))
            slow = 2.3 if float(opts.get("max-aspect") or 1) > 1.2 else 1
            return round(chunks * ROG_RATES["swap_chunk_min"] * slow + 2, 1)
    except Exception:
        return None


# ---------------------------------------------------------------- submit
def _copy_tree(src, dst, skip_dir=lambda rel: False, skip_file=lambda rel: False):
    n = 0
    for root, dirs, files in os.walk(src):
        rel_root = os.path.relpath(root, src).replace("\\", "/")
        rel_root = "" if rel_root == "." else rel_root + "/"
        dirs[:] = [d for d in dirs if not skip_dir(rel_root + d)]
        for f in files:
            rel = rel_root + f
            if skip_file(rel):
                continue
            out = os.path.join(dst, *rel.split("/"))
            os.makedirs(os.path.dirname(out), exist_ok=True)
            shutil.copy2(os.path.join(root, f), out)
            n += os.path.getsize(out)
    return n


def _skip_scratch(rel):
    base = rel.rsplit("/", 1)[-1]
    return base == "work" or base.startswith("_v") or base.startswith("_explore") or base == "__pycache__"


def release_guard():
    import importlib.util
    import os
    spec = importlib.util.spec_from_file_location("release_guard", os.path.join(os.path.dirname(__file__), "release_guard.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def gather_inputs(kind, names, inn):
    """Copy what the job needs into its in\\ folder, laid out like a data folder (takes\\, animate\\, refs\\ ...)."""
    total = 0
    if kind == "voice_design":            # made from the description alone
        os.makedirs(inn, exist_ok=True)
        return 0
    if kind == "character_draw":
        src, dst = (os.path.join(b, "cast", "drawn", names["drawn"]) for b in (DATA, inn))
        os.makedirs(dst, exist_ok=True)           # drawing one again starts from the finished character
        if os.path.isfile(os.path.join(src, "rig.json")):
            return _copy_tree(src, dst, _skip_scratch)
        if os.path.isfile(os.path.join(src, "design.png")):       # learning to act: drawn from the finished design
            shutil.copyfile(os.path.join(src, "design.png"), os.path.join(dst, "design.png"))
            return os.path.getsize(os.path.join(dst, "design.png"))
        return 0
    if kind.startswith("animate_"):
        p = os.path.join(DATA, "animate", names["project"])
        if not os.path.isfile(os.path.join(p, "script.txt")):
            sys.exit(f"no animate project {names['project']} in {os.path.join(DATA, 'animate')}")
        total += _copy_tree(p, os.path.join(inn, "animate", names["project"]), _skip_scratch)
        bank = os.path.join(DATA, "voicebank")
        if os.path.isdir(bank):
            total += _copy_tree(bank, os.path.join(inn, "voicebank"))
    else:
        t = os.path.join(DATA, "takes", names["take"])
        if not os.path.isfile(os.path.join(t, "manifest.json")):
            sys.exit(f"no take {names['take']} in {os.path.join(DATA, 'takes')} - run vp.py prep / ingest first")
        if kind == "asset":
            skip = lambda rel: _skip_scratch(rel) or rel.split("/")[0] in ("asset", "bgswap", "swap")
        else:   # swap needs the asset plate and matte, not the big alpha .mov or earlier results
            skip = lambda rel: _skip_scratch(rel) or rel.split("/")[0] in ("bgswap", "swap")
        total += _copy_tree(t, os.path.join(inn, "takes", names["take"]), skip,
                            lambda rel: rel.lower().endswith(".mov") or "greenscreen" in rel.lower())
        if kind == "swap":
            refs = [f for f in os.listdir(os.path.join(DATA, "refs"))
                    if os.path.splitext(f)[0] == names["ref"]] if os.path.isdir(os.path.join(DATA, "refs")) else []
            if not refs:
                sys.exit(f"no reference image {names['ref']} in {os.path.join(DATA, 'refs')}")
            os.makedirs(os.path.join(inn, "refs"), exist_ok=True)
            for f in refs:
                shutil.copy2(os.path.join(DATA, "refs", f), os.path.join(inn, "refs", f))
                total += os.path.getsize(os.path.join(inn, "refs", f))
    return total


def submit(kind, names, opts):
    names = dict(names)
    if kind.startswith("animate_") and "source_revision" not in names:
        validate({"kind": kind, **names, "opts": opts})
        names["source_revision"] = release_guard().revision(os.path.join(DATA, "animate", names["project"]))
    j = {"kind": kind, **names, "opts": opts, "asked": datetime.now().timestamp()}      # to the split second, for voices_changed()
    validate(j)                                   # same check the ROG makes, so mistakes show up now
    release_guard().check(DATA, j)
    if not os.path.isdir(QROOT):
        try:
            os.makedirs(QROOT, exist_ok=True)
        except OSError:
            sys.exit(f"can't reach the queue at {QROOT} (is the Ryzen on?)")
    for st in STATES:
        os.makedirs(os.path.join(QROOT, st), exist_ok=True)
    for jd in job_dirs("waiting") + job_dirs("running"):
        o = load_job(jd)
        if o and o["kind"] == kind and all(o.get(n) == v for n, v in names.items()) and o.get("opts") == opts:
            print(f"already queued: {os.path.basename(jd)}")
            return os.path.basename(jd)
    jid = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + kind.replace("_", "-") + "-" + \
        (names.get("project") or names.get("take") or names.get("voice") or names.get("drawn"))
    stage = os.path.join(QROOT, "waiting", "_" + jid)        # hidden from the ROG until complete
    try:
        size = gather_inputs(kind, names, os.path.join(stage, "in"))
        if kind.startswith("animate_"):         # what the ROG works from; collection withholds if any of it changes
            j["inputs"] = release_guard().input_files(os.path.join(stage, "in"), names["project"])
        j.update(id=jid, created=now(), origin={"host": socket.gethostname(), "data": DATA},
                 est_min=estimate(kind, names, opts), size_mb=round(size / 2 ** 20, 1), steps_done=[],
                 attempts=0, pauses=0)
        history(j, "submitted", f"{j['size_mb']} MB of inputs")
        write_json(os.path.join(stage, "job.json"), j)
        os.rename(stage, os.path.join(QROOT, "waiting", jid))
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    print(f"queued {jid}: {label(j)}, {nice_min(j['est_min'])} on the ROG, {j['size_mb']} MB")
    return jid


# ---------------------------------------------------------------- status
# ---------------------------------------------------------------- run now: start without the 10 idle minutes
# rog-queue\run-now.json asks the ROG to work through the queue now, even while someone is using it, until the queue
# is empty or a number of jobs is done, and never past RUN_NOW_HOURS. The ROG still needs to be plugged in.
RUN_NOW_HOURS = 8
RUN_NOW_MAX_JOBS = 20


def run_now_path():
    return os.path.join(QROOT, "run-now.json")


def run_now(jobs=None, by="page"):
    """Start a run now: jobs=None means until the queue is empty."""
    if jobs is not None and not (isinstance(jobs, int) and 1 <= jobs <= RUN_NOW_MAX_JOBS):
        raise ValueError(f"Pick 1 to {RUN_NOW_MAX_JOBS} jobs.")
    if not os.path.isdir(QROOT):
        raise ValueError("The ROG's queue isn't reachable.")
    until = datetime.now(timezone.utc).timestamp() + RUN_NOW_HOURS * 3600
    r = {"jobs": jobs, "done": 0, "by": by, "started": now(),
         "until": datetime.fromtimestamp(until, timezone.utc).isoformat(timespec="seconds")}
    write_json(run_now_path(), r)
    return r


def run_now_state():
    """The run now in force, with how many jobs are left (None = until empty), or None."""
    r = read_json(run_now_path())
    if not r:
        return None
    try:
        expired = datetime.fromisoformat(r["until"]).timestamp() < datetime.now(timezone.utc).timestamp()
    except (KeyError, ValueError):
        expired = True
    r["expired"] = expired
    r["left"] = None if r.get("jobs") is None else max(0, int(r["jobs"]) - int(r.get("done", 0)))
    return r


def run_now_count():
    """One more job finished under a run now. Returns the state, or None once it's used up."""
    r = read_json(run_now_path())
    if not r:
        return None
    r["done"] = int(r.get("done", 0)) + 1
    write_json(run_now_path(), r)
    return run_now_state()


def run_now_end():
    try:
        os.remove(run_now_path())
        return True
    except OSError:
        return False


def puller_status():
    s = read_json(os.path.join(QROOT, "status.json")) or {}
    s["age_s"] = age_s(s.get("time"))
    return s


_ratio = {}       # finished job folder -> (kind, how long it really took compared with its estimate): they never change


def learned(kind):
    """How much longer or shorter than their estimate the last five jobs of this kind took."""
    for jd in job_dirs("archive")[-60:]:
        if jd in _ratio:
            continue
        j = load_job(jd) or {}
        at = {e: [h.get("time") for h in j.get("history") or [] if h.get("event") == e] for e in ("started", "done")}
        r = None
        if len(at["started"]) == 1 and len(at["done"]) == 1 and j.get("est_min"):        # retried and paused ones say nothing
            r = (age_s(at["started"][0]) - age_s(at["done"][0])) / 60 / j["est_min"]
        _ratio[jd] = (j.get("kind"), r)
    mine = [r for k, r in _ratio.values() if k == kind and r and r > .05][-5:]
    return min(2.5, max(.4, sorted(mine)[len(mine) // 2])) if mine else 1


def summary():
    """What the studio page and `list` show. Never raises: an unreachable queue is reported as such."""
    if not os.path.isdir(QROOT):
        return {"reachable": False, "root": QROOT, "waiting": [], "running": [], "done": [], "failed": []}
    out = {"reachable": True, "root": QROOT}
    for st in ("waiting", "running", "done", "failed"):
        rows = []
        for jd in job_dirs(st):
            j = load_job(jd)
            if not j:
                continue
            rows.append({"id": j["id"], "label": label(j), "kind": j["kind"], "est_min": round(j["est_min"] * learned(j["kind"]), 1) if j.get("est_min") else j.get("est_min"),
                         "stopping": os.path.exists(os.path.join(jd, "stop")),
                         "age_s": age_s(j.get("created")), "pauses": j.get("pauses", 0),
                         "paused": bool(j.get("pauses")) and st == "waiting",
                         "error": j.get("error"), "files": len((j.get("result") or {}).get("files", [])),
                         "names": {n: j[n] for n in ("project", "take", "voice", "drawn") if j.get(n)},
                         "started": next((h.get("time") for h in reversed(j.get("history") or []) if h.get("event") == "started"), None)})
        out[st] = rows
    s = puller_status()
    out["rog"] = {k: s.get(k) for k in ("state", "job", "note", "time", "age_s", "on_ac", "idle_s")}
    out["rog"]["seen"] = s.get("age_s") is not None and s["age_s"] < 120
    out["run_now"] = run_now_state()
    w = out["waiting"]
    out["waiting_min"] = round(sum(r["est_min"] or 0 for r in w), 1)
    out["oldest_s"] = max((r["age_s"] or 0 for r in w), default=0)
    out["stale"] = out["oldest_s"] > 24 * 3600
    return out


ROG_STATES = {"working": "working on it", "pausing": "finishing a chunk, then pausing for its user",
              "waiting-for-idle": "in use, will start after 10 idle minutes",
              "on-battery": "on battery, needs to be plugged in", "idle": "free, nothing to do",
              "starting": "starting up"}


def print_list():
    s = summary()
    if not s["reachable"]:
        print(f"queue not reachable at {s['root']} (is the Ryzen on?)")
        return
    rog = s["rog"]
    rn = s.get("run_now")
    if rn and not rn["expired"]:
        print("Run now: " + ("until the queue is empty" if rn["left"] is None else f"{rn['left']} job(s) left")
              + f", ends by {rn['until']}")
    if rog["seen"] and rn and not rn["expired"] and rog["state"] == "waiting-for-idle":
        print("ROG: Run now asked for, it starts within 15 seconds")
    elif rog["seen"]:
        print(f"ROG: {ROG_STATES.get(rog['state'], rog['state'])}" + (f" - {rog['note']}" if rog.get("note") else ""))
    else:
        print(f"ROG: not seen for {nice_age(rog['age_s'])} (away, asleep or off)" if rog["age_s"] is not None
              else "ROG: never seen (puller not installed?)")
    for st in ("running", "waiting", "failed", "done"):
        for r in s[st]:
            extra = ("paused, " if r["paused"] else "") + nice_min(r["est_min"])
            if st == "failed":
                extra = (r["error"] or "")[:120]
            if st == "done":
                extra = f"{r['files']} result files, run `rogqueue.py collect`"
            print(f"  {st:8} {r['id']}  {r['label']}  (queued {nice_age(r['age_s'])} ago; {extra})")
    if not any(s[st] for st in ("running", "waiting", "failed", "done")):
        print("  queue empty")
    elif s["waiting"]:
        print(f"waiting work: {nice_min(s['waiting_min'])}" + ("  ** over 24 h old **" if s["stale"] else ""))


# ---------------------------------------------------------------- collect / cancel / retry
def publish_results(job, out):
    """Stage beside destinations. Preserve originals until all replacements pass."""
    import hashlib
    import tempfile
    from pathlib import Path

    def digest(path):
        with path.open("rb") as stream:
            checksum = hashlib.sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                checksum.update(block)
            return checksum.digest()

    base = Path(DATA).resolve()
    guard = release_guard()
    pending, published = [], []
    stage = Path(tempfile.mkdtemp(prefix="_collect_", dir=base))
    retain = False
    try:
        def fail(exc):
            raise exc

        for folder, _, names in os.walk(out, onerror=fail):
            for filename in names:
                src = Path(folder) / filename
                rel = src.relative_to(out).as_posix()
                if not rel.startswith(OUT_PREFIXES):
                    raise ValueError("Unexpected output location")
                if job["kind"].startswith("animate_"):
                    prefix = "animate/" + job["project"] + "/"
                    if not rel.startswith(prefix) or rel[len(prefix):].lower() in ("script.txt", "make.json", "scene.json"):
                        raise ValueError("Output outside the selected cartoon or replacing its source")
                if rel.startswith("cast/") and (job["kind"] != "character_draw" or not rel.startswith("cast/drawn/" + job["drawn"] + "/")
                                                or rel.endswith("/character.json")):
                    raise ValueError("Output outside the selected character or replacing its notes")
                if job.get("take") and not rel.startswith("takes/" + job["take"] + "/"):
                    raise ValueError("Output outside the selected take")
                dst = base / rel
                if dst.resolve() != dst or not src.resolve().is_relative_to(Path(out).resolve()):
                    raise ValueError("Unexpected result alias")
                copy = stage / str(len(pending))
                shutil.copy2(src, copy)
                if digest(src) != digest(copy):
                    raise OSError("Transfer verification failed")
                pending.append((rel, copy, dst))
        outputs = [rel for rel, _, _ in pending]
        guard.check(base, job)
        guard.check_inputs(base, job, outputs)
        # The journal lets the next collection undo a publication cut off part way (a crash or power cut): each
        # original is copied beside it as N.old before its replacement, and the journal says what was put where.
        journal = [{"rel": rel, "n": int(copy.name), "new": guard._digest(copy), "had": dst.exists()}
                   for rel, copy, dst in pending]
        with open(stage / "journal.json", "w", encoding="utf-8") as stream:
            json.dump({"job": job.get("id"), "files": journal}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        for rel, copy, dst in pending:
            dst.parent.mkdir(parents=True, exist_ok=True)
            previous = None
            if dst.exists():
                previous = copy.with_suffix(".old")
                shutil.copy2(dst, previous)
            os.replace(copy, dst)
            published.append((dst, previous))
        guard.check(base, job)
        guard.check_inputs(base, job, outputs, published=True)
        return [entry[0] for entry in pending]
    except Exception:
        for dst, previous in reversed(published):
            try:
                if previous:
                    os.replace(previous, dst)
                else:
                    dst.unlink(missing_ok=True)
            except OSError:
                retain = True
        if retain:
            raise OSError(f"Restore interrupted. Preserve recovery folder {stage}")
        raise
    finally:
        if not retain:
            shutil.rmtree(stage, ignore_errors=True)


def voices_changed(j):
    """Characters who were given another voice after this job was queued: what it speaks for them is in the old one."""
    if not str(j.get("kind", "")).startswith("animate_"):
        return set()
    try:
        with open(os.path.join(DATA, "animate", j["project"], "work", "voices-changed.json"), encoding="utf-8") as fh:
            changed = json.load(fh)
        since = j.get("asked") or datetime.fromisoformat(j["created"]).timestamp()
        return {c for c, t in changed.items() if t >= since}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return set()


def keep_finished(j, jd):
    """The cartoon was changed while the ROG worked on it: bring home the voices, lines and shots that still fit it, each to
    its number now. Nothing that is there already is replaced. Returns (what was kept, files), or None when nothing fits."""
    import animate_script as A
    name = j["project"]
    inn, out, live = (os.path.join(r, "animate", name) for r in (os.path.join(jd, "in"), os.path.join(jd, "out"), DATA))
    (was, before), (chars, shots) = A.parse(inn), A.parse(live)
    digest = release_guard()._digest
    keep = os.path.join(jd, "keep")
    shutil.rmtree(keep, ignore_errors=True)

    def made(*rel):                                 # what the job worked with: its own result, or what it was given
        return next((p for p in (os.path.join(r, *rel) for r in (out, inn)) if os.path.isfile(p)), None)

    def take(src, *rel):
        dst = os.path.join(keep, "animate", name, *rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)

    other = voices_changed(j)
    same = set()                                    # characters who still speak with the voice this job used
    for c, words in chars.items():
        used, here = made("voices", c + ".wav"), os.path.join(live, "voices", c + ".wav")
        if c in other or was.get(c) != words or not used or (os.path.isfile(here) and digest(here) != digest(used)):
            continue
        same.add(c)
        if not os.path.isfile(here):
            for f in os.listdir(os.path.dirname(used)):
                if re.match(rf"{re.escape(c)}(?:_\d)?\.(?:wav|txt)$", f) and not os.path.exists(os.path.join(live, "voices", f)):
                    take(os.path.join(os.path.dirname(used), f), "voices", f)
    lines, spare = 0, [l for sh in before for l in sh["lines"]]
    sound = {}                                      # each line now: the audio it will have
    for l in (l for sh in shots for l in sh["lines"]):
        if os.path.isfile(l["wav"]):
            sound[l["n"]] = l["wav"]
            continue
        o = next((o for o in spare if (o["who"], o["text"]) == (l["who"], l["text"]) and l["who"] in same
                  and os.path.isfile(os.path.join(out, "lines", f"{o['n']:03d}.wav"))), None)
        if o:
            spare.remove(o)
            sound[l["n"]] = os.path.join(out, "lines", f"{o['n']:03d}.wav")
            take(sound[l["n"]], "lines", f"{l['n']:03d}.wav")
            lines += 1
    films, used = 0, set()
    for n, sh in enumerate(shots, 1):
        art = os.path.join(live, "art", sh["image"])
        for i, o in enumerate(before, 1):
            film, pic = os.path.join(out, "shots", f"shot_{i:02d}.mp4"), made("art", o["image"])
            if i in used or not os.path.isfile(film) or not pic or A._sig_shot(o) != A._sig_shot(sh) \
                    or os.path.exists(os.path.join(live, "shots", f"shot_{n:02d}.mp4")) or (os.path.isfile(art) and digest(art) != digest(pic)):
                continue
            pairs = [(made("lines", os.path.basename(a["wav"])), sound.get(b["n"])) for a, b in zip(o["lines"], sh["lines"])]
            if all(a and b and digest(a) == digest(b) for a, b in pairs):
                used.add(i)
                films += 1
                take(film, "shots", f"shot_{n:02d}.mp4")
                if not os.path.isfile(art):
                    take(pic, "art", sh["image"])
                break
    if not os.path.isdir(keep):
        return None
    now_ = {k: v for k, v in j.items() if k != "_dir"} | {"source_revision": release_guard().revision(live), "inputs": {}}
    files = publish_results(now_, keep)             # inputs {}: refused if any of these has appeared meanwhile
    shutil.rmtree(keep, ignore_errors=True)
    said = [f"{n} {w}{'s' if n > 1 else ''}" for n, w in ((lines, "voice line"), (films, "shot")) if n] or ["the voices"]
    return " and ".join(said), files


def recover_collections():
    """Undo publications that were cut off part way, using each leftover collection folder's journal.

    Only files that still hold exactly what that collection wrote are put back; anything changed since is left.
    Returns the number of folders cleared. A folder that can't be fully undone is kept and reported."""
    from pathlib import Path
    base = Path(DATA)
    guard = release_guard()
    cleared = 0
    for stage in sorted(base.glob("_collect_*")):
        if not stage.is_dir():
            continue
        journal = stage / "journal.json"
        if not journal.exists() and any(stage.glob("*.old")):
            # Kept by an older collection whose own undo failed: its originals need a person, not a guess.
            print(f"kept {stage}: it holds originals from an unfinished publication without a journal. Reconcile by hand.")
            continue
        try:
            entries = json.loads(journal.read_text("utf-8"))["files"] if journal.exists() else []
            for entry in reversed(entries):
                dst = base / entry["rel"]
                if not dst.is_file() or guard._digest(dst) != entry["new"]:
                    continue                      # never replaced, already undone, or changed since: leave it
                old = stage / f"{entry['n']}.old"
                if entry["had"]:
                    if not old.is_file():
                        raise OSError(f"no saved original for {entry['rel']}")
                    os.replace(old, dst)
                else:
                    dst.unlink()
            shutil.rmtree(stage)
            cleared += 1
            if entries:
                print(f"undid an unfinished publication ({len(entries)} files) from {stage.name}")
        except (OSError, ValueError, KeyError) as exc:
            print(f"couldn't undo the unfinished publication in {stage}: {exc}. Keep that folder.")
    return cleared


def keep_and_archive(j, jd):
    """keep_finished(), with the job put away as done. False when nothing could be kept: the caller says why it was withheld."""
    if j.get("kind") not in ("animate_voices", "animate_make", "animate_render"):
        return False
    try:
        got = keep_finished(j, jd)
    except (OSError, ValueError, KeyError) as exc:
        print(f"could not keep what {j['id']} finished: {exc}")
        return False
    if not got:
        return False
    j["kept"] = got[0]
    history(j, "collected", f"The cartoon was changed meanwhile. Kept {got[0]} ({len(got[1])} files)")
    save_job(j)
    for sub in ("in", "out"):
        shutil.rmtree(os.path.join(jd, sub), ignore_errors=True)
    os.rename(jd, os.path.join(QROOT, "archive", j["id"]))
    print(f"collected {j['id']}: kept {got[0]} after a change")
    return True


def collect(all_hosts=False):
    me = socket.gethostname()
    n = 0
    recover_collections()
    for jd in job_dirs("done"):
        j = load_job(jd)
        if not j or (j.get("origin", {}).get("host") != me and not all_hosts):
            continue
        out = os.path.join(jd, "out")
        try:
            release_guard().check(DATA, j)
            if voices_changed(j):
                raise ValueError("A character was given another voice while this was being made. Make it again.")
        except Exception as exc:
            if keep_and_archive(j, jd):
                n += 1
                continue
            j["error"] = "Withheld before collection: " + str(exc)
            history(j, "withheld", j["error"])
            save_job(j)
            os.rename(jd, os.path.join(QROOT, "failed", j["id"]))
            continue
        try:
            files = publish_results(j, out)
        except ValueError as exc:
            if keep_and_archive(j, jd):
                n += 1
                continue
            j["error"] = "Withheld during collection: " + str(exc)
            history(j, "withheld", j["error"])
            save_job(j)
            os.rename(jd, os.path.join(QROOT, "failed", j["id"]))
            continue
        except OSError as exc:                    # a file in use (the Studio playing it) or a sharing error
            note = "Collection will try again: " + (getattr(exc, "strerror", None) or str(exc))
            if j.get("note") != note:
                j["note"] = note
                history(j, "postponed", note)
                save_job(j)
            print(f"postponed {j['id']}: {note}")
            continue
        history(j, "collected", f"{len(files)} files into {DATA}")
        save_job(j)
        arch = os.path.join(QROOT, "archive", j["id"])
        for sub in ("in", "out"):
            shutil.rmtree(os.path.join(jd, sub), ignore_errors=True)
        os.rename(jd, arch)
        print(f"collected {j['id']}: {len(files)} files")
        for rel in files:
            if rel.endswith("_final.mp4") or "/swap/" in rel:
                print(f"    {os.path.join(DATA, *rel.split('/'))}")
        n += 1
    if not n:
        print("nothing to collect")
    return n


def cancel(jid):
    st, jd = find(jid)
    if st != "waiting":
        sys.exit(f"{jid}: {st or 'not found'} - only waiting jobs can be cancelled")
    shutil.rmtree(jd)
    print(f"cancelled {jid} (the ROG deletes its cached copy on its next pass)")


def request_stop(jid):
    """Ask the ROG to stop a job it is running: it checks for this file every few seconds."""
    st, jd = find(jid)
    if st != "running":
        return False
    open(os.path.join(jd, "stop"), "w").close()
    return True


def dismiss(jid):
    """Clear a failed job off the list: it moves to the archive with its log (inputs deleted)."""
    st, jd = find(jid)
    if st != "failed":
        return False
    j = load_job(jd)
    if j:
        history(j, "cleared", "from the studio page")
        save_job(j)
    shutil.rmtree(os.path.join(jd, "in"), ignore_errors=True)
    os.rename(jd, os.path.join(QROOT, "archive", jid))
    return True


def retry(jid):
    st, jd = find(jid)
    if st != "failed":
        sys.exit(f"{jid}: {st or 'not found'} - only failed jobs can be retried")
    j = load_job(jd)
    j.pop("error", None)
    history(j, "retry")
    save_job(j)
    os.rename(jd, os.path.join(QROOT, "waiting", jid))
    print(f"{jid} is waiting again (it resumes from the chunks it already finished)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("submit")
    p.add_argument("kind", choices=sorted(KINDS))
    for n in ("project", "take", "ref", "prompt", "start", "duration", "seed", "out", "max-aspect", "height", "shot"):
        p.add_argument(f"--{n}")
    p.add_argument("--force", action="store_true")
    sp.add_parser("list")
    p = sp.add_parser("collect"); p.add_argument("--all", action="store_true", help="also jobs other machines asked for")
    p = sp.add_parser("cancel"); p.add_argument("id")
    p = sp.add_parser("retry"); p.add_argument("id")
    p = sp.add_parser("run-now", help="start now, without the 10 idle minutes (ROG still needs to be plugged in)")
    p.add_argument("--jobs", type=int, help="this many jobs, then back to normal (default: until the queue is empty)")
    p.add_argument("--end", action="store_true", help="back to normal after the current job")
    a = ap.parse_args()
    if a.cmd == "run-now":
        if a.end:
            print("back to normal" if run_now_end() else "no run now was on")
        else:
            try:
                r = run_now(a.jobs, by="command")
            except ValueError as e:
                sys.exit(str(e))
            print("run now: " + ("until the queue is empty" if a.jobs is None else f"{a.jobs} job(s)") + f", ends by {r['until']}")
        return
    if a.cmd == "submit":
        k = KINDS[a.kind]
        names, opts = {}, {}
        for n in k["needs"]:
            v = getattr(a, n)
            if not v:
                sys.exit(f"{a.kind} needs --{n}")
            names[n] = v
        for o, pat in k["opts"].items():
            v = getattr(a, o.replace("-", "_"))
            if pat is None:
                if v:
                    opts[o] = True
            elif v is not None:
                opts[o] = v
        try:
            submit(a.kind, names, opts)
        except ValueError as e:
            sys.exit(str(e))
    elif a.cmd == "list":
        print_list()
    elif a.cmd == "collect":
        collect(a.all)
    elif a.cmd == "cancel":
        cancel(a.id)
    elif a.cmd == "retry":
        retry(a.id)


if __name__ == "__main__":
    main()
