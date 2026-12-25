"""ROG puller: runs heavy studio jobs from the Ryzen's queue when the ROG is free (see rogqueue.py).

Started at logon by Install-RogPuller.ps1 (pythonw, no window). Every 15 s it looks at the queue on the Ryzen's D
share, and it takes a job only when all of these hold:
  - the ROG is on AC power
  - nobody has touched it for IDLE_START seconds (10 min), and no full-screen app, game or presentation is running
  - the Ryzen share is reachable

While a job runs, it keeps the PC awake. When someone comes back, or the charger comes out, it asks the job to pause
before its next chunk (5 min at most), then stops the ComfyUI it started itself, so the ROG is theirs again.
Renders resume from their finished chunks. Inputs are cached under rog-cache\\<job id> and deleted once the results
are on the Ryzen.

Windows notifications (local only):
  - when someone signs in or comes back while work is waiting, and every 2 h while it keeps waiting
  - when a job pauses, finishes or fails

Test options: --once (one pass, then exit), --idle-file F (read the idle seconds from file F instead of the keyboard
and mouse, so a test can play "user away" and "user back"), --ignore-power, --power-file F (F says "ac" or "battery").

Run now (rogqueue.py run-now, or Run now on the studio page) skips the 10 idle minutes and the full-screen check, and
someone using the ROG doesn't pause its jobs. It still needs AC power: pulling the charger pauses as usual. It ends
when its number of jobs is done, the queue is empty, someone ends it, or after rogqueue.RUN_NOW_HOURS.
"""
import _winapi, socket
import argparse, ctypes, json, msvcrt, os, re, shutil, subprocess, sys, time, urllib.request
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rogqueue as Q

BASE = os.path.dirname(HERE)                                   # C:\HomeActingStudio
CACHE = os.path.join(BASE, "rog-cache")
LOGS = os.path.join(BASE, "Logs")
LOG = os.path.join(LOGS, "rog-puller.log")
PY = os.path.join(BASE, "tools", "eval-venv", "Scripts", "python.exe")
COMFY_CFG = os.path.join(BASE, "comfy-runtime.json")
IDLE_START = 600          # seconds without input before a job may start
IDLE_BACK = 30            # input within this many seconds while working = someone is back
TICK = 15
REMIND_S = 2 * 3600
CACHE_KEEP_DAYS = 14
NO_WINDOW = 0x08000000

ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
k32, u32, sh32 = ctypes.windll.kernel32, ctypes.windll.user32, ctypes.windll.shell32
k32.GetTickCount.restype = wintypes.DWORD


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


class POWER(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]


ARGS = None
FORCED = False           # this job was started by Run now: someone using the ROG doesn't pause it
WATCH = None
NOTES = None             # the Notifier, so a pause can tell it the user already knows


def log(msg):
    os.makedirs(LOGS, exist_ok=True)
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
    if sys.stdout:
        try:
            print(line, flush=True)
        except (OSError, ValueError):
            pass


# ---------------------------------------------------------------- is the ROG free?
def idle_seconds():
    if ARGS and ARGS.idle_file:
        try:
            return float(open(ARGS.idle_file).read().strip())
        except (OSError, ValueError):
            return 0.0
    li = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    if not u32.GetLastInputInfo(ctypes.byref(li)):
        return 0.0
    return ((k32.GetTickCount() - li.dwTime) & 0xFFFFFFFF) / 1000.0


def on_ac():
    if ARGS and ARGS.ignore_power:
        return True
    if ARGS and ARGS.power_file:             # test: the file says "ac" or "battery"
        try:
            return open(ARGS.power_file).read().strip() == "ac"
        except OSError:
            return True
    p = POWER()
    return bool(k32.GetSystemPowerStatus(ctypes.byref(p))) and p.ACLineStatus == 1


def screen_free():
    """False while a full-screen game/video, presentation or 'busy' app is in front (QUERY_USER_NOTIFICATION_STATE)."""
    if ARGS and ARGS.idle_file:
        return True
    st = ctypes.c_int(0)
    if sh32.SHQueryUserNotificationState(ctypes.byref(st)) != 0:
        return True
    return st.value in (1, 5, 6)       # not present (locked/screensaver), accepts notifications, quiet time


