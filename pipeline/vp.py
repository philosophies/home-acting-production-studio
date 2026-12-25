"""Home Acting & Production Studio video pipeline: performance video -> reusable asset -> background swap / character swap.

Jobs run on this machine's ComfyUI (127.0.0.1:8188) or the Ryzen's (see use() and README). Footage stays on the home network.

  vp.py prep       --video FILE --take NAME [--start S] [--duration S] [--seg-seconds 5]
  vp.py asset      --take NAME                       2x plate, matte, alpha .mov, green screen, stills, manifest
  vp.py background --name NAME (--prompt TEXT | --image FILE) [--seed N]
  vp.py set        --name NAME [--take NAME] [--light day|evening] [--seed N] [blender options]
  vp.py set        ... [--on auto|ryzen|local]   render a Blender set script (sets/NAME.py) as background NAME;
                                                 auto renders on the Ryzen when its worker is idle
  vp.py ryzen                                    show the Ryzen render worker state
  vp.py bgswap     --take NAME --background NAME [--harmonize 0.15]
  vp.py ref        --name NAME --prompt TEXT [--seed N]        character reference image (Z-Image Turbo)
  vp.py swap       --take NAME --ref NAME_OR_FILE --prompt TEXT [--start S] [--duration S] [--out NAME]
  vp.py all        --video FILE --take NAME [--bg-prompt TEXT]   prep + asset (+ background + bgswap)

Outputs go to <root>\\pipeline\\takes\\<take>\\  (see README.md).
Run with the eval venv:  C:\\HomeActingStudio\\tools\\eval-venv\\Scripts\\python.exe vp.py ...
"""
import argparse, copy, glob, json, math, os, re, shutil, subprocess, sys, time, urllib.error, urllib.request, uuid

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("VP_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # C:\HomeActingStudio or D:\HomeActingStudio
# Data folders (takes, backgrounds, refs, animate projects) live under VP_DATA when it is set. The ROG puller sets it
# to a per-job cache so queued jobs never touch this machine's own projects (see rog_puller.py).
DATA = os.environ.get("VP_DATA") or HERE
WF = os.path.join(HERE, "workflows")
TAKES = os.path.join(DATA, "takes")
BGS = os.path.join(DATA, "backgrounds")
SETS = os.path.join(HERE, "sets")
BLENDER = os.environ.get("VP_BLENDER", r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe")
REFS = os.path.join(DATA, "refs")
COMFY = os.path.join(ROOT, "ComfyUI-v0.46.0", "ComfyUI")
COMFY_IN = os.path.join(COMFY, "input")
COMFY_OUT = os.path.join(COMFY, "output")
SERVER = "http://127.0.0.1:8188"
YUNET = os.path.join(ROOT, "tools", "facemodels", "face_detection_yunet_2023mar.onnx")

CHUNK = 81      # SCAIL-2 frames per generation (4n+1)
OVERLAP = 5     # frames carried from the previous chunk
SWAP_H = 640    # swap generation height; face lands at ~170 px for these takes


# ---------------------------------------------------------------- helpers
def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit("command failed: " + " ".join(cmd) + "\n" + r.stderr[-2000:])
    return r.stdout


def ff(*args):
    run(["ffmpeg", "-v", "error", "-y", *args])


def probe(path):
    out = json.loads(run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
                          "stream=width,height,r_frame_rate,nb_read_frames", "-of", "json", path]))["streams"][0]
    n, d = out["r_frame_rate"].split("/")
    return int(out["width"]), int(out["height"]), float(n) / float(d), int(out["nb_read_frames"])


