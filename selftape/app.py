"""Self-tape studio: an AI scene reader and a line checker that run entirely on this computer.

Start:  venv\\Scripts\\python.exe app.py   then open http://127.0.0.1:8650
Home-network hosting (HTTPS + PIN) is switched on with network.py; settings live in server.json.
Nothing is sent off this machine or the home network. Takes are kept in ./takes.
"""
import errno
import difflib, gzip, hashlib, hmac, ipaddress, json, os, re, secrets, shutil, ssl, subprocess, sys, tempfile, threading, time, wave
import urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote

import numpy as np
import soundfile as sf

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "models")
CACHE = os.path.join(HERE, "cache")
TAKES = os.path.join(HERE, "takes")
CERTS = os.path.join(HERE, "certs")
CFG = {}
if os.path.exists(os.path.join(HERE, "server.json")):
    with open(os.path.join(HERE, "server.json")) as _fh:
        CFG = json.load(_fh)
HOST = CFG.get("host", "127.0.0.1")
PORT = int(os.environ.get("SELFTAPE_PORT", CFG.get("port", 8650)))
TLS = bool(CFG.get("tls"))
PIN_ON = bool(CFG.get("pin_hash"))
MAX_UPLOAD = 2 * 1024 ** 3  # a few minutes of 4K phone video
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_OFFLINE", "1")  # the Whisper model is already downloaded; never reach out

VOICES = [  # a short list of the clearest Kokoro voices
    ("af_heart", "Heart (US, female)"), ("af_bella", "Bella (US, female)"), ("af_nicole", "Nicole (US, female, soft)"),
    ("af_sarah", "Sarah (US, female)"), ("am_michael", "Michael (US, male)"), ("am_adam", "Adam (US, male)"),
    ("am_eric", "Eric (US, male)"), ("am_liam", "Liam (US, male, young)"), ("bf_emma", "Emma (UK, female)"),
    ("bf_isabella", "Isabella (UK, female)"), ("bm_george", "George (UK, male)"), ("bm_lewis", "Lewis (UK, male)"),
]

_tts = None
_stt = None
_rogq = False


PIPE = os.path.normpath(os.path.join(HERE, "..", "pipeline"))   # her projects: takes, cartoons, sets, actor kit
_sj = False
_editor = None

def protected_casting_refs():
    import productions
    return productions.casting_refs()


def editor_mod():
    global _editor
    if _editor is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("studio_edit", os.path.join(PIPE, "studio_edit.py"))
        _editor = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_editor)
    return _editor



def studio_jobs():
    """pipeline\\studio_jobs.py: the jobs the page starts (light ones here, heavy ones on the ROG), or None."""
    global _sj
    if _sj is False:
        mod = None
        p = os.path.join(PIPE, "studio_jobs.py")
        if os.path.exists(p):
            import importlib.util
            spec = importlib.util.spec_from_file_location("studio_jobs", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        _sj = mod
    return _sj


def rog_queue():
    """The studio's view of heavy jobs waiting for the ROG (pipeline\rogqueue.py), or None if it isn't here."""
    global _rogq
    if _rogq is False:
        mod = None
        sj = studio_jobs()
        if sj:
            mod = sj.Q
        elif os.path.exists(os.path.join(HERE, "rogqueue.py")):
            import importlib.util
            spec = importlib.util.spec_from_file_location("rogqueue", os.path.join(HERE, "rogqueue.py"))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        _rogq = mod
    return _rogq


RUNNER = None


JOB_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,140}$")


def rog_finished(days=2, most=6):
    """Heavy jobs whose results have come home lately, newest first, until she clears them."""
    q, out = rog_queue(), []
    for jd in reversed(q.job_dirs("archive")[-20:]) if q else []:
        j = q.load_job(jd)
        done = next((h for h in reversed((j or {}).get("history") or []) if h.get("event") == "collected"), None)
        if not done or j.get("cleared") or studio_jobs().gone_by(done.get("time")) > days * 86400:
            continue
        film = f"animate/{j.get('project')}/{j.get('project')}_final.mp4"
        out.append({"id": j["id"], "label": q.label(j), "show": studio_jobs().titled(j, q.label(j)), "kind": j["kind"], "finished": done["time"], "open": studio_jobs().page(j),
                    "result": film if j["kind"] == "animate_make" and os.path.exists(os.path.join(PIPE, *film.split("/"))) else None})
    return out[:most]


def rog_clear(jid):
    q = rog_queue()
    jd = os.path.join(q.QROOT, "archive", jid) if q else ""
    j = q.load_job(jd) if jd and os.path.isdir(jd) else None
    if not j:
        return False
    j["cleared"] = q.now()
    q.save_job(j | {"_dir": jd})
    return True


def job_action(act, jid, rog):
    """Cancel a waiting job, stop a running one, try a failed one again, or clear a finished/failed one."""
    if not JOB_ID.match(jid):
        return False
    if rog and act == "clear" and rog_clear(jid):
        return True
    if rog:
        q = rog_queue()
        if not q:
            return False
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                return {"cancel": lambda: q.cancel(jid) is None, "stop": lambda: q.request_stop(jid),
                        "retry": lambda: q.retry(jid) is None, "clear": lambda: q.dismiss(jid)}[act]()
            except (SystemExit, OSError, KeyError):
                return False
    sj = studio_jobs()
    if not sj:
        return False
    if act == "stop":
        return bool(RUNNER and RUNNER.stop_job(jid))
    return bool({"cancel": sj.cancel, "retry": sj.retry, "clear": sj.dismiss}[act](jid))


def clear_finished():
    """Clear every finished job off the list at once. Failed ones stay: they need somebody to look at them."""
    sj, n = studio_jobs(), 0
    for p in sj.jobs("done") if sj else []:
        j = sj.read(p)
        if j and not j.get("dismissed"):
            n += bool(sj.dismiss(j["id"]))
    for r in rog_finished(most=1000) if sj else []:
        n += bool(rog_clear(r["id"]))
    return n


def jobs_summary():
    sj = studio_jobs()
    return {"here": sj.summary() if sj else None, "rog": queue_summary(), "busy": bool(RUNNER and RUNNER.busy()), "library": library_stamp()}


# ---------- her files: finished videos, pictures and reports, streamed to any signed-in device ----------
MEDIA_DIRS = ("takes/", "animate/", "backgrounds/", "actors/", "refs/", "cast/", "voicebank/")
MEDIA_TYPES = {".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".png": "image/png",
               ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".wav": "audio/wav",
               ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".ogg": "audio/ogg", ".html": "text/html; charset=utf-8", ".txt": "text/plain; charset=utf-8"}


def media_path(rel):
    from urllib.parse import unquote
    rel = unquote(rel).replace("\\", "/").lstrip("/")
    # Curated audio is a separate, narrow authenticated media namespace.
    if rel.startswith("edits/audio/"):
        try:
            return str(editor_mod().audio_file(PIPE, rel))
        except (ValueError, OSError):
            return None
    if rel.startswith("edits/neural/"):
        try:return str(editor_mod().neural_media(PIPE,rel))
        except (OSError,ValueError,KeyError):return None
    # Other editor media is intentionally limited to finished UUID-named MP4s.
    is_edit_export = bool(re.fullmatch(r"edits/[a-f0-9]{32}/exports/[a-f0-9]{32}\.mp4", rel))
    if ".." in rel.split("/") or (not rel.startswith(MEDIA_DIRS) and not is_edit_export):
        return None
    full = os.path.realpath(os.path.join(PIPE, *rel.split("/")))
    if not full.startswith(os.path.realpath(PIPE) + os.sep) or not os.path.isfile(full):
        return None
    if is_edit_export and not editor_mod().available_export(PIPE, full):
        return None
    if rel.startswith("takes/") and len(rel.split("/")) > 2:
        try:
            require_creative_take(rel.split("/")[1])
        except ValueError:
            return None
    if os.path.splitext(full)[1].lower() not in MEDIA_TYPES:
        return None
    return full


# ---------- her scene library: saved on this computer so every device sees the same scenes ----------
SCENES = os.path.join(HERE, "scenes")
SCENE_ID = re.compile(r"s\d{8}-\d{6}-[0-9a-f]{4}$")
_scene_lock = threading.Lock()


def scene_file(sid):
    if not isinstance(sid, str) or not SCENE_ID.match(sid):
        raise ValueError("bad scene id")
    return os.path.join(SCENES, sid + ".json")


def scene_read(sid):
    try:
        with open(scene_file(sid), encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return None


def put_in_place(tmp, path):
    """Windows won't replace a file while another page is reading it: wait a moment and try again, up to half a second."""
    for wait in (.05, .1, .15, .2, None):
        try:
            return os.replace(tmp, path)
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def scene_write(sc):
    f = scene_file(sc["id"])
    tmp = f + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(sc, fh, ensure_ascii=False, indent=1)
    put_in_place(tmp, f)


def scene_title(text, characters=()):
    """A starting title: the script's own, else the first scene heading ("School hallway - after class"), else who's in it."""
    named = script_front(text)["title"]
    if named:
        return named[:60]
    for line in text.splitlines()[:40]:
        m = re.match(r"\s*(?:INT|EXT|INT\.?/EXT|I/E)\.?\s+(.+)", line)
        if m:
            return m.group(1).strip().capitalize()[:60]
    if characters:
        names = [c.title() for c in characters[:3]]
        return (", ".join(names[:-1]) + " & " + names[-1] if len(names) > 1 else names[0])[:60]
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    return first[:60] or "Untitled scene"


def scenes_list():
    out = []
    for name in os.listdir(SCENES) if os.path.isdir(SCENES) else []:
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(SCENES, name), encoding="utf-8") as fh:
                sc = json.load(fh)
        except (OSError, ValueError):
            continue
        runs = sc.get("runs") or []
        out.append({"id": sc["id"], "title": sc.get("title") or "Untitled scene", "me": sc.get("me"),
                    "lines": sc.get("lines", 0), "characters": sc.get("characters", []), "updated": sc.get("updated"),
                    "runs": len(runs), "last": runs[-1] if runs else None})
    return sorted(out, key=lambda x: x["updated"] or "", reverse=True)


BEAT_FIELDS = ("want", "tactic", "feel")


def beat_notes(beats):
    """{line key: {want, tactic, feel}}, keyed by part, line and which repeat of it; empty notes are dropped.
    Past 500 notes the rest are left out, so the scene and its script still save (Round 2, R2-6)."""
    if not isinstance(beats, dict):
        raise ValueError("Those beat notes couldn't be saved.")
    out = {}
    for key, note in list(beats.items())[:500]:
        if isinstance(note, dict):
            note = {f: str(note.get(f) or "").strip()[:200] for f in BEAT_FIELDS}
            note = {f: v for f, v in note.items() if v}
            if note:
                out[str(key)[:2100]] = note
    return out


PREP_FIELDS = ("who", "where", "before", "want", "obstacle")


def scene_prep(prep):
    """Scene prep (December 17 review): the five given-circumstances questions, a few words each; empty ones dropped."""
    if not isinstance(prep, dict):
        raise ValueError("That scene prep couldn't be saved.")
    out = {f: re.sub(r"\s+", " ", str(prep.get(f) or "")).strip()[:300] for f in PREP_FIELDS}
    return {f: v for f, v in out.items() if v}


class SceneConflict(ValueError):
    """The scene was saved from another device or window since this page read it (Round 2, R2-7)."""
    def __init__(self, sc):
        super().__init__("This scene changed on another device.")
        self.scene = sc


def scene_save(d):
    """rev: the scene revision the page last read. Pages that send it are refused (SceneConflict) when the scene has
    been saved since; pages that don't (older pages, imports) save as before. Runs and off-book dates don't count."""
    text = str(d.get("text", ""))
    if len(text) > 200_000:
        raise ValueError("That script is too long (over 200,000 characters).")
    voice = d.get("voice") or {}
    if not isinstance(voice, dict) or len(voice) > 60:
        raise ValueError("bad voices")
    voice = {str(k)[:80]: str(v)[:60] for k, v in voice.items()}
    parsed = parse_script(text)
    with _scene_lock:
        sc = scene_read(d["id"]) if d.get("id") else None
        if d.get("id") and sc is None:
            raise ValueError("That scene was deleted.")
        rev = d.get("rev")
        if sc is not None and rev is not None and (type(rev) is not int or rev != sc.get("rev", 0)):
            raise SceneConflict(sc)
        if sc is None and d.get("migrate"):  # a device moving its old saved script here: once per script
            same = [x for x in scenes_list() if (scene_read(x["id"]) or {}).get("text") == text]
            if same:
                return scene_read(same[0]["id"])
        if sc is None:
            os.makedirs(SCENES, exist_ok=True)
            sc = {"id": time.strftime("s%Y%m%d-%H%M%S-") + secrets.token_hex(2), "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
                  "runs": []}
        if d.get("beats") is not None:  # beat notes on her lines (December 17 audit, U5); older pages don't send them
            sc["beats"] = beat_notes(d["beats"])
        if d.get("prep") is not None:   # scene prep; older pages don't send it
            sc["prep"] = scene_prep(d["prep"])
        title = str(d.get("title") or "").strip()[:80]
        sc.update(title=title or scene_title(text, parsed["characters"]), titled=bool(title), text=text, me=str(d.get("me") or "")[:80] or None, voice=voice,
                  lines=len(parsed["lines"]), characters=parsed["characters"], updated=time.strftime("%Y-%m-%dT%H:%M:%S"),
                  rev=sc.get("rev", 0) + 1)
        scene_write(sc)
    return sc


def scene_add_run(sid, res, me):
    with _scene_lock:
        sc = scene_read(sid)
        if not sc:
            return
        sc.setdefault("runs", []).append({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "me": me,
                                          "pct": round(res["accuracy"] * 100), "perfect": res["perfect"],
                                          "her_lines": res["her_lines"], "pick": res["pickup_avg"], "take": res.get("take")})
        sc["runs"] = sc["runs"][-30:]
        scene_write(sc)


def scene_delete(sid):
    """Moves the scene to scenes\\_deleted (a grown-up can put it back)."""
    with _scene_lock:
        f = scene_file(sid)
        if os.path.exists(f):
            os.makedirs(os.path.join(SCENES, "_deleted"), exist_ok=True)
            os.replace(f, os.path.join(SCENES, "_deleted", os.path.basename(f)))
            return True
    return False


# ---------- her takes: sent from the phone, checked, made into casting copies and set versions ----------
ACTOR = CFG.get("actor", "performer")
VIDEO_EXTS = ("mp4", "mov", "m4v", "webm", "mkv")
TAKE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
SETTINGS = os.path.join(HERE, "studio.json")
_take_lock = threading.Lock()


def adir(*p):
    return os.path.join(PIPE, "actors", ACTOR, *p)