# Power: this computer may stand in a bedroom, so the puller never asks for the *display* - the screen turns off on its
# normal timeout (10 min on AC). It asks only that the *system* stays out of standby, and only while work is waiting or
# running on AC power. This laptop uses Modern Standby, which on its own enters standby when the screen times out
# ("Idle Timeout" in the event log, even with "sleep after: never"), and the puller starts work at that same moment.
class _Detailed(ctypes.Structure):
    _fields_ = [("mod", ctypes.c_void_p), ("id", ctypes.c_ulong), ("count", ctypes.c_ulong), ("strs", ctypes.c_void_p)]


class _Reason(ctypes.Union):
    _fields_ = [("detailed", _Detailed), ("simple", ctypes.c_wchar_p)]


class REASON_CONTEXT(ctypes.Structure):
    _fields_ = [("Version", ctypes.c_ulong), ("Flags", ctypes.c_ulong), ("Reason", _Reason)]


k32.PowerCreateRequest.restype = ctypes.c_void_p
k32.PowerSetRequest.argtypes = k32.PowerClearRequest.argtypes = [ctypes.c_void_p, ctypes.c_int]
SYSTEM_REQUIRED, EXECUTION_REQUIRED = 1, 3       # POWER_REQUEST_TYPE; 0 (display required) is never used
_power = {"handle": None, "on": False}


def keep_awake(on):
    """Keep the system (not the screen) running. Shows in `powercfg /requests` under SYSTEM as the puller."""
    if on == _power["on"]:
        return
    if _power["handle"] is None:
        ctx = REASON_CONTEXT(0, 1)                   # POWER_REQUEST_CONTEXT_SIMPLE_STRING
        ctx.Reason.simple = "Home Acting & Production Studio: rendering a studio job (screen may stay off)"
        _power["reason"] = ctx                       # keep the string alive
        _power["handle"] = k32.PowerCreateRequest(ctypes.byref(ctx))
    h = _power["handle"]
    ok = True
    for kind in (SYSTEM_REQUIRED, EXECUTION_REQUIRED):
        ok &= bool(k32.PowerSetRequest(h, kind) if on else k32.PowerClearRequest(h, kind))
    if not ok:      # fall back to the older per-thread call
        k32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))
    _power["on"] = on
    log("keeping the system awake (screen can turn off)" if on else "system may sleep again")


k32.QueryUnbiasedInterruptTime.argtypes = [ctypes.POINTER(ctypes.c_ulonglong)]


def awake_clock():
    """Seconds of time the PC was actually running (standby and sleep don't count)."""
    v = ctypes.c_ulonglong(0)
    k32.QueryUnbiasedInterruptTime(ctypes.byref(v))
    return v.value / 1e7


class StandbyWatch:
    """Notices when the PC was in standby between two looks (wall time ran on, awake time didn't) and logs it."""
    def __init__(self):
        self.wall, self.awake = time.time(), awake_clock()

    def check(self, where):
        w, a = time.time(), awake_clock()
        gap = (w - self.wall) - (a - self.awake)
        self.wall, self.awake = w, a
        if gap > 60:
            log(f"the ROG was in standby for about {gap / 60:.0f} min ({where})")
            return gap
        return 0


# ---------------------------------------------------------------- notifications
TOAST_PS = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null
$t = [Security.SecurityElement]::Escape($env:VP_TOAST_TITLE)
$b = [Security.SecurityElement]::Escape($env:VP_TOAST_BODY)
$x = New-Object Windows.Data.Xml.Dom.XmlDocument
$x.LoadXml("<toast><visual><binding template='ToastGeneric'><text>$t</text><text>$b</text></binding></visual></toast>")
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""


HELD = []                 # notifications kept back while nobody is at the ROG


def toast(title, body, hold=True):
    """Show a Windows notification - but only to someone who is there. While the ROG is idle (e.g. overnight in the
    bedroom) the message is held and shown when someone next uses it, so nothing lights up while people sleep."""
    if hold and idle_seconds() >= 60:
        HELD.append((title, body))
        log(f"notify (held until someone is back): {title} - {body}")
        return
    _show(title, body)


def flush_held():
    if not HELD:
        return
    if len(HELD) == 1:
        _show(*HELD[0])
    else:
        _show("Studio: while you were away", " · ".join(b for _, b in HELD[-4:]))
    HELD.clear()