def has_audio(path):
    return bool(run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", path]).strip())


def take_dir(take, *sub):
    d = os.path.join(TAKES, take, *sub)
    os.makedirs(d, exist_ok=True)
    return d


def load_manifest(take):
    p = os.path.join(TAKES, take, "manifest.json")
    if not os.path.exists(p):
        sys.exit(f"no take '{take}' - run prep first")
    return _rebase(json.load(open(p, encoding="utf-8")), take)


def _rebase(v, take):
    """Manifests hold absolute paths. A take copied to another machine or folder (the ROG queue does this) points
    them at wherever the take lives now: anything under ...\\takes\\<take>\\ is moved to this TAKES folder."""
    if isinstance(v, dict):
        return {k: _rebase(x, take) for k, x in v.items()}
    if isinstance(v, list):
        return [_rebase(x, take) for x in v]
    if isinstance(v, str):
        mark = os.sep + "takes" + os.sep + take + os.sep
        i = v.replace("/", os.sep).lower().rfind(mark.lower())
        if i > 0:
            return os.path.join(TAKES, take, v.replace("/", os.sep)[i + len(mark):])
    return v


def save_manifest(take, m):
    json.dump(m, open(os.path.join(TAKES, take, "manifest.json"), "w", encoding="utf-8"), indent=1)


def stage(src, name):
    """Copy a file into the input folder of the ComfyUI that will run the job (see use()) and return its name."""
    if BACKEND["name"] == "ryzen":
        dst = os.path.join(RYZEN_COMFY, "input", name)
        BACKEND["cleanup"].append(dst)
    else:
        dst = os.path.join(COMFY_IN, name)
    shutil.copyfile(src, dst)
    return name


_WF_NAMES = {}


def wf(name):
    g = json.load(open(os.path.join(WF, name), encoding="utf-8"))
    _WF_NAMES[id(g)] = name.split(".")[0]
    return g


def api(path, body=None):
    req = urllib.request.Request(SERVER + path, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read() or b"{}")


def comfy(graph, label):
    """Queue a graph on the chosen machine (see use()), wait, return {node_id: [file paths]}."""
    for n in graph.values():
        n.pop("_meta", None)
    pause = os.environ.get("VP_PAUSE_FILE")
    if pause and os.path.exists(pause):    # the ROG puller asks for a pause between chunks when someone uses the ROG
        log(f"paused before {label} (finished chunks are kept; the job resumes from here)")
        sys.exit(75)
    if BACKEND["name"] == "ryzen":
        return comfy_ryzen(graph, label)
    try:
        pid = api("/prompt", {"prompt": graph, "client_id": uuid.uuid4().hex})["prompt_id"]
    except urllib.error.HTTPError as e:
        sys.exit(f"ComfyUI rejected {label}: {e.read().decode()[:2000]}")
    except urllib.error.URLError:
        sys.exit("ComfyUI is not running on 127.0.0.1:8188 - start it with Start-StudioComfy.ps1")
    t0 = time.time()
    while True:
        time.sleep(2)
        h = api(f"/history/{pid}").get(pid)
        if not h:
            continue
        st = h.get("status", {})
        if st.get("status_str") == "error":
            msgs = [m[1] for m in st.get("messages", []) if m[0] == "execution_error"]
            m = msgs[-1] if msgs else st
            sys.exit(f"{label} failed in node {m.get('node_id')} ({m.get('node_type')}): {m.get('exception_message', m)}")
        if st.get("completed"):
            break
    outs = {}
    for nid, o in h.get("outputs", {}).items():
        for kind in ("images", "videos", "gifs"):
            for f in o.get(kind, []):
                if f.get("type") == "output":
                    outs.setdefault(nid, []).append(os.path.join(COMFY_OUT, f.get("subfolder", ""), f["filename"]))
    log(f"  {label} done in {time.time() - t0:.0f}s")
    return outs


# ---------------------------------------------------------------- Ryzen offload
# Rule (set by the user): everything the Ryzen can finish in under RYZEN_MAX_MIN minutes runs there; the ROG only
# gets jobs that would take longer, or that the Ryzen cannot run at all (14B video models need more than its
# 8 GB VRAM + 16 GB RAM). Estimates come from measured Ryzen times in ryzen/rates.json, updated after every job.
RYZEN = os.environ.get("VP_RYZEN_ROOT", r"\\STUDIO-HOST\D\HomeActingStudio")   # the Ryzen's D share
RYZEN_COMFY = os.environ.get("VP_RYZEN_COMFY", os.path.join(RYZEN, "ComfyUI-v0.46.0", "ComfyUI"))
RYZEN_FRESH = 20          # seconds: a heartbeat older than this means the Ryzen worker is off
import studio_rates
RYZEN_MAX_MIN = studio_rates.MAX_MIN
RYZEN_STALL = 300         # while a job runs: how long the heartbeat may stall (model loading) before giving up
ROG_ONLY = {"vp_04_swap_chunk": "SCAIL-2 14B is too big for the Ryzen",
            "vp_05_talk_chunk": "InfiniteTalk 14B is too big for the Ryzen"}
COMFY_START = 30           # seconds for the worker to start ComfyUI on the Ryzen when it is not running (measured ~20 s)
BACKEND = {"name": "rog", "cleanup": []}
# lighter model files used on the Ryzen: the full-precision ones (12.3 GB + 8 GB for Z-Image) exceed its 16 GB RAM
# plus page file ("paging file is too small"). Results differ slightly from the ROG's for the same seed.
RYZEN_MODEL_SWAP = {"z_image_turbo_bf16.safetensors": "z_image_turbo_int8_convrot.safetensors",
                    "qwen_3_4b.safetensors": "qwen_3_4b_fp8_mixed.safetensors"}


def ryzen_worker(max_age=None):
    """The Ryzen render worker's heartbeat, or None if it is not running / not reachable (no beat for max_age s).
    A busy Ryzen can miss beats while it pages big models in, so waiting on a handed-over job uses a long max_age."""
    for attempt in range(4):        # the worker swaps this file every few seconds; a read can land mid-swap
        try:
            with open(os.path.join(RYZEN, "render-queue", "worker.json"), encoding="utf-8-sig") as f:
                b = json.load(f)
            break
        except (OSError, ValueError):
            time.sleep(0.5)
    else:
        return None
    from datetime import datetime, timezone
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(b["time"].replace("Z", "+00:00"))).total_seconds()
    return b if age < (max_age or RYZEN_FRESH) else None


rates = studio_rates.read
learn_rate = studio_rates.learn


def use(job, units=1):
    """Pick the machine for a command made of `units` jobs of kind `job` and remember it for stage()/comfy().
    VP_ON=rog / VP_ON=ryzen overrides the choice. Returns 'ryzen' or 'rog'."""
    forced = os.environ.get("VP_ON", "auto").lower()
    est = rates().get(job, 600) * max(units, 0) / 60
    wk = ryzen_worker()
    if wk and job.startswith("vp_") and units and not wk.get("comfy"):
        est += COMFY_START / 60   # cold start
    if job in ROG_ONLY:
        name, why = "rog", ROG_ONLY[job]
    elif forced in ("rog", "local"):
        name, why = "rog", "VP_ON=rog"
    elif not wk:
        if forced == "ryzen":
            sys.exit("VP_ON=ryzen but the Ryzen render worker is not running (vp.py ryzen)")
        name, why = "rog", "the Ryzen worker is not running"
    elif forced == "ryzen" or est <= RYZEN_MAX_MIN:
        name, why = "ryzen", f"about {est:.0f} min there"
    else:
        name, why = "rog", f"about {est:.0f} min on the Ryzen, over the {RYZEN_MAX_MIN} min limit"
    BACKEND["name"] = name
    log(f"{job.replace('_', ' ')} x{units}: {'Ryzen' if name == 'ryzen' else 'ROG'} ({why})")
    return name


def _ryzen_cleanup():
    """Remove this run's inputs and outputs from the Ryzen's ComfyUI folders (they are copied back already), and
    withdraw any of its jobs still waiting in the queue (e.g. after an error or Ctrl+C)."""
    for jid in BACKEND.get("submitted", []):
        for ext in (".json", ".prompt"):
            try:
                os.remove(os.path.join(RYZEN, "render-queue", "jobs", jid + ext))
            except OSError:
                pass
    for f in BACKEND["cleanup"]:
        try:
            os.remove(f)
        except OSError:
            pass
    BACKEND["cleanup"].clear()


import atexit
atexit.register(_ryzen_cleanup)


def ryzen_submit(job, prompt_body=None):
    """Put a job in the Ryzen queue; returns its id."""
    q = os.path.join(RYZEN, "render-queue")
    jid = f"{job.get('script', job.get('type', 'job')).split('.')[0]}_{time.strftime('%Y%m%d-%H%M%S')}_{uuid.uuid4().hex[:6]}"
    if prompt_body is not None:
        json.dump(prompt_body, open(os.path.join(q, "jobs", jid + ".prompt"), "w"))
    tmp = os.path.join(q, "jobs", jid + ".tmp")
    json.dump({**job, "from": os.environ.get("COMPUTERNAME", "")}, open(tmp, "w"))
    os.replace(tmp, tmp[:-4] + ".json")   # appears atomically, so the worker never reads half a file
    BACKEND.setdefault("submitted", []).append(jid)
    return jid