def jread(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def jwrite(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    put_in_place(path + ".tmp", path)


def settings():
    return {"casting_name": "Performer"} | (jread(SETTINGS, {}) or {})


def settings_save(d):
    name = str(d.get("casting_name", "")).strip()
    if not re.match(r"^[A-Za-z][A-Za-z .'-]{0,39}$", name):
        raise ValueError("Use letters only (spaces, - and ' are fine), up to 40.")
    s = settings() | {"casting_name": name}
    jwrite(SETTINGS, s)
    return s


def slug(text, n=30):
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", str(text).lower())).strip("-")[:n].strip("-")


def file_part(text):
    """'Maya Lopez' -> 'Maya-Lopez' for casting file names (letters, numbers and -)."""
    words = re.findall(r"[A-Za-z0-9]+", str(text))
    return "-".join(w.capitalize() if w.isupper() else w[:1].upper() + w[1:] for w in words)[:40]


def take_path(tid):
    if not isinstance(tid, str) or not TAKE_NAME.match(tid):
        raise ValueError("bad take")
    for ext in VIDEO_EXTS:
        p = adir("takes", f"{tid}.{ext}")
        if os.path.exists(p):
            return p
    raise ValueError("That take isn't here any more.")


def take_meta(tid):
    return jread(adir("analysis", tid + ".studio.json"), {}) or {}


_gone = set()              # takes that were deleted: what was still working on them writes nothing back


def take_meta_set(tid, **kw):
    with _take_lock:
        m = take_meta(tid) | kw
        if tid in _gone:
            return m
        jwrite(adir("analysis", tid + ".studio.json"), m)
    return m


def take_new_id(piece):
    """The next free number. A deleted take keeps its own, or deleting the next one would write over it."""
    import glob
    day = time.strftime("%Y-%m-%d")
    n = 1
    while glob_takes(f"{day}_{piece}_take{n}") or glob.glob(adir("_deleted", f"{day}_{piece}_take{n}.*")):
        n += 1
    return f"{day}_{piece}_take{n}"


def glob_takes(tid):
    import glob
    return glob.glob(adir("takes", tid + ".*"))


def save_upload(rfile, length, final, fh):
    """Publish only a complete, closed file. The caller owns an exclusive reservation."""
    part = fh.name
    try:
        with fh:
            while length:
                try:
                    chunk = rfile.read(min(length, 1 << 20))
                except OSError:
                    chunk = b""
                if not chunk:
                    raise ValueError("The recording didn't finish sending. Check your Wi-Fi and try again.")
                fh.write(chunk)
                length -= len(chunk)
        os.rename(part, final)  # Windows refuses to overwrite an existing recording
    except Exception:
        try:
            os.remove(part)
        except OSError:
            pass  # never hide the original error
        raise


def receive_take(rfile, length, ext, scene_id):
    """Stores the phone's file exactly as sent (never re-encoded) in her take library."""
    if length <= 0:
        raise ValueError("This recording is empty. Choose a recording with sound or video.")
    sc = scene_read(scene_id) if scene_id else None
    piece = slug(sc["title"]) if sc else "free"
    piece = piece or "scene"
    with _take_lock:
        tid = take_new_id(piece)
        os.makedirs(adir("takes"), exist_ok=True)
        fh = open(adir("takes", tid + ".uploading"), "xb")
    save_upload(rfile, length, adir("takes", f"{tid}.{ext}"), fh)
    take_meta_set(tid, id=tid, scene=sc["id"] if sc else None, scene_title=sc["title"] if sc else None,
                  me=(sc or {}).get("me"), uploaded=time.strftime("%Y-%m-%dT%H:%M:%S"), size=length, lines_state="waiting")
    threading.Thread(target=process_take, args=(tid,), daemon=True).start()
    return tid


def resume_takes():
    """Takes whose check was cut off by a restart: heard again, one at a time. Twice at most, so a take that itself
    stops the Studio can't do so forever."""
    import glob
    for f in sorted(glob.glob(adir("analysis", "*.studio.json"))):
        m = jread(f, {}) or {}
        tid = os.path.basename(f)[:-len(".studio.json")]
        if m.get("lines_state") not in ("waiting", "checking"):
            continue
        try:
            take_path(tid)
        except ValueError:
            continue                          # deleted meanwhile
        tries = int(m.get("resumed") or 0)
        if tries >= 2:
            take_meta_set(tid, lines_state="failed", lines_error="the check was interrupted. Your take is safe.")
            continue
        take_meta_set(tid, resumed=tries + 1)
        process_take(tid)


REHEARSAL_DAYS = 30


def tidy_rehearsals(now=None):
    """Moves rehearsal recordings that no scene lists any more, older than REHEARSAL_DAYS, to takes\\_deleted. Nothing is
    erased (a grown-up can put them back). If any scene can't be read, nothing is moved."""
    import glob
    used = set()
    for f in glob.glob(os.path.join(SCENES, "*.json")) + glob.glob(os.path.join(SCENES, "_deleted", "*.json")):
        sc = jread(f)
        if not isinstance(sc, dict):
            return 0
        used |= {r.get("take") for r in sc.get("runs") or [] if isinstance(r, dict)}
    old, moved = (now or time.time()) - REHEARSAL_DAYS * 86400, 0
    for f in glob.glob(os.path.join(TAKES, "take-*")):
        name = os.path.basename(f)
        if name.endswith((".json", ".uploading")) or name in used or os.path.getmtime(f) > old:
            continue
        os.makedirs(os.path.join(TAKES, "_deleted"), exist_ok=True)
        try:
            for part in (f + ".json", f):     # the recording last, so a half-finished move is finished next time
                if os.path.exists(part):
                    os.replace(part, os.path.join(TAKES, "_deleted", os.path.basename(part)))
            moved += 1
        except OSError:
            pass                              # being played right now: next time
    return moved


def starter_sounds():
    """The sound effects that come with Studio Edit, made here the first time."""
    import importlib.util
    f = os.path.join(PIPE, "studio_sounds.py")
    if os.path.isfile(f):
        spec = importlib.util.spec_from_file_location("studio_sounds", f)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.ensure(PIPE)


STARTED = time.time()


def tidy_uploads():
    """What a recording that never finished sending left behind when the Studio stopped. The device still has the recording."""
    import glob
    for f in glob.glob(adir("takes", "*.uploading")) + glob.glob(os.path.join(TAKES, "*.uploading")):
        if os.path.getmtime(f) < STARTED:         # anything newer is arriving right now
            os.remove(f)


def after_start():
    for job in (starter_sounds, tidy_uploads, resume_takes, tidy_rehearsals):
        try:
            job()
        except Exception as e:
            print(f"{job.__name__}: {type(e).__name__}: {e}", flush=True)


def process_take(tid):
    """Hears the take once: the line check uses the words, and the check card job finds them already written."""
    try:
        f = take_path(tid)
        take_meta_set(tid, lines_state="checking")
        heard, segs = hear(f)
        if tid in _gone:
            return
        jwrite(adir("analysis", tid + ".transcript.json"), {"segments": segs})
        meta = take_meta(tid)
        sc = scene_read(meta["scene"]) if meta.get("scene") else None
        if sc:
            parsed = parse_script(sc["text"])
            me = sc.get("me") if sc.get("me") in parsed["characters"] else (parsed["characters"] or [None])[0]
            if parsed["lines"] and me:
                res = check_take(f, parsed["lines"], me, heard=heard)
                res["take"] = os.path.basename(f)
                if tid in _gone:
                    return
                jwrite(adir("analysis", tid + ".lines.json"), res | {"me": me})
                scene_add_run(sc["id"], res, me)
                os.makedirs(adir("pieces"), exist_ok=True)   # her lines: the report's line accuracy for this piece
                with open(adir("pieces", tid.split("_")[1] + ".txt"), "w", encoding="utf-8") as fh:
                    fh.write("\n".join(l["spoken"] for l in parsed["lines"] if l["who"] == me))
        take_meta_set(tid, lines_state="done", lines_error=None, resumed=None)
    except subprocess.CalledProcessError as e:
        print(f"line check of {tid}: ffmpeg could not read its sound ({e.returncode})", flush=True)
        take_meta_set(tid, lines_state="failed", lines_error="the Studio couldn\u2019t hear this take. Check that the video has sound. Your take is safe.")
    except Exception as e:
        take_meta_set(tid, lines_state="failed", lines_error=f"{type(e).__name__}: {e}")
    sj = studio_jobs()
    if sj and tid not in _gone:
        try:
            sj.submit("take_card", {"actor": ACTOR, "clip": tid}, {}, who="page")
        except (ValueError, SystemExit) as e:
            take_meta_set(tid, card_error=str(e))


def take_info(f, full=False):
    import glob
    tid, ext = os.path.splitext(os.path.basename(f))
    m = re.match(r"(\d{4}-\d{2}-\d{2})_([^_]+)_?(.*)", tid)
    date, piece, label = (m.group(1), m.group(2), m.group(3)) if m else ("", tid, "")
    meta = take_meta(tid)
    lines = jread(adir("analysis", tid + ".lines.json"))
    rel = lambda p: os.path.relpath(p, PIPE).replace(os.sep, "/")
    versions = []
    for cj in glob.glob(adir("casting", "*.json")):
        c = jread(cj, {}) or {}
        mp4 = cj[:-5] + ".mp4"
        if c.get("take") == tid and os.path.exists(mp4):
            versions.append({"kind": "casting", "name": os.path.basename(mp4), "file": rel(mp4), "made": c.get("made"),
                             "gain_db": c.get("gain_db"), "start": c.get("start"), "end": c.get("end")})
    for sj_ in glob.glob(adir("casting", "*.slate.json")):   # her slate for this performance, a file of its own
        s = jread(sj_, {}) or {}
        mp4 = sj_[:-len(".slate.json")] + ".mp4"
        if s.get("for") == tid and os.path.exists(mp4):
            c = jread(mp4[:-4] + ".json", {}) or {}
            if c.get("take") != s.get("slate"):
                continue
            versions.append({"kind": "slate", "name": os.path.basename(mp4), "file": rel(mp4), "made": c.get("made"),
                             "gain_db": c.get("gain_db"), "start": c.get("start"), "end": c.get("end"), "slate": s.get("slate")})
    for v in sorted(glob.glob(os.path.join(PIPE, "takes", tid, "bgswap", tid + "_*.mp4"))):
        versions.append({"kind": "set", "name": os.path.basename(v)[len(tid) + 1:-4], "file": rel(v)})
    still = adir("stills", tid + ".jpg")
    out = {"id": tid, "date": date, "piece": piece, "label": label, "file": rel(f), "ext": ext[1:].lower(),
           "title": meta.get("scene_title") or piece.replace("-", " ").capitalize(), "scene": meta.get("scene"),
           "me": (lines or {}).get("me") or meta.get("me"), "uploaded": meta.get("uploaded"),
           "lines_state": meta.get("lines_state"), "lines_error": meta.get("lines_error"),
           "still": rel(still) if os.path.exists(still) else None,
           "card": jread(adir("analysis", tid + ".card.json")), "versions": versions,
           "lines": {k: lines[k] for k in ("accuracy", "perfect", "her_lines", "pickup_avg", "heard_reader")} if lines else None,
           "cues": [r.get("start") for r in lines.get("lines", [])][:400] if lines else None,
           "sort": (date, os.path.getmtime(f))}
    if full:
        preview = adir("analysis", tid + ".preview.mp4")
        if os.path.isfile(preview) and os.path.getmtime(preview) >= os.path.getmtime(f):
            out["preview"] = rel(preview)
    if full and lines:
        out["line_rows"] = lines["lines"]
    if full:
        try:
            require_creative_take(tid)
        except ValueError:
            out["reserved"] = True          # the page says so before Studio Edit has to refuse it
    return out


def takes_list():
    import glob
    files = [f for f in glob.glob(adir("takes", "*.*")) if f.rsplit(".", 1)[-1].lower() in VIDEO_EXTS]
    out = sorted((take_info(f) for f in files), key=lambda t: t["sort"], reverse=True)
    for t in out:
        t.pop("sort")
    return out


_cast_lock = threading.Lock()        # choosing a casting copy's name and putting it in line are one step


def casting_owner(out):
    """The take a casting file name belongs to: made already, or still in line. None if it is free."""
    sj = studio_jobs()
    for j in map(sj.read, sj.jobs("waiting") + sj.jobs("running")) if sj else ():        # these first: one that finishes now has its file by then
        if j and j.get("kind") == "casting_copy" and str(j.get("out")).lower() == out.lower():
            return j.get("clip")
    c = jread(adir("casting", out + ".json"))      # (Windows names ignore case, so this finds Maya/MAYA too)
    return c.get("take") if c else "" if os.path.exists(adir("casting", out + ".mp4")) else None


def take_export(d):
    """A casting copy of a take. With slate_for, the take is her slate: it gets the same trim and volume rules as a
    casting copy, the name of the performance it goes with plus _Slate, and stays a separate file (owner, December 17)."""
    tid = str(d.get("id"))
    t = take_info(take_path(tid))
    slate_for = d.get("slate_for")
    if slate_for is not None:
        slate_for = str(slate_for)
        if slate_for == tid:
            raise ValueError("Choose the take with your slate, not this performance.")
        base = take_info(take_path(slate_for))
    else:
        base = t
    who = file_part(settings()["casting_name"]) or "Self-tape"
    role = file_part(base["me"] or "") or "Self-tape"
    project = file_part(base["title"]) or "Scene"
    out = f"{who}_{role}_{project}"[:84] + "_Slate" if slate_for else f"{who}_{role}_{project}"[:90]
    opts = {}
    for k in ("start", "end"):
        if d.get(k) not in (None, ""):
            try:
                v = float(d[k])
            except (TypeError, ValueError):
                raise ValueError("Trim times are seconds, like 2.5.")
            if not 0 <= v < 10000:
                raise ValueError("bad trim")
            opts[k] = f"{v:.2f}"
    sj = studio_jobs()
    if not sj:
        raise ValueError("The Studio's projects aren't on this computer.")
    import productions
    productions.reserve_casting_take(sys.modules[__name__], tid)
    with _cast_lock:
        if slate_for:
            association = jread(adir("casting", out + ".slate.json"), {}) or {}
            if casting_owner(out) not in (None, tid) or (association and association != {"for": slate_for, "slate": tid}):
                suffix = hashlib.sha256((slate_for + "\n" + tid).encode()).hexdigest()[:12]
                out = out[:-6][:70] + "_" + suffix + "_Slate"
        else:                                     # another take of the same scene: every one keeps its own file
            label = file_part(t["label"]) or "Take"
            names = [out, f"{out}_{label}", f"{out}_{t['date']}_{label}", f"{out}_{hashlib.sha256(tid.encode()).hexdigest()[:12]}"]
            owners = [casting_owner(n) for n in names]
            out = names[owners.index(tid) if tid in owners else owners.index(None) if None in owners else 3]
        job = sj.submit("casting_copy", {"actor": ACTOR, "clip": tid, "out": out}, opts, who="page") | {"file": out + ".mp4"}
        if slate_for:
            jwrite(adir("casting", out + ".slate.json"), {"for": slate_for, "slate": tid})
    return job


def take_let_go(tid):
    """The Studio's own work on a take that is being deleted ends first: its check card and its preview hold the video open for as
    long as it is. What she asked for herself (a casting copy, a set) isn't stopped: then the take stays, and she is told why."""
    sj = studio_jobs()
    end = time.time() + 10
    while sj:
        mine = [(st, j) for st in ("waiting", "running") for j in map(sj.read, sj.jobs(st)) if j and j.get("clip") == tid]
        if any(st == "running" and j.get("kind") not in ("take_card", "take_preview") for st, j in mine):
            raise ValueError("The Studio is making something from this take right now. Delete it when that is finished.")
        own = [(st, j["id"]) for st, j in mine if j.get("kind") in ("take_card", "take_preview")]
        if not own:
            return
        if time.time() > end:
            raise ValueError("The Studio is still checking this take. Try again in a minute.")
        for st, jid in own:
            try:
                sj.cancel(jid) if st == "waiting" else RUNNER and RUNNER.stop_job(jid)
            except OSError:
                pass                              # a page is reading that record, or it was just started: looked at again below
        time.sleep(.1)


def take_delete(tid):
    """Moves the take and its checks to actors\\<actor>\\_deleted (a grown-up can put them back)."""
    take_path(tid)
    with _take_lock:
        _gone.add(tid)
    try:
        take_let_go(tid)
        return take_move_out(tid)
    except Exception:
        with _take_lock:
            _gone.discard(tid)
        raise


def take_move_out(tid):
    import glob
    dest = adir("_deleted")
    os.makedirs(dest, exist_ok=True)
    for p in glob_takes(tid) + glob.glob(adir("analysis", tid + ".*")) + glob.glob(adir("stills", tid + ".jpg")):
        for attempt in range(40):                # Windows won't move a file while a device is still playing it, or the line check still reads its sound
            try:
                os.replace(p, os.path.join(dest, os.path.basename(p)))
                break
            except PermissionError:
                if attempt == 39:
                    raise ValueError("This take is still playing somewhere. Close it on your other devices and try again.")
                time.sleep(.25)
    return True


def backgrounds():
    import glob
    return [{"name": os.path.basename(p)[:-4], "file": "backgrounds/" + os.path.basename(p)}
            for p in sorted(glob.glob(os.path.join(PIPE, "backgrounds", "*.png")))]


# ---------- Make: her cartoon projects (pipeline\\animate) ----------
ANIM = os.path.join(PIPE, "animate")
PROJ_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,40}$")
ART_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_ -]{0,60}\.(png|jpe?g)$", re.I)
PY_PIPE = os.path.join(os.path.dirname(PIPE), "tools", "eval-venv", "Scripts", "python.exe")
_as = False
MAKE_STARTER = """# Characters: NAME = what their voice sounds like (age, accent, pitch, pace, mood).
# A character with no voice line here is voiced by you: record their lines on the Make page.
BUDDY = a cheerful talking cat, bright squeaky voice, quick and excited, full of mischief

# Shots: [picture | who is in it, left or right | draw: what to draw if there's no picture yet | prompt: how they move (not "they talk": talking is added for you)]
[kitchen.png | PERFORMER left, BUDDY right | draw: 2D cartoon illustration, flat colors, clean outlines, a cheerful teenager in a green hoodie and a cheerful orange cat sitting on the kitchen counter, both facing the viewer, cozy kitchen, vertical | prompt: the teenager leans on the counter and the cat flicks its tail, small natural movements]
PERFORMER: Buddy... did you eat my sandwich?
BUDDY: What sandwich? I don't see any sandwich!
PERFORMER: You have mustard on your whiskers!
"""


def ascript():
    global _as
    if _as is False:
        mod = None
        p = os.path.join(PIPE, "animate_script.py")
        if os.path.exists(p):
            import importlib.util
            spec = importlib.util.spec_from_file_location("animate_script", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        _as = mod
    return _as


_scene = False


def scene_mod():
    """pipeline\\scene.py: scene.json, the cartoon's shots and lines with permanent IDs. None where it isn't installed."""
    global _scene
    if _scene is False:                      # kept only once it is whole: two pages can ask at the same moment
        p, mod = os.path.join(PIPE, "scene.py"), None
        if os.path.exists(p):
            import importlib.util
            spec = importlib.util.spec_from_file_location("scene", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        _scene = mod
    return _scene


def scene_sync(d):
    """After the script changed as text: scene.json (if this cartoon has one) follows it, keeping IDs and poses."""
    S = scene_mod()
    if S and os.path.exists(S.path(d)):
        S.write(d, S.sync(S.read(d), ascript().parse(d)[1], proj_meta(d).get("board", {})))


def drawn_info(d, shots, doc, revision, mine=()):
    """The drawn version (stage.py): what stands in the way of making it, and the film if there is one."""
    S = scene_mod()
    people = S.cast(PIPE)
    if not people:
        return None                                  # the drawn characters aren't installed on this computer
    why, secs, voices = [], 0, 0
    doc = S.with_places(doc, d, PIPE)
    for n, (s, sh) in enumerate(zip(doc["shots"], shots), 1):
        bad = S.problems(s, [], people, PIPE)
        silent = [l for l in sh["lines"] if not os.path.isfile(l["wav"])]
        hers = sum(l["who"] in mine for l in silent)          # only she can record these; the studio makes the others first
        voices += len(silent) - hers
        bad += [f"record your {hers} lines" if hers > 1 else "record your line"] if hers else []
        why += [f"Shot {n}: {'; '.join(bad)}."] if bad else []
        words = sum(len(l["text"].split()) for l in s["lines"])
        secs += (words / 2.6 + .35 * len(s["lines"]) + 1.3 if words else S.QUIET) * (6 + 4 * max(1, len(s["who"])))
    film, now = film_state(d, shots, [s["where"] for s in doc["shots"]], revision)
    new = S.drawn(PIPE)                              # faces.py: one picture per feeling
    faces = {k: os.path.join(DRAWN_DIR, k, "faces.jpg") if k in new else os.path.join(PIPE, "cast", "family", "faces", k + ".jpg") for k in people}
    return {"poses": {k: v["poses"] for k, v in people.items()},
            "faces": {k: f"{rel(f)}?v={int(os.path.getmtime(f))}" for k, f in faces.items() if os.path.isfile(f)}, "why": why if shots else ["Add your first shot."], "voices": voices,
            "minutes": max(1, round(secs / 60)), "seconds": round(secs), "cant": sorted({k for s in doc["shots"] for k in s["who"]} - set(people)), "film": film, "current": now,
            "holds": {k: v["holding"] for k, v in people.items() if v.get("holding")}}


def proj_dir(name):
    if not isinstance(name, str) or not PROJ_NAME.match(name) or name.startswith("_"):
        raise ValueError("bad project")
    d = os.path.join(ANIM, name)
    if not os.path.isfile(os.path.join(d, "script.txt")):
        raise ValueError("That project isn't here any more.")
    return d


def proj_meta(d):
    return jread(os.path.join(d, "make.json"), {}) or {}


def proj_visible(m):
    return not m.get("show_after") or time.strftime("%Y-%m-%d") >= m["show_after"]


def rel(p):
    return os.path.relpath(p, PIPE).replace(os.sep, "/")


def make_status(d, chars, shots):
    lines = [l for sh in shots for l in sh["lines"]]
    rendered = [os.path.exists(os.path.join(d, "shots", f"shot_{i:02d}.mp4")) for i in range(1, len(shots) + 1)]
    name = os.path.basename(d)
    final = os.path.join(d, f"{name}_final.mp4")
    newest = max([os.path.getmtime(os.path.join(d, "script.txt"))] +
                 [os.path.getmtime(os.path.join(d, "shots", f"shot_{i:02d}.mp4")) for i, r in enumerate(rendered, 1) if r])
    mine = sorted({l["who"] for l in lines if l["who"] not in chars and l["who"] != "NARRATOR"} |
                  {l["who"] for l in lines if l["mine"]})
    return {"lines": len(lines), "with_audio": sum(1 for l in lines if os.path.exists(l["wav"])),
            "mine_lines": sum(1 for l in lines if l["who"] in mine),
            "mine_recorded": sum(1 for l in lines if l["who"] in mine and l["mine"]), "mine": mine,
            "shots": len(shots), "rendered": sum(rendered),
            "final": rel(final) if os.path.exists(final) else None,
            "final_current": os.path.exists(final) and all(rendered) and os.path.getmtime(final) >= newest - 1,
            "need_art": [sh["image"] for sh in shots if not os.path.exists(os.path.join(d, "art", sh["image"])) and not sh["draw"]],
            "to_paint": sum(1 for sh in shots if not os.path.exists(os.path.join(d, "art", sh["image"])) and sh["draw"])}


def film_state(d, shots, where, revision):
    """The drawn film: (its address with its time, whether it is of the cartoon as it is now), or (None, False). where: each shot's kind of place."""
    film, rec = os.path.join(d, "work", "stage", "film.mp4"), jread(os.path.join(d, "work", "stage", "film.json"), None)
    if not rec or not os.path.exists(film):
        return None, False
    needs = [l["wav"] for sh in shots for l in sh["lines"]]
    needs += [os.path.join(d, "art", os.path.splitext(sh["image"])[0] + ".made.json") for sh, w in zip(shots, where) if w == "draw"]
    made = os.path.getmtime(film)
    return f"{rel(film)}?v={int(made)}", rec.get("revision") == revision and all(os.path.exists(f) and os.path.getmtime(f) <= made for f in needs)


def make_list():
    A = ascript()
    out = []
    for name in sorted(os.listdir(ANIM)) if os.path.isdir(ANIM) else []:
        d = os.path.join(ANIM, name)
        if name.startswith("_") or not PROJ_NAME.match(name) or not os.path.isfile(os.path.join(d, "script.txt")):
            continue
        m = proj_meta(d)
        if not proj_visible(m):
            continue
        item = {"id": name, "title": m.get("title") or name.replace("_", " ").capitalize(), "owner": m.get("owner", "family"),
                "updated": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(os.path.getmtime(os.path.join(d, "script.txt"))))}
        try:
            chars, shots = A.parse(d)
            item |= make_status(d, chars, shots)
            art = next((os.path.join(d, "art", sh["image"]) for sh in shots if os.path.exists(os.path.join(d, "art", sh["image"]))), None)
            item["thumb"] = rel(art) if art else None
            board = m.get("board", {})
            film, item["film_current"] = film_state(d, shots, [board.get(sh["image"], {}).get("where") for sh in shots], cartoon_revision(name))
            item["film"] = film.split("?")[0] if film else None
            item["premiere"] = bool(m.get("show_after") and item["final"])       # it was kept for a day, and the day has come
        except ValueError as e:
            item["error"] = str(e)
        out.append(item)
    out.sort(key=lambda x: x["updated"], reverse=True)
    return sorted(out, key=lambda x: x["owner"] != "performer")   # hers first, newest first


def cartoon_revision(name):
    directory = proj_dir(name)
    with open(os.path.join(directory, "script.txt"), encoding="utf-8") as source:
        payload = [name, proj_meta(directory), source.read()]
    scene = os.path.join(directory, "scene.json")     # the same as pipeline\\release_guard.py's revision()
    if os.path.exists(scene):
        with open(scene, encoding="utf-8") as source:
            payload.append(source.read())
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def make_info(name):
    d = proj_dir(name)
    m = proj_meta(d)
    if not proj_visible(m):
        raise ValueError("That project isn't here any more.")
    A = ascript()
    with open(os.path.join(d, "script.txt"), encoding="utf-8") as source:
        text = source.read()
    info = {"id": name, "title": m.get("title") or name.replace("_", " ").capitalize(), "owner": m.get("owner", "family"),
            "script": text, "revision": cartoon_revision(name)}
    try:
        chars, shots = A.parse_text(text, d)
    except ValueError as e:
        return info | {"error": str(e)}
    st = make_status(d, chars, shots)
    info |= st
    info["chars"] = [{"name": c, "desc": desc, "outdated": outdated_voice(d, c, desc),
                      "voices": [{"k": k, "file": rel(p)} for k, p in
                                 [(1, os.path.join(d, "voices", f"{c}.wav"))] + [(k, os.path.join(d, "voices", f"{c}_{k}.wav")) for k in (2, 3)]
                                 if os.path.exists(p)]} for c, desc in chars.items()]
    info["shotlist"] = []
    for i, sh in enumerate(shots, 1):
        img = os.path.join(d, "art", sh["image"])
        out = os.path.join(d, "shots", f"shot_{i:02d}.mp4")
        info["shotlist"].append({"i": i, "image": sh["image"], "art": rel(img) if os.path.exists(img) else None,
                              "draw": sh["draw"], "prompt": sh["prompt"], "cast": sh["cast"], "dur": sh["dur"],
                              "render": rel(out) if os.path.exists(out) else None,
                              "lines": [{"n": l["n"], "who": l["who"], "note": l["note"], "text": l["text"],
                                         "audio": rel(l["wav"]) if os.path.exists(l["wav"]) else None, "recorded": l["mine"],
                                         "stamp": int(os.path.getmtime(l["wav"])) if os.path.exists(l["wav"]) else 0,
                                         "mine": l["who"] in st["mine"]} for l in sh["lines"]]})
    if info["owner"] == "performer":                      # her cartoons are edited as a storyboard
        info["board"] = True
        info["roles"], info["front"] = m.get("roles", {}), m.get("front", "")
        if m.get("imported") and os.path.isfile(os.path.join(d, "work", "source.txt")):
            with open(os.path.join(d, "work", "source.txt"), encoding="utf8") as original:
                info["source"] = original.read(200_000)
        for f in ("script-kept.txt", "source.txt"):
            if os.path.isfile(os.path.join(d, "work", f)):
                with open(os.path.join(d, "work", f), encoding="utf8") as kept:
                    info["kept_script"] = kept.read(200_000)
                break
        bm, busy = m.get("board", {}), placing(name)
        for e, sh in zip(info["shotlist"], shots):
            e.update(board_shot(d, name, sh, bm.get(sh["image"], {}), busy))
        if scene_mod():
            doc = scene_mod().sync(scene_mod().read(d), shots, bm)      # read only: saving the board is what writes it
            for e, s in zip(info["shotlist"], doc["shots"]):
                e["id"] = s["id"]
                for l, x in zip(e["lines"], s["lines"]):
                    l.update(id=x["id"], pose=x.get("pose", ""), feel=x.get("feel", []))
            info["drawn"] = drawn_info(d, shots, doc, info["revision"], st["mine"])
    q = rog_queue()
    if q and all(os.path.exists(l["wav"]) for sh in shots for l in sh["lines"]):
        try:
            info["render_min"] = q.estimate("animate_render", {"project": name}, {})
        except Exception:
            pass
    elif q:
        info["voice_min"] = q.estimate("animate_voices", {"project": name}, {})
    return info


def make_new(title):
    title = str(title or "").strip()[:60]
    base = slug(title, 30).replace("-", "_") or "cartoon"
    name, k = base, 2
    while os.path.exists(os.path.join(ANIM, name)):
        name, k = f"{base}_{k}", k + 1
    r = subprocess.run([PY_PIPE, "animate.py", "new", name], cwd=PIPE, capture_output=True, text=True, timeout=120,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    d = os.path.join(ANIM, name)
    if r.returncode or not os.path.isdir(d):
        raise ValueError("Couldn't start the project: " + (r.stderr or r.stdout)[-300:])
    with open(os.path.join(d, "script.txt"), "w", encoding="utf-8") as fh:
        fh.write(BOARD_HEAD)                     # she starts with an empty storyboard, not someone else's story
    jwrite(os.path.join(d, "make.json"), {"title": title or name, "owner": "performer", "created": time.strftime("%Y-%m-%dT%H:%M:%S")})
    return {"id": name}


def make_save_script(name, text, title=None, *, draft=None):
    d = draft or proj_dir(name)
    if title is not None:
        m = proj_meta(d)
        was, note = None if draft else cartoon_revision(name), os.path.join(d, "work", "stage", "film.json")
        jwrite(os.path.join(d, "make.json"), m | {"title": str(title).strip()[:60] or m.get("title") or name})
        film = jread(note, None)
        if was and film and film.get("revision") == was:      # a new name doesn't make the film an earlier version
            jwrite(note, film | {"revision": cartoon_revision(name)})
    if text is None:                              # a new title only
        return {"changed": {}}
    text = str(text).replace("\r\n", "\n")
    if len(text) > 100_000:
        raise ValueError("That script is too long.")
    with open(os.path.join(d, "script.txt"), encoding="utf-8") as source:
        old = source.read()
    if old == text:
        return {"changed": {}}
    changed = ascript().rekey(d, old, text)       # raises ScriptError (a ValueError): nothing saved
    os.makedirs(os.path.join(d, "work", "_old"), exist_ok=True)
    with open(os.path.join(d, "work", "_old", time.strftime("script-%Y%m%d-%H%M%S.txt")), "w", encoding="utf-8") as fh:
        fh.write(old)
    with open(os.path.join(d, "script.txt"), "w", encoding="utf-8") as fh:
        fh.write(text)
    scene_sync(d)
    return {"changed": changed}


def _line(d, n):
    _, shots = ascript().parse(d)
    lines = {l["n"]: l for sh in shots for l in sh["lines"]}
    if n not in lines:
        raise ValueError("There's no line with that number.")
    return lines[n], shots


def line_is(name, n, expect):
    """Recordings are filed by line number, and numbers shift when another window adds, removes or reorders lines.
    The page says which line it means (speaker and text); a mismatch means it is showing an older version."""
    try:
        ln, _ = _line(proj_dir(name), n)
    except ValueError:
        return False
    return (isinstance(expect, dict) and isinstance(expect.get("who"), str) and isinstance(expect.get("text"), str)
            and expect["who"].casefold() == str(ln["who"]).casefold() and expect["text"] == ln["text"])


LINE_CHANGED = "This line changed in another window. Nothing was saved here; the latest version is shown."


def make_record(name, n, rfile, length, ext):
    """Her own recording of a line: tidied (silence trimmed, level set) into lines\\NNN.mine.wav. Never cloned."""
    d = proj_dir(name)
    ln, shots = _line(d, n)
    if length > 50 * 1024 ** 2:
        raise ValueError("That recording is too big.")
    raw = os.path.join(d, "work", f"_rec{n:03d}.{ext}")
    os.makedirs(os.path.dirname(raw), exist_ok=True)
    with open(raw, "wb") as fh:
        left = length
        while left > 0:
            chunk = rfile.read(min(left, 1 << 20))
            if not chunk:
                break
            fh.write(chunk)
            left -= len(chunk)
    out = os.path.join(d, "lines", f"{n:03d}.mine.wav")
    tmp = out + ".new.wav"
    trim = "silenceremove=start_periods=1:start_silence=0.05:start_threshold=-48dB"
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", raw, "-af",
                        f"{trim},areverse,{trim},areverse,adelay=60,apad=pad_dur=0.12,loudnorm=I=-18:TP=-2:LRA=11",
                        "-ac", "1", "-ar", "24000", tmp], capture_output=True, text=True)
    size = os.path.getsize(raw)
    os.remove(raw)
    if r.returncode or not os.path.exists(tmp):
        print(f"  recording not read: {size} of {length} bytes, {ext}: {r.stderr.strip()[-300:]}", flush=True)
        if size < 400:                                       # only the first bytes of a file: the microphone gave nothing
            raise ValueError("The microphone didn’t send any sound. Close other apps that use it, then record again.")
        raise ValueError("Couldn't read that recording.")
    if ascript().seconds(tmp) < 0.4:
        os.remove(tmp)
        raise ValueError("I couldn't hear anything. Check the microphone and try again.")
    if os.path.exists(out):
        # keep the old take
        old = os.path.join(d, "work", "_old", time.strftime("%Y%m%d-%H%M%S"), "lines")
        os.makedirs(old, exist_ok=True)
        os.replace(out, os.path.join(old, os.path.basename(out)))
    os.replace(tmp, out)
    ascript().redo_shots(d, ascript().shots_with(shots, [n]))
    return {"ok": True}