def _show(title, body):
    log(f"notify: {title} - {body}")
    env = dict(os.environ, VP_TOAST_TITLE=title, VP_TOAST_BODY=body)
    try:
        subprocess.run([os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell",
                                     "v1.0", "powershell.exe"), "-NoProfile", "-NonInteractive", "-Command", TOAST_PS],
                       env=env, creationflags=NO_WINDOW, timeout=30, capture_output=True)
    except (OSError, subprocess.SubprocessError) as e:
        log(f"notification failed: {e}")


class Notifier:
    def __init__(self):
        self.last_remind = 0.0
        self.was_away = True            # treat startup (sign-in) like coming back
        self.started = time.time()

    def tick(self, idle, ac, waiting):
        back = self.was_away and idle < 60 and time.time() - self.started > 45
        if idle < 60:
            flush_held()
        if idle >= IDLE_START:
            self.was_away = True
        if not waiting:
            if idle < 60:
                self.was_away = False
            return
        due = time.time() - self.last_remind > REMIND_S and idle < 60
        if back or due:
            n = len(waiting)
            mins = sum(j.get("est_min") or 0 for j in waiting)
            oldest = max(Q.age_s(j.get("created")) or 0 for j in waiting)
            what = waiting[0]["label"] if n == 1 else f"{n} jobs"
            body = (f"{what} waiting for the ROG ({Q.nice_min(mins)}, oldest queued {Q.nice_age(oldest)} ago). "
                    + ("Plug in the charger and " if not ac else "")
                    + ("leave the ROG idle to run it." if ac else "leave it idle to run it."))
            toast("Studio: work waiting", body)
            self.last_remind = time.time()
            self.was_away = False
        elif idle < 60:
            self.was_away = False


