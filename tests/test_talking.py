"""New characters who act and talk: asking for one, the ROG's job, looking at the drawings, and using them. No drawing engine, no live data."""
import json, os, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
BOX = Path(tempfile.mkdtemp(prefix="vp-talking-"))
skip = shutil.ignore_patterns("__pycache__", "vlo-runtime", "cache", "takes", "scenes", "certs", "data", "cast")
for part in ("selftape", "pipeline"):
    shutil.copytree(REPO / part, BOX / part, ignore=skip)
PIPE = BOX / "pipeline"
FAM = PIPE / "cast/family"
FAM.mkdir(parents=True)
for f, d in (("talk_rig.json", {}), ("body_rig.json", {}), ("cast.json", {"characters": {}})):
    (FAM / f).write_text(json.dumps(d))
os.environ.update(VP_ROOT=str(BOX), VP_STUDIO_JOBS=str(BOX / "studio-jobs"), VP_ROG_QUEUE=str(BOX / "rog-queue"), PYTHONDONTWRITEBYTECODE="1")
sys.path.insert(0, str(BOX / "selftape"))
import app  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\0\0\0\rIHDR" + (400).to_bytes(4, "big") + (900).to_bytes(4, "big") + b"\x08\x06\0\0\0"
Q = app.rog_queue()


def waiting():
    return [Q.load_job(d) for d in Q.job_dirs("waiting")]


def drawn_by_the_rog(j, poses=("chin", "hold", "talk"), extra=()):
    """What rog_puller.py leaves behind when newchar_job.py has finished."""
    jd = Path(j["_dir"])
    out = jd / "out/cast/drawn" / j["drawn"]
    (out / "poses").mkdir(parents=True), (out / "looks").mkdir()
    for f in ("cutout.png", "bust.png", "model_full.png", "master.png", "faces.jpg", *[f"poses/{j['drawn']}_{p}.png" for p in poses], "looks/rest.jpg", *[f"looks/{p}.jpg" for p in poses], *extra):
        (out / f).parent.mkdir(parents=True, exist_ok=True)
        (out / f).write_bytes(PNG)
    (out / "rig.json").write_text(json.dumps({"talk": {"eyes": []}, "body": {"poses": list(poses), "holding": ["hold"]}, "raw": {}, "doubts": {"chin": "a hand covers the mouth"}, "missing": ["neck"]}))
    j.update(result={"files": []}), Q.save_job(j)
    os.rename(jd, Path(Q.QROOT) / "done" / j["id"])


