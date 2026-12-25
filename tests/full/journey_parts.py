"""What tests/full/journeys.cjs needs besides tests/cartoon_studio.py: characters of every kind, a stand-in Dad's Laptop that
makes voices, and a stand-in drawer for characters who learn to act. They use the Studio's own queues, so everything between a
button and its result is the real thing. A spoken line holds its own words and voice, so a mix-up can be seen.
"""
import json, os, shutil, struct, subprocess, threading, time, wave
from pathlib import Path


def say(path, text, voice):
    """A quiet wav that contains "voice|text" as bytes, one second and a bit."""
    raw = f"<<{voice}|{text}>>".encode("utf-8")
    raw += b" " * (len(raw) % 2)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
        w.writeframes(struct.pack("<h", 0) * 24000 + raw + struct.pack("<h", 0) * 6000)


def mine(app, key, name, art, voice="a calm voice", look="A person in a long black coat. No visible mouth."):
    d = Path(app.MINE_DIR) / key
    d.mkdir(parents=True)
    for f in ("cutout.png", "bust.png", "model_full.png"):
        shutil.copy(art, d / f)
    (d / "character.json").write_text(json.dumps({"name": name, "by": "performer", "look": look, "voice": voice, "height": .9, "state": "ready"}), "utf8")


def bank(app, key, words):
    say(Path(app.BANK_DIR) / f"{key}.wav", "sample", key)
    (Path(app.BANK_DIR) / f"{key}.txt").write_text("sample", "utf8")
    (Path(app.BANK_DIR) / f"{key}.json").write_text(json.dumps({"describe": words, "by": "performer"}), "utf8")


DRAWER = '''"""Stand-in for newchar_job.py: the family's drawings under the new name."""
import argparse, json, os, shutil, sys, time
ap = argparse.ArgumentParser(); ap.add_argument("key"); ap.add_argument("--look"); ap.add_argument("--holds"); ap.add_argument("--seed"); ap.add_argument("--again"); ap.add_argument("--here", action="store_true"); a = ap.parse_args()
here = os.path.dirname(os.path.abspath(__file__)); fam, out = os.path.join(here, "cast", "family"), os.path.join(here, "cast", "drawn", a.key)
if "fail please" in a.look: sys.exit("No drawing of this character passed the checks. Try simpler words.")
for n in range(1, 6):
    print(f"Drawing {n} of 5", flush=True); time.sleep(2.2)
talk, body = (json.load(open(os.path.join(fam, f), encoding="utf8"))["dad"] for f in ("talk_rig.json", "body_rig.json"))
for d in ("poses", "looks"): os.makedirs(os.path.join(out, d), exist_ok=True)
for f in ("cutout.png", "bust.png"): shutil.copyfile(os.path.join(fam, "dad", f), os.path.join(out, f))
shutil.copyfile(os.path.join(fam, "dad", "bust.png"), os.path.join(out, "model_full.png"))
shutil.copyfile(os.path.join(fam, "dad", "bust.png"), os.path.join(out, "looks", "rest.jpg"))
for p in body["poses"]:
    shutil.copyfile(os.path.join(fam, "poses", f"dad_{p}.png"), os.path.join(out, "poses", f"{a.key}_{p}.png")); shutil.copyfile(os.path.join(fam, "dad", "bust.png"), os.path.join(out, "looks", p + ".jpg"))
if os.path.exists(os.path.join(fam, "faces", "dad.jpg")): shutil.copyfile(os.path.join(fam, "faces", "dad.jpg"), os.path.join(out, "faces.jpg"))
json.dump({"talk": talk, "body": body, "raw": {}, "doubts": {}, "missing": []}, open(os.path.join(out, "rig.json"), "w", encoding="utf8"))
print("Drawn. Look at the pictures in the Library.")
'''


def laptop(app, box):
    """Dad's Laptop: checks in, and does one job at a time while box/laptop-on exists."""
    Q, on = app.rog_queue(), box / "laptop-on"
    while True:
        time.sleep(.7)
        working = ""
        for jd in Q.job_dirs("waiting")[:1] if on.exists() else []:
            j = Q.load_job(jd)
            dst = os.path.join(Q.QROOT, "running", j["id"])
            os.rename(jd, dst)
            j["_dir"], working = dst, j["id"]
            Q.history(j, "started"); Q.save_job(j)
            out = os.path.join(dst, "out")
            total = 4
            for n in range(1, total + 1):
                beat(Q, "working", j["id"], f"{Q.label(j)}: Speaking line {n} of {total}")
                time.sleep(float(os.environ.get("VP_LAPTOP_S", "1.2")))
            files = work(app, j, Path(out))
            j["result"] = {"files": files, "finished": Q.now()}
            Q.history(j, "done"); Q.save_job(j)
            os.rename(dst, os.path.join(Q.QROOT, "done", j["id"]))
            app.RUNNER and setattr(app.RUNNER, "last_collect", 0)
        beat(Q, "idle" if on.exists() else "waiting-for-idle", "", "")


def beat(Q, state, job, note):
    try:
        Q.write_json(os.path.join(Q.QROOT, "status.json"), {"time": Q.now(), "state": state, "job": job, "note": note, "on_ac": True, "idle_s": 900})
    except OSError:
        pass