# ---------------------------------------------------------------- ComfyUI
class Comfy:
    def __init__(self):
        cfg = json.load(open(COMFY_CFG, encoding="utf-8-sig"))
        self.dir, self.port = cfg["Directory"], int(cfg["Port"])
        self.url = f"http://127.0.0.1:{self.port}"
        self.proc = None

    def up(self):
        try:
            with urllib.request.urlopen(self.url + "/queue", timeout=4) as r:
                return r.status == 200
        except Exception:
            return False

    def ensure(self):
        if self.up():
            return
        if self.proc and self.proc.poll() is None:
            self.stop()
        stem = os.path.join(LOGS, f"comfy-puller-{time.strftime('%Y%m%d-%H%M%S')}")
        # same arguments as Start-StudioComfy.ps1 (see the notes there on pinned memory and dynamic VRAM)
        args = [os.path.join(self.dir, "python_embeded", "python.exe"), "-s", r"ComfyUI\main.py", "--listen",
                "127.0.0.1", "--port", str(self.port), "--disable-all-custom-nodes", "--offline",
                "--disable-pinned-memory"]
        log(f"starting ComfyUI (logs {stem}.*.log)")
        self.proc = subprocess.Popen(args, cwd=self.dir, stdout=open(stem + ".stdout.log", "w"),
                                     stderr=open(stem + ".stderr.log", "w"), creationflags=NO_WINDOW)
        for _ in range(90):
            time.sleep(2)
            if self.up():
                log("ComfyUI is up")
                return
            if self.proc.poll() is not None:
                raise RuntimeError(f"ComfyUI exited with code {self.proc.returncode}, see {stem}.stderr.log")
        raise RuntimeError("ComfyUI did not start within 3 minutes")

    def stop(self):
        """Stop ComfyUI only if this puller started it (a ComfyUI someone else started is left alone)."""
        if self.proc and self.proc.poll() is None:
            log("stopping the ComfyUI this puller started")
            self.proc.terminate()
            try:
                self.proc.wait(30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None


# ---------------------------------------------------------------- status heartbeat
STATUS = {"state": "starting", "job": "", "note": ""}


def beat(**kw):
    STATUS.update(kw)
    s = dict(STATUS, host=os.environ.get("COMPUTERNAME", "ROG"), time=Q.now(), pid=os.getpid(),
             idle_s=round(idle_seconds()), on_ac=on_ac())
    try:
        Q.write_json(os.path.join(Q.QROOT, "status.json"), s)
    except OSError:
        pass


# ---------------------------------------------------------------- jobs
def snapshot(root):
    snap = {}
    for r, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(r, f)
            st = os.stat(p)
            snap[os.path.relpath(p, root).replace("\\", "/")] = [st.st_size, int(st.st_mtime)]
    return snap


def changed_files(root, snap):
    out = []
    for rel, sm in snapshot(root).items():
        parts = rel.split("/")
        keep = re.search(r"/work/asset/(plate|matte)\d{3}\.mp4$", "/" + rel)  # a background swap needs these
        if rel.startswith(".") or any(p.startswith("_v") for p in parts[:-1]) or ("work" in parts[:-1] and not keep):
            continue
        if snap.get(rel) != sm:
            out.append(rel)
    return sorted(out)


def tail(path, n=12):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return [l.rstrip() for l in f.readlines()[-n:] if l.strip()]
    except OSError:
        return []


def apply_force(j, root):
    """What --force means inside a fresh job cache. Work folders are never copied in, so chunks always start fresh;
    only finished cartoon shots would be skipped as 'done already', so those are removed here."""
    if not (j.get("opts") or {}).get("force") or j["kind"] != "animate_render":
        return
    shots = os.path.join(root, "animate", j["project"], "shots")
    shot = (j.get("opts") or {}).get("shot")
    names = [f"shot_{int(shot):02d}.mp4"] if shot else (os.listdir(shots) if os.path.isdir(shots) else [])
    for n in names:
        p = os.path.join(shots, n)
        if n.endswith(".mp4") and os.path.isfile(p):
            os.remove(p)


def move(j, state):
    dst = os.path.join(Q.QROOT, state, j["id"])
    os.rename(j["_dir"], dst)
    j["_dir"] = dst


def renderer_guard(jid):
    # No sharing. Windows keeps the file busy while an inherited handle is alive,
    # even if the puller dies between CreateProcess and recording the child PID.
    return _winapi.CreateFile(os.path.join(CACHE, jid + ".renderer"), 0x40000000,
                              0, 0, 4, 0x80, 0)  # GENERIC_WRITE, OPEN_ALWAYS, NORMAL


def launch_step(jid, args, **kwargs):
    handle = renderer_guard(jid)
    try:
        os.set_handle_inheritable(handle, True)
        startup = subprocess.STARTUPINFO()
        startup.lpAttributeList = {"handle_list": [handle]}
        return subprocess.Popen(args, startupinfo=startup, close_fds=True, **kwargs)
    finally:
        _winapi.CloseHandle(handle)


def recover_running(*, wait_for_renderer=False):
    """Called under the puller lock, including after a share reconnect."""
    held = []
    for folder in Q.job_dirs("running"):
        jid = os.path.basename(folder)
        try:
            j = Q.load_job(folder)
            if not j or j.get("id") != jid or j.get("puller_host") != socket.gethostname():
                held.append(jid)
                continue
            Q.validate(j)
            try:
                _winapi.CloseHandle(renderer_guard(jid))
            except OSError:
                # The old renderer still owns the GPU. Defer all starts until it exits.
                if wait_for_renderer:
                    return None
                held.append(jid)
                continue
            if os.path.exists(os.path.join(folder, "stop")):
                # A stop request must never cause a restart or discard inputs.
                held.append(jid)
                continue
            if any(os.path.exists(os.path.join(Q.QROOT, state, jid))
                   for state in Q.STATES if state != "running"):
                held.append(jid)
                continue
            if j.get("result") and j["history"][-1]["event"] == "done":
                # The completed result was saved just before the final rename.
                move(j, "done")
                continue
            cache = os.path.join(CACHE, jid)
            if not os.path.isdir(os.path.join(folder, "in")) or (
                    (j.get("steps_done") or os.path.isdir(cache)) and
                    not isinstance(Q.read_json(os.path.join(cache, ".snapshot.json")), dict)):
                held.append(jid)
                continue
            Q.history(j, "recovered", "Puller restarted. Resuming saved work.")
            Q.save_job(j)
            move(j, "waiting")
            log(f"requeued interrupted job {jid}")
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError):
            held.append(jid)  # live child, unavailable share or incomplete record
    return held