def ryzen_wait(jid, timeout=6 * 3600):
    """Wait for a Ryzen job; returns seconds taken. Raises RuntimeError with the worker's log on failure."""
    q = os.path.join(RYZEN, "render-queue")
    t = time.time()
    shown = None
    while time.time() - t < timeout:
        if os.path.exists(os.path.join(q, "done", jid + ".json")):
            return time.time() - t
        if os.path.exists(os.path.join(q, "failed", jid + ".json")):
            lg = os.path.join(q, "done", jid + ".log")
            msg = open(lg, errors="replace").read()[-2000:] if os.path.exists(lg) else "(no log)"
            hp = os.path.join(q, "done", jid + ".history.json")
            if os.path.exists(hp):
                h = next(iter(json.load(open(hp, encoding="utf-8-sig")).values()), {})
                errs = [m[1] for m in h.get("status", {}).get("messages", []) if m[0] == "execution_error"]
                if errs:
                    msg += f"\nnode {errs[-1].get('node_id')} ({errs[-1].get('node_type')}): {errs[-1].get('exception_message')}"
            raise RuntimeError("Ryzen job failed:\n" + msg)
        wk = ryzen_worker(max_age=RYZEN_STALL)
        if wk is None:
            raise RuntimeError(f"no heartbeat from the Ryzen worker for {RYZEN_STALL} s; it seems to have stopped")
        if wk.get("job") not in (jid, "") and shown != "wait":
            log(f"  the Ryzen is busy with {wk.get('job')}; this job is queued")
            shown = "wait"
        elif wk.get("job") == jid and wk.get("note") == "starting ComfyUI" and shown != "start":
            log("  starting ComfyUI on the Ryzen")
            shown = "start"
        time.sleep(2)
    raise RuntimeError("timed out waiting for the Ryzen")


GPU_OOM_RE = re.compile(r"out of memory|OutOfMemoryError|Allocation on device|CUBLAS_STATUS_ALLOC_FAILED", re.I)
WORKER_RETRIED = "WORKER GPU out of memory"   # the live render worker's own retry line (Start-RenderWorker.ps1)


def ryzen_comfy_url():
    """The Ryzen ComfyUI's address from here: loopback on the Ryzen itself (its D: drive is the root), otherwise the
    LAN address the worker publishes in comfy-lan.json (its firewall rule admits only the listed peers). None if
    there is no way to reach it."""
    if not RYZEN.startswith("\\\\") and os.path.isdir(RYZEN):
        return "http://127.0.0.1:8188"
    try:
        with open(os.path.join(RYZEN, "comfy-lan.json"), encoding="utf-8-sig") as f:
            lan = json.load(f)
        return f"http://{lan['Bind']}:{int(lan.get('Port', 8188))}"
    except (OSError, ValueError, KeyError, TypeError):
        return None


def ryzen_free():
    """Ask the Ryzen's ComfyUI to unload its models and release cached memory. Returns True if it answered."""
    url = ryzen_comfy_url()
    if not url:
        return False
    req = urllib.request.Request(url + "/free", data=json.dumps({"unload_models": True, "free_memory": True}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=15).read()
    except (urllib.error.URLError, OSError, ValueError):
        return False
    time.sleep(3)              # ComfyUI frees on its next idle tick
    return True


def comfy_ryzen(graph, label):
    name = _WF_NAMES.get(id(graph), "comfy")
    # unique save names: ComfyUI caches results of identical graphs and would hand back the file name of an earlier
    # run, whose file our cleanup has already deleted; a new prefix re-runs only the save step from the cache
    tag = uuid.uuid4().hex[:6]
    for n in graph.values():
        ins = n.get("inputs", {})
        if isinstance(ins.get("filename_prefix"), str):
            ins["filename_prefix"] += "_" + tag
        for k, v in ins.items():
            if isinstance(v, str) and v in RYZEN_MODEL_SWAP:
                ins[k] = RYZEN_MODEL_SWAP[v]
    jid = ryzen_submit({"type": "comfy", "label": label}, {"prompt": graph, "client_id": uuid.uuid4().hex})
    try:
        sec = ryzen_wait(jid)
    except RuntimeError as e:
        # The Ryzen's 8 GB card can refuse a step that fits on its own (seen Dec 18: a second masking segment right
        # after the first, and masking right after a video model). Unloading ComfyUI's models lets it fit: retry once.
        # a worker from December 18 on retries this itself and says so in its log: don't run it a third time
        if not GPU_OOM_RE.search(str(e)) or WORKER_RETRIED in str(e) or not ryzen_free():
            sys.exit(f"{label} on the Ryzen: {e}\n(re-run with VP_ON=rog to use the ROG instead)")
        log(f"  {label}: the Ryzen's graphics card ran out of memory; freed it, trying once more")
        jid = ryzen_submit({"type": "comfy", "label": label}, {"prompt": graph, "client_id": uuid.uuid4().hex})
        try:
            sec = ryzen_wait(jid)
        except RuntimeError as e2:
            sys.exit(f"{label} on the Ryzen: {e2}\n(re-run with VP_ON=rog to use the ROG instead)")
    h = next(iter(json.load(open(os.path.join(RYZEN, "render-queue", "done", jid + ".history.json"),
                                 encoding="utf-8-sig")).values()))
    outs = {}
    for nid, o in h.get("outputs", {}).items():
        for kind in ("images", "videos", "gifs"):
            for f in o.get(kind, []):
                if f.get("type") == "output":
                    p = os.path.join(RYZEN_COMFY, "output", f.get("subfolder", ""), f["filename"])
                    outs.setdefault(nid, []).append(p)
                    BACKEND["cleanup"].append(p)
    # learn from the worker's own timing (excludes queue wait and ComfyUI start-up)
    lg = os.path.join(RYZEN, "render-queue", "done", jid + ".log")
    work = sec
    try:
        import re
        txt = open(lg, errors="replace").read()
        m = re.search(r"WORKER comfy done in ([\d,]+) s", txt)
        if m:
            work = float(m.group(1).replace(",", ""))
            st = re.search(r"WORKER started ComfyUI in ([\d,]+) s", txt)
            if st:
                work -= float(st.group(1).replace(",", ""))
    except OSError:
        pass
    cached = {c for m in h.get("status", {}).get("messages", []) if m[0] == "execution_cached" for c in m[1].get("nodes", [])}
    if len(cached) < len(graph) / 2:      # a mostly-cached run says nothing about how long the job takes
        learn_rate(name, max(work, 1))
    log(f"  {label} done in {sec:.0f}s on the Ryzen")
    return outs


def concat(parts, dst, audio_from=None, expected_frames=None):
    """Publish only a finished movie. A failed rerender leaves the last export playable."""
    if not parts:
        raise ValueError("No video segments")
    dst = os.path.abspath(dst)
    tmp = os.path.join(os.path.dirname(dst), ".pending-" + uuid.uuid4().hex + ".mp4")
    lst = tmp + ".txt"
    try:
        with open(lst, "w", encoding="utf-8") as f:
            for path in parts:
                path = os.path.abspath(path).replace(os.sep, "/")
                if "\n" in path or "\r" in path:
                    raise ValueError("Invalid segment path")
                f.write("file '" + path.replace("'", "'\\''") + "'\n")
        args = ["-f", "concat", "-safe", "0", "-i", lst]
        if audio_from and has_audio(audio_from):
            # Preserve all video frames even when the microphone stopped early.
            args += ["-i", audio_from, "-map", "0:v", "-map", "1:a:0", "-af", "apad",
                     "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest"]
        else:
            args += ["-c", "copy"]
        ff(*args, tmp)
        if expected_frames is not None and probe(tmp)[3] != expected_frames:
            raise ValueError("Joined video frame count differs from the source")
        os.replace(tmp, dst)
    finally:
        for path in (lst, tmp):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass


def read_frames(path, gray=False, step=1):
    cap = cv2.VideoCapture(path)
    frames, i = [], 0
    while True:
        ok, f = cap.read()
        if not ok:
            break
        if i % step == 0:
            frames.append(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) if gray else f)
        i += 1
    return frames