def make_unrecord(name, n):
    d = proj_dir(name)
    _, shots = _line(d, n)
    f = os.path.join(d, "lines", f"{n:03d}.mine.wav")
    if os.path.exists(f):
        old = os.path.join(d, "work", "_old", time.strftime("%Y%m%d-%H%M%S"), "lines")
        os.makedirs(old, exist_ok=True)
        os.replace(f, os.path.join(old, os.path.basename(f)))
        ascript().redo_shots(d, ascript().shots_with(shots, [n]))
    return {"ok": True}


def make_pick_voice(name, char, k):
    """Use candidate k as the character's voice: its spoken lines are made again with it, and their shots redone."""
    d = proj_dir(name)
    chars, shots = ascript().parse(d)
    if char not in chars or k not in (2, 3):
        raise ValueError("bad voice")
    v = lambda suffix, ext: os.path.join(d, "voices", f"{char}{suffix}.{ext}")
    if not os.path.exists(v(f"_{k}", "wav")):
        raise ValueError("That voice hasn't been made yet.")
    for ext in ("wav", "txt"):
        if os.path.exists(v(f"_{k}", ext)):
            os.replace(v("", ext), v("_swap", ext)) if os.path.exists(v("", ext)) else None
            os.replace(v(f"_{k}", ext), v("", ext))
            if os.path.exists(v("_swap", ext)):
                os.replace(v("_swap", ext), v(f"_{k}", ext))
    redo = [l["n"] for sh in shots for l in sh["lines"] if l["who"] == char and not l["mine"]]
    old = os.path.join(d, "work", "_old", time.strftime("%Y%m%d-%H%M%S"), "lines")
    for n in redo:
        f = os.path.join(d, "lines", f"{n:03d}.wav")
        if os.path.exists(f):
            os.makedirs(old, exist_ok=True)
            os.replace(f, os.path.join(old, os.path.basename(f)))
    ascript().redo_shots(d, ascript().shots_with(shots, redo))
    return {"redo_lines": len(redo)}


def art_files(d, image):
    """A shot's picture, with the record and speaker masks of one made from characters."""
    stem = os.path.splitext(image)[0]
    return [f for f in [image, stem + ".made.json"] + [f"{stem}_{k.upper()}.png" for k in shot_masks(d, image)] if os.path.exists(os.path.join(d, "art", f))]


def shelve_art(d, image):
    """Another picture takes this one's place: the old one is kept, and its masks and record no longer fit."""
    old = os.path.join(d, "work", "_old", time.strftime("%Y%m%d-%H%M%S"), "art")
    for f in art_files(d, image):
        os.makedirs(old, exist_ok=True)
        os.replace(os.path.join(d, "art", f), os.path.join(old, f))


def picture_from(name, d, want):
    """(folder, picture) of a shot's picture that another shot wants to use too: from this cartoon or another of hers."""
    src, image = want.get("cartoon") or name, want.get("image")
    folder = d if src == name else proj_dir(src)
    m = proj_meta(folder)
    if m.get("owner") != "performer" or not proj_visible(m) or not isinstance(image, str) or not ART_NAME.match(image) or not image.lower().endswith(".png") \
            or not os.path.isfile(os.path.join(folder, "art", image)):
        raise ValueError("That picture isn't there any more. Pick another one.")
    if image in placing(src):
        raise ValueError("That picture is still being made. Use it once it's ready.")
    return folder, image


def reuse_art(folder, image, d, to):
    """Copy a picture, its record and its masks to another shot. The copies are complete before the old picture moves."""
    if os.path.abspath(folder) == os.path.abspath(d) and image == to:
        return
    a, b, new = os.path.splitext(image)[0], os.path.splitext(to)[0], []
    for f in art_files(folder, image):
        dst = os.path.join(d, "art", b + f[len(a):])
        shutil.copyfile(os.path.join(folder, "art", f), dst + ".new")
        new.append(dst)
    shelve_art(d, to)
    for dst in new:
        os.replace(dst + ".new", dst)


def make_art(name, image, rfile, length):
    d = proj_dir(name)
    _, shots = ascript().parse(d)
    if not ART_NAME.match(image or "") or image not in {sh["image"] for sh in shots}:
        raise ValueError("That picture isn't in the script.")
    if length > 40 * 1024 ** 2:
        raise ValueError("That picture is too big.")
    raw = os.path.join(d, "work", "_upload_art")
    os.makedirs(os.path.dirname(raw), exist_ok=True)
    with open(raw, "wb") as fh:
        fh.write(rfile.read(length))
    dst = os.path.join(d, "art", image)
    tmp = dst + ".new" + os.path.splitext(image)[1]
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", raw, "-frames:v", "1", tmp], capture_output=True, text=True)
    os.remove(raw)
    if r.returncode or not os.path.exists(tmp):
        raise ValueError("Couldn't read that picture. Use a PNG or JPG.")
    shelve_art(d, image)
    os.replace(tmp, dst)
    m = proj_meta(d)
    if m.get("owner") == "performer":
        m.setdefault("board", {}).setdefault(image, {})["where"] = "own"
        jwrite(os.path.join(d, "make.json"), m)
    ascript().redo_shots(d, [i for i, sh in enumerate(shots, 1) if sh["image"] == image])
    return {"ok": True}


def require_creative_take(tid):
    import productions
    if productions.fold([("take", tid), ("scene", take_meta(tid).get("scene"))]) & productions.fold(protected_casting_refs()):
        raise ValueError("This take is reserved for casting.")


def make_pictures(name):
    """Every shot picture that is missing or out of date, from its characters and its place."""
    todo = [s for s in make_info(name)["shotlist"] if s.get("pic") in ("none", "old", "mismatch") and s["who"]
            and (s["where"] == "bg" and s["bg"] or s["where"] == "draw" and s["draw"])]
    if not todo:
        raise ValueError("Every picture is up to date. To get a different one, press Make a different picture under it.")
    for s in todo:
        last = make_place(name, {"image": s["image"], "who": s["who"], "bg": s["bg"] if s["where"] == "bg" else "",
                                 "draw": s["draw"] if s["where"] == "draw" else "", "shot": s["framing"]})
    return last | {"count": len(todo)}


def make_run(name, what, production=None, silent=False):
    d = proj_dir(name)
    if what == "pictures":
        return make_pictures(name)
    if what in ("voices", "make", "drawn") and proj_meta(d).get("owner") == "performer" and not silent:
        with open(os.path.join(d, "script.txt"), encoding="utf-8") as source:
            if not any(sh["lines"] for sh in ascript().parse_text(source.read(), d)[1]):
                raise ValueError("Nobody says anything in this cartoon yet. Write the script first.")
    sj = studio_jobs()
    if not sj:
        raise ValueError("The studio's projects aren't on this computer.")
    kind = {"voices": "animate_voices", "render": "animate_render", "finish": "animate_stitch",
            "make": "animate_make", "drawn": "animate_stage"}.get(what)
    if not kind:
        raise ValueError("bad step")
    if what == "drawn":
        info = make_info(name)
        if not info.get("drawn"):
            raise ValueError("The drawn version isn't available for this cartoon.")
        if info["drawn"]["why"]:
            raise ValueError(" ".join(info["drawn"]["why"]))
        with open(os.path.join(proj_dir(name), "script.txt"), encoding="utf-8") as source:
            if not scene_mod().matches(scene_mod().read(proj_dir(name)), ascript().parse_text(source.read(), proj_dir(name))[1]):
                make_board(name, {"shots": info["shotlist"]})     # a cartoon from before scene.json: save it in the new form first
    origin = {"project": name, "source_revision": cartoon_revision(name)}
    if production:
        import productions
        item = productions.get(productions.DB, production) if isinstance(production, str) and productions.ID.fullmatch(production) else None
        if not item or item["archived"] or item["record"].get("workspace") == "casting" or not any(
                link["kind"] == "make" and link["ref"] == name for link in item["record"]["links"]):
            raise ValueError("Reopen this storyboard from its active project.")
        origin["production_id"] = production
    if what == "drawn" and info["drawn"]["voices"]:      # the voices first, and the drawing by itself once they are home
        first = sj.submit("animate_voices", origin, {}, who="page")
        sj.submit(kind, origin, {}, who="page", wait_for=first["id"], size_s=info["drawn"]["seconds"])
        return first | {"then": "drawn"}
    return sj.submit(kind, origin, {}, who="page", size_s=info["drawn"]["seconds"] if what == "drawn" else None)


def make_copy(name, title=None):
    """Copy one of her storyboards into a new cartoon, for an alternate version. The script, drawings, voices and
    line recordings come along; rendered shots and the finished video don't (the copy makes its own). The copy is
    built under a hidden name and only then given its real one, so a half-made copy never shows up."""
    src = proj_dir(name)
    m = proj_meta(src)
    if m.get("owner") != "performer" or not proj_visible(m):
        raise ValueError("Only cartoons you started can be copied.")
    if placing(name):
        raise ValueError("Pictures for this cartoon are still being made. Copy it once they're finished.")
    title = (str(title or "").strip() or f"{m.get('title') or name} (copy)")[:60]
    base = slug(title, 30).replace("-", "_") or "cartoon"
    new, k = base, 2
    while os.path.exists(os.path.join(ANIM, new)):
        new, k = f"{base}_{k}", k + 1
    top = os.path.normcase(os.path.abspath(src))

    def skip(folder, names):
        if os.path.normcase(os.path.abspath(folder)) != top:
            return []
        return [n for n in names if n in ("shots", "work") or n.lower().endswith(".mp4")]

    tmp = os.path.join(ANIM, "_copying-" + secrets.token_hex(6))
    try:
        shutil.copytree(src, tmp, ignore=skip)
        for sub in ("art", "voices", "lines", "shots", "work"):
            os.makedirs(os.path.join(tmp, sub), exist_ok=True)
        original = os.path.join(src, "work", "source.txt")       # an imported script's original text
        if os.path.isfile(original):
            shutil.copyfile(original, os.path.join(tmp, "work", "source.txt"))
        kept = os.path.join(src, "work", "script-kept.txt")
        if os.path.isfile(kept):
            shutil.copyfile(kept, os.path.join(tmp, "work", "script-kept.txt"))
        meta = {k: v for k, v in m.items() if k != "show_after"}
        meta.update(title=title, created=time.strftime("%Y-%m-%dT%H:%M:%S"), copied_from=name)
        jwrite(os.path.join(tmp, "make.json"), meta)
        os.replace(tmp, os.path.join(ANIM, new))
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return {"id": new, "title": title}


def make_delete(name):
    d = proj_dir(name)
    if proj_meta(d).get("owner") != "performer":
        raise ValueError("Only projects you started can be deleted here.")
    dest = os.path.join(ANIM, "_deleted")
    os.makedirs(dest, exist_ok=True)
    os.replace(d, os.path.join(dest, name + time.strftime("-%Y%m%d-%H%M%S")))
    return {"deleted": True}


# ---------- Library: her characters, backgrounds and voices (pipeline\\library.py) ----------
CAST_DIR = os.path.join(PIPE, "cast")
MINE_DIR = os.path.join(CAST_DIR, "mine")
DRAWN_DIR = os.path.join(CAST_DIR, "drawn")      # characters who can act and talk (pipeline\\newchar.py), drawn on the ROG
CBG_DIR = os.path.join(CAST_DIR, "backgrounds")
BANK_DIR = os.path.join(PIPE, "voicebank")
LIB_KEY = re.compile(r"^[a-z][a-z0-9_]{0,30}$")
FAMILY_KEYS = ("mom", "dad", "performer", "sibling")
SIZES = {"tiny": 0.35, "small": 0.55, "kid": 0.8, "teen": 0.85, "grown-up": 0.95, "tall": 1.05}
_lib = False
LIB_LOCK = threading.Lock()      # Library changes one at a time (they rewrite the same small JSON files)


def library_mod():
    """pipeline\\library.py (its top level is standard library only), for rebuilding cast\\mine\\cast.json."""
    global _lib
    if _lib is False:
        _lib = None
        p = os.path.join(PIPE, "library.py")
        if os.path.exists(p):
            import importlib.util
            spec = importlib.util.spec_from_file_location("library", p)
            _lib = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(_lib)
    return _lib


def lib_key(name):
    k = re.sub(r"[^a-z0-9]+", "_", str(name or "").strip().lower()).strip("_")[:30]
    if not k or not k[0].isalpha():
        raise ValueError("Give it a name that starts with a letter.")
    return k


def stamp(p):
    return f"{rel(p)}?v={int(os.path.getmtime(p))}"


def library_stamp():
    """Changes when a voice, place or character arrives, changes or goes: open pages compare it to know when to look again."""
    seen = []
    for top, deep in ((CBG_DIR, 0), (os.path.join(PIPE, "backgrounds"), 0), (BANK_DIR, 1), (MINE_DIR, 1), (DRAWN_DIR, 1)):
        for base, dirs, files in os.walk(top):
            level = 0 if base == top else base[len(top):].strip("\\/").count(os.sep) + 1
            dirs[:] = [x for x in dirs if level < deep and x != "work"]
            for f in files:
                try:
                    st = os.stat(os.path.join(base, f))
                except OSError:
                    continue
                seen.append(f"{base[len(top):]}/{f}:{st.st_mtime_ns}:{st.st_size}")
    for f in (VOICES_FILE, places_file()):
        seen.append(str(os.stat(f).st_mtime_ns) if os.path.isfile(f) else "-")
    return hashlib.sha1("\n".join(sorted(seen)).encode("utf-8")).hexdigest()[:16]


def library():
    fam = jread(os.path.join(CAST_DIR, "family", "cast.json"), {}).get("characters", {})
    chars = [{"key": k, "name": c["name"], "family": True, "look": c.get("look", ""), "voice": c.get("voice", ""),
              "image": stamp(os.path.join(CAST_DIR, "family", k, "bust.png")), "state": "ready"}
             for k, c in fam.items() if os.path.exists(os.path.join(CAST_DIR, "family", k, "bust.png"))]
    for k in sorted(os.listdir(MINE_DIR)) if os.path.isdir(MINE_DIR) else []:
        d = os.path.join(MINE_DIR, k)
        c = jread(os.path.join(d, "character.json"), None)
        if not c or not LIB_KEY.match(k):
            continue
        rounds = []
        for r in reversed(library_mod().rounds(d) if library_mod() else []):
            rd = os.path.join(d, "rounds", f"{r:03d}")
            meta = jread(os.path.join(rd, "round.json"), {}) or {}
            imgs = [stamp(os.path.join(rd, f"{i}.png")) for i in (1, 2, 3) if os.path.exists(os.path.join(rd, f"{i}.png"))]
            if imgs:
                rounds.append({"n": r, "look": meta.get("look", ""), "mode": meta.get("mode", "words"), "images": imgs})
        img = next((p for p in (os.path.join(d, "bust.png"), os.path.join(d, "model_full.png")) if os.path.exists(p)), None)
        size = min(SIZES, key=lambda s: abs(SIZES[s] - float(c.get("height", 0.85))))
        chars.append({"key": k, "name": c.get("name", k), "family": False, "look": c.get("look", ""), "voice": c.get("voice", ""),
                      "size": size, "state": c.get("state", "new"), "changing": c.get("changing"), "picked": c.get("picked"),
                      "ready": os.path.exists(os.path.join(d, "cutout.png")),
                      "image": stamp(img) if img else (rounds[0]["images"][0] if rounds else None), "rounds": rounds})
    acting = set(scene_mod().cast(PIPE)) if scene_mod() else set()
    at = {c["key"]: n for n, c in enumerate(chars) if not c["family"]}
    for t in talking():                                 # a design who learns to act stays one character
        n = at.get(t["key"])
        if n is None:
            chars.append(t)
        elif t["state"] == "ready":
            chars[n] = t | {"design": chars[n]["image"]}
        else:
            chars[n]["learning"] = t
    chosen = jread(VOICES_FILE, {}) or {}
    for c in chars:
        c.update(can_act=c["key"] in acting, speaks=usual_voice(c["key"], c.get("voice"), chosen))
    bgs, notes, uses = [], places(), place_uses()
    for kind, folder, prefix in (("cartoon", CBG_DIR, "cast/backgrounds/"), ("set", os.path.join(PIPE, "backgrounds"), "backgrounds/")):
        for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if f.lower().endswith(".png"):
                meta = jread(os.path.join(folder, f[:-4] + ".json"), {}) or {}
                e = os.path.join(folder, "_earlier", f)
                bgs.append({"name": f[:-4], "for": kind, "file": stamp(os.path.join(folder, f)), "look": meta.get("look", ""),
                            "mine": meta.get("by") == "performer", "earlier": stamp(e) if os.path.exists(e) else None})
                if kind == "cartoon":
                    n = notes.get(f[:-4]) or {}
                    bgs[-1].update(title=n.get("title") or f[:-4].replace("_", " "), star=bool(n.get("star")), away=bool(n.get("away")), used=uses.get(f[:-4], []),
                                   made=meta.get("made") or meta.get("uploaded") or time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(os.path.getmtime(os.path.join(folder, f)))))
    voices = []
    for f in sorted(os.listdir(BANK_DIR)) if os.path.isdir(BANK_DIR) else []:
        stem, ext = os.path.splitext(f)
        if ext.lower() in (".wav", ".mp3", ".m4a", ".flac", ".ogg") and not stem.startswith("_"):
            meta = jread(os.path.join(BANK_DIR, stem + ".json"), {}) or {}
            voices.append({"name": stem, "file": stamp(os.path.join(BANK_DIR, f)), "describe": meta.get("describe", ""),
                           "mine": meta.get("by") == "performer"})
    choices = []
    cd = os.path.join(BANK_DIR, "_choices")
    for f in sorted(os.listdir(cd)) if os.path.isdir(cd) else []:
        if f.endswith(".json") and not f.startswith("_"):
            n = f[:-5]
            files = [stamp(os.path.join(cd, f"{n}_{k}.wav")) for k in (1, 2, 3) if os.path.exists(os.path.join(cd, f"{n}_{k}.wav"))]
            if files:
                choices.append({"name": n, "describe": (jread(os.path.join(cd, f), {}) or {}).get("describe", ""), "files": files,
                                "replaces": os.path.exists(os.path.join(BANK_DIR, n + ".wav"))})
    return {"stamp": library_stamp(), "characters": chars, "backgrounds": bgs, "voices": voices, "voice_choices": choices, "shot_pictures": shot_pictures(), "helper_s": helper_seconds(),
            "helper": os.path.exists(LLM_EXE) and os.path.exists(LLM_MODEL)}