def claim(exclude=()):
    waiting = [j for j in (Q.load_job(d) for d in Q.job_dirs("waiting")) if j and j["id"] not in exclude]
    if not waiting:
        return None
    waiting.sort(key=lambda j: j.get("created", ""))
    j = waiting[0]
    try:
        j["puller_host"] = socket.gethostname()
        Q.save_job(j)
        move(j, "running")
    except OSError:
        return None                    # cancelled or taken meanwhile
    return j


def run_job(j, comfy):
    jid = j["id"]
    cache = os.path.join(CACHE, jid)
    pause = cache + ".pause"
    joblog = cache + ".log"
    try:
        steps = Q.validate(j)
    except ValueError as e:
        return finish_failed(j, f"rejected: {e}", joblog)
    j["attempts"] = j.get("attempts", 0) + 1
    Q.history(j, "started", f"attempt {j['attempts']}")
    Q.save_job(j)
    beat(state="working", job=jid, note=f"{j['_label']}: copying inputs")
    log(f"job {jid}: {j['_label']}")
    if not os.path.isdir(cache):
        tmp = cache + ".copying"
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(os.path.join(j["_dir"], "in"), tmp)
        apply_force(j, tmp)
        Q.write_json(os.path.join(tmp, ".snapshot.json"), snapshot(tmp))
        os.rename(tmp, cache)
    if j["kind"].startswith("animate_"):
        try:
            if Q.release_guard().revision(os.path.join(cache, "animate", j["project"])) != j.get("source_revision"):
                raise ValueError("Queued files differ from the submitted storyboard")
        except Exception as exc:
            return finish_failed(j, str(exc), joblog)
    # --force is applied once, above, when the cache is built. The scripts never get it: with it, a resumed render
    # would throw away the chunks it finished before the pause.
    steps = [[x for x in cmd if x != "--force"] for cmd in steps]
    snap = Q.read_json(os.path.join(cache, ".snapshot.json")) or {}
    try:
        os.remove(pause)
    except OSError:
        pass
    env = dict(os.environ, VP_DATA=cache, VP_ON="rog", VP_PAUSE_FILE=pause, PYTHONUNBUFFERED="1",
               PYTHONIOENCODING="utf-8")
    keep_awake(True)
    try:
        comfy.ensure()
        for i, cmd in enumerate(steps):
            if i in j.get("steps_done", []):
                continue
            log(f"job {jid}: {' '.join(cmd)}")
            with open(joblog, "a", encoding="utf-8") as lf:
                lf.write(f"\n== {Q.now()} {' '.join(cmd)}\n")
                lf.flush()
                p = launch_step(jid, [PY, os.path.join(HERE, cmd[0])] + cmd[1:], cwd=HERE, env=env, stdout=lf,
                                     stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
                while p.poll() is None:
                    time.sleep(5)
                    if WATCH.check(f"during {j['_label']}"):
                        STATUS["note"] = f"{j['_label']}: resumed after standby"
                    last = (tail(joblog, 1) or [""])[-1][:160]
                    if os.path.exists(os.path.join(j["_dir"], "stop")):     # stopped from the studio page
                        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True,
                                       creationflags=NO_WINDOW)
                        p.wait()
                        return finish_stopped(j, cache, joblog, pause)
                    want_pause = (idle_seconds() < IDLE_BACK and not FORCED) or not on_ac()
                    if want_pause and not os.path.exists(pause):
                        open(pause, "w").close()
                        log(f"job {jid}: someone is using the ROG (or it is on battery), pausing after this chunk")
                    beat(state="pausing" if os.path.exists(pause) else "working", job=jid,
                         note=f"{j['_label']}: {last}")
            rc = p.returncode
            if rc == 75:
                return finish_paused(j, comfy)
            if rc != 0:
                return finish_failed(j, f"step '{' '.join(cmd)}' exited with code {rc}: " +
                                     " | ".join(tail(joblog, 3)), joblog)
            j.setdefault("steps_done", []).append(i)
            Q.save_job(j)
        # all steps done: hand the results back
        beat(state="working", job=jid, note=f"{j['_label']}: copying results to the Ryzen")
        files = changed_files(cache, snap)
        out = os.path.join(j["_dir"], "out")
        for rel in files:
            dst = os.path.join(out, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.join(cache, *rel.split("/")), dst)
        shutil.copyfile(joblog, os.path.join(j["_dir"], "log.txt"))
        j["result"] = {"files": files, "finished": Q.now()}
        Q.history(j, "done", f"{len(files)} result files")
        Q.save_job(j)
        move(j, "done")
        shutil.rmtree(cache, ignore_errors=True)
        for f in (joblog, pause):
            try:
                os.remove(f)
            except OSError:
                pass
        finals = [f for f in files if f.endswith(".mp4") and ("_final" in f or "/swap/" in f or "/asset/" in f)]
        toast("Studio: job finished", f"{j['_label']} is done ({len(files)} files"
              + (f", e.g. {os.path.basename(finals[0])}" if finals else "") + ").")
        log(f"job {jid}: done, {len(files)} result files")
    except Exception as e:     # copying or ComfyUI trouble: keep the cache so a retry resumes
        return finish_failed(j, f"{type(e).__name__}: {e}", joblog)
    # no keep_awake(False) here: the main loop decides on its next look (more work may be waiting)