# ---------------------------------------------------------------- prep
def detect_content_box(video):
    """Find the real picture inside a letterboxed upload (TikTok caption/watermark live in the black bars)."""
    cap = cv2.VideoCapture(video)
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    rows, cols = [], []
    for k in range(24):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(n * (k + 0.5) / 24))
        ok, f = cap.read()
        if not ok:
            continue
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        lit = g > 18
        rows.append(lit.mean(axis=1))
        cols.append(lit)
    r = np.median(rows, axis=0) > 0.9
    best, cur, start = (0, 0), 0, 0
    for i, v in enumerate(list(r) + [False]):
        if v:
            if cur == 0:
                start = i
            cur += 1
        else:
            if cur > best[1] - best[0]:
                best = (start, start + cur)
            cur = 0
    y0, y1 = best
    if y1 - y0 < 64:
        h, w = cols[0].shape
        return 0, 0, w, h
    c = np.median([l[y0:y1].mean(axis=0) for l in cols], axis=0) > 0.5
    xs = np.where(c)[0]
    x0, x1 = int(xs[0]), int(xs[-1]) + 1
    y0, y1 = y0 + 2, y1 - 2          # stay clear of the soft bar edge
    w, h = (x1 - x0) // 2 * 2, (y1 - y0) // 2 * 2
    return x0, y0, w, h


def cmd_prep(a):
    take = a.take
    d = take_dir(take, "source")
    x, y, w, h = detect_content_box(a.video)
    log(f"content box {w}x{h} at ({x},{y})")
    src = os.path.join(d, "take.mp4")
    trim = []
    if a.start:
        trim += ["-ss", str(a.start)]
    trim += ["-i", a.video]
    if a.duration:
        trim += ["-t", str(a.duration)]
    vf = f"crop={w}:{h}:{x}:{y}"
    if min(w, h) > 1080:  # 4K phone video: work at 1080p (the asset step mattes >=720 px at native size)
        k = 1080 / min(w, h)
        vf += f",scale={int(w * k) // 2 * 2}:{int(h * k) // 2 * 2}:flags=lanczos"
        log(f"scaling {w}x{h} down to 1080p for the pipeline")
    ff(*trim, "-vf", vf + ",setsar=1", "-c:v", "libx264", "-crf", "12", "-preset", "slow",
       "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", src)
    W, H, fps, n = probe(src)
    seg = int(round(a.seg_seconds * fps))
    segs = []
    for i, s0 in enumerate(range(0, n, seg)):
        s1 = min(n, s0 + seg)
        p = os.path.join(d, f"seg{i:03d}.mp4")
        ff("-i", src, "-vf", f"trim=start_frame={s0}:end_frame={s1},setpts=PTS-STARTPTS", "-an",
           "-c:v", "libx264", "-crf", "12", "-preset", "slow", "-pix_fmt", "yuv420p", p)
        segs.append({"file": p, "start": s0, "frames": s1 - s0})
    m = {"take": take, "video": os.path.abspath(a.video), "content_box": [x, y, w, h], "trim_start": a.start or 0,
         "fps": fps, "frames": n, "size": [W, H], "segments": segs, "created": time.strftime("%Y-%m-%d %H:%M")}
    save_manifest(take, m)
    log(f"prep: {n} frames at {fps:g} fps, {len(segs)} segments -> {d}")