def places_file():
    return os.path.join(CBG_DIR, "_places.json")


def places():
    """What she calls her cartoon places, her favorites and the ones she put away: {place: {title, star, away}}. The picture's file
    name never changes, because the shots know a place by it; and painting a place again leaves these notes alone."""
    n = jread(places_file(), {})
    return {k: v for k, v in n.items() if isinstance(v, dict)} if isinstance(n, dict) else {}


def place_uses():
    """{place: [{cartoon, title, shot}]}: every shot that has picked the place, or whose picture was painted with it."""
    out = {}
    for c in make_list() if ascript() else []:
        if c.get("error"):
            continue
        d = os.path.join(ANIM, c["id"])
        board = proj_meta(d).get("board") or {}
        for i, sh in enumerate(ascript().parse(d)[1], 1):
            b = board.get(sh["image"]) or {}
            made = jread(os.path.join(d, "art", os.path.splitext(sh["image"])[0] + ".made.json"), {}) or {}
            place = b.get("bg") if b.get("where") == "bg" else "" if b.get("where") == "own" else made.get("place") or made.get("bg")
            if place:
                out.setdefault(place, []).append({"cartoon": c["id"], "title": c["title"], "shot": i})
    return out


def place_note(d):
    """Rename a place, make it a favorite, or put it away (it leaves the choices under Where; shots that use it keep it)."""
    key = str(d.get("name", ""))
    if not LIB_KEY.match(key) or not os.path.exists(os.path.join(CBG_DIR, key + ".png")):
        raise ValueError("That place isn't in the Library any more.")
    notes = places()
    n = dict(notes.get(key) or {})
    if "title" in d:
        t = re.sub(r"\s+", " ", str(d["title"] or "")).strip()
        if not t or len(t) > 40:
            raise ValueError("Give it a name of up to 40 characters.")
        for f in os.listdir(CBG_DIR):
            k = f[:-4]
            if f.lower().endswith(".png") and k != key and ((notes.get(k) or {}).get("title") or k.replace("_", " ")).casefold() == t.casefold():
                raise ValueError("Another place already has that name.")
        n["title"] = t
    for f in ("star", "away"):
        if f in d:
            n[f] = d[f] is True
    notes[key] = n
    jwrite(places_file(), notes)
    return {"ok": True}


def shot_pictures(most=60):
    """The pictures in her cartoons, newest cartoon first, so each one can be found again from the Library."""
    out = []
    for c in make_list() if ascript() else []:
        if c["owner"] != "performer" or c.get("error"):
            continue
        d = os.path.join(ANIM, c["id"])
        for i, sh in enumerate(ascript().parse(d)[1], 1):
            f = os.path.join(d, "art", sh["image"])
            if os.path.exists(f):
                m = {}
                try:
                    with open(os.path.splitext(f)[0] + ".made.json", encoding="utf-8") as made:
                        m = json.load(made)
                except (OSError, ValueError):
                    pass
                out.append({"file": stamp(f), "cartoon": c["id"], "title": c["title"], "shot": i,
                            "place": m.get("place") or m.get("bg") or "", "draw": m.get("draw") or "",
                            "image": sh["image"], "who": m.get("who") or [], "bg": m.get("bg") or "", "framing": m.get("shot") or "full", "made": bool(m)})
    return out[:most]


def helper_seconds():
    """How long the describe helper usually thinks, from its last answers."""
    try:
        with open(os.path.join(CACHE, "describe-timing.jsonl"), encoding="utf8") as log:
            took = sorted(r["startup"] + r["inference"] for r in map(json.loads, log.readlines()[-7:]) if r.get("result") == "ok")
        return round(took[len(took) // 2]) if took else 40
    except (OSError, ValueError, KeyError):
        return 40


def talking():
    """Characters who can act and talk: being drawn, waiting for someone to look at them, or in use."""
    S, out = scene_mod(), []
    rigs = S.drawn(PIPE, waiting=True) if S else {}
    for k in sorted(os.listdir(DRAWN_DIR)) if os.path.isdir(DRAWN_DIR) else []:
        c = jread(os.path.join(DRAWN_DIR, k, "character.json"), None)
        if not c or not LIB_KEY.match(k):
            continue
        rig = rigs.get(k, ({},))[0]
        pic = lambda n: os.path.join(DRAWN_DIR, k, "looks", n + ".jpg")
        looks = [{"pose": p, "image": stamp(pic(p)), "doubt": rig.get("doubts", {}).get(p, "")}
                 for p in ["rest"] + rig.get("body", {}).get("poses", []) if rig and os.path.exists(pic(p))]
        bust = os.path.join(DRAWN_DIR, k, "bust.png")
        out.append({"key": k, "name": c.get("name", k), "family": False, "acts": True, "look": c.get("look", ""), "holds": c.get("holds", ""),
                    "voice": c.get("voice", ""), "size": min(SIZES, key=lambda s: abs(SIZES[s] - float(c.get("height", 0.85)))),
                    "state": "ready" if rig and c.get("kept") else "looking" if rig else "drawing", "looks": looks,
                    "missing": rig.get("missing", []), "from_design": bool(c.get("design")), "image": stamp(bust) if rig and os.path.exists(bust) else None})
    return out


def character_talk(d):
    """A new character who can act and talk, drawn on this computer if it can (studio_jobs.can_draw_here), else on the ROG: a new one, all of it again, one drawing again, or "looks right"."""
    again, redo = str(d.get("again") or ""), bool(d.get("redo"))
    teach = d.get("teach") is True                       # a finished design from the Library learns to act: same name, voice and cartoons
    old = d.get("key") is not None and not teach
    key = str(d.get("key")) if old or teach else lib_key(d.get("name"))
    p = os.path.join(DRAWN_DIR, key, "character.json")
    c = jread(p, None) if LIB_KEY.match(key) else None
    if old and not c:
        raise ValueError("That character isn't here any more.")
    ready = os.path.exists(os.path.join(DRAWN_DIR, key, "rig.json"))
    design = os.path.join(DRAWN_DIR, key, "design.png")
    if old and d.get("stop"):                            # stays a picture only
        if c.get("kept") or not os.path.isdir(os.path.join(MINE_DIR, key)):
            raise ValueError("This character is in use.")
        trash = os.path.join(PIPE, "_deleted", time.strftime("%Y%m%d-%H%M%S"))
        os.makedirs(trash, exist_ok=True)
        shutil.move(os.path.join(DRAWN_DIR, key), os.path.join(trash, "learning_" + key))
        return {"ok": True}
    if old and d.get("keep"):
        if not ready:
            raise ValueError("Still being drawn.")
        c["kept"] = True
        jwrite(p, c)
        library_mod() and library_mod().rebuild_cast()
        return {"ok": True}
    if old and not again and not redo:                   # small changes: name, voice, size
        if str(d.get("name") or "").strip():
            c["name"] = str(d["name"]).strip()[:40]
        if "voice" in d:
            c["voice"] = re.sub(r"\s+", " ", str(d["voice"] or "")).strip()[:300]
        if d.get("size") in SIZES:
            c["height"] = SIZES[d["size"]]
        jwrite(p, c)
        other = os.path.join(MINE_DIR, key, "character.json")        # the design they learned from
        if jread(other, None):
            jwrite(other, jread(other, {}) | {k: c[k] for k in ("name", "voice", "height") if k in c})
        library_mod() and library_mod().rebuild_cast()
        return {"ok": True}
    if teach:
        m = jread(os.path.join(MINE_DIR, key, "character.json"), None) if LIB_KEY.match(key) else None
        if not m or not os.path.isfile(os.path.join(MINE_DIR, key, "cutout.png")):
            raise ValueError("Pick a design for this character first.")
        if c:
            raise ValueError("They already learned to act." if c.get("kept") else "They are learning to act already.")
        c = {"name": m.get("name", key), "by": "performer", "voice": m.get("voice", ""), "height": m.get("height", 0.85), "design": True,
             "look": one_line(m.get("look") or "a cartoon character")}
        os.makedirs(os.path.dirname(design), exist_ok=True)
        shutil.copyfile(os.path.join(MINE_DIR, key, "cutout.png"), design)
    elif not old:
        if key in FAMILY_KEYS or os.path.isdir(os.path.join(CAST_DIR, "family", key)):
            raise ValueError("That name belongs to the family. Pick another one.")
        if c or os.path.isdir(os.path.join(MINE_DIR, key)):
            raise ValueError("You already have a character with that name.")
        c = {"name": str(d.get("name")).strip()[:40], "by": "performer", "voice": re.sub(r"\s+", " ", str(d.get("voice") or "")).strip()[:300],
             "height": SIZES.get(d.get("size"), 0.85)}
    if redo and ready and c.get("kept"):
        raise ValueError("This character is in use. Make a new one instead, so your cartoons keep theirs.")
    if again and not ready:
        raise ValueError("Still being drawn.")
    if not again:
        c["look"] = one_line(d.get("look") or c.get("look"))
        holds = re.sub(r"\s+", " ", str(d.get("holds", c.get("holds", "")) or "")).strip().lstrip("-").strip()[:280]
        c["holds"] = holds if not holds or re.match(r"(he|she|they|it)\b", holds, re.I) else "They hold " + holds
    c["asked"] = int(c.get("asked", 0)) + 1
    opts = {"look": c["look"], "seed": str(100 * (c["asked"] - 1))} | ({"holds": c["holds"]} if c.get("holds") else {}) | ({"again": again} if again else {})
    sj = studio_jobs()
    if sj and sj.can_draw_here():
        r = sj.submit("character_draw_here", {"drawn": key}, opts)
        jwrite(p, c)
        return r
    q = rog_queue()
    if not q:
        raise ValueError("The ROG's job line isn't reachable.")
    import contextlib, io
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            jid = q.submit("character_draw", {"drawn": key}, opts)
        except SystemExit as e:
            raise ValueError(str(e))
    jwrite(p, c)                                         # only once it is really in the line
    return {"id": jid, "where": "rog", "label": f"{key} talking character"}


def lib_submit(kind, names, opts):
    sj = studio_jobs()
    if not sj:
        raise ValueError("The studio's projects aren't on this computer.")
    return sj.submit(kind, names, opts, who="page")


TEXT_MAX = 900                      # same as rogqueue.TEXT; never cut a description silently


def one_line(text, n=TEXT_MAX):
    t = re.sub(r"\s+", " ", str(text or "")).strip().lstrip("-").strip()
    if not t:
        raise ValueError("Describe it in a few words first.")
    if len(t) > n:
        raise ValueError(f"That description is {len(t)} characters; the studio takes up to {n}. "
                         "Shorten it, or press “Help me describe it” to tighten it.")
    return t


def character_new(d):
    key = lib_key(d.get("name"))
    if key in FAMILY_KEYS:
        raise ValueError("That name belongs to the family. Pick another one.")
    cdir = os.path.join(MINE_DIR, key)
    old = jread(os.path.join(cdir, "character.json"), None)
    if old and d.get("redo") and os.path.isdir(os.path.join(DRAWN_DIR, key)):
        raise ValueError("They are learning to act from the design they have. Let that finish, or press “Keep the picture only” first.")
    if (old and not d.get("redo")) or os.path.isdir(os.path.join(DRAWN_DIR, key)):
        raise ValueError("You already have a character with that name.")
    c = (old or {}) | {"name": old["name"] if old and d.get("redo") else str(d.get("name")).strip()[:40], "by": "performer"}
    if d.get("look") is not None or not old:
        c["look"] = one_line(d.get("look"))
    c["voice"] = re.sub(r"\s+", " ", str(d.get("voice", c.get("voice", "")) or "")).strip()[:300]
    c["height"] = SIZES.get(d.get("size"), c.get("height", 0.85))
    mode = d.get("mode") if d.get("mode") in ("like", "picture") else "words"
    if os.path.exists(os.path.join(cdir, "cutout.png")):
        c["changing"] = "designing"
    else:
        c["state"] = "designing"
    jwrite(os.path.join(cdir, "character.json"), c)
    n = len(os.listdir(os.path.join(cdir, "rounds"))) if os.path.isdir(os.path.join(cdir, "rounds")) else 0
    opts = {"look": c["look"], "seed": str(101 + 7 * n), "mode": mode}
    if mode == "like":
        if not re.match(r"^\d{1,3}-[123]$", str(d.get("from", ""))):
            raise ValueError("Pick the design to make more like.")
        opts["from"] = str(d["from"])
    return lib_submit("character_make", {"character": key}, opts)


def character_edit(d):
    key = str(d.get("key", ""))
    p = os.path.join(MINE_DIR, key, "character.json")
    c = jread(p, None) if LIB_KEY.match(key) else None
    if not c:
        raise ValueError("That character isn't here any more.")
    if "voice" in d:
        c["voice"] = re.sub(r"\s+", " ", str(d["voice"] or "")).strip()[:300]
    if d.get("look"):
        c["look"] = one_line(d["look"])
    if str(d.get("name") or "").strip():
        c["name"] = str(d["name"]).strip()[:40]
    if d.get("keep"):                       # keep using the current design: put the new ones away
        c.pop("changing", None)
    if d.get("size") in SIZES:
        c["height"] = SIZES[d["size"]]
    jwrite(p, c)
    other = os.path.join(DRAWN_DIR, key, "character.json")           # they are learning to act: one character, one name and voice
    if jread(other, None):
        jwrite(other, jread(other, {}) | {k: c[k] for k in ("name", "voice", "height") if k in c})
    if library_mod():
        library_mod().rebuild_cast()
    return {"ok": True}


def character_pick(d):
    key = str(d.get("key", ""))
    if not LIB_KEY.match(key) or not os.path.isdir(os.path.join(MINE_DIR, key)):
        raise ValueError("That character isn't here any more.")
    k = str(d.get("k", ""))
    if not re.match(r"^(\d{1,3}-)?[123]$", k):
        raise ValueError("Pick a design.")
    return lib_submit("character_finish", {"character": key}, {"pick": k})


def save_picture(rfile, length, dst, fit=None):
    """An uploaded picture, converted to PNG (and cropped to fill fit=(w, h) if given)."""
    if length > 40 * 1024 ** 2:
        raise ValueError("That picture is too big.")
    raw = dst + ".upload"
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(raw, "wb") as fh:
        fh.write(rfile.read(length))
    vf = ["-vf", f"scale={fit[0]}:{fit[1]}:force_original_aspect_ratio=increase,crop={fit[0]}:{fit[1]}"] if fit else []
    tmp = dst + ".new.png"
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", raw, "-frames:v", "1"] + vf + [tmp], capture_output=True, text=True)
    os.remove(raw)
    if r.returncode or not os.path.exists(tmp):
        raise ValueError("Couldn't read that picture. Use a PNG or JPG.")
    os.replace(tmp, dst)


def lib_target(q):
    """(key, name) for an upload: an existing character by its key, or a new one by its name."""
    key = (q.get("key") or [""])[0]
    if key:
        if not LIB_KEY.match(key) or not os.path.isdir(os.path.join(MINE_DIR, key)):
            raise ValueError("That character isn't here any more.")
        return key, (jread(os.path.join(MINE_DIR, key, "character.json"), {}) or {}).get("name", key)
    name = (q.get("name") or [""])[0]
    return lib_key(name), name


def character_drawing(q, rfile, length):
    key, name = lib_target(q)
    if key in FAMILY_KEYS:
        raise ValueError("That name belongs to the family. Pick another one.")
    cdir = os.path.join(MINE_DIR, key)
    c = jread(os.path.join(cdir, "character.json"), None) or {}
    save_picture(rfile, length, os.path.join(cdir, "model_full.png"))
    c |= {"name": c.get("name") or name.strip()[:40], "by": "performer", "look": one_line((q.get("look") or [""])[0], 1000) or c.get("look", ""), "state": "cutting out",
          "voice": re.sub(r"\s+", " ", (q.get("voice") or [c.get("voice", "")])[0]).strip()[:300],
          "height": SIZES.get((q.get("size") or [""])[0], c.get("height", 0.85))}
    jwrite(os.path.join(cdir, "character.json"), c)
    return lib_submit("character_finish", {"character": key}, {})


def character_picture(q, rfile, length):
    """Her drawing (or a photo of an outfit) redrawn in the studio's style: 3 designs to pick from."""
    key, name = lib_target(q)
    if key in FAMILY_KEYS:
        raise ValueError("That name belongs to the family. Pick another one.")
    cdir = os.path.join(MINE_DIR, key)
    c = jread(os.path.join(cdir, "character.json"), None) or {}
    save_picture(rfile, length, os.path.join(cdir, "picture.png"))
    look = re.sub(r"\s+", " ", (q.get("look") or [c.get("look", "")])[0]).strip()[:400].lstrip("-")
    c |= {"name": c.get("name") or name.strip()[:40], "by": "performer", "look": look,
          "voice": re.sub(r"\s+", " ", (q.get("voice") or [c.get("voice", "")])[0]).strip()[:300],
          "height": SIZES.get((q.get("size") or [""])[0], c.get("height", 0.85))}
    if os.path.exists(os.path.join(cdir, "cutout.png")):
        c["changing"] = "designing"
    else:
        c["state"] = "designing"
    jwrite(os.path.join(cdir, "character.json"), c)
    n = len(os.listdir(os.path.join(cdir, "rounds"))) if os.path.isdir(os.path.join(cdir, "rounds")) else 0
    return lib_submit("character_make", {"character": key}, {"look": look, "seed": str(101 + 7 * n), "mode": "picture"})


def bg_folder(kind):
    return os.path.join(PIPE, "backgrounds") if kind == "set" else CBG_DIR


def background_back(d):
    """Swap a background with the version it had before it was painted again (so she can swap back too)."""
    key, folder = lib_key(d.get("name")), bg_folder(d.get("for"))
    e = os.path.join(folder, "_earlier")
    if not os.path.exists(os.path.join(e, key + ".png")) or (jread(os.path.join(folder, key + ".json"), {}) or {}).get("by") != "performer":
        raise ValueError("There's no earlier version of that one.")
    for ext in (".png", ".json"):
        a, b = os.path.join(folder, key + ext), os.path.join(e, key + ext)
        if os.path.exists(a) and os.path.exists(b):
            os.replace(a, a + ".swap"); os.replace(b, a); os.replace(a + ".swap", b)
    return {"ok": True}


def background_keep(d):
    """Keep the new version: the earlier one goes to the deleted folder."""
    key, folder = lib_key(d.get("name")), bg_folder(d.get("for"))
    e = os.path.join(folder, "_earlier")
    trash = os.path.join(PIPE, "_deleted", time.strftime("%Y%m%d-%H%M%S"))
    for ext in (".png", ".json"):
        if os.path.exists(os.path.join(e, key + ext)):
            os.makedirs(trash, exist_ok=True)
            shutil.move(os.path.join(e, key + ext), os.path.join(trash, f"earlier_{key}{ext}"))
    return {"ok": True}


def background_new(d):
    key = lib_key(d.get("name"))
    kind = "set" if d.get("for") == "set" else "cartoon"
    folder = os.path.join(PIPE, "backgrounds") if kind == "set" else CBG_DIR
    meta = jread(os.path.join(folder, key + ".json"), None)
    if os.path.exists(os.path.join(folder, key + ".png")) and not (meta and meta.get("by") == "performer"):
        raise ValueError("There's already a background with that name.")
    seed = int((meta or {}).get("seed", 0)) + 1 if meta else 7
    return lib_submit("background_make", {"bgname": key}, {"look": one_line(d.get("look")), "for": kind, "seed": str(seed)})


def background_upload(q, rfile, length):
    key = lib_key((q.get("name") or [""])[0])
    kind = "set" if (q.get("for") or [""])[0] == "set" else "cartoon"
    folder = os.path.join(PIPE, "backgrounds") if kind == "set" else CBG_DIR
    meta = jread(os.path.join(folder, key + ".json"), None)
    if os.path.exists(os.path.join(folder, key + ".png")) and ((q.get("fresh") or [""])[0] == "1" or not (meta and meta.get("by") == "performer")):
        raise ValueError("There's already a background with that name.")
    save_picture(rfile, length, os.path.join(folder, key + ".png"), None if kind == "set" else (768, 1344))
    jwrite(os.path.join(folder, key + ".json"), {"look": "", "by": "performer", "uploaded": time.strftime("%Y-%m-%dT%H:%M:%S")})
    return {"ok": True, "file": ("backgrounds/" if kind == "set" else "cast/backgrounds/") + key + ".png"}


VOICES_FILE = os.path.join(CAST_DIR, "voices.json")        # {character: saved voice, or "" for a new one from the description each time}


def bank_has(name):
    return bool(name) and any(os.path.exists(os.path.join(BANK_DIR, name + e)) for e in (".wav", ".mp3", ".m4a", ".flac", ".ogg"))


def usual_voice(key, words, chosen=None):
    """What a character sounds like in a new cartoon: the saved voice chosen for them, else the one with their name, else their description."""
    pick = (jread(VOICES_FILE, {}) or {} if chosen is None else chosen).get(key)
    if key == "performer" and not pick:
        return ""                                       # her lines are hers to record
    bank = key if pick is None else pick
    return "@" + bank if bank_has(bank) else re.sub(r"\s+", " ", words or "").strip()


def character_voice(d):
    """The voice a character starts with in every new cartoon. {bank: a saved voice} or {bank: ""}: made from the description."""
    key, bank = str(d.get("key", "")), str(d.get("bank") or "")
    if key not in {c["key"] for c in library()["characters"]}:
        raise ValueError("That character isn't here any more.")
    if bank and not bank_has(lib_key(bank)):
        raise ValueError("That saved voice isn't here any more.")
    now = jread(VOICES_FILE, {}) or {}
    now[key] = bank
    jwrite(VOICES_FILE, now)
    return {"ok": True}


def voice_new(d):
    key = lib_key(d.get("name"))
    if os.path.exists(os.path.join(BANK_DIR, key + ".wav")) and not (jread(os.path.join(BANK_DIR, key + ".json"), {}) or {}).get("by") == "performer":
        raise ValueError("There's already a voice with that name.")
    q = rog_queue()
    if not q:
        raise ValueError("The ROG's job line isn't reachable.")
    import contextlib, io
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            jid = q.submit("voice_design", {"voice": key}, {"describe": one_line(d.get("describe")), "seed": str(int(time.time()) % 1000)})
        except SystemExit as e:
            raise ValueError(str(e))
    return {"id": jid, "where": "rog", "label": f"{key} voice design"}


def voice_pick(d):
    key, k = lib_key(d.get("name")), int(d.get("k", 0))
    cd = os.path.join(BANK_DIR, "_choices")
    src = os.path.join(cd, f"{key}_{k}.wav")
    if k not in (1, 2, 3) or not os.path.exists(src):
        raise ValueError("That voice isn't here any more.")
    meta = jread(os.path.join(cd, key + ".json"), {}) or {}
    for ext in ("wav", "txt"):
        s = os.path.join(cd, f"{key}_{k}.{ext}")
        if os.path.exists(s):
            shutil.copyfile(s, os.path.join(BANK_DIR, f"{key}.{ext}"))
    jwrite(os.path.join(BANK_DIR, key + ".json"), {"describe": meta.get("describe", ""), "by": "performer"})
    chosen = jread(VOICES_FILE, {}) or {}
    if chosen.pop(key, None) == "":                     # a voice picked for a character by name is their usual one from now on
        jwrite(VOICES_FILE, chosen)
    for f in os.listdir(cd):
        if f.startswith(key + "_") or f == key + ".json":
            os.remove(os.path.join(cd, f))
    return {"ok": True, "used_in": voice_users(key)}


def voice_users(key):
    """(cartoon, character) pairs whose script says CHARACTER = @key."""
    out = []
    for p in sorted(os.listdir(ANIM)) if os.path.isdir(ANIM) else []:
        try:
            text = open(os.path.join(ANIM, p, "script.txt"), encoding="utf-8").read()
        except OSError:
            continue
        out += [{"project": p, "char": m.group(1)} for m in re.finditer(rf"(?m)^\s*([A-Za-z][A-Za-z0-9_ ]*?)\s*=\s*@{re.escape(key)}\s*$", text)]
    return out


def voice_keep_old(d):
    """She'd rather keep the voice she had: the new versions go away."""
    key = lib_key(d.get("name"))
    cd = os.path.join(BANK_DIR, "_choices")
    for f in os.listdir(cd) if os.path.isdir(cd) else []:
        if f.startswith(key + "_") or f == key + ".json":
            os.remove(os.path.join(cd, f))
    return {"ok": True}


def outdated_voice(d, char, desc):
    """This cartoon speaks with a copy of a saved voice (NAME = @key), and the saved one has been changed since."""
    mine = os.path.join(d, "voices", f"{char}.wav")
    if not desc.startswith("@") or not os.path.isfile(mine):
        return False
    saved = next((p for p in (os.path.join(BANK_DIR, desc[1:].strip() + e) for e in (".wav", ".mp3", ".m4a", ".flac", ".ogg")) if os.path.isfile(p)), None)
    if not saved:
        return False
    try:
        a, b = [], []
        for p, got in ((mine, a), (saved, b)):
            with wave.open(p, "rb") as w:
                got += [(w.getnchannels(), w.getsampwidth(), w.getframerate()), w.readframes(w.getnframes())]
        if a[0] == b[0]:
            return a[1] != b[1]
    except (OSError, EOFError, wave.Error):
        pass
    return os.path.getmtime(saved) > os.path.getmtime(mine)      # another format: the copy can't be compared, its date can


def voice_update(d):
    """Make the lines again in every cartoon that uses this voice."""
    key = lib_key(d.get("name"))
    n = 0
    for u in voice_users(key):
        try:
            n += make_bank_voice(u["project"], u["char"], key)["redo_lines"]
        except ValueError:
            pass
    return {"redo_lines": n}


def voice_upload(q, rfile, length):
    """A voice from a recording: someone else's, with their OK. Her own voice is never put in the bank."""
    if (q.get("ok") or [""])[0] != "1":
        raise ValueError("Tick the box first.")
    key = lib_key((q.get("name") or [""])[0])
    if os.path.exists(os.path.join(BANK_DIR, key + ".wav")):
        raise ValueError("There's already a voice with that name.")
    if length > 30 * 1024 ** 2:
        raise ValueError("That recording is too big.")
    os.makedirs(BANK_DIR, exist_ok=True)
    raw = os.path.join(BANK_DIR, f"_{key}.upload")
    with open(raw, "wb") as fh:
        fh.write(rfile.read(length))
    out = os.path.join(BANK_DIR, key + ".wav")
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", raw, "-t", "20", "-ac", "1", "-ar", "24000",
                        "-af", "silenceremove=start_periods=1:start_threshold=-45dB,loudnorm=I=-18:TP=-2", out],
                       capture_output=True, text=True)
    os.remove(raw)
    if r.returncode or not os.path.exists(out):
        raise ValueError("Couldn't read that recording.")
    words, _ = hear(out)
    if len(words) < 6:
        os.remove(out)
        raise ValueError("I couldn't hear enough talking in that. Use 8 to 20 seconds of one person speaking.")
    with open(os.path.join(BANK_DIR, key + ".txt"), "w", encoding="utf-8") as fh:
        fh.write(" ".join(w for w, _, _ in words))
    jwrite(os.path.join(BANK_DIR, key + ".json"), {"describe": "from a recording", "by": "performer", "permission": "confirmed on upload"})
    return {"ok": True}