class Talking(unittest.TestCase):
    def setUp(self):
        for d in (PIPE / "cast/drawn", PIPE / "cast/mine", BOX / "rog-queue"):
            shutil.rmtree(d, ignore_errors=True)
        (BOX / "rog-queue").mkdir()

    def ask(self, **d):
        return app.character_talk({"name": "Ruby Rose", "look": "a cheerful baker with red hair", "holds": "a big bowl", "voice": "warm", "size": "grown-up"} | d)

    def one(self, key="ruby_rose"):
        return next(c for c in app.library()["characters"] if c["key"] == key)

    def test_from_words_to_a_character_in_a_cartoon(self):
        r = self.ask()
        self.assertEqual((r["where"], r["label"]), ("rog", "ruby_rose talking character"))
        j, = waiting()
        self.assertEqual(Q.label(j), r["label"])
        self.assertEqual(Q.validate(j), [["newchar_job.py", "ruby_rose", "--look", "a cheerful baker with red hair", "--seed", "0", "--holds", "They hold a big bowl"]])
        self.assertEqual(self.one()["state"], "drawing")
        drawn_by_the_rog(j)
        Q.collect()
        c = self.one()
        self.assertEqual((c["state"], c["missing"], [l["pose"] for l in c["looks"]]), ("looking", ["neck"], ["rest", "chin", "hold", "talk"]))
        self.assertEqual(c["looks"][1]["doubt"], "a hand covers the mouth")
        S = app.scene_mod()
        self.assertNotIn("ruby_rose", S.cast(str(PIPE)))                       # nobody has looked yet
        app.character_talk({"key": "ruby_rose", "keep": True})
        self.assertEqual(S.cast(str(PIPE))["ruby_rose"]["holding"], ["hold"])
        self.assertTrue(all(os.path.isfile(f) for f in S.files(str(PIPE), ["ruby_rose"]) if "ruby_rose" in f))
        self.assertIn("../drawn/ruby_rose/cutout.png", (PIPE / "cast/mine/cast.json").read_text())
        self.assertEqual(json.loads((FAM / "body_rig.json").read_text()), {})  # the family's own lists never change

    def test_one_drawing_again_brings_the_rest_along(self):
        self.ask(); drawn_by_the_rog(*waiting()); Q.collect()
        app.character_talk({"key": "ruby_rose", "again": "chin"})
        j, = waiting()
        self.assertEqual((j["opts"]["again"], j["opts"]["seed"]), ("chin", "100"))        # other numbers: other drawings
        self.assertTrue((Path(j["_dir"]) / "in/cast/drawn/ruby_rose/rig.json").is_file())
        with self.assertRaises(ValueError):
            Q.validate(j | {"opts": j["opts"] | {"again": "../x"}})

    def test_nobody_is_replaced(self):
        (FAM / "mom").mkdir(exist_ok=True), (PIPE / "cast/mine/buddy").mkdir(parents=True)
        for name in ("Mom", "Performer", "Buddy"):
            with self.assertRaises(ValueError):
                self.ask(name=name)
        self.ask()
        with self.assertRaises(ValueError):
            self.ask()
        with self.assertRaises(ValueError):
            app.character_new({"name": "Ruby Rose", "look": "x"})
        with self.assertRaises(ValueError):
            app.character_talk({"key": "ruby_rose", "keep": True})             # nothing to keep yet
        drawn_by_the_rog(*waiting()); Q.collect(); app.character_talk({"key": "ruby_rose", "keep": True})
        with self.assertRaises(ValueError):
            app.character_talk({"key": "ruby_rose", "redo": True})             # her cartoons use this one

    def test_results_stay_in_their_own_folder(self):
        self.ask()
        drawn_by_the_rog(*waiting(), extra=["character.json"])                 # would overwrite the page's notes
        Q.collect()
        self.assertEqual(self.one()["state"], "drawing")
        self.assertEqual(len(Q.job_dirs("failed")), 1)

    def test_when_the_queue_is_away_nothing_is_left_behind(self):
        with mock.patch.object(app, "rog_queue", lambda: None), self.assertRaises(ValueError):
            self.ask()
        self.assertFalse((PIPE / "cast/drawn/ruby_rose").exists())

    def test_small_changes_and_delete(self):
        self.ask()
        app.character_talk({"key": "ruby_rose", "voice": "  loud  and\nproud ", "size": "tall"})
        self.assertEqual((self.one()["voice"], self.one()["size"]), ("loud and proud", "tall"))
        self.assertEqual(self.ask(name="Bo", holds="She holds a kite.")["where"], "rog")
        app.library_delete({"what": "character", "key": "ruby_rose"})
        self.assertEqual([c["key"] for c in app.library()["characters"]], ["bo"])


FAKE = """import os, sys, time
from pathlib import Path
out = Path(sys.argv[sys.argv.index('--drawn') + 1]); how = os.environ.get('FAKE', 'ok'); work = out / 'work'; work.mkdir(parents=True, exist_ok=True)
if how == 'oom': print('juniper master'); sys.exit('torch.OutOfMemoryError: Allocation on device')
if how == 'nobody': sys.exit('No drawing of this character passed the checks. Try simpler words.')
if how == 'pause':
    n = len(list(work.glob('try*'))); (work / f'try{n}').write_text('x')
    for _ in range(100):
        if os.path.exists(os.environ['VP_PAUSE_FILE']): print('paused'); sys.exit(75)
        time.sleep(.1)
again = sys.argv[sys.argv.index('--again') + 1] if '--again' in sys.argv else ''
for d in ('poses', 'looks'): (out / d).mkdir(exist_ok=True)
if again and not (out / 'cutout.png').exists(): sys.exit('the finished character is missing')
for f in [f'poses/{sys.argv[1]}_{again}.png'] if again else ['cutout.png', 'bust.png', 'poses/%s_chin.png' % sys.argv[1], 'looks/chin.jpg']: (out / f).write_text(how + again)
(out / 'rig.json').write_text('{"talk": {}, "body": {"poses": ["chin"], "holding": []}, "doubts": {}, "missing": []}'); print('drawn')
"""