def finish_paused(j, comfy):
    j["pauses"] = j.get("pauses", 0) + 1
    Q.history(j, "paused", "the ROG went on battery" if FORCED else "someone used the ROG")
    Q.save_job(j)
    move(j, "waiting")
    comfy.stop()
    log(f"job {j['id']}: paused, back in the queue; the cached inputs and finished chunks are kept")
    beat(state="waiting-for-idle", job="", note=f"paused {j['_label']}")
    NOTES.was_away, NOTES.last_remind = False, time.time()
    if FORCED:                          # Run now: only the charger pauses it
        toast("Studio: job paused", hold=False, body=f"{j['_label']} paused: the ROG is on battery. Run now carries on "
              "once it's plugged in again.")
    else:
        toast("Studio: job paused", hold=False, body=f"{j['_label']} paused so you can use the ROG. It carries on after 10 idle minutes.")


def finish_stopped(j, cache, joblog, pause):
    log(f"job {j['id']}: stopped from the studio page")
    Q.history(j, "stopped", "from the studio page")
    try:
        if os.path.exists(joblog):
            shutil.copyfile(joblog, os.path.join(j["_dir"], "log.txt"))
        Q.save_job(j)
        shutil.rmtree(os.path.join(j["_dir"], "in"), ignore_errors=True)
        try:
            os.remove(os.path.join(j["_dir"], "stop"))
        except OSError:
            pass
        os.rename(j["_dir"], os.path.join(Q.QROOT, "archive", j["id"]))
    except OSError as e:
        log(f"could not record the stop on the Ryzen: {e}")
    shutil.rmtree(cache, ignore_errors=True)
    for f in (joblog, pause):
        try:
            os.remove(f)
        except OSError:
            pass


def finish_failed(j, why, joblog):
    log(f"job {j['id']}: FAILED - {why}")
    j["error"] = why[:2000]
    Q.history(j, "failed", why[:300])
    try:
        if os.path.exists(joblog):
            shutil.copyfile(joblog, os.path.join(j["_dir"], "log.txt"))
        Q.save_job(j)
        move(j, "failed")
    except OSError as e:
        log(f"could not record the failure on the Ryzen: {e}")
    toast("Studio: job failed", f"{j['_label']}: {why[:150]}")


def tidy_cache():
    """Remove cached job copies the queue no longer needs (done, cancelled, collected; failed after 14 days)."""
    if not os.path.isdir(CACHE):
        return
    for name in os.listdir(CACHE):
        jid = name.split(".")[0]
        st, _ = Q.find(jid)
        p = os.path.join(CACHE, name)
        old = time.time() - os.path.getmtime(p) > CACHE_KEEP_DAYS * 86400
        if st in ("waiting", "running") or (st == "failed" and not old):
            continue
        log(f"tidy: removing cached {name} ({st or 'no longer queued'})")
        shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else os.remove(p)