def library_delete(d):
    what, key = d.get("what"), str(d.get("key", ""))
    if not LIB_KEY.match(key):
        raise ValueError("bad name")
    trash = os.path.join(PIPE, "_deleted", time.strftime("%Y%m%d-%H%M%S"))
    if what == "character":
        have = [(os.path.join(p, key), n + key) for p, n in ((MINE_DIR, "character_"), (DRAWN_DIR, "acting_")) if os.path.isdir(os.path.join(p, key))]
        if not have:
            raise ValueError("Only characters you made can be deleted.")
        os.makedirs(trash, exist_ok=True)
        for src, to in have:
            shutil.move(src, os.path.join(trash, to))
        chosen = jread(VOICES_FILE, {}) or {}
        if chosen.pop(key, None) is not None:             # somebody new with the same name starts fresh
            jwrite(VOICES_FILE, chosen)
        if library_mod():
            library_mod().rebuild_cast()
        return {"ok": True}
    if what in ("cartoon", "set", "voice"):
        folder = {"cartoon": CBG_DIR, "set": os.path.join(PIPE, "backgrounds"), "voice": BANK_DIR}[what]
        if (jread(os.path.join(folder, key + ".json"), {}) or {}).get("by") != "performer":
            raise ValueError("Only things you made can be deleted.")
        os.makedirs(trash, exist_ok=True)
        for f in os.listdir(folder):
            if os.path.splitext(f)[0] == key:
                shutil.move(os.path.join(folder, f), os.path.join(trash, f"{what}_{f}"))
        notes = places() if what == "cartoon" else {}
        if notes.pop(key, None) is not None:              # a new place with the same name starts fresh
            jwrite(places_file(), notes)
        return {"ok": True}
    raise ValueError("bad item")


def make_place(name, d):
    """A shot's picture from library characters and a background; their voice lines go into the script."""
    pdir = proj_dir(name)
    chars, shots = ascript().parse(pdir)
    image = str(d.get("image", ""))
    if image not in {sh["image"] for sh in shots} or not image.lower().endswith(".png"):
        raise ValueError("Shots made from characters need a picture name ending in .png.")
    lib = {c["key"]: c for c in library()["characters"] if c["state"] == "ready"}
    who = [w for w in d.get("who") or [] if w in lib][:4]
    if not who:
        raise ValueError("Pick at least one character.")
    opts = {"image": image, "who": ",".join(who), "shot": "bust" if d.get("shot") == "bust" else "full"}
    if d.get("bg"):
        opts["bg"] = lib_key(d["bg"])
    elif d.get("draw"):
        opts["draw"] = one_line(d["draw"])
        if d.get("again") is True:                   # the same words, another picture
            opts["again"] = True
    # give each character a voice line, so their lines can be spoken (Performer's are hers to record)
    text = open(os.path.join(pdir, "script.txt"), encoding="utf-8").read()
    add = [f"{k.upper()} = {lib[k]['speaks']}" for k in who                # KEY, like place.py's speaker masks
           if lib[k].get("speaks") and k.upper() not in chars]
    if add:
        lines = text.splitlines()
        at = max((i for i, l in enumerate(lines) if re.match(r"^[A-Z][A-Z0-9_ ]*?\s*=", l.strip())), default=-1) + 1
        make_save_script(name, "\n".join(lines[:at] + add + lines[at:]) + "\n")
    return lib_submit("place_shot", {"project": name}, opts)


# ---------- the storyboard: her cartoons are edited shot by shot; the script is written from it ----------
# make.json keeps what the script can't: each shot's place (a Library background, a described place, or her own
# picture) and framing. A picture made from characters leaves art\<stem>.made.json, so the page can tell when the
# picture no longer matches who's in the shot or where it is.
BOARD_HEAD = "# Written by the storyboard on the Make page. Change the cartoon there; this file follows.\n"
POS = {1: ["center"], 2: ["left", "right"], 3: ["left", "center", "right"], 4: ["left", "left", "right", "right"]}
MASK_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
MAKE_LOCK = threading.Lock()                 # one change to a cartoon's files at a time


def shot_masks(d, image):
    """Characters a picture was made with (from place.py's speaker masks, art\\<stem>_<KEY>.png)."""
    stem, art = os.path.splitext(image)[0] + "_", os.path.join(d, "art")
    return [f[len(stem):-4].lower() for f in sorted(os.listdir(art)) if os.path.isdir(art)
            and f.startswith(stem) and f.lower().endswith(".png") and MASK_NAME.match(f[len(stem):-4])] if os.path.isdir(art) else []


def placing(name):
    """Pictures of this cartoon being made from characters right now."""
    sj, out = studio_jobs(), set()
    for st in ("waiting", "running") if sj else ():
        for p in sj.jobs(st):
            o = sj.read(p)
            if o and o.get("kind") == "place_shot" and o.get("project") == name:
                out.add((o.get("opts") or {}).get("image"))
    return out


def board_shot(d, name, sh, b, busy):
    img = sh["image"]
    who = [c.lower() for c in sh["cast"]]
    where = b.get("where") or ("draw" if sh["draw"] else "")
    bg, draw, framing = b.get("bg", ""), b.get("draw") or sh["draw"], b.get("shot", "full")
    art = os.path.join(d, "art", img)
    made = jread(os.path.join(d, "art", os.path.splitext(img)[0] + ".made.json"), None)
    made_who = []
    if img in busy:
        pic = "making"
    elif not os.path.exists(art):
        pic = "none"
    elif made:
        same = (made.get("who") == who and made.get("shot", "full") == framing and
                ((where == "bg" and made.get("bg") == bg) or (where == "draw" and made.get("draw") == draw)))
        pic = "ok" if same else "old"
    elif where == "own":
        pic = "own"
    else:
        made_who = shot_masks(d, img)
        pic = "own" if not made_who else "ok" if sorted(made_who) == sorted(who) else "mismatch"
    return {"who": who, "where": where, "bg": bg, "draw": draw, "framing": framing, "pic": pic, "made_who": made_who, "action": b.get("action", ""),
            "place": (made or {}).get("place", ""), "stamp": int(os.path.getmtime(art) * 1000) if os.path.exists(art) else 0}


def make_board(name, data, *, draft=None):
    """Writes the script from the storyboard the page sends: shots in order, who's in each (left to right), lines."""
    d = draft or proj_dir(name)
    m = proj_meta(d)
    if m.get("owner") != "performer":
        raise ValueError("This cartoon is changed as text.")
    shots_in = data.get("shots")
    if not isinstance(shots_in, list) or len(shots_in) > 60:
        raise ValueError("A cartoon can have up to 60 shots.")
    lib = {c["key"]: c for c in library()["characters"]}
    with open(os.path.join(d, "script.txt"), encoding="utf-8") as source:
        old = source.read()
    try:
        chars_old, shots_old = ascript().parse_text(old, d)
    except ValueError:
        chars_old, shots_old = {}, []
    known = {sh["image"] for sh in shots_old}
    nxt, board, body, used, reuse = int(m.get("next", 1)), {}, [], [], []
    S = scene_mod()
    was, people, doc = (S.sync(S.read(d), shots_old, m.get("board", {})), S.cast(PIPE), []) if S else (None, {}, [])

    before = {l["id"]: l for s in was["shots"] for l in s["lines"]} if was else {}

    def clean(s, n, what):
        s = re.sub(r"\s+", " ", str(s or "")).strip()
        if len(s) > n:
            raise ValueError(f"{what} is {len(s)} characters; up to {n} fit.")
        return s

    def key(k):
        k = str(k or "").strip().lower()
        if not LIB_KEY.match(k):
            raise ValueError("Pick who's in each shot and who says each line.")
        return k

    for i, sh in enumerate(shots_in, 1):
        if not isinstance(sh, dict):
            raise ValueError("bad storyboard")
        img = str(sh.get("image") or "")
        if img not in known or img in board:                     # a new shot gets a picture name she never sees
            while True:
                img, nxt = f"shot{nxt}.png", nxt + 1
                if img not in known and img not in board and not os.path.exists(os.path.join(d, "art", img)):
                    break
        who = list(dict.fromkeys(key(k) for k in (sh.get("who") or [])))
        if len(who) > 4:
            raise ValueError(f"Shot {i}: up to 4 characters fit in a shot.")
        where = sh.get("where") if sh.get("where") in ("bg", "draw", "own") else ""
        b = {"where": where, "shot": "bust" if sh.get("framing") == "bust" else "full"}
        if where == "bg" and sh.get("bg"):
            b["bg"] = lib_key(sh["bg"])
        if where == "draw":
            b["draw"] = clean(sh.get("draw"), TEXT_MAX, f"Shot {i}'s place")
        if "action" not in sh and m.get("board", {}).get(img, {}).get("action"):      # a page opened before this was sent
            b["action"] = m["board"][img]["action"]
        elif sh.get("action"):                                   # what the script says happens here: a note for her, not an instruction
            b["action"] = clean(sh["action"], 700, f"Shot {i}'s action")
        board[img] = b
        if isinstance(sh.get("from"), dict):                     # the picture of another shot, used here too
            reuse.append((*picture_from(name, d, sh["from"]), img))
        prompt = clean(sh.get("prompt"), 300, f"Shot {i}'s movement").translate(str.maketrans("|[]", ",()"))
        lines, kept = [], []
        if len(sh.get("lines") or []) > 40:
            raise ValueError(f"Shot {i} has more than 40 lines. Split the shot first.")
        for ln in sh.get("lines") or []:
            text = clean(ln.get("text"), 400, "A line")
            if text:
                note = clean(ln.get("note"), 60, "A note").translate(str.maketrans("()", "  ")).strip()
                lines.append(f"{key(ln.get('who')).upper()}{f' ({note})' if note else ''}: {text}")
                used.append(key(ln.get("who")))
                pose = ln.get("pose") if ln.get("pose") in people.get(key(ln.get("who")), {}).get("poses", []) else None
                old_line = before.get(ln.get("id") if isinstance(ln.get("id"), str) else "", {})
                # a page opened before the emotion menu doesn't send feelings: the saved ones stay
                feel = S.feels(text, ln["feel"] if "feel" in ln else old_line.get("feel")) if S else []
                same = not pose and old_line.get("moves") and (old_line["text"], old_line.get("feel", [])) == (text, feel)
                kept.append({"id": ln.get("id"), "who": key(ln.get("who")), "text": text} | ({"pose": pose} if pose else {})
                            | ({"feel": feel} if feel else {}) | ({"moves": old_line["moves"]} if same else {}))
        used += who
        doc.append({"id": sh.get("id"), "image": img, "who": who, "where": where, "bg": b.get("bg", ""), "framing": b["shot"], "lines": kept})
        cast = ", ".join(f"{k.upper()} {p}" for k, p in zip(who, POS.get(len(who), [])))
        parts = [img] + ([cast] if cast else []) + ([f"prompt: {prompt}"] if prompt else []) + ([] if lines else ["3s"])
        body += [f"[{' | '.join(parts)}]"] + lines + [""]
    extra = {}                                    # the names written in the script and who plays them, and its title page
    if "roles" in data:
        roles = data["roles"]
        if not isinstance(roles, dict) or len(roles) > 60 or any(not 1 <= len(str(n).strip()) <= 40 for n in roles):
            raise ValueError("Choose who plays each part again.")
        extra["roles"] = {re.sub(r"\s+", " ", str(n)).strip().upper(): key(k) for n, k in roles.items()}
    if "front" in data:
        extra["front"] = str(data["front"] or "")[:4000]
    if isinstance(data.get("kept_script"), str) and 0 < len(data["kept_script"]) <= 200_000:      # the script she saved: shots can be made from it again
        os.makedirs(os.path.join(d, "work"), exist_ok=True)
        with open(os.path.join(d, "work", "script-kept.txt"), "w", encoding="utf-8") as fh:
            fh.write(data["kept_script"])
    decl = []
    for k in dict.fromkeys(used):                 # every voiced character gets a voice; Performer's lines are hers to record
        K = k.upper()
        if K in chars_old:
            decl.append(f"{K} = {chars_old[K]}")
        elif (lib.get(k) or {}).get("speaks"):        # Performer has none unless one was chosen for her: her lines are hers to record
            decl.append(f"{K} = {one_line(lib[k]['speaks'])}")
    text = BOARD_HEAD + "\n".join(decl) + ("\n\n" if decl else "\n") + "\n".join(body)
    changed = make_save_script(name, text, draft=draft)["changed"]
    jwrite(os.path.join(d, "make.json"), proj_meta(d) | {"board": board, "next": nxt} | extra)
    if S:
        S.write(d, S.assign(doc, was))
    for folder, image, img in reuse:
        reuse_art(folder, image, d, img)
        ascript().redo_shots(d, [n for n, k in enumerate(board, 1) if k == img])
    return {"changed": changed}


def make_voice(name, d):
    """Another voice for one character in this cartoon only: a saved one, words to make a new one from, their usual one, or
    (for her own part) none, so she records the lines."""
    char, path_ = str(d.get("char") or "").upper(), os.path.join(proj_dir(name), "script.txt")
    folder = os.path.dirname(path_)
    chars, shots = ascript().parse(folder)
    if not any(l["who"] == char for sh in shots for l in sh["lines"]):
        raise ValueError("That character has no lines in this cartoon.")
    if d.get("record"):
        want = ""
    elif d.get("usual"):
        c = next((c for c in library()["characters"] if c["key"] == char.lower()), {})
        want = c.get("speaks", "")
        if not want:
            raise ValueError("That character has no usual voice yet. Choose a saved voice, or describe one.")
    elif d.get("bank"):
        want = "@" + lib_key(d["bank"])
        if not bank_has(want[1:]):
            raise ValueError("That saved voice isn't here any more.")
    else:
        want = one_line(d.get("describe"), 300).lstrip("@")
    if not want and char != "PERFORMER":
        raise ValueError("Choose a voice.")
    with open(path_, encoding="utf-8") as source:
        rows = source.read().splitlines()
    rows = [r for r in rows if not re.match(rf"^\s*{re.escape(char)}\s*=", r)]
    if want:
        first = next((n for n, r in enumerate(rows) if r.lstrip().startswith("[")), len(rows))
        at = max((n for n, r in enumerate(rows[:first]) if re.match(r"^\s*[A-Z][A-Z0-9_ ]*?\s*=", r)), default=-1) + 1
        if not at:
            at = next((n for n, r in enumerate(rows[:first]) if not r.startswith("#")), first)
        rows.insert(at, f"{char} = {want}")
    with open(path_, "w", encoding="utf-8") as fh:
        fh.write("\n".join(rows) + "\n")
    return say_again(name, char)


def make_bank_voice(name, char, bank):
    """Use a saved voice for a character: NAME = @bank in the script, and their spoken lines are made again."""
    d = proj_dir(name)
    chars, shots = ascript().parse(d)
    if char not in chars:
        raise ValueError("That character has no voice line in the script.")
    bank = lib_key(bank)
    if not any(os.path.exists(os.path.join(BANK_DIR, bank + e)) for e in (".wav", ".mp3", ".m4a", ".flac", ".ogg")):
        raise ValueError("That saved voice isn't here any more.")
    with open(os.path.join(d, "script.txt"), encoding="utf-8") as source:
        text = source.read()
    text = re.sub(rf"(?m)^(\s*{re.escape(char)}\s*=).*$", lambda m: f"{m.group(1)} @{bank}", text, count=1)
    with open(os.path.join(d, "script.txt"), "w", encoding="utf-8") as fh:
        fh.write(text)
    return say_again(name, char)


