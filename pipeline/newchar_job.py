"""Draws a new talking character for the Studio page: the queue's character_draw job on the ROG (rogqueue.py, rog_puller.py), or
character_draw_here on the Ryzen (studio_jobs.py), when it has the drawing models.

    newchar_job.py KEY --look "TEXT" [--holds "TEXT"] [--seed N]       everything: master, gestures, faces
    newchar_job.py KEY --look "TEXT" [--holds "TEXT"] --again GESTURE --seed N       one drawing again, the rest stays
    A design.png in the character's folder is a finished design from the Library: they are redrawn from it and keep its look.
    ... --here       on the Ryzen: its own drawing engine, taking turns on the graphics card

Results go to DATA/cast/drawn/KEY. The page's own notes there (character.json) are never written here. This starts newchar.py and
faces.py with the Python that has their picture tools. Exit code 75: paused between two drawings; finished ones are kept in work.

With --here everything is drawn in studio-jobs\\drawing and only a finished character reaches DATA. It steps aside between two drawings
when another Studio job is waiting. If this computer can't do it (no room on the card, the engine won't start), the ROG gets the job.
"""
import argparse, glob, json, os, re, shutil, subprocess, sys, threading, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
DATA = os.environ.get("VP_DATA") or HERE
TTS_PY = os.path.join(os.environ.get("VP_TTS_DIR") or os.path.join(BASE, "tts"), "venv", "Scripts", "python.exe")


def engine():
    """The drawing engine the queue already started for this job."""
    with open(os.path.join(BASE, "comfy-runtime.json"), encoding="utf-8-sig") as fh:
        return f"http://127.0.0.1:{int(json.load(fh)['Port'])}"


def let_go():
    """The render worker keeps ComfyUI's models on the card between jobs. Ask it to let go, but never in the middle of a picture."""
    try:
        with open(os.path.join(BASE, "comfy-runtime.json"), encoding="utf-8-sig") as fh:
            at = json.load(fh)
        url = f"http://{at.get('Bind') or '127.0.0.1'}:{int(at['Port'])}"
        q = json.loads(urllib.request.urlopen(url + "/queue", timeout=5).read())
        if not q.get("queue_running") and not q.get("queue_pending"):
            urllib.request.urlopen(urllib.request.Request(url + "/free", b'{"unload_models":true,"free_memory":true}', {"Content-Type": "application/json"}), timeout=5).read()
    except Exception:
        pass                                          # it isn't running: nothing to let go


def design(folder):
    p = os.path.join(folder, "design.png")
    return ["--like", p] if os.path.isfile(p) else []


NOBODY = ("No drawing of this character passed", "None of the new drawings passed", "there is no drawing called")      # the ROG would say the same


def here(a):
    sys.path.insert(0, HERE)
    import card, studio_jobs as S
    stage = os.path.join(S.JROOT, "drawing", f"{a.key}-{a.seed}" + (f"-{a.again}" if a.again else ""))
    out = os.path.join(stage, "data", "cast", "drawn", a.key)
    live = os.path.join(S.HERE, "cast", "drawn", a.key)
    notes = lambda rel: S.Q._skip_scratch(rel) or rel == "character.json"
    for old in glob.glob(os.path.join(S.JROOT, "drawing", a.key + "-*")):       # an earlier try that was cancelled
        if old != stage:
            shutil.rmtree(old, ignore_errors=True)
    os.makedirs(out, exist_ok=True)
    if a.again and not os.path.isfile(os.path.join(out, "rig.json")):
        S.Q._copy_tree(live, out, notes, notes)
    pause, over = os.path.join(stage, "pause"), threading.Event()
    if os.path.exists(pause):
        os.remove(pause)

    def watch():
        while not over.wait(2):
            rows = [S.read(p) for p in S.jobs("waiting")]
            if any(j and j.get("kind") != "character_draw_here" and not j.get("wait_for") for j in rows):
                open(pause, "w").close()
                return

    said = []

    def run(script, *more):
        p = subprocess.Popen([TTS_PY, "-B", "-u", os.path.join(HERE, script), *more], cwd=HERE, env=dict(os.environ, PYTHONUTF8="1", VP_PAUSE_FILE=pause),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for ln in p.stdout:
            print(ln, end="", flush=True)
            said.append(ln.strip())
        return p.wait()

    rc = 1
    with card.Turn(card.queue(HERE), 300) as mine:
        if mine:
            let_go()
            threading.Thread(target=watch, daemon=True).start()
            rc = run("newchar.py", a.key, "--look", a.look, "--holds", a.holds, "--seed", str(a.seed), "--drawn", out,
                     "--comfy", os.path.join(BASE, "ComfyUI-v0.46.0"), *(["--again", a.again] if a.again else design(live)))
            if rc == 0 and not a.again:
                rc = run("faces.py", "--drawn", out)
            over.set()
        else:
            said.append("the graphics card stayed busy")
    if rc == 75:
        print("Paused for another job. The finished drawings are kept.", flush=True)
        sys.exit(75)
    if rc == 0:
        done = os.path.join(stage, "done")
        shutil.rmtree(done, ignore_errors=True)
        S.Q._copy_tree(out, os.path.join(done, "cast", "drawn", a.key), notes, notes)
        S.Q.publish_results({"id": os.path.basename(stage), "kind": "character_draw", "drawn": a.key}, done)
        shutil.rmtree(stage, ignore_errors=True)
        print("Drawn. Look at the pictures in the Library.", flush=True)
        return
    why = next((s for s in reversed(said) if s), "no answer")
    if not any(s.startswith(NOBODY) for s in said):
        opts = {"look": a.look, "seed": str(a.seed)} | ({"holds": a.holds} if a.holds else {}) | ({"again": a.again} if a.again else {})
        try:
            S.Q.submit("character_draw", {"drawn": a.key}, opts)
        except (SystemExit, Exception) as e:
            sys.exit(f"{why} (and the ROG couldn't take it: {e})")
        print(f"This computer couldn't draw it ({why[:120]}), so the ROG will.", flush=True)
        shutil.rmtree(stage, ignore_errors=True)
        return
    shutil.rmtree(stage, ignore_errors=True)
    sys.exit(why)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("key"); ap.add_argument("--look", required=True); ap.add_argument("--holds", default="")
    ap.add_argument("--seed", type=int, default=0); ap.add_argument("--again", default="")
    ap.add_argument("--here", action="store_true")
    a = ap.parse_args()
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,30}", a.key):
        sys.exit("bad character name")
    if a.here:
        return here(a)
    out = os.path.join(DATA, "cast", "drawn", a.key)
    cmd = [TTS_PY, "-B", "-u", os.path.join(HERE, "newchar.py"), a.key, "--look", a.look, "--holds", a.holds, "--seed", str(a.seed),
           "--drawn", out, "--engine", os.environ.get("VP_DRAW_ENGINE") or engine()] + (["--again", a.again] if a.again else design(out))
    env = dict(os.environ, PYTHONUTF8="1")
    rc = subprocess.run(cmd, cwd=HERE, env=env).returncode
    if rc == 0 and not a.again:
        rc = subprocess.run([TTS_PY, "-B", "-u", os.path.join(HERE, "faces.py"), "--drawn", out], cwd=HERE, env=env).returncode
    sys.exit(rc)


if __name__ == "__main__":
    main()