# ---------------------------------------------------------------- main loop
def main():
    global ARGS, NOTES
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--idle-file")
    ap.add_argument("--ignore-power", action="store_true")
    ap.add_argument("--power-file")
    ARGS = ap.parse_args()
    os.makedirs(CACHE, exist_ok=True)
    os.makedirs(LOGS, exist_ok=True)
    lock = open(os.path.join(BASE, "rog-puller.lock"), "w")
    for attempt in range(12):          # a puller that was just stopped may take a moment to let go of the lock
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            break
        except OSError:
            time.sleep(5)
    else:
        log("another puller is already running; exiting")
        return
    log(f"puller started (queue {Q.QROOT})")
    global WATCH
    comfy = Comfy()
    notes = NOTES = Notifier()
    WATCH = StandbyWatch()
    last_tidy = 0.0
    rn_on = False                                    # a Run now is under way (for its start and end notices)
    me = os.path.abspath(__file__)
    code = [me, os.path.join(HERE, "rogqueue.py")]   # the queue's job kinds are checked with rogqueue.py too
    stamp = [os.path.getmtime(p) for p in code]
    while True:
        try:
            if [os.path.getmtime(p) for p in code] != stamp:   # a new version was deployed: hand over to it between jobs
                log("puller code changed: restarting")
                subprocess.Popen([sys.executable, me] + sys.argv[1:], cwd=HERE, creationflags=NO_WINDOW)
                return
            idle, ac = idle_seconds(), on_ac()
            WATCH.check("between jobs")
            if not os.path.isdir(Q.QROOT):
                STATUS.update(state="away", note="Ryzen not reachable")
                keep_awake(False)
            else:
                held = recover_running(wait_for_renderer=True)
                if held is None:
                    beat(state="checking", job="", note="Waiting for the previous renderer to finish.")
                    if ARGS.once:
                        break
                    time.sleep(TICK)
                    continue
                waiting = [dict(j, label=Q.label(j)) for j in (Q.load_job(d) for d in Q.job_dirs("waiting"))
                           if j and j["id"] not in held]
                rn = Q.run_now_state()
                if rn and (rn["expired"] or rn["left"] == 0 or not waiting):
                    Q.run_now_end()
                    why = "its time ran out" if rn["expired"] else "the queue is empty" if not waiting else "its jobs are done"
                    log(f"run now over: {why}; back to waiting for 10 idle minutes")
                    if rn_on:
                        toast("Studio: back to normal", f"Run now is over ({why}). Jobs wait for 10 idle minutes again.")
                    rn, rn_on = None, False
                keep_awake(bool(waiting) and ac)     # stay up (screen off) so the 10-idle-minute start can happen
                notes.tick(idle, ac, waiting)
                if time.time() - last_tidy > 3600:
                    tidy_cache()
                    last_tidy = time.time()
                if not waiting:
                    if held:
                        beat(state="checking", job=held[0], note="An interrupted job needs an owner check.")
                    else:
                        beat(state="idle", job="", note="")
                    comfy.stop()
                elif not ac:
                    beat(state="on-battery", job="", note=f"{len(waiting)} waiting")
                elif not rn and (idle < IDLE_START or not screen_free()):
                    beat(state="waiting-for-idle", job="", note=f"{len(waiting)} waiting, idle {idle / 60:.0f} min")
                else:
                    j = claim(held)
                    if j:
                        j["_label"] = Q.label(j)
                        global FORCED
                        FORCED = bool(rn)
                        if rn and not rn_on:
                            rn_on = True
                            left = "until the queue is empty" if rn["left"] is None else f"{rn['left']} job(s)"
                            log(f"run now: starting without the idle wait ({left})")
                            toast("Studio: running jobs now", f"Run now started from the studio ({left}). The ROG may be "
                                  "slow until they finish; it stays plugged-in-only.")
                        run_job(j, comfy)
                        if FORCED and not os.path.isdir(os.path.join(Q.QROOT, "waiting", j["id"])):
                            st = Q.run_now_count()             # finished, failed or stopped: one job cleared
                            if st and st["left"] is not None:
                                log(f"run now: {st['left']} job(s) left")
                        FORCED = False
                        try:                        # jobs this ROG asked for itself go straight into its projects
                            if Q.collect():
                                log("collected this machine's finished jobs into its projects")
                        except Exception as e:
                            log(f"collect failed: {e}")
                        continue                    # look for the next job straight away
        except Exception as e:
            log(f"loop error: {type(e).__name__}: {e}")
        if ARGS.once:
            break
        time.sleep(TICK)
    keep_awake(False)
    comfy.stop()


if __name__ == "__main__":
    main()