class Here(unittest.TestCase):
    """The same request on a computer that has the drawing models: it draws, steps aside, and falls back on the ROG."""
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="vp-here-")); self.S = S = app.studio_jobs(); self.saved = {n: (PIPE / n).read_bytes() for n in ("newchar.py", "faces.py")}
        (PIPE / "newchar.py").write_text(FAKE); (PIPE / "faces.py").write_text("import sys; from pathlib import Path; (Path(sys.argv[2]) / 'faces.jpg').write_text('f')")
        for d in (PIPE / "cast/drawn", PIPE / "cast/mine", BOX / "rog-queue", BOX / "studio-jobs"): shutil.rmtree(d, ignore_errors=True)
        (BOX / "rog-queue").mkdir(); (BOX / "render-queue/jobs").mkdir(parents=True, exist_ok=True)
        for m in S.DRAWING: f = BOX / "ComfyUI-v0.46.0/ComfyUI/models" / m; f.parent.mkdir(parents=True, exist_ok=True); f.write_text("m")
        for st in (*S.STATES, "logs"): (BOX / "studio-jobs" / st).mkdir(parents=True)
        tts = self.tmp / "venv/Scripts"; tts.mkdir(parents=True)
        self.patches = [mock.patch.object(S, "PY", sys.executable), mock.patch.object(S, "ensure_render_worker", return_value=True), mock.patch.dict(os.environ, VP_TTS_DIR=os.environ.get("VP_TTS_DIR") or r"C:\HomeActingStudio\tts")]
        [p.start() for p in self.patches]; self.runner = S.Runner(log=lambda *a: None)

    def tearDown(self):
        [p.stop() for p in self.patches]; [(PIPE / n).write_bytes(b) for n, b in self.saved.items()]; shutil.rmtree(BOX / "ComfyUI-v0.46.0"), shutil.rmtree(BOX / "render-queue"), shutil.rmtree(self.tmp)

    def ask(self, **d): return app.character_talk({"name": "Juniper", "look": "a girl", "holds": "a kite"} | d)
    def go(self, how="ok"):
        with mock.patch.dict(os.environ, FAKE=how): self.runner.run(self.S.jobs("waiting")[0])
    def files(self): d = PIPE / "cast/drawn/juniper"; return sorted(p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file())

    def test_drawn_here_and_published_when_finished(self):
        r = self.ask(); self.assertEqual((r["where"], r["label"]), ("here", "juniper talking character")); self.assertEqual(waiting(), []); self.assertEqual(self.files(), ["character.json"])
        self.go(); self.assertEqual(len(self.S.jobs("done")), 1, self.S.log_tail(r["id"]))
        self.assertEqual(self.files(), ["bust.png", "character.json", "cutout.png", "faces.jpg", "looks/chin.jpg", "poses/juniper_chin.png", "rig.json"])       # no work files
        self.assertEqual(json.loads((PIPE / "cast/drawn/juniper/character.json").read_text())["name"], "Juniper"); self.assertEqual(list((BOX / "studio-jobs/drawing").iterdir()), [])
        self.ask(key="juniper", again="chin"); self.go(); self.assertEqual((PIPE / "cast/drawn/juniper/poses/juniper_chin.png").read_text(), "okchin"); self.assertEqual((PIPE / "cast/drawn/juniper/cutout.png").read_text(), "ok")

    def test_the_rog_gets_what_this_computer_cannot_draw(self):
        self.ask(); self.go("oom"); self.assertEqual(len(self.S.jobs("done")), 1); j, = waiting(); self.assertEqual((j["kind"], j["drawn"], j["opts"]), ("character_draw", "juniper", {"look": "a girl", "seed": "0", "holds": "They hold a kite"}))
        self.assertEqual(self.files(), ["character.json"]); self.assertEqual(Q.label(j), "juniper talking character")

    def test_a_description_nobody_can_draw_says_so(self):
        self.ask(); self.go("nobody"); self.assertEqual(waiting(), []); f, = self.S.summary()["failed"]; self.assertIn("simpler words", f["plain"] + f["error"])

    def test_it_steps_aside_and_carries_on(self):
        self.ask(); jid = Path(self.S.jobs("waiting")[0]).stem
        self.S.write(self.S.path("waiting", "z-set-held"), {"id": "z-set-held", "kind": "bgswap", "wait_for": "x", "opts": {}})      # one that waits for the ROG doesn't count
        import threading; threading.Timer(4, lambda: self.S.write(self.S.path("waiting", "20990101-take-check"), {"id": "20990101-take-check", "kind": "take_check", "opts": {}})).start()
        self.go("pause"); self.assertEqual(self.S.jobs("failed") + self.S.jobs("done") + self.S.jobs("running"), []); self.assertTrue(os.path.exists(self.S.path("waiting", jid)))
        self.assertTrue(list((BOX / "studio-jobs/drawing").rglob("try0"))); seen = []
        class Once(self.S.Runner):
            TICK = 0
            def ready(s, wp): seen.append(os.path.basename(wp)); s.stop = True; return False
        Once(log=lambda *a: None).loop(); self.assertIn("character-draw-here", seen[-1]); self.assertEqual(len(seen), 3)               # it goes last, though it is the oldest
        os.remove(self.S.path("waiting", "20990101-take-check")); os.remove(self.S.path("waiting", "z-set-held")); self.go(); self.assertIn("rig.json", self.files())

    def test_without_the_models_the_rog_draws(self):
        os.remove(BOX / "ComfyUI-v0.46.0/ComfyUI/models" / self.S.DRAWING[0]); self.assertEqual(self.ask()["where"], "rog")


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        shutil.rmtree(BOX, ignore_errors=True)