def say_again(name, char):
    """The voice changed: what was spoken in the old one is put aside. Lines somebody recorded stay."""
    d = proj_dir(name)
    _, shots = ascript().parse(d)
    old = os.path.join(d, "work", "_old", time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(os.path.join(old, "voices"), exist_ok=True)
    for f in os.listdir(os.path.join(d, "voices")):
        if re.match(rf"^{re.escape(char)}(_\d)?\.(wav|txt)$", f):
            os.replace(os.path.join(d, "voices", f), os.path.join(old, "voices", f))
    when = os.path.join(d, "work", "voices-changed.json")       # rogqueue.py: what Dad's Laptop is still making in the old voice stays away
    jwrite(when, (jread(when, {}) or {}) | {char: time.time()})
    redo = [l["n"] for sh in shots for l in sh["lines"] if l["who"] == char and not l["mine"]]
    os.makedirs(os.path.join(old, "lines"), exist_ok=True)
    for n in redo:
        f = os.path.join(d, "lines", f"{n:03d}.wav")
        if os.path.exists(f):
            os.replace(f, os.path.join(old, "lines", os.path.basename(f)))
    ascript().redo_shots(d, ascript().shots_with(shots, redo))
    return {"redo_lines": len(redo)}


# ---------- the describe helper: a small language model on this computer turns her words into drawable ones ----------
LLM_ROOT = os.environ.get("VP_LLM_ROOT") or os.path.dirname(HERE)
LLM_EXE = os.path.join(LLM_ROOT, "tools", "llama", "llama-server.exe")
LLM_MODEL = os.path.join(LLM_ROOT, "models", "llm", "Qwen3-4B-Instruct-2507-Q4_K_M.gguf")
LLM_PORT = 8660                     # loopback only: nothing else on the network can reach it
LLM_IDLE = 600                      # stop it after 10 quiet minutes
LLM_PID = os.path.join(HERE, "cache", "llm.json")
_llm = {"pid": None, "last": 0.0}
_llm_lock = threading.Lock()
RULES = {
    "character": ("You help a teenager describe an original cartoon character so an image generator can draw it. "
                  "Rewrite her description as one paragraph of concrete visual details only: body type and size, age, skin tone, "
                  "face, hair, facial hair, each piece of clothing with its colours and patterns, shoes, accessories and jewelry, "
                  "expression. Keep every visible idea she gave. Turn ideas, moods, cultures and vibes into specific things you can "
                  "see (for example 'Pan-African colours' becomes 'red, black and green'). If she names a real person, a celebrity, "
                  "a brand, or a character from a show, game or film, never use the name: describe an original look in the same "
                  "spirit instead. When she links a culture or a time in history to clothes or jewelry, name the items themselves "
                  "(for example 'gold ankh pendant, gold scarab ring'), not the kings, pharaohs, warriors or wizards of it, unless "
                  "she says the character is one. The whole face and mouth stay uncovered: no masks, veils or face coverings. "
                  "Don't mention art style, drawing technique, the background or the camera. About 60 words, every sentence "
                  "finished. Reply with the description only."),
    "background": ("You help a teenager describe a place so an image generator can paint it as an empty scene. Rewrite her "
                   "description as one paragraph of concrete visual details only: what the place is, the main objects and where "
                   "they are, materials, colours, one time of day and the light that matches it. No people or animals. Turn ideas, "
                   "moods and vibes into things you can see; don't write feelings. Never use names of real people, brands, or "
                   "places from shows, games or films: describe an original place in the same spirit. About 50 words, every "
                   "sentence finished. Reply with the description only."),
    "voice": ("You help a teenager describe a voice so a voice generator can make it. Rewrite her description as one sentence "
              "about the voice only: gender, age, pitch, pace, accent, tone, emotion and way of speaking. Never name a real "
              "person or a character from a show, game or film: describe how the voice sounds instead. Under 40 words. "
              "Reply with the description only."),
}


def llm_up():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{LLM_PORT}/health", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def llm_start():
    if llm_up():
        return
    if not (os.path.exists(LLM_EXE) and os.path.exists(LLM_MODEL)):
        raise ValueError("The describe helper isn't installed on this computer.")
    os.makedirs(os.path.dirname(LLM_PID), exist_ok=True)
    # A slow SSD or a busy render can leave an existing loader alive beyond a request.
    # Share that process with the next caller. A service restart can also inherit a loading server.
    p = _llm.get("loader")
    if not p or p.poll() is not None:
        loading = False
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{LLM_PORT}/health", timeout=2) as r:
                if r.status == 200:
                    return
        except urllib.error.HTTPError as exc:
            loading = exc.code == 503
            exc.close()
        except TimeoutError:
            loading = True
        except OSError:
            pass
        p = None
        if not loading:
            with open(os.path.join(HERE, "cache", "llm.log"), "ab") as log:
                p = subprocess.Popen([LLM_EXE, "-m", LLM_MODEL, "--host", "127.0.0.1", "--port",
                    str(LLM_PORT), "-c", "4096", "--parallel", "1", "-t", str(max(2, (os.cpu_count() or 4) // 2))],
                    stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            _llm.update(pid=p.pid, loader=p)
            jwrite(LLM_PID, {"pid": p.pid})
    deadline = time.monotonic() + 480
    while time.monotonic() < deadline:
        if llm_up():
            return
        if p and p.poll() is not None:
            raise ValueError("The describe helper didn't start.")
        time.sleep(1)
    raise ValueError("The describe helper is taking too long to start. Try again in a minute.")


def llm_idle_stop():
    """Stops the helper after LLM_IDLE quiet seconds (also one left by an earlier copy of the studio)."""
    while True:
        time.sleep(60)
        try:
            pid = _llm["pid"] or (jread(LLM_PID, {}) or {}).get("pid")
            if pid and time.time() - _llm["last"] > LLM_IDLE and not _llm_lock.locked():
                r = subprocess.run(["tasklist", "/FI", f"PID eq {int(pid)}", "/FO", "CSV", "/NH"], capture_output=True, text=True)
                if "llama-server.exe" in r.stdout:
                    subprocess.run(["taskkill", "/PID", str(int(pid)), "/F"], capture_output=True)
                _llm["pid"] = None
                try:
                    os.remove(LLM_PID)
                except OSError:
                    pass
        except Exception:
            pass


def rewrite(d):
    kind = d.get("kind") if d.get("kind") in RULES else "character"
    text = one_line(d.get("text"), 2000)        # the helper can shorten text that's too long to draw
    queued = time.monotonic()
    with _llm_lock:
        entered = time.monotonic()
        _llm["last"] = time.time()
        ready = None
        failure = "ok"
        try:
            llm_start()
            ready = time.monotonic()
            body = json.dumps({"messages": [{"role": "system", "content": RULES[kind]}, {"role": "user", "content": text}],
                               "temperature": 0.4, "max_tokens": 260}).encode()
            req = urllib.request.Request(f"http://127.0.0.1:{LLM_PORT}/v1/chat/completions", data=body,
                                         headers={"Content-Type": "application/json"})
            # 180 s: on the Ryzen the helper runs on the processor, and a busy render (now at lower priority) slows it
            with urllib.request.urlopen(req, timeout=180) as r:
                choice = json.load(r)["choices"][0]
                out, cut = choice["message"]["content"], choice.get("finish_reason") == "length"
        except Exception as exc:
            if ready is None:
                failure = "startup-" + type(exc).__name__
                if isinstance(exc, ValueError):
                    raise
                raise ValueError("The describe helper could not start.") from exc
            failure = type(exc).__name__
            raise ValueError("The describe helper didn't answer. Try again.")
        finally:
            _llm["last"] = time.time()
            # Timings only. Never log the request or generated text.
            try:
                with open(os.path.join(CACHE, "describe-timing.jsonl"), "a", encoding="utf8") as log:
                    log.write(json.dumps(dict(at=int(time.time()), wait=round(entered-queued, 2),
                        startup=round((ready or time.monotonic())-entered, 2),
                        inference=round(time.monotonic()-ready, 2) if ready else 0,
                        result=failure)) + "\n")
            except OSError:
                pass
    out = re.sub(r"(?s)<think>.*?</think>", "", out)
    out = re.sub(r"\s+", " ", out).strip().strip('"').strip()
    if cut or len(out) > TEXT_MAX:              # never hand back half a word: keep whole sentences only
        whole = re.findall(r"[^.!?]*[.!?]", out[:TEXT_MAX])
        out = "".join(whole).strip() if whole else out[:TEXT_MAX].rsplit(" ", 1)[0].rstrip(",;:")
    if not out:
        raise ValueError("The describe helper came back empty. Try again.")
    return {"text": out}


# ---------- restart when the studio's own code changes (so updates need no admin run) ----------
# Every file it loads once and keeps: one that isn't here would be updated on the disk while the old one goes on working.
CODE = [os.path.join(HERE, "app.py"), *(os.path.join(PIPE, n) for n in ("studio_jobs.py", "rogqueue.py", "animate_script.py", "scene.py"))]


def watch_code(srv):
    stamp = lambda: [os.path.getmtime(p) if os.path.exists(p) else 0 for p in CODE]
    first = stamp()
    while True:
        time.sleep(10)
        if stamp() == first:
            continue
        time.sleep(5)  # let a copy finish
        while (RUNNER and RUNNER.busy()) or NATURAL.state == "preparing" or _llm_lock.locked():
            time.sleep(15)  # never cut a job short: wait until the studio is idle
        print("studio code changed: restarting", flush=True)
        try:
            subprocess.Popen([sys.executable] + sys.argv, cwd=HERE, close_fds=True,
                             creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        except OSError as e:
            print("restart failed:", e, flush=True)
            continue
        try:
            srv.socket.close()
        finally:
            os._exit(0)


def queue_summary():
    q = rog_queue()
    if not q:
        return {"available": False}
    s = q.summary()
    rows = lambda st: [{"id": r["id"], "label": r["label"], "age": q.nice_age(r["age_s"]), "age_s": r["age_s"], "est": q.nice_min(r["est_min"]),
                        "paused": r["paused"], "stopping": r.get("stopping", False), "error": r.get("error") or ""}
                       for r in s.get(st, [])]
    rog = s.get("rog") or {}
    out = {st: rows(st) for st in ("waiting", "running", "failed")}
    sj = studio_jobs()
    name = sj.home_names if sj else str
    for st in ("waiting", "running", "failed") if sj else ():
        for r, x in zip(s.get(st, []), out[st]):
            x.update(open=sj.page(r["names"]), show=sj.titled(r["names"], r["label"]), kind=r["kind"], usual_s=round((r["est_min"] or 0) * 60), gone_s=sj.gone_by(r["started"]) if st == "running" else 0,
                     part=sj.part((rog.get("note") or "") if st == "running" else ""), error=name(x["error"]))
    return {"available": True, "reachable": s["reachable"], "finished": rog_finished() if sj else [], "waiting": out["waiting"], "running": out["running"],
            "done": len(s.get("done", [])), "failed": out["failed"],
            "waiting_est": q.nice_min(s.get("waiting_min")), "stale": s.get("stale", False),
            "rog_seen": bool(rog.get("seen")), "rog_state": name(q.ROG_STATES.get(rog.get("state"), rog.get("state") or "")),
            "rog_note": name(rog.get("note") or ""), "rog_age": q.nice_age(rog.get("age_s")),
            "rog_ac": rog.get("on_ac"), "run_now": run_now_view(q, s.get("run_now"))}


def run_now_view(q, rn):
    """Run now, as the page shows it: None when off."""
    if not rn or rn.get("expired") or rn.get("left") == 0 or not hasattr(q, "run_now"):
        return None
    try:
        from datetime import datetime
        ends = datetime.fromisoformat(rn["until"]).astimezone().strftime("%-I:%M %p" if os.name != "nt" else "%#I:%M %p")
    except (KeyError, ValueError):
        ends = ""
    return {"left": rn.get("left"), "done": rn.get("done", 0), "ends": ends}


def run_now_action(d):
    """Start Run now (jobs: a number, or "all" for until the queue is empty) or end it."""
    q = rog_queue()
    if not q or not hasattr(q, "run_now"):
        raise ValueError("The ROG's queue isn't on this computer.")
    if d.get("end"):
        q.run_now_end()
        return {"ok": True}
    jobs = d.get("jobs")
    if jobs == "all":
        jobs = None
    elif not (isinstance(jobs, int) and not isinstance(jobs, bool)):
        raise ValueError("Pick how many jobs.")
    q.run_now(jobs, by="page")
    return {"ok": True}
_lock = threading.Lock()
_hear_lock = threading.Lock()   # the line check has its own turn: a long take never holds up the reader's next line


def tts_model():
    global _tts
    if _tts is None:
        from kokoro_onnx import Kokoro
        _tts = Kokoro(os.path.join(MODELS, "kokoro-v1.0.onnx"), os.path.join(MODELS, "voices-v1.0.bin"))
    return _tts


def stt_model():
    global _stt
    if _stt is None:
        from faster_whisper import WhisperModel
        _stt = WhisperModel("small.en", device="cpu", compute_type="int8", download_root=os.path.join(MODELS, "whisper"))
    return _stt


# ---------- script parsing ----------

NAME_COLON = re.compile(r"^\s*([A-Z][A-Za-z0-9 .'\-]{0,30}?)\s*(\([^)]*\))?\s*:\s*(.*)$")
# "Listen: I don't care" inside a speech is dialogue, not a new speaker, when the script names its speakers in capitals
# on their own line (see parse_script).
CUE = re.compile(r"^\s*([A-Z][A-Z0-9 .'\-]{1,30}?)\s*(\((?:V\.O\.|O\.S\.|O\.C\.|CONT'D|CONT’D|[^)]*)\))*\s*$")
HEADING = re.compile(r"^\s*(INT\.|EXT\.|INT/EXT|I/E|FADE|CUT TO|DISSOLVE|THE END|SCENE\b)", re.I)


AGE = re.compile(r"\b([A-Z][A-Z'\-]{1,20}(?: [A-Z][A-Z'\-]{1,20})?)\s*\((\d{1,2})\)")
NOT_DIRECTION = re.compile(r"^(V\.?O\.?|O\.?S\.?|O\.?C\.?|CONT['’]?D|MORE|\d{1,2})$", re.I)


def spoken(text):
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", text)
    return re.sub(r"\s+", " ", t).strip()


def directions(text):
    """'(not stopping)' and '[beat]' in a speech become the reader's acting note: 'not stopping, beat'."""
    found = [d.strip() for g in re.findall(r"\(([^)]*)\)|\[([^\]]*)\]", text) for d in g if d.strip()]
    return ", ".join(d for d in found if not NOT_DIRECTION.match(d))[:200]


# What a script says about itself before anyone speaks: kept with the script, never spoken.
FRONT_CAST = r"characters?|cast(?: list| of characters)?|roles"
FRONT_PLACE = r"setting|location|place"
FRONT_MORE = (r"runtime|run time|running time|length|duration|time|time period|genre|tone|format|logline|premise|synopsis|summary|"
              r"theme|pages|props|costumes?|notes?|authors?|written by|writer|credit|director|directed by|draft|draft date|date|"
              r"contact|copyright|source|version|episode|series|based on")
FRONT = re.compile(rf"^(title|{FRONT_CAST}|{FRONT_PLACE}|{FRONT_MORE})\s*:\s*(.*)$", re.I)
FRONT_ALONE = re.compile(rf"^({FRONT_CAST}|{FRONT_PLACE}|synopsis|logline)()$", re.I)
BYLINE = re.compile(r"^(?:written )?by\b", re.I)
CAST_ENTRY = re.compile(r"^([^\W\d_][\w .'\u2019\-]{0,39}?)\s*(\([^)]*\))?\s*(?:(?::|,|\s[-\u2013\u2014])\s*(.*))?$")


def script_rows(text):
    return [r.replace("**", "").strip() for r in text.replace("\r", "").split("\n")]     # ** is bold in pasted text


def script_front(text):
    """The title page: {"title", "setting", "cast": {NAME: description}, "header": its text, "rows": how many lines it takes}.
    "Runtime: 3 minutes" or a list of characters isn't somebody talking. A label that speaks more than once is a character."""
    rows = script_rows(text)
    said = [m.group(1).strip().upper() for r in rows for m in [NAME_COLON.match(r) or CUE.match(r)] if m]
    out, block, gap, end, first = {"title": "", "setting": "", "cast": {}}, None, False, 0, None
    for i, line in enumerate(rows):
        if not line:
            gap = True
            continue
        m = FRONT.match(line) or FRONT_ALONE.match(line)
        if m and said.count(m.group(1).upper()) < 2:
            label, rest, block = m.group(1).lower(), m.group(2).strip(), "more"
            if label == "title":
                out["title"] = rest
            elif re.fullmatch(FRONT_PLACE, label):
                out["setting"], block = rest, "setting"
            elif re.fullmatch(FRONT_CAST, label):
                block = None if rest else "cast"
                out["cast"].update({n.strip().upper(): "" for n in rest.split(",") if n.strip()})
            empty, gap, end = not rest, False, i + 1
            continue
        if HEADING.match(line):
            break
        if block == "cast":
            bare = re.sub(r"^(?:[*\u2022\u00b7\-\u2013]|\d+[.)])\s*", "", line)
            e = CAST_ENTRY.match(bare)
            name = e.group(1).strip().upper() if e and len(e.group(1).split()) <= 4 else ""
            listed = bare != line or not gap or not out["cast"] or bool(e and re.search(r"\d", e.group(2) or ""))
            if listed and name not in out["cast"]:
                if name:
                    out["cast"][name] = " ".join(x for x in (e.group(2), e.group(3)) if x)
                gap, end = False, i + 1
                continue
            block = None
        speech = NAME_COLON.match(line) or (CUE.match(line) and line == line.upper())
        if block and not speech and not line.startswith("(") and (empty or not gap):
            if block == "setting":
                out["setting"] = f"{out['setting']} {line}".strip()
            empty, gap, end = False, False, i + 1
            continue
        block = None
        if first is None and not NAME_COLON.match(line):              # "The Umbrella Desk" above "Runtime:" or "by Jo"
            first = line
            after = next((r for r in rows[i + 1:] if r), "")
            if not speech or FRONT.match(after) or BYLINE.match(after):
                if BYLINE.match(after):
                    end = i + 1
                continue
        elif BYLINE.match(line) and end:
            end = i + 1
            continue
        if speech:
            break
    if end and not out["title"] and first and len(first) <= 60 and first[-1] not in ".!?)":
        out["title"] = first
    return out | {"rows": end, "header": "\n".join(rows[:end]).strip()}


def parse_script(text):
    lines, cur, on_cue = [], None, False      # on_cue: this speech began with a name on its own line
    does = []                                 # what happens before the next speech
    front = script_front(text)
    rows = [""] * front["rows"] + script_rows(text)[front["rows"]:]
    cues = {c.group(1).strip() for r in rows if r.strip() == r.strip().upper() for c in [CUE.match(r)] if c}

    def push():
        if cur and spoken(cur["text"]):
            cur["spoken"] = spoken(cur["text"])
            cur["direction"] = directions(cur["text"])
            if cur["before"]:
                cur["action"] = cur["before"]
            del cur["before"]
            lines.append(cur)

    ages = {}
    for name, age in AGE.findall(front["header"]):
        ages.setdefault(name.strip(), int(age))
    for line in rows:
        for name, age in AGE.findall(line):  # "MAYA (14) catches up with JONAH (17)"
            ages.setdefault(name.strip(), int(age))
        if not line:
            push(); cur = None; continue
        if HEADING.match(line) or re.match(r"^(?:Title|Author|Authors|Credit|Draft date|Contact|Copyright|Source|Notes):", line, re.I):
            push(); cur = None; continue
        if line.startswith(("#", "=", "!", ">")):
            push(); cur = None
            if line.startswith("!") and line[1:].strip():
                does.append(line[1:].strip())
            continue
        if line.startswith("@") and CUE.fullmatch(line[1:].upper()):
            line = line[1:].upper()
        if line.startswith(".") and not line.startswith("..") and line[1:].isupper():
            push(); cur = None; continue
        m = NAME_COLON.match(line)
        if m and cur is not None and on_cue and m.group(1) != m.group(1).upper() and m.group(1).strip().upper() not in cues:
            m = None                          # "Listen: I don't care." belongs to whoever is speaking
        if m and len(m.group(1).split()) <= 4:
            push()
            on_cue = False
            cur = {"who": m.group(1).strip().upper(), "text": ((m.group(2) or "") + " " + m.group(3)).strip(), "before": " ".join(does)}
            does = []
            continue
        c = CUE.match(line)
        if c and line == line.upper() and any(ch.isalpha() for ch in line) and len(c.group(1).split()) <= 4:
            push()
            on_cue = True
            cur = {"who": c.group(1).strip().upper(), "text": "", "before": " ".join(does)}
            does = []
            continue
        if cur is not None:
            cur["text"] = (cur["text"] + " " + line).strip()
        elif line != line.upper():            # outside a speech: what happens. "CUT TO:" isn't
            does.append(re.sub(r"^\((.*)\)$", r"\1", line).strip())
    push()
    chars = []
    for l in lines:
        if l["who"] not in chars:
            chars.append(l["who"])
    return {"lines": lines, "characters": chars, "ages": {c: ages[c] for c in chars if c in ages}, "action": " ".join(does)}


# ---------- reader voice ----------

def synth(text, voice, speed):
    key = hashlib.sha1(f"{voice}|{speed}|{text}".encode()).hexdigest()[:20]
    path = os.path.join(CACHE, key + ".wav")
    if not os.path.exists(path):
        with _lock:
            audio, sr = tts_model().create(text, voice=voice, speed=float(speed), lang="en-gb" if voice.startswith("b") else "en-us")
        sf.write(path, audio, sr)
    with open(path, "rb") as fh:
        return fh.read()


# ---------- natural reader voices (Qwen3-TTS CustomVoice, rendered in the background) ----------
# The natural voices take a few seconds of graphics-card time per line, so a scene is prepared when it is
# loaded (voice_worker.py, in the Qwen3 environment) and kept in cache\natural. Until a line is ready the
# reader uses the matching quick Kokoro voice, so rehearsal never waits.

TTS_DIR = os.environ.get("VP_TTS_DIR") or os.path.normpath(os.path.join(HERE, "..", "tts"))
NAT_PY = os.path.join(TTS_DIR, "venv", "Scripts", "python.exe")
NAT_MODEL = os.path.join(TTS_DIR, "models", "Qwen3-TTS-12Hz-1.7B-CustomVoice")
NAT_CACHE = os.path.join(CACHE, "natural")
NAT_VOICES = [  # (speaker, label, quick Kokoro stand-in while the line is prepared)
    ("aiden", "Aiden (US, male)", "am_michael"), ("ryan", "Ryan (male, lively)", "am_adam"),
    ("serena", "Serena (female, warm)", "af_heart"), ("vivian", "Vivian (female, bright)", "af_bella"),
    ("sohee", "Sohee (female, expressive)", "af_sarah"), ("uncle_fu", "Fu (older male, low)", "am_eric"),
]
NAT_STANDIN = {s: k for s, _, k in NAT_VOICES}


def natural_available():
    return all(os.path.exists(p) for p in (NAT_PY, os.path.join(NAT_MODEL, "config.json"), os.path.join(HERE, "voice_worker.py")))


def nat_line(text, voice, direction="", age=None):
    """The cache file and worker request for one reader line in a natural voice."""
    speaker = voice[2:]
    if speaker not in NAT_STANDIN:
        raise ValueError("unknown voice")
    text = text.strip()[:600]
    who = f"A {int(age)}-year-old character" if isinstance(age, (int, float)) and 5 <= age <= 99 else "An actor"
    instruct = who + " talking naturally to a scene partner, like a real conversation, not narrating"
    if direction:
        instruct += "; delivery: " + re.sub(r"[\r\n]+", " ", str(direction))[:200]
    key = hashlib.sha1(f"q|{speaker}|{instruct}|{text}".encode()).hexdigest()[:20]
    return {"key": key, "text": text, "speaker": speaker, "instruct": instruct, "out": os.path.join(NAT_CACHE, key + ".wav")}


# Directed voices: a second, optional set (VoxCPM2, directed_worker.py). Made-up people from reader_voices.json who
# also hear the line before theirs. Without VoxCPM2 on this computer they aren't offered and nothing else changes.
VOX_DIR = os.environ.get("VP_VOX_DIR") or os.path.normpath(os.path.join(HERE, "..", "vox"))
VOX_PY = os.path.join(VOX_DIR, "venv", "Scripts", "python.exe")
VOX_MODEL = os.path.join(VOX_DIR, "model", "VoxCPM2")


def load_directed():
    try:
        with open(os.path.join(HERE, "reader_voices.json"), encoding="utf-8") as fh:
            return {v["id"]: v for v in json.load(fh)}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


VOX_VOICES = load_directed()


def directed_available():
    return bool(VOX_VOICES) and all(os.path.exists(p) for p in (VOX_PY, os.path.join(VOX_MODEL, "model.safetensors"), os.path.join(HERE, "directed_worker.py")))


def directed_line(text, voice, direction="", cue=""):
    v = VOX_VOICES.get(voice[2:])
    if not v:
        raise ValueError("unknown voice")
    one = lambda t, n: re.sub(r"\s+", " ", str(t or "")).strip()[:n]
    text, direction, cue = text.strip()[:600], one(direction, 200), one(cue, 120)
    made = hashlib.sha1(f"{v['design']}|{v['sample']}".encode()).hexdigest()[:8]     # a changed description is a new voice
    shipped = os.path.join(HERE, "reader_samples", f"{v['id']}-{made}.wav")          # the same voice on every computer
    ref = shipped if os.path.exists(shipped) and os.path.exists(shipped + ".json") else os.path.join(NAT_CACHE, "readers", f"{v['id']}-{made}.wav")
    key = hashlib.sha1(f"x5|{v['id']}|{made}|{json.dumps(v.get('moods', {}), sort_keys=True)}|{ref == shipped}|{direction}|{cue}|{text}".encode()).hexdigest()[:20]
    return {"key": key, "engine": "x", "text": text, "direction": direction, "cue": cue, "out": os.path.join(NAT_CACHE, key + ".wav"),
            "voice": {k: v[k] for k in ("id", "design", "sample", "pitch")} | {"moods": v.get("moods", {}), "ref": ref}}


def prepared_line(d):
    """The request for a line in a prepared voice, or None for the quick ones and for voices this computer doesn't have."""
    voice = str(d.get("voice", ""))
    if voice.startswith("q:"):
        return nat_line(d["text"], voice, d.get("direction", ""), d.get("age"))
    if voice.startswith("x:") and voice[2:] in VOX_VOICES:
        return directed_line(d["text"], voice, d.get("direction", ""), d.get("cue", ""))
    return None


def engine_ready(it):
    return directed_available() if it.get("engine") == "x" else natural_available()


def available_memory_mb():
    if os.name != 'nt':
        return None
    import ctypes
    # MEMORYSTATUSEX uses two DWORDs and seven DWORDLONG fields.
    info = ctypes.create_string_buffer(64)
    ctypes.c_uint32.from_buffer(info).value = 64
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(info):
        # Available physical memory and process-visible commit headroom.
        return tuple(ctypes.c_uint64.from_buffer(info, offset).value // 2**20 for offset in (16, 32))
    return None


def voice_load_wait():
    if _llm_lock.locked():
        return "finishing a description"
    memory = available_memory_mb()
    if memory is not None and (memory[0] < 3072 or memory[1] < 1024):
        return "waiting for memory to load natural voices"
    return ""


class Natural:
    MAX_LINES = 8  # one voice inference batch before checking for a queued render
    RETRY_BUSY = 5

    def __init__(self):
        self.lock = threading.Lock()
        self.pending, self.failed = {}, set()
        self.thread = None
        self.state, self.note = "idle", ""

    def want(self, items):
        with self.lock:
            asked = {it["key"]: it for it in items if not os.path.exists(it["out"]) and it["key"] not in self.failed}
            waiting = asked | {k: it for k, it in self.pending.items() if k not in asked}      # the newest choice goes first
            self.pending = dict(list(waiting.items())[:500])
            if self.pending and not (self.thread and self.thread.is_alive()):
                self.thread = threading.Thread(target=self.run, daemon=True)
                self.thread.start()

    def status(self, items):
        keys = {it["key"]: it for it in items}
        ready = sum(os.path.exists(it["out"]) for it in keys.values())
        failed = sum(k in self.failed for k in keys)
        return {"total": len(keys), "ready": ready, "failed": failed, "state": self.state, "note": self.note}

    def log(self, msg):
        with open(os.path.join(NAT_CACHE, "voice-worker.log"), "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")

    def run(self):
        while True:
            with self.lock:
                batch = list(self.pending.values())
                if not batch:
                    self.state, self.note = "idle", ""
                    self.thread = None
                    return
                engine = batch[0].get("engine", "q")          # one kind of voice at a time: both don't fit on the card
                batch = [it for it in batch if it.get("engine", "q") == engine][:self.MAX_LINES]
            self.use(engine)
            # Only defer a new model load. A warm worker already owns its memory.
            proc = getattr(self, "proc", None)
            if proc is None or proc.poll() is not None:
                reason = voice_load_wait()
                if reason:
                    self.state, self.note = "waiting", reason
                    time.sleep(self.RETRY_BUSY)
                    continue
            self.state, self.note = "preparing", ""
            self.n = getattr(self, "n", 0) + 1
            job = os.path.join(NAT_CACHE, f"job-{self.n % 4}.json")
            with open(job, "w", encoding="utf-8") as fh:
                json.dump({"model": VOX_MODEL if engine == "x" else NAT_MODEL, "items": batch}, fh)
            self.log(f"start {len(batch)} lines")
            rc, out = self.send_job(job)
            if rc == 3:  # graphics card busy with a render: quick voices meanwhile, try again shortly
                self.state, self.note = "waiting", "the graphics card is busy with a render"
                time.sleep(self.RETRY_BUSY)
                continue
            if rc != 0:
                self.log(f"exit {rc}: " + " | ".join(out[-5:]))
                with self.lock:  # don't retry forever: these lines stay on the quick voice
                    for it in batch:
                        if self.pending.pop(it["key"], None):
                            self.failed.add(it["key"])

    def use(self, engine):
        """Let a loaded worker of the other kind go first; closing its input makes it finish and free the card."""
        p = getattr(self, "proc", None)
        if engine != getattr(self, "engine", "q") and p and p.poll() is None:
            try:
                p.stdin.close()
                p.wait(20)
            except (OSError, subprocess.TimeoutExpired):
                p.kill()
                p.wait()
        self.engine = engine

    def send_job(self, job):
        """Hand a job to the voice worker, reusing it while it's still loaded (it stays ~2.5 min after a job)."""
        p = getattr(self, "proc", None)
        try:
            if p and p.poll() is None:
                p.stdin.write(job + "\n")
                p.stdin.flush()
            else:
                env = dict(os.environ, HF_HUB_OFFLINE="1", PYTHONIOENCODING="utf-8")
                py, worker = (VOX_PY, "directed_worker.py") if getattr(self, "engine", "q") == "x" else (NAT_PY, "voice_worker.py")
                p = self.proc = subprocess.Popen([py, os.path.join(HERE, worker), job],
                                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                                 text=True, encoding="utf-8", errors="replace", env=env,
                                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as e:
            if p and e.errno in (22, 32):
                self.proc = None
                return 3, []
            return 1, [f"error {e}"]
        out = []
        for ln in p.stdout:
            ln = ln.strip()
            parts = ln.split(" ", 2)
            if parts[0] in ("done", "fail") and len(parts) > 1:
                with self.lock:
                    self.pending.pop(parts[1], None)
                    if parts[0] == "fail":
                        self.failed.add(parts[1])
            if parts[0] in ("loaded", "fail", "busy", "error", "batch"):
                self.log(ln)
            out.append(ln)
            if parts[0] == "jobdone":
                return (int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 1), out
        return p.wait() or 3, out  # idle shutdown can race a new request


NATURAL = Natural()


def reader_voices():
    quick = [{"id": v, "name": n, "natural": False} for v, n in VOICES]
    natural = [{"id": "q:" + s, "name": n, "natural": True} for s, n, _ in NAT_VOICES] if natural_available() else []
    directed = [{"id": "x:" + v["id"], "name": v["label"], "natural": True, "directed": True} for v in VOX_VOICES.values()] if directed_available() else []
    return directed + natural + quick


def reader_audio(d):
    """Audio for one reader line and whether it is the natural voice (False = quick stand-in for now)."""
    voice, speed = d["voice"], d.get("speed", 1.0)
    if voice.startswith(("q:", "x:")):
        it = prepared_line(d)
        if it and os.path.exists(it["out"]):
            with open(it["out"], "rb") as fh:
                return fh.read(), True
        if it and engine_ready(it):
            NATURAL.want([it])
        standin = NAT_STANDIN[voice[2:]] if voice[0] == "q" else VOX_VOICES.get(voice[2:], {}).get("quick", "am_michael")
        return synth(d["text"], standin, speed), False
    return synth(d["text"], voice, speed), True


def prepare(lines):
    items = [it for it in (prepared_line(d) for d in lines[:400] if d.get("text", "").strip()) if it]
    ready = [it for it in items if engine_ready(it)]
    if ready:
        NATURAL.want(ready)
    return NATURAL.status(ready or items) | {"available": bool(ready) if items else natural_available()}


# ---------- line check ----------

def norm_words(text):
    t = text.lower().replace("’", "'").replace("—", " ").replace("-", " ")
    return [w.strip("'") for w in re.findall(r"[a-z0-9']+", t) if w.strip("'")]


def decode(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def hear(path):
    """Her words with timings: (word, start, end) tuples, and the same as segments in actor.py's transcript format."""
    audio = decode(path)
    with _hear_lock:
        # No script prompt: it biases Whisper toward the written words (hiding real slips) and made it skip audio.
        segs, _ = stt_model().transcribe(audio, word_timestamps=True, vad_filter=True, language="en")
        segs = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip(),
                 "words": [{"start": round(w.start, 2), "end": round(w.end, 2), "word": w.word.strip()} for w in (s.words or [])]}
                for s in segs]
    return [(w["word"], w["start"], w["end"]) for s in segs for w in s["words"]], segs


def match_words(script, heard, hers):
    """Which script word each heard word is, as difflib opcodes. In order, as many words as possible; a word that could be hers or the
    reader's is hers. (Longest run first, as difflib does it, gave her "spoon" to the reader's line when only she was recorded.)"""
    n, m = len(script), len(heard)
    if n * m > 60_000_000:      # a whole play against an hour of talking would need gigabytes
        return difflib.SequenceMatcher(None, script, heard, autojunk=False).get_opcodes()
    names = {w: i for i, w in enumerate(dict.fromkeys(script + heard))}
    h = np.array([names[w] for w in heard], np.int32)
    best, pair = np.zeros((n + 1, m + 1), np.int32), np.full((n + 1, m + 1), -1, np.int32)
    for i, w in enumerate(script):
        run = np.maximum(best[i, :-1], pair[i, :-1] + 1)               # one more for the word right after the last one
        pair[i + 1, 1:] = np.where(h == names[w], run + (8 if hers[i] else 5), -1)
        best[i + 1] = np.maximum.accumulate(np.maximum(best[i], pair[i + 1]))
    blocks, i, j, joined = [], n, m, False
    while i and j:
        if joined or pair[i, j] == best[i, j]:
            joined = pair[i - 1, j - 1] >= 0 and pair[i - 1, j - 1] + 1 >= best[i - 1, j - 1]
            i, j = i - 1, j - 1
            if blocks and blocks[-1][:2] == [i + 1, j + 1]:
                blocks[-1] = [i, j, blocks[-1][2] + 1]
            else:
                blocks.append([i, j, 1])
        elif best[i, j] == best[i - 1, j]:
            i -= 1
        else:
            j -= 1
    ops, a, b = [], 0, 0
    for i, j, k in [*reversed(blocks), [n, m, 0]]:
        if a < i or b < j:
            ops.append(("replace" if a < i and b < j else "delete" if a < i else "insert", a, i, b, j))
        if k:
            ops.append(("equal", i, i + k, j, j + k))
        a, b = i + k, j + k
    return ops


def check_take(path, lines, me, heard=None):
    if heard is None:
        heard = hear(path)[0]
    htoks, htimes = [], []
    for word, st, en in heard:
        for t in norm_words(word):
            htoks.append(t); htimes.append((st, en))
    stoks, owner = [], []  # every script word, and which line it belongs to
    for i, l in enumerate(lines):
        for t in norm_words(l["spoken"]):
            stoks.append(t); owner.append(i)
    status = ["missed"] * len(stoks)
    said = [None] * len(stoks)
    added = {}
    time_of = [None] * len(stoks)
    for op, a0, a1, b0, b1 in match_words(stoks, htoks, [lines[i]["who"] == me for i in owner]):
        if op == "equal":
            for k in range(a1 - a0):
                status[a0 + k] = "ok"; time_of[a0 + k] = htimes[b0 + k]
        elif op == "replace":
            for k in range(a1 - a0):
                status[a0 + k] = "changed"
                said[a0 + k] = " ".join(htoks[b0:b1]) if k == 0 else None
        elif op == "insert":
            at = owner[a0 - 1] if a0 > 0 else 0
            added.setdefault(at, []).extend(htoks[b0:b1])
    out, prev_end = [], None
    mine_total = mine_ok = 0
    gaps = []
    for i, l in enumerate(lines):
        idx = [k for k, o in enumerate(owner) if o == i]
        words = [{"w": stoks[k], "s": status[k], "said": said[k]} for k in idx]
        times = [time_of[k] for k in idx if time_of[k]]
        start, end = (times[0][0], times[-1][1]) if times else (None, None)
        row = {"who": l["who"], "mine": l["who"] == me, "words": words, "added": added.get(i, []), "start": start}
        if row["mine"]:
            row["spoken"] = l["spoken"][:1500]
            n_ok = sum(1 for w in words if w["s"] == "ok")
            mine_total += len(words); mine_ok += n_ok
            row["accuracy"] = round(n_ok / max(len(words), 1), 3)
            if start is not None and prev_end is not None and i > 0 and not lines[i - 1]["who"] == me:
                row["pickup"] = round(start - prev_end, 2)
                gaps.append(row["pickup"])
        prev_end = end  # pick-up is measured only against the line directly before
        out.append(row)
    mine_rows = [r for r in out if r["mine"]]
    return {
        "lines": out,
        "accuracy": round(mine_ok / max(mine_total, 1), 3),
        "perfect": sum(1 for r in mine_rows if r["accuracy"] == 1 and not r["added"]),
        "her_lines": len(mine_rows),
        "pickup_avg": round(sum(gaps) / len(gaps), 2) if gaps else None,
        "heard_reader": any(not r["mine"] and any(w["s"] == "ok" for w in r["words"]) for r in out),
        "transcript": " ".join(w for w, _, _ in heard).strip(),
    }


# ---------- web server ----------

# ---------- access: PIN for other devices on the home network ----------

FAILS = {}  # ip -> [count, locked_until]
_pin_lock = threading.Lock()
COOKIE_DAYS = 90


def sign(exp):
    return hmac.new(bytes.fromhex(CFG["cookie_secret"]), str(exp).encode(), hashlib.sha256).hexdigest()


def pin_ok(pin):
    h = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(CFG["pin_salt"]), 200_000).hex()
    return hmac.compare_digest(h, CFG["pin_hash"])


PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Self-Tape Studio</title><style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#1b1820;color:#f3eee6;font:16px/1.5 "Segoe UI",system-ui,sans-serif}}
.c{{max-width:560px;padding:28px}}h1{{font:700 26px/1.15 Georgia,serif}}input,button{{font:inherit;font-size:18px;min-height:48px;border-radius:10px;padding:8px 14px}}
input{{width:12em;background:#24202b;color:#f3eee6;border:1px solid #3a3443;letter-spacing:.2em}}button,a.b{{background:#ffd58a;color:#1b1820;border:0;font-weight:700;cursor:pointer;text-decoration:none;display:inline-block;padding:12px 16px;border-radius:10px}}
.m{{color:#a59eb0}}.e{{color:#ff7b7b}}li{{margin:6px 0}}code{{background:#24202b;padding:1px 5px;border-radius:4px}}</style></head><body><div class="c">{body}</div></body></html>"""

DEVICE_HELP = """<h1>Set up this device</h1>
<p>So the microphone works and the browser stops warning you, this device needs to trust the studio's home certificate. You only do this once per device.</p>
<p><a class="b" href="/selftape-home-ca.cer">Download the certificate</a></p>
<ul>
<li><b>Windows:</b> open the downloaded file, choose <i>Install Certificate</i>, <i>Current User</i>, <i>Place all certificates in the following store</i>, <i>Trusted Root Certification Authorities</i>. Restart the browser.</li>
<li><b>Android:</b> Settings, Security, Encryption &amp; credentials, Install a certificate, <i>CA certificate</i>, pick the downloaded file.</li>
<li><b>iPhone / iPad:</b> open the file in Safari, then Settings, General, VPN &amp; Device Management, install the profile. Then Settings, General, About, Certificate Trust Settings, switch it on.</li>
<li><b>Mac:</b> open the file in Keychain Access, double-click it, set <i>When using this certificate</i> to <i>Always Trust</i>.</li>
</ul>
<p class="m">This certificate only works for this studio's own computer and home-network addresses; it cannot be used for any other website.</p>
<p><a class="b" href="/">Back to the studio</a></p>"""


class BadRequest(ValueError):
    """The request itself can't be used (cut off, or not what the page sends). Answered with 400, never 500."""


class StudioServer(ThreadingHTTPServer):
    # Every picture and request is its own connection. The standard 5 waiting places filled up when a few devices opened
    # a page together, and Windows then refused the rest.
    request_queue_size = 128

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError, ssl.SSLError)):   # a device that left is normal
            super().handle_error(request, client_address)


UPLOAD_WAIT = 45          # seconds an upload may go completely quiet before the Studio stops waiting for it
ICON = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="7" fill="#1b1820"/>'
        b'<path fill="#ffd58a" d="m16 5 3.2 7.2 7.8.8-5.9 5.2 1.7 7.7L16 22l-6.8 3.9 1.7-7.7L5 13l7.800-.8z"/></svg>')
PAGES = {"/": ("index.html",), "/index.html": ("index.html",), "/edit": ("editor.html",), "/projects": ("projects.html",),
         "/academy": ("academy.html",), "/project-bar.js": ("project-bar.js", "text/javascript"), "/studio.css": ("studio.css", "text/css"),
         **{f"/fonts/{f}.woff2": (f"fonts/{f}.woff2", "font/woff2") for f in ("zilla", "work", "mono", "hand")}}
_packed = {}              # file -> (its time and size, its tag, its compressed bytes)


def packed(path):
    """A page file with its tag and a compressed copy, made once per version of the file."""
    st = os.stat(path)
    key, hit = (st.st_mtime_ns, st.st_size), _packed.get(path)
    if hit and hit[0] == key:
        return hit
    with open(path, "rb") as fh:
        body = fh.read()
    _packed[path] = hit = (key, '"' + hashlib.sha256(body).hexdigest()[:24] + '"', gzip.compress(body, 6), body)
    return hit


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_page(self, name, ctype="text/html", cache="no-cache", folder=None):
        """A page, script or style: compressed, and not sent again while the device's copy is still the current one."""
        _, tag, small, body = packed(os.path.join(folder or HERE, name))
        same = self.headers.get("If-None-Match", "").removeprefix("W/") == tag
        zipped = "gzip" in self.headers.get("Accept-Encoding", "")
        self.send_response(304 if same else 200)
        self.send_header("ETag", tag)
        self.send_header("Cache-Control", cache)           # no-cache: the device asks each time, so an update shows at once
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        out = b"" if same else small if zipped else body
        if not same:
            self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text/") else ""))
            if zipped:
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def refuse(self, code, message):
        """Say no to an upload that hasn't been read. Closing at once makes Windows reset the connection, and the page
        then shows a network failure instead of the reason, so the rest is read and thrown away for a moment."""
        out = self.send(code, {"error": message})
        try:
            self.wfile.flush()
            self.connection.settimeout(2)
            end = time.time() + 15
            while time.time() < end and self.rfile.read1(1 << 20):
                pass
        except (OSError, ValueError):
            pass
        return out

    def send(self, code, body, ctype="application/json", headers=()):
        if code >= 400 and isinstance(body, dict) and isinstance(body.get("error"), str) and studio_jobs():
            body = body | {"error": studio_jobs().home_names(body["error"])}
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def send_media(self, rel, download=False):
        full = media_path(rel)
        if not full:
            return self.send(404, {"error": "not found"})
        self.send_file(full, MEDIA_TYPES[os.path.splitext(full)[1].lower()], download)

    def send_file(self, full, ctype, download=False):
        size = os.path.getsize(full)
        start, end = 0, size - 1
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range", ""))
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
        part = m is not None and (m.group(1) or m.group(2))
        self.send_response(206 if part else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if part:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{os.path.basename(full)}"')
        self.send_header("Cache-Control", "private, max-age=60")
        self.send_header("X-Content-Type-Options", "nosniff")
        if ctype.startswith("text/html"):
            self.send_header("Content-Security-Policy", "sandbox; default-src 'self' data:; img-src 'self' data:; style-src 'unsafe-inline' 'self'")
        self.end_headers()
        with open(full, "rb") as fh:
            fh.seek(start)
            left = end - start + 1
            try:
                while left > 0:
                    chunk = fh.read(min(left, 1 << 20))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (ConnectionError, OSError):
                pass  # the phone stopped watching

    def page(self, body, code=200, headers=()):
        self.send(code, PAGE.format(body=body), "text/html; charset=utf-8", headers)

    def size(self):
        try:
            return max(0, int(self.headers.get("Content-Length", 0)))
        except ValueError:
            return 0

    def body(self, limit=50 * 1024 ** 2):
        n = self.size()
        if n > limit:
            raise ValueError("request too large")
        try:
            data = self.rfile.read(n)
        except OSError:
            data = b""
        if len(data) < n:
            raise BadRequest("That didn't finish sending. Check your Wi-Fi and try again.")
        return data

    def data(self, raw=None):
        """The JSON object a page sent."""
        try:
            d = json.loads((self.body() if raw is None else raw) or b"{}")
        except BadRequest:
            raise
        except ValueError:
            d = None
        if not isinstance(d, dict):
            raise BadRequest("The Studio didn't understand that. Reload the page and try again.")
        return d

    def whole(self, limit=50 * 1024 ** 2):
        """An uploaded picture or recording, received in full before anything is locked, changed or replaced."""
        left = self.size()
        if left > limit:
            raise BadRequest(f"That file is too big (up to {limit // 1024 ** 2} MB).")
        out = tempfile.SpooledTemporaryFile(8 * 1024 ** 2)
        while left:
            try:
                chunk = self.rfile.read(min(left, 1 << 20))
            except OSError:
                chunk = b""
            if not chunk:
                out.close()
                raise BadRequest("That didn't finish sending, so nothing was changed. Check your Wi-Fi and try again.")
            out.write(chunk)
            left -= len(chunk)
        out.seek(0)
        return out

    def local(self):
        return ipaddress.ip_address(self.client_address[0]).is_loopback

    def elsewhere(self):
        """Asked for by a page of another website. On the Studio's own computer there is no PIN to stop that."""
        site = self.headers.get("Sec-Fetch-Site")
        if site:
            return site not in ("same-origin", "none")
        origin = self.headers.get("Origin", "null")               # an older browser; ours say null while a page closes
        own = lambda host: re.sub(r":(80|443)$", "", host.lower())
        return origin != "null" and own(origin.partition("://")[2]) != own(self.headers.get("Host", ""))

    def authed(self):
        if not PIN_ON or self.local():
            return True
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "st" and "." in v:
                exp, sig = v.split(".", 1)
                if exp.isdigit() and int(exp) > time.time() and hmac.compare_digest(sig, sign(exp)):
                    return True
        return False

    def public(self):
        """Pages anyone on the home network may open: login and device setup."""
        p = self.path.split("?")[0]
        if p == "/favicon.ico":
            return self.send(200, ICON, "image/svg+xml") or True
        if p == "/login":
            return self.page('<h1>Self-Tape Studio</h1><form method="post" action="/login"><p>Enter the studio PIN</p>'
                             '<p><input name="pin" type="password" inputmode="numeric" autocomplete="current-password" autofocus> <button>Open</button></p></form>'
                             '<p class="m">New device? <a href="/device" style="color:#ffd58a">Set up this device</a> first.</p>') or True
        if p == "/device":
            return self.page(DEVICE_HELP) or True
        if p in ("/selftape-home-ca.cer", "/selftape-home-ca.crt"):
            path = os.path.join(CERTS, p.lstrip("/"))
            if os.path.exists(path):
                with open(path, "rb") as fh:
                    self.send(200, fh.read(), "application/x-x509-ca-cert", [("Content-Disposition", f'attachment; filename="{p.lstrip("/")}"')])
                return True
        return False

    def deny(self):
        if self.path.startswith("/api/") or self.path.startswith("/takes/"):
            message = "Enter the studio PIN first (reload the page)."
            return self.refuse(401, message) if self.command == "POST" else self.send(401, {"error": message})
        self.send(303, b"", "text/plain", [("Location", "/login")])

    def do_GET(self):
        if self.public():
            return
        if not self.authed():
            return self.deny()
        page = PAGES.get(self.path.split("?")[0])
        if page:
            return self.send_page(*page)
        if self.path.startswith("/vlo/"):
            import vlo_preview
            return vlo_preview.handle(self, HERE)
        if self.path == "/api/editor":
            return editor_mod().handle(sys.modules[__name__], self)
        if self.path == "/api/academy":
            import academy
            return academy.handle(self)
        if self.path == "/api/productions" or self.path.startswith("/api/productions/"):
            import productions
            return productions.handle(sys.modules[__name__], self)
        if self.path == "/api/voices":
            return self.send(200, reader_voices())
        if self.path == "/api/queue":
            return self.send(200, queue_summary())
        if self.path == "/api/jobs":
            return self.send(200, jobs_summary())
        if self.path == "/api/scenes":
            return self.send(200, scenes_list())
        if self.path.startswith("/api/scenes/"):
            try:
                sc = scene_read(self.path[len("/api/scenes/"):].split("?")[0])
            except ValueError:
                sc = None
            return self.send(200, sc) if sc else self.send(404, {"error": "That scene isn't here any more."})
        if self.path.startswith("/media/"):
            rel, _, q = self.path[len("/media/"):].partition("?")
            return self.send_media(rel, download="dl=1" in q.split("&"))
        if self.path == "/api/takes":
            return self.send(200, takes_list())
        if self.path.startswith("/api/takes/"):
            try:
                return self.send(200, take_info(take_path(self.path[len("/api/takes/"):].split("?")[0]), full=True) | {"sort": None})
            except ValueError as e:
                return self.send(404, {"error": str(e)})
        if self.path == "/api/settings":
            return self.send(200, settings())
        if self.path == "/api/make":
            return self.send(200, make_list() if ascript() else [])
        if self.path == "/api/library":
            return self.send(200, library())
        if self.path.startswith("/api/make/"):
            try:
                with MAKE_LOCK:
                    snapshot = make_info(self.path[len("/api/make/"):].split("?")[0])
                return self.send(200, snapshot)
            except ValueError as e:
                return self.send(404, {"error": str(e)})
        if self.path == "/api/backgrounds":
            return self.send(200, backgrounds())
        if self.path.startswith("/takes/"):
            p = os.path.join(TAKES, os.path.basename(self.path))
            if os.path.isfile(p):
                return self.send_file(p, "audio/webm" if p.endswith(".webm") else MEDIA_TYPES.get(os.path.splitext(p)[1].lower(), "application/octet-stream"))
        self.send(404, {"error": "not found"})

    def login(self):
        ip = self.client_address[0]
        pin = parse_qs(self.body(1024).decode(errors="ignore")).get("pin", [""])[0].strip()
        with _pin_lock:                           # a try counts before the PIN is looked at, so many at once are still five
            count, until = FAILS.get(ip, [0, 0])
            if until <= time.time():
                count, until = count + 1, 0
                FAILS[ip] = [0, time.time() + 600] if count >= 5 else [count, 0]
        if until:
            return self.page(f'<h1>Too many tries</h1><p>Wait {int((until - time.time()) // 60) + 1} minutes, then <a href="/login" style="color:#ffd58a">try again</a>.</p>', 429)
        if PIN_ON and pin_ok(pin):
            FAILS.pop(ip, None)
            exp = int(time.time()) + COOKIE_DAYS * 86400
            cookie = f"st={exp}.{sign(exp)}; Max-Age={COOKIE_DAYS * 86400}; Path=/; HttpOnly; SameSite=Strict" + ("; Secure" if TLS else "")
            return self.send(303, b"", "text/plain", [("Location", "/"), ("Set-Cookie", cookie)])
        time.sleep(1)
        left = 5 - count if count < 5 else 0
        return self.page(f'<h1>Wrong PIN</h1><p class="e">{"Locked for 10 minutes." if not left else f"{left} tries left."}</p><p><a href="/login" style="color:#ffd58a">Try again</a></p>', 401)

    def upload(self):
        video = self.path == "/api/takes/upload"
        default = "mp4" if video else "webm"
        ext = re.sub(r"[^a-z0-9]", "", self.headers.get("X-Ext", default).lower())[:5]
        if video and ext not in VIDEO_EXTS:
            return self.refuse(400, "Send a video (mp4 or mov).")
        try:
            n = int(self.headers.get("Content-Length", 0))
        except ValueError:
            n = 0
        if n <= 0:
            return self.send(400, {"error": "No recording came through. Choose a recording and try again."})
        if n > MAX_UPLOAD:
            return self.refuse(413, "That file is over 2 GB. Trim it or export a smaller copy.")
        try:
            if video:
                scene = self.headers.get("X-Scene") or None
                if scene:
                    scene_file(scene)
                name = receive_take(self.rfile, n, ext, scene)
            else:
                name = time.strftime("take-%Y%m%d-%H%M%S-") + secrets.token_hex(8) + "." + (ext or default)
                final = os.path.join(TAKES, name)
                save_upload(self.rfile, n, final, open(final + ".uploading", "xb"))
        except ValueError as e:
            return self.send(400, {"error": str(e)})
        except OSError as e:
            if e.errno == errno.ENOSPC or getattr(e, "winerror", None) in (39, 112):
                return self.send(507, {"error": "Studio storage is full. Keep your original and ask for help freeing up space."})
            return self.send(500, {"error": "Studio couldn't finish saving. Keep your original and ask for help."})
        return self.send(200, {"id": name})

    def do_POST(self):
        if self.path == "/login":
            return self.login()
        if not self.authed():
            return self.deny()
        if self.elsewhere():
            return self.refuse(403, "The Studio only takes changes from its own pages.")
        self.connection.settimeout(UPLOAD_WAIT)     # a device that went quiet must not hold the Studio up
        if self.path in ("/api/editor/save", "/api/editor/export", "/api/editor/import") or self.path.startswith(("/api/editor/neural/", "/api/editor/sound?")):
            return editor_mod().handle(sys.modules[__name__], self)
        if self.path in ("/api/scripts/preview", "/api/scripts/word", "/api/scripts/cartoon", "/api/scripts/acting"):
            import script_import
            return script_import.handle(sys.modules[__name__], self)
        if self.path == "/api/academy":
            import academy
            return academy.handle(self, write=True)
        if self.path in ("/api/productions/save", "/api/productions/archive", "/api/productions/delete", "/api/productions/uncast"):
            import productions
            return productions.handle(sys.modules[__name__], self)
        try:
            if self.path == "/api/parse":
                return self.send(200, parse_script(str(self.data().get("text") or "")))
            if self.path == "/api/tts":
                d = self.data()
                if not str(d.get("text") or "").strip() or not d.get("voice"):
                    raise BadRequest("Choose a voice and a line to read.")
                audio, natural = reader_audio(d)
                return self.send(200, audio, "audio/wav", [("X-Voice", "natural" if natural else "quick")])
            if self.path == "/api/jobs":
                sj = studio_jobs()
                if not sj:
                    return self.send(503, {"error": "The studio's projects aren't on this computer."})
                d = self.data()
                try:
                    for field in ("take", "clip"):
                        candidate = (d.get("names") or {}).get(field)
                        if candidate:
                            take_path(str(candidate))
                            require_creative_take(str(candidate))
                    return self.send(200, sj.submit(str(d.get("kind")), {k: str(v) for k, v in (d.get("names") or {}).items()},
                                                    d.get("opts") or {}, who="page"))
                except (ValueError, SystemExit) as e:
                    return self.send(400, {"error": str(e)})
            if self.path == "/api/jobs/run-now":
                try:
                    return self.send(200, run_now_action(self.data()))
                except (ValueError, OSError) as e:
                    return self.send(400, {"error": str(e)})
            if self.path == "/api/jobs/clear-finished":
                return self.send(200, {"ok": True, "cleared": clear_finished()})
            if self.path in ("/api/jobs/cancel", "/api/jobs/stop", "/api/jobs/retry", "/api/jobs/clear"):
                d = self.data()
                return self.send(200, {"ok": job_action(self.path.rsplit("/", 1)[1], str(d.get("id", "")), d.get("where") == "rog")})
            if self.path == "/api/scenes":
                try:
                    return self.send(200, scene_save(self.data()))
                except SceneConflict as e:
                    return self.send(409, {"error": str(e), "rev": e.scene.get("rev", 0), "updated": e.scene.get("updated")})
                except ValueError as e:
                    return self.send(400, {"error": str(e)})
            if self.path == "/api/scenes/delete":
                try:
                    return self.send(200, {"deleted": scene_delete(self.data().get("id"))})
                except ValueError as e:
                    return self.send(400, {"error": str(e)})
            if self.path == "/api/takes/upload" or self.path.startswith("/api/upload"):
                return self.upload()
            if self.path.startswith("/api/library/"):
                path, _, q = self.path.partition("?")
                qs = parse_qs(q)
                act = path[len("/api/library/"):]
                n = self.size()
                try:
                    if act == "rewrite":                     # slow, and touches no files: not under the lock
                        return self.send(200, rewrite(self.data()))
                    if act == "character-drawing":
                        src = self.whole(40 * 1024 ** 2)
                        with LIB_LOCK:
                            out = character_drawing(qs, src, n)
                        return self.send(200, out)
                    if act == "character-picture":
                        src = self.whole(40 * 1024 ** 2)
                        with LIB_LOCK:
                            out = character_picture(qs, src, n)
                        return self.send(200, out)
                    if act == "background-upload":
                        return self.send(200, background_upload(qs, self.whole(40 * 1024 ** 2), n))
                    if act == "voice-upload":
                        return self.send(200, voice_upload(qs, self.whole(30 * 1024 ** 2), n))
                    fn = {"character": character_new, "character-talk": character_talk, "character-voice": character_voice, "character-edit": character_edit, "character-pick": character_pick,
                          "background": background_new, "voice": voice_new, "voice-pick": voice_pick,
                          "place": place_note, "background-back": background_back, "background-keep": background_keep,
                          "voice-keep-old": voice_keep_old, "voice-update": voice_update,
                          "delete": library_delete}.get(act)
                    if not fn:
                        return self.send(404, {"error": "not found"})
                    body = self.data()
                    with LIB_LOCK:
                        out = fn(body)
                    return self.send(200, out)
                except ConnectionError:
                    return                       # the device left; there is no one to answer
                except (ValueError, SystemExit, OSError) as e:
                    return self.refuse(400, str(e))
            if self.path.startswith("/api/make"):
                if not ascript():
                    return self.send(503, {"error": "The studio's projects aren't on this computer."})
                path, _, q = self.path.partition("?")
                qs = parse_qs(q)
                parts = path.split("/")[3:]          # /api/make/<project>/<action>
                # Everything the device sends is received first: a slow or stalled phone must not hold the lock.
                try:
                    src = self.whole() if parts[1:] in (["record"], ["art"]) else None
                    d = self.data() if src is None else None
                except BadRequest as e:
                    return self.refuse(400, str(e))
                MAKE_LOCK.acquire()                  # one change to a cartoon's files at a time
                try:
                    if parts == ["new"]:
                        return self.send(200, make_new(d.get("title")))
                    if len(parts) != 2:
                        return self.send(404, {"error": "not found"})
                    name, act = parts
                    n = int((qs.get("n") or ["0"])[0]) if (qs.get("n") or ["0"])[0].isdigit() else 0
                    if act == "record":
                        try:
                            expect = json.loads(unquote(self.headers.get("X-Line", "")))
                        except ValueError:
                            expect = None
                        if not line_is(name, n, expect):
                            return self.send(409, {"error": LINE_CHANGED, "line_changed": True})
                        ext = re.sub(r"[^a-z0-9]", "", self.headers.get("X-Ext", "webm").lower())[:5] or "webm"
                        return self.send(200, make_record(name, n, src, self.size(), ext))
                    if act == "art":
                        return self.send(200, make_art(name, (qs.get("image") or [""])[0], src, self.size()))
                    if act in ("script", "board", "run", "copy") and d.get("revision") != cartoon_revision(name):
                        return self.send(409, {"error": "A newer version exists. Copy your draft before reloading."})
                    if act == "script":
                        result = make_save_script(name, d.get("text"), d.get("title"))
                        return self.send(200, result | {"revision": cartoon_revision(name)})
                    if act == "unrecord":
                        if not line_is(name, int(d.get("n", 0)), d.get("line")):
                            return self.send(409, {"error": LINE_CHANGED, "line_changed": True})
                        return self.send(200, make_unrecord(name, int(d.get("n", 0))))
                    if act == "voice":
                        return self.send(200, make_pick_voice(name, str(d.get("char")), int(d.get("k", 0))))
                    if act == "run":
                        receipt = make_run(name, str(d.get("what")), d.get("production"), d.get("silent") is True)
                        return self.send(200, receipt | {"board": name, "revision": d["revision"]})
                    if act == "delete":
                        return self.send(200, make_delete(name))
                    if act == "copy":
                        return self.send(200, make_copy(name, d.get("title")))
                    if act == "place":
                        return self.send(200, make_place(name, d))
                    if act == "charvoice":
                        return self.send(200, make_voice(name, d))
                    if act == "bankvoice":
                        return self.send(200, make_bank_voice(name, str(d.get("char")), str(d.get("bank"))))
                    if act == "board":
                        make_board(name, d)
                        return self.send(200, make_info(name))
                    return self.send(404, {"error": "not found"})
                except (ValueError, SystemExit) as e:
                    return self.send(400, {"error": str(e)})
                finally:
                    MAKE_LOCK.release()
            if self.path in ("/api/takes/preview", "/api/takes/export", "/api/takes/set", "/api/takes/card", "/api/takes/delete", "/api/settings"):
                d = self.data()
                sj = studio_jobs()
                try:
                    if self.path == "/api/settings":
                        return self.send(200, settings_save(d))
                    tid = str(d.get("id"))
                    take_path(tid)
                    if self.path == "/api/takes/delete":
                        return self.send(200, {"deleted": take_delete(tid)})
                    if not sj:
                        return self.send(503, {"error": "The studio's projects aren't on this computer."})
                    if self.path == "/api/takes/preview":
                        return self.send(200, sj.submit("take_preview", {"actor": ACTOR, "clip": tid}, {}, who="page"))
                    if self.path == "/api/takes/export":
                        return self.send(200, take_export(d))
                    if self.path == "/api/takes/card":
                        return self.send(200, sj.submit("take_card", {"actor": ACTOR, "clip": tid}, {"force": True}, who="page"))
                    require_creative_take(tid)
                    return self.send(200, sj.submit("put_in_set", {"take": tid, "background": str(d.get("background"))}, {}, who="page"))
                except (ValueError, SystemExit) as e:
                    return self.send(400, {"error": str(e)})
            if self.path == "/api/prepare":
                return self.send(200, prepare(self.data().get("lines", [])))
            if self.path == "/api/check":
                d = self.data()
                if not all(d.get(k) for k in ("id", "lines", "me")):
                    raise BadRequest("Choose a recording and your part first.")
                path = os.path.join(TAKES, os.path.basename(str(d["id"])))
                t = time.time()
                res = check_take(path, d["lines"], d["me"])
                res["seconds"] = round(time.time() - t, 1)
                res["take"] = os.path.basename(d["id"])
                with open(path + ".json", "w") as fh:
                    json.dump(res, fh)
                if d.get("scene"):
                    try:
                        scene_add_run(d["scene"], res, d["me"])
                    except ValueError:
                        pass
                return self.send(200, res)
        except BadRequest as e:
            return self.send(400, {"error": str(e)})
        except ConnectionError:
            return                  # the device left; there is no one to answer
        except Exception as e:  # report to the page instead of dropping the connection
            return self.send(500, {"error": f"{type(e).__name__}: {e}"})
        self.send(404, {"error": "not found"})


if __name__ == "__main__":
    os.makedirs(CACHE, exist_ok=True)
    os.makedirs(TAKES, exist_ok=True)
    os.makedirs(NAT_CACHE, exist_ok=True)
    os.makedirs(SCENES, exist_ok=True)
    jwrite(os.path.join(CACHE, "started.json"), {"started": time.strftime("%Y-%m-%dT%H:%M:%S"), "pid": os.getpid(),
                                                "make": bool(ascript())})   # lets a grown-up see the studio restarted
    tts_model()
    threading.Thread(target=stt_model, daemon=True).start()  # warm up the line checker in the background
    sj = studio_jobs()
    if sj:
        RUNNER = sj.Runner(log=lambda m: print(m, flush=True)).start()
    for attempt in range(30):  # after a self-restart the old copy may hold the port for a moment
        try:
            srv = StudioServer((HOST, PORT), H)
            break
        except OSError:
            if attempt == 29:
                raise
            time.sleep(1)
    if TLS:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(os.path.join(CERTS, "server.crt"), os.path.join(CERTS, "server.key"))
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True, do_handshake_on_connect=False)  # handshake in the worker thread
    scheme = "https" if TLS else "http"
    where = "this computer and the home network" if HOST != "127.0.0.1" else "this computer only"
    print(f"Self-tape studio running at {scheme}://127.0.0.1:{PORT} ({where}{', PIN on' if PIN_ON else ''})  Ctrl+C to stop")
    threading.Thread(target=watch_code, args=(srv,), daemon=True).start()
    threading.Thread(target=llm_idle_stop, daemon=True).start()
    threading.Thread(target=after_start, daemon=True).start()
    import studio_health
    threading.Thread(target=studio_health.monitor, args=(rewrite,), daemon=True).start()
    srv.serve_forever()