def work(app, j, out):
    made = []

    def put(rel):
        made.append(rel)
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    if j["kind"] == "voice_design":
        for k in (1, 2, 3):
            say(put(f"voicebank/_choices/{j['voice']}_{k}.wav"), "sample", f"{j['voice']}{k}")
            put(f"voicebank/_choices/{j['voice']}_{k}.txt").write_text("sample", "utf8")
        put(f"voicebank/_choices/{j['voice']}.json").write_text(json.dumps({"describe": j["opts"]["describe"]}), "utf8")
    elif j["kind"] in ("animate_voices", "animate_make"):
        d = os.path.join(app.ANIM, j["project"])
        chars, shots = app.ascript().parse(d)
        base = f"animate/{j['project']}/"
        for c, desc in chars.items():
            if not os.path.exists(os.path.join(d, "voices", c + ".wav")):
                if desc.startswith("@"):
                    shutil.copy(os.path.join(app.BANK_DIR, desc[1:] + ".wav"), put(base + f"voices/{c}.wav"))
                else:
                    say(put(base + f"voices/{c}.wav"), "sample", desc)
        for sh in shots:
            for l in sh["lines"]:
                if l["who"] in chars and not os.path.exists(l["wav"]):
                    say(put(base + f"lines/{l['n']:03d}.wav"), l["text"], chars[l["who"]])
        if j["kind"] == "animate_make":
            f = put(base + f"{j['project']}_final.mp4")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=180x320:r=10", "-t", "1", "-pix_fmt", "yuv420p", str(f)], check=True)
            for i in range(1, len(shots) + 1):
                shutil.copy(f, put(base + f"shots/shot_{i:02d}.mp4"))
    return made


def fit(app, box):
    fam, sj = box / "pipeline/cast/family", app.studio_jobs()
    (box / "pipeline/newchar_job.py").write_text(DRAWER, "utf8")
    sj.can_draw_here = lambda: True
    mine(app, "the_man", "The Man", fam / "dad/cutout.png")
    mine(app, "robot", "Robot", fam / "mom/cutout.png", voice="")
    app.library_mod().rebuild_cast()
    for k in ("dad", "the_man", "captain"):
        bank(app, k, f"the saved voice of {k}")
    for d in ("waiting", "running", "done", "failed", "archive"):
        os.makedirs(os.path.join(app.rog_queue().QROOT, d), exist_ok=True)
    (box / "laptop-on").write_text("", "utf8")
    sj.Runner.TICK, sj.Runner.COLLECT_EVERY = 1, 2
    threading.Thread(target=laptop, args=(app, box), daemon=True).start()
    for k, c in (("hall", "tan"), ("roof", "steelblue")):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color={c}:s=768x1344", "-frames:v", "1", str(Path(app.CBG_DIR) / f"{k}.png")], check=True)
        (Path(app.CBG_DIR) / f"{k}.json").write_text(json.dumps({"look": f"an empty {k}", "by": "performer"}), "utf8")


def real_voices(app, j, out):
    """The job itself, with the real speech program: the steps Dad's Laptop runs, on a copy of what it was sent."""
    import sys
    jd = Path(j["_dir"])
    shutil.copytree(jd / "in", out, dirs_exist_ok=True)
    had = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
    env = {**os.environ, "VP_DATA": str(out)}
    for step in ("voices", "lines"):
        r = subprocess.run([app.studio_jobs().PY, "-B", os.path.join(app.PIPE, "animate.py"), step, j["project"]], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        print(r.stdout[-1500:], r.stderr[-1500:], flush=True)
        if r.returncode:
            sys.exit("the voices failed")
    new = [p for p in out.rglob("*") if p.is_file()]
    for p in new:
        rel = p.relative_to(out).as_posix()
        if rel in had or "/work/" in rel:
            p.unlink()
    return [p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()]


def fit_film(app, box, have):
    """The family's own Dad and The Man (who has learned to act), their saved voices, the place, and real speech."""
    global work
    have = Path(have)
    app.library_mod().rebuild_cast()
    shutil.copytree(have / "the_man", Path(app.DRAWN_DIR) / "the_man", ignore=shutil.ignore_patterns("work"))
    (Path(app.DRAWN_DIR) / "the_man/character.json").write_text(json.dumps({"name": "The Man", "by": "performer", "look": "A man in a long black coat.", "voice": "quiet and unhurried", "height": 1.05, "kept": True}), "utf8")
    for f in (have / "bank").iterdir():
        shutil.copy(f, app.BANK_DIR)
    for f in (have / "places").iterdir():
        shutil.copy(f, app.CBG_DIR)
    app.library_mod().rebuild_cast()
    for d in ("waiting", "running", "done", "failed", "archive"):
        os.makedirs(os.path.join(app.rog_queue().QROOT, d), exist_ok=True)
    (box / "laptop-on").write_text("", "utf8")
    work = real_voices
    app.studio_jobs().Runner.TICK, app.studio_jobs().Runner.COLLECT_EVERY = 1, 2
    threading.Thread(target=laptop, args=(app, box), daemon=True).start()