# ---------------------------------------------------------------- asset
def face_stats(plate, matte_path, stills_dir, fps):
    """Face height in the 2x plate, best reference frames, subject extent for the swap crop."""
    det = cv2.FaceDetectorYN.create(YUNET, "", (320, 320), 0.6)
    cap, capm = cv2.VideoCapture(plate), cv2.VideoCapture(matte_path)
    heights, cands, lefts, rights, i = [], [], [], [], 0
    while True:
        ok, f = cap.read()
        okm, mf = capm.read()
        if not ok or not okm:
            break
        if i % 3 == 0:
            m = mf[:, :, 2]
            cols = np.where((m > 128).any(axis=0))[0]
            if len(cols):
                lefts.append(cols[0]); rights.append(cols[-1])
            det.setInputSize((f.shape[1], f.shape[0]))
            _, faces = det.detect(f)
            if faces is not None and len(faces):
                fc = max(faces, key=lambda r: r[14])
                heights.append(float(fc[3]))
                # frontal score: eyes level and nose centred between them
                (ex1, ey1), (ex2, ey2), (nx, _) = fc[4:6], fc[6:8], fc[8:10]
                frontal = 1 - abs((nx - ex1) / max(1, ex2 - ex1) - 0.5) - abs(ey1 - ey2) / max(1, fc[3])
                sharp = cv2.Laplacian(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()
                cands.append((frontal * fc[14], sharp, i))
        i += 1
    # stills: one every 10 s + the 3 most frontal/sharp frames, saved as RGBA cut-outs
    want = set(range(0, i, int(fps * 10)))
    cands.sort(reverse=True)
    best = []
    for c in cands:
        if all(abs(c[2] - b) > fps * 3 for b in best):
            best.append(c[2])
        if len(best) == 3:
            break
    want |= set(best)
    cap, capm = cv2.VideoCapture(plate), cv2.VideoCapture(matte_path)
    j = 0
    while True:
        ok, f = cap.read()
        okm, mf = capm.read()
        if not ok or not okm:
            break
        if j in want:
            rgba = np.dstack([f, mf[:, :, 2]])
            tag = "best" if j in best else "t"
            cv2.imwrite(os.path.join(stills_dir, f"{tag}_{j / fps:06.1f}s.png"), rgba)
        j += 1
    return {
        "face_height_px_median": round(float(np.median(heights)), 1) if heights else None,
        "face_height_px_p10": round(float(np.percentile(heights, 10)), 1) if heights else None,
        "face_detected_ratio": round(len(heights) / max(1, math.ceil(i / 3)), 2),
        "subject_x_range": [int(np.percentile(lefts, 2)), int(np.percentile(rights, 98))] if lefts else None,
        "best_frames_s": [round(b / fps, 1) for b in best],
    }


def publish_asset_pair(plate, matte, pp, mp, frames):
    """Copy both files before replacing either. A broken pair must never count as ready."""
    token = "." + uuid.uuid4().hex + ".mp4"
    staged = [pp + token, mp + token]
    marker = pp + ".incomplete"
    try:
        for src, tmp in zip((plate, matte), staged):
            shutil.copyfile(src, tmp)
        left, right = map(probe, staged)
        if left != right or left[3] != frames:
            raise ValueError("Plate and mask must match each other and the source frame count")
        with open(marker, "w", encoding="ascii") as f:
            f.write("Retry asset generation before compositing")
        os.replace(staged[0], pp)
        os.replace(staged[1], mp)
        os.remove(marker)
    finally:
        for path in staged:
            try:
                os.remove(path)
            except FileNotFoundError:
                pass


def cmd_asset(a):
    take = a.take
    m = load_manifest(take)
    work = take_dir(take, "work", "asset")
    upscale = m["size"][1] < 720             # social uploads (320 px tall) get RealESRGAN 2x
    plates, mattes = [], []
    def ready(i):
        pp = os.path.join(work, f"plate{i:03d}.mp4")
        return (not a.force and os.path.isfile(pp) and not os.path.exists(pp + ".incomplete")
                and os.path.isfile(os.path.join(work, f"matte{i:03d}.mp4")))
    todo = sum(not ready(i) for i in range(len(m["segments"])))
    use("vp_01_asset_segment", todo)
    for i, s in enumerate(m["segments"]):
        pp, mp = os.path.join(work, f"plate{i:03d}.mp4"), os.path.join(work, f"matte{i:03d}.mp4")
        if ready(i):
            plates.append(pp); mattes.append(mp)
            continue
        g = wf("vp_01_asset_segment.api.json")
        g["1"]["inputs"]["file"] = stage(s["file"], f"vp_{take}_seg{i:03d}.mp4")
        if not upscale:                      # camera footage: already big enough, matte at native size
            for k in ("3", "4"):
                g.pop(k)
            for k, inp in (("6", "image"), ("9", "images"), ("13", "images")):
                g[k]["inputs"][inp] = ["2", 0]
        g["9"]["inputs"]["max_objects"] = m.get("people", 1) or 1
        g["9"]["inputs"]["detection_threshold"] = m.get("detect_threshold", 0.5)
        g["14"]["inputs"]["filename_prefix"] = f"vp/{take}/plate{i:03d}"
        g["17"]["inputs"]["filename_prefix"] = f"vp/{take}/matte{i:03d}"
        log(f"asset segment {i + 1}/{len(m['segments'])}")
        o = comfy(g, f"asset seg {i}")
        publish_asset_pair(o["14"][0], o["17"][0], pp, mp, s["frames"])
        plates.append(pp); mattes.append(mp)

    d = take_dir(take, "asset")
    src = os.path.join(TAKES, take, "source", "take.mp4")
    plate, matte = os.path.join(d, "plate_2x.mp4" if upscale else "plate.mp4"), os.path.join(d, "matte.mp4")
    frames = sum(segment["frames"] for segment in m["segments"])
    concat(plates, plate, audio_from=src, expected_frames=frames)
    concat(mattes, matte, expected_frames=frames)
    log("building alpha + green-screen versions")
    # ProRes 4444 with alpha: drops straight into Premiere / Resolve / Final Cut / After Effects
    ff("-i", plate, "-i", matte, "-filter_complex", "[1:v]format=gray[a];[0:v][a]alphamerge,format=yuva444p10le[v]",
       "-map", "[v]", "-map", "0:a?", "-c:v", "prores_ks", "-profile:v", "4444", "-c:a", "pcm_s16le",
       os.path.join(d, "performance_alpha.mov"))
    # green screen for phone editors (CapCut etc.) that only key colours
    ff("-i", plate, "-i", matte, "-filter_complex",
       "[1:v]format=gray[a];[0:v][a]alphamerge[fg];color=c=0x00B140:s=%dx%d:r=%g[bg];[bg][fg]overlay=shortest=1[v]"
       % (*probe(plate)[:2], m["fps"]), "-map", "[v]", "-map", "0:a?", "-c:v", "libx264", "-crf", "14",
       "-pix_fmt", "yuv420p", "-c:a", "copy", os.path.join(d, "greenscreen.mp4"))
    stills = take_dir(take, "asset", "stills")
    log("measuring face size, picking reference stills")
    st = face_stats(plate, matte, stills, m["fps"])
    W, H, _, n = probe(plate)
    m["asset"] = {"plate": plate, "matte": matte, "size": [W, H], "frames": n, "scale": 2 if upscale else 1, **st}
    save_manifest(take, m)
    fh = st["face_height_px_median"]
    log(f"asset done -> {d}")
    log(f"face height in plate: median {fh} px (p10 {st['face_height_px_p10']}); "
        f"detected in {st['face_detected_ratio']:.0%} of sampled frames")


# ---------------------------------------------------------------- images (backgrounds, character refs)
def gen_image(prompt, w, h, seed, prefix):
    g = wf("vp_02_generate_image.api.json")
    g["57:27"]["inputs"]["text"] = prompt
    g["57:13"]["inputs"].update(width=w, height=h)
    g["57:3"]["inputs"]["seed"] = seed
    g["9"]["inputs"]["filename_prefix"] = prefix
    return comfy(g, "image")["9"][0]


def cmd_background(a):
    os.makedirs(BGS, exist_ok=True)
    dst = os.path.join(BGS, a.name + ".png")
    if a.image:
        img = cv2.imread(a.image)
        if img is None:
            sys.exit("cannot read " + a.image)
        cv2.imwrite(dst, img)
    else:
        use("vp_02_generate_image")
        log("generating background")
        shutil.copyfile(gen_image(a.prompt + ", empty scene, no people", 1152, 640, a.seed, "vp/backgrounds/" + a.name), dst)
    log("background ->", dst)


def cmd_ref(a):
    os.makedirs(REFS, exist_ok=True)
    dst = os.path.join(REFS, a.name + ".png")
    prompt = (a.prompt + ", waist-up, standing facing the camera, arms relaxed at the sides, plain light grey wall "
              "background, soft even indoor light, realistic photograph, sharp focus")
    use("vp_02_generate_image")
    log("generating character reference")
    shutil.copyfile(gen_image(prompt, 768, 1024, a.seed, "vp/refs/" + a.name), dst)
    log("reference ->", dst)


def render_set_ryzen(name, opts, png):
    """Sync sets/ to the Ryzen, queue the Blender job, wait for the PNG. Returns seconds taken, or raises."""
    t = time.time()
    r = subprocess.run(["robocopy", SETS, os.path.join(RYZEN, "sets"), "/MIR", "/XD", "renders", "__pycache__",
                        "/NFL", "/NDL", "/NJH", "/NJS", "/NP", "/R:2", "/W:2"], capture_output=True, text=True)
    if r.returncode >= 8:
        raise RuntimeError("could not copy sets to the Ryzen: " + r.stdout[-500:])
    jid = ryzen_submit({"type": "blender", "script": name + ".py", "args": opts})
    log(f"queued on the Ryzen as {jid} (sync {time.time() - t:.0f} s)")
    ryzen_wait(jid, timeout=3600)
    shutil.copyfile(os.path.join(RYZEN, "render-queue", "done", jid + ".png"), png)
    sec = time.time() - t
    learn_rate("blender_set", sec)
    return sec


def cmd_set(a):
    """Render sets/<name>.py in Blender (headless) into backgrounds/<out>.png, sized to the take's plate.

    The set is code, so the same room comes back identical in every take, and the camera height, lens and
    depth of field can be matched to the real phone.
    --on auto (default) renders on the Ryzen when its worker is running and idle, otherwise here; ryzen / local
    force one machine. Local renders also save sets/renders/<out>.blend for hand edits."""
    script = os.path.join(SETS, a.name + ".py")
    if not os.path.exists(script):
        sys.exit("no set script " + script)
    w, h = 1152, 640
    if a.take:
        w, h = load_manifest(a.take)["asset"]["size"]
    out = a.out or (a.name if a.light == "day" else f"{a.name}_{a.light}")
    os.makedirs(BGS, exist_ok=True)
    png = os.path.join(BGS, out + ".png")
    opts = ["--width", str(w), "--height", str(h), "--light", a.light, "--seed", str(a.seed), "--samples", str(a.samples),
            "--cam-height", str(a.cam_height), "--focal", str(a.focal), "--tilt", str(a.tilt), "--focus", str(a.focus),
            "--fstop", str(a.fstop), "--exposure", str(a.exposure)]
    where = a.on
    if where == "auto":
        if os.environ.get("VP_ON", "auto").lower() in ("rog", "local"):
            where = "local"
        else:
            where = "ryzen" if use("blender_set") == "ryzen" else "local"
    if where == "ryzen":
        if not ryzen_worker():
            sys.exit("the Ryzen render worker is not running (see ryzen\\README in the pipeline README)")
        log(f"rendering set {a.name} ({a.light}) at {w}x{h} x2 on the Ryzen")
        try:
            sec = render_set_ryzen(a.name, opts, png)
        except RuntimeError as e:
            if a.on == "ryzen":
                sys.exit(str(e))
            log(f"{e}\nfalling back to rendering here")
            where = "local"
        else:
            log(f"set -> {png}  ({sec:.0f} s on the Ryzen)   use:  vp.py bgswap --take TAKE --background {out}")
            return
    if not os.path.exists(BLENDER):
        sys.exit("Blender not found at " + BLENDER + " (set VP_BLENDER)")
    os.makedirs(os.path.join(SETS, "renders"), exist_ok=True)
    cmd = [BLENDER, "-b", "--factory-startup", "--python", script, "--", "--out", png,
           "--blend", os.path.join(SETS, "renders", out + ".blend")] + opts
    log(f"rendering set {a.name} ({a.light}) at {w}x{h} x2 here")
    t = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode or not os.path.exists(png):
        sys.exit(r.stdout[-3000:] + r.stderr[-3000:])
    log(f"set -> {png}  ({time.time() - t:.0f} s)   use:  vp.py bgswap --take TAKE --background {out}")


def cmd_ryzen(a):
    """Show the Ryzen render worker's state."""
    wk = ryzen_worker()
    print(json.dumps(wk, indent=1) if wk else f"Ryzen render worker not running (no fresh heartbeat under {RYZEN})")


# ---------------------------------------------------------------- background swap
def cmd_bgswap(a):
    take = a.take
    m = load_manifest(take)
    if "asset" not in m:
        sys.exit("run asset first")
    bg = a.background if os.path.exists(a.background) else os.path.join(BGS, a.background + ".png")
    if not os.path.exists(bg):
        sys.exit("no background " + a.background)
    name = os.path.splitext(os.path.basename(bg))[0]
    use("vp_03_bgswap_segment", len(m["segments"]))
    bg_in = stage(bg, f"vp_bg_{name}.png")
    work = take_dir(take, "work", "bgswap_" + name)
    parts = []
    for i in range(len(m["segments"])):
        if os.path.exists(os.path.join(TAKES, take, "work", "asset", f"plate{i:03d}.mp4.incomplete")):
            raise ValueError("Interrupted plate and mask transfer. Run asset again.")
        g = wf("vp_03_bgswap_segment.api.json")
        g["1"]["inputs"]["file"] = stage(os.path.join(TAKES, take, "work", "asset", f"plate{i:03d}.mp4"), f"vp_{take}_plate{i:03d}.mp4")
        g["3"]["inputs"]["file"] = stage(os.path.join(TAKES, take, "work", "asset", f"matte{i:03d}.mp4"), f"vp_{take}_matte{i:03d}.mp4")
        g["6"]["inputs"]["image"] = bg_in
        g["10"]["inputs"]["strength"] = a.harmonize
        g["13"]["inputs"]["filename_prefix"] = f"vp/{take}/bg_{name}_{i:03d}"
        log(f"bgswap segment {i + 1}/{len(m['segments'])}")
        p = os.path.join(work, f"{i:03d}.mp4")
        shutil.copyfile(comfy(g, f"bgswap seg {i}")["13"][0], p)
        parts.append(p)
    dst = os.path.join(take_dir(take, "bgswap"), f"{take}_{name}.mp4")
    concat(parts, dst, audio_from=os.path.join(TAKES, take, "source", "take.mp4"),
           expected_frames=m.get("frames"))
    log("bgswap ->", dst)


# ---------------------------------------------------------------- character swap
def swap_crop(m, max_aspect, gh):
    """Window around her: wide enough for her gestures up to max_aspect (width/height), full plate height.
    Generation height gh sets face size (640 -> ~160 px face on these takes); wider windows cost much more time."""
    W, H = m["asset"]["size"]
    x0, x1 = m["asset"]["subject_x_range"] or (0, W)
    need = int((x1 - x0) * 1.12)
    cw = min(W, int(H * max_aspect), max(int(H * 0.75), need))
    cx = (x0 + x1) // 2
    left = max(0, min(W - cw, cx - cw // 2))
    gw = int(round(gh * cw / H / 32)) * 32
    return left, cw, H, gw, gh


def feather_mask(w, h, f):
    m = np.ones((h, w), np.float32)
    ramp = np.linspace(0, 1, f, dtype=np.float32)
    m[:, :f] *= ramp; m[:, -f:] *= ramp[::-1]
    return m[..., None]


def cmd_swap(a):
    take = a.take
    m = load_manifest(take)
    if "asset" not in m:
        sys.exit("run asset first")
    ref = a.ref if os.path.exists(a.ref) else os.path.join(REFS, a.ref + ".png")
    if not os.path.exists(ref):
        sys.exit("no reference image " + a.ref)
    out_name = a.out or os.path.splitext(os.path.basename(ref))[0]
    fps = m["fps"]
    left, cw, ch, gw, gh = swap_crop(m, a.max_aspect, a.height)
    log(f"swap crop {cw}x{ch} at x={left} -> generated at {gw}x{gh}")
    work = take_dir(take, "work", "swap_" + out_name)
    plate = m["asset"]["plate"]

    s0 = int(round((a.start or 0) * fps))
    n_all = m["asset"]["frames"]
    s1 = n_all if not a.duration else min(n_all, s0 + int(round(a.duration * fps)))
    n = s1 - s0
    drive = os.path.join(work, "drive.mp4")
    ff("-i", plate, "-vf", f"trim=start_frame={s0}:end_frame={s1},setpts=PTS-STARTPTS,crop={cw}:{ch}:{left}:0,"
       f"scale={gw}:{gh}:flags=lanczos", "-an", "-c:v", "libx264", "-crf", "10", "-pix_fmt", "yuv420p", drive)
    drive_frames = read_frames(drive)
    n = len(drive_frames)
    step = CHUNK - OVERLAP
    n_chunks = max(1, math.ceil((n - OVERLAP) / step))
    log(f"{n} frames -> {n_chunks} chunk(s) of {CHUNK}")
    use("vp_04_swap_chunk")
    ref_in = stage(ref, f"vp_ref_{out_name}.png")
    out_frames, prev = [], None
    for c in range(n_chunks):
        a0 = c * step
        fr = drive_frames[a0:a0 + CHUNK]
        real = len(fr)
        fr = fr + [fr[-1]] * (CHUNK - real)          # pad the last chunk to 81 (SCAIL needs 4n+1)
        cp = os.path.join(work, f"drive{c:03d}.mp4")
        vw = cv2.VideoWriter(cp + ".tmp.mp4", cv2.VideoWriter_fourcc(*"mp4v"), fps, (gw, gh))
        for f in fr:
            vw.write(f)
        vw.release()
        ff("-i", cp + ".tmp.mp4", "-c:v", "libx264", "-crf", "10", "-pix_fmt", "yuv420p", cp)
        os.remove(cp + ".tmp.mp4")
        g = wf("vp_04_swap_chunk.api.json")
        g["155"]["inputs"]["file"] = stage(cp, f"vp_{take}_{out_name}_drive{c:03d}.mp4")
        g["30"]["inputs"]["image"] = ref_in
        g["213:3"]["inputs"]["text"] = a.prompt
        g["213:178"]["inputs"]["value"] = gw
        g["213:179"]["inputs"]["value"] = gh
        g["213:19"]["inputs"]["noise_seed"] = a.seed
        g["202"]["inputs"]["filename_prefix"] = f"vp/{take}/swap_{out_name}_{c:03d}"
        if prev is None:
            for k in ("300", "301", "302", "303"):
                g.pop(k)
            g["213:114"]["inputs"].pop("previous_frames")
            g["201"]["inputs"]["images"] = ["213:6", 0]
        else:
            g["300"]["inputs"]["file"] = stage(prev, f"vp_{take}_{out_name}_prev{c:03d}.mp4")
        keep = os.path.join(work, f"out{c:03d}.mp4")
        if os.path.exists(keep) and not a.force:
            log(f"swap chunk {c + 1}/{n_chunks} already done (reused; --force to redo)")
        else:
            log(f"swap chunk {c + 1}/{n_chunks}")
            shutil.copyfile(comfy(g, f"swap chunk {c}")["202"][0], keep)
        frames = read_frames(keep)
        frames = frames[:real]
        out_frames += frames if prev is None else frames[OVERLAP:]
        prev = keep
    out_frames = out_frames[:n]

    d = take_dir(take, "swap")
    crop_path = os.path.join(d, f"{take}_{out_name}_crop.mp4")
    full_path = os.path.join(d, f"{take}_{out_name}.mp4")
    src = os.path.join(TAKES, take, "source", "take.mp4")
    t_args = ["-ss", f"{s0 / fps:.3f}", "-t", f"{n / fps:.3f}", "-i", src]
    # vertical crop version (good for TikTok/Reels as-is)
    tmp = crop_path + ".tmp.mp4"
    vw = cv2.VideoWriter(tmp, cv2.VideoWriter_fourcc(*"mp4v"), fps, (gw, gh))
    for f in out_frames:
        vw.write(f)
    vw.release()
    ff("-i", tmp, *t_args, "-map", "0:v", "-map", "1:a?", "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-shortest", crop_path)
    os.remove(tmp)
    # paste back into the full 2x plate with feathered side edges (background around her is kept by replace mode)
    cap = cv2.VideoCapture(plate)
    cap.set(cv2.CAP_PROP_POS_FRAMES, s0)
    W, H = m["asset"]["size"]
    fm = feather_mask(cw, ch, 64)
    edge = max(24, cw // 12)
    gain = None
    vw = cv2.VideoWriter(tmp, cv2.VideoWriter_fourcc(*"mp4v"), fps, (W, H))
    for f in out_frames:
        ok, bgf = cap.read()
        if not ok:
            break
        up = cv2.resize(f, (cw, ch), interpolation=cv2.INTER_LANCZOS4).astype(np.float32)
        win = bgf[:, left:left + cw].astype(np.float32)
        # replace mode re-renders the wall slightly off-tone: match the window's edge strips to the plate
        # (per channel gain, smoothed over time so it cannot flicker)
        strips = lambda im: np.concatenate([im[:, :edge], im[:, -edge:]], axis=1).reshape(-1, 3).mean(0)
        g = strips(win) / np.maximum(strips(up), 1)
        gain = g if gain is None else 0.9 * gain + 0.1 * g
        up = up * gain
        bgf[:, left:left + cw] = (up * fm + win * (1 - fm)).clip(0, 255).astype(np.uint8)
        vw.write(bgf)
    vw.release()
    ff("-i", tmp, *t_args, "-map", "0:v", "-map", "1:a?", "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-shortest", full_path)
    os.remove(tmp)
    log("swap ->", full_path)
    log("swap (vertical crop) ->", crop_path)


# ---------------------------------------------------------------- all
def cmd_all(a):
    cmd_prep(a)
    cmd_asset(argparse.Namespace(take=a.take, force=False))
    if a.bg_prompt:
        name = a.take + "_bg"
        cmd_background(argparse.Namespace(name=name, prompt=a.bg_prompt, image=None, seed=1))
        cmd_bgswap(argparse.Namespace(take=a.take, background=name, harmonize=0.15))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("prep"); p.add_argument("--video", required=True); p.add_argument("--take", required=True)
    p.add_argument("--start", type=float); p.add_argument("--duration", type=float); p.add_argument("--seg-seconds", type=float, default=5)
    p = sp.add_parser("asset"); p.add_argument("--take", required=True); p.add_argument("--force", action="store_true")
    p = sp.add_parser("background"); p.add_argument("--name", required=True); g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--prompt"); g.add_argument("--image"); p.add_argument("--seed", type=int, default=1)
    p = sp.add_parser("set"); p.add_argument("--name", required=True); p.add_argument("--take", help="match this take's plate size")
    p.add_argument("--out", help="background name (default NAME, or NAME_LIGHT)"); p.add_argument("--light", default="day")
    p.add_argument("--seed", type=int, default=1); p.add_argument("--samples", type=int, default=256)
    p.add_argument("--cam-height", type=float, default=1.25); p.add_argument("--focal", type=float, default=26.0)
    p.add_argument("--tilt", type=float, default=-2.0); p.add_argument("--focus", type=float, default=1.0)
    p.add_argument("--fstop", type=float, default=4.0); p.add_argument("--exposure", type=float, default=0.0)
    p.add_argument("--on", choices=["auto", "ryzen", "local"], default="auto", help="which machine renders (auto = Ryzen when idle)")
    sp.add_parser("ryzen")
    p = sp.add_parser("bgswap"); p.add_argument("--take", required=True); p.add_argument("--background", required=True)
    p.add_argument("--harmonize", type=float, default=0.15)
    p = sp.add_parser("ref"); p.add_argument("--name", required=True); p.add_argument("--prompt", required=True); p.add_argument("--seed", type=int, default=1)
    p = sp.add_parser("swap"); p.add_argument("--take", required=True); p.add_argument("--ref", required=True)
    p.add_argument("--prompt", required=True); p.add_argument("--start", type=float); p.add_argument("--duration", type=float)
    p.add_argument("--out"); p.add_argument("--seed", type=int, default=1)
    p.add_argument("--force", action="store_true", help="regenerate chunks already in work/ (needed after changing prompt, ref, seed or window)")
    p.add_argument("--max-aspect", type=float, default=1.0, help="widest swap window as width/height (1.0 = square; 1.55 fits wide arm gestures, ~2.5x slower)")
    p.add_argument("--height", type=int, default=SWAP_H, help="generation height (640 keeps the face ~160 px)")
    p = sp.add_parser("all"); p.add_argument("--video", required=True); p.add_argument("--take", required=True)
    p.add_argument("--start", type=float); p.add_argument("--duration", type=float); p.add_argument("--seg-seconds", type=float, default=5)
    p.add_argument("--bg-prompt")
    a = ap.parse_args()
    {"prep": cmd_prep, "asset": cmd_asset, "background": cmd_background, "set": cmd_set, "ryzen": cmd_ryzen, "bgswap": cmd_bgswap,
     "ref": cmd_ref, "swap": cmd_swap, "all": cmd_all}[a.cmd](a)


if __name__ == "__main__":
    main()
