"""Casting copies: every take keeps its own file, a stopped one never harms the copy that was there, and no finished video says
where it was filmed. Real ffmpeg on made-up pictures. Run with the pipeline's Python (it needs OpenCV)."""
import hashlib, json, subprocess, sys, tempfile, threading, time, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch
ROOT = Path(__file__).resolve().parents[1]
for d in ("pipeline", "selftape"):
    sys.path.insert(0, str(ROOT / d))
import actor                            # first: it brings numpy, which can only be loaded once
sys.modules.setdefault("soundfile", Mock())
import app
import productions
import studio_edit as edit
import studio_jobs as sj

PLACE = "+12.3456-065.4321/"            # made up


def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *map(str, args)], check=True)


def film(path, seconds=3, size="320x568", tags=()):
    ff("-f", "lavfi", "-i", f"testsrc2=s={size}:r=30:d={seconds}", "-f", "lavfi", "-i", f"sine=d={seconds}", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", *tags, path)


def about(path):
    return subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format_tags:stream_tags:stream_side_data", "-of", "json", str(path)], text=True)


def shape(path):
    s = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", str(path)]))["streams"][0]
    return s["width"], s["height"]


def plays(path):
    return not subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"], capture_output=True).returncode


class Names(unittest.TestCase):
    """Which file a casting copy goes to. The jobs are only put in line here, unless a test finishes them."""
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(t.cleanup); self.top = Path(t.name)
        for d in ("takes", "analysis", "casting"):
            (self.top / "a" / d).mkdir(parents=True)
        for d in ("waiting", "running", "done", "failed"):
            (self.top / "jobs" / d).mkdir(parents=True)
        for p in (patch.object(app, "adir", lambda *n: str(self.top.joinpath("a", *n))), patch.object(app, "PIPE", str(self.top)), patch.object(app, "SETTINGS", str(self.top / "settings.json")),
                  patch.object(sj, "JROOT", str(self.top / "jobs")), patch.object(sj, "validate", lambda j: None), patch.object(app, "studio_jobs", lambda: sj), patch.object(productions, "reserve_casting_take", lambda *a: None)):
            p.start(); self.addCleanup(p.stop)

    def take(self, day=25, n=1, title="Boat"):
        tid = f"2026-12-{day}_{title.lower()}_take{n}"; (self.top / "a/takes" / (tid + ".mp4")).write_bytes(tid.encode())
        app.jwrite(str(self.top / "a/analysis" / (tid + ".studio.json")), {"id": tid, "scene_title": title, "me": "KEEPER"}); return tid

    def finish(self):
        for p in sj.jobs("waiting"):
            j = sj.read(p); f = self.top / "a/casting" / (j["out"] + ".mp4"); f.write_bytes(j["clip"].encode()); f.with_suffix(".json").write_text(json.dumps({"take": j["clip"]})); Path(p).unlink()

    def test_the_same_take_number_on_three_days(self):
        files = []
        for day in (25, 26, 27):
            files.append(app.take_export({"id": self.take(day)})["file"].lower()); self.finish()
        self.assertEqual(len(set(files)), 3, files)

    def test_two_takes_before_the_first_is_made(self):
        files = [app.take_export({"id": self.take(n=n)})["file"].lower() for n in (1, 2)]
        self.assertEqual(len(set(files)), 2, files)

    def test_making_it_again_replaces_its_own_copy(self):
        one, two = self.take(25), self.take(26); names = {}
        for tid in (one, two, one, two):
            names.setdefault(tid, set()).add(app.take_export({"id": tid})["file"]); self.finish()
        self.assertEqual([len(v) for v in names.values()], [1, 1], names); self.assertEqual((self.top / "a/casting" / names[one].pop()).read_bytes(), one.encode())

    def test_many_presses_at_once_make_one_job(self):
        tid = self.take(); wait = threading.Barrier(8)

        def press(_):
            wait.wait(); return app.take_export({"id": tid})["id"]
        for _ in range(6):
            with ThreadPoolExecutor(8) as ex:
                ids = set(ex.map(press, range(8)))
            self.assertEqual((len(ids), len(sj.jobs("waiting"))), (1, 1)); self.finish()


class Files(unittest.TestCase):
    """The program that writes the copy, with a real video."""
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(t.cleanup); self.top = Path(t.name); (self.top / "me/takes").mkdir(parents=True); (self.top / "me/casting").mkdir()
        self.copy = self.top / "me/casting/Copy.mp4"

    def code(self, take, end):
        """actor.py export, with the picture and sound measurements given (they need the face model)."""
        w, h = shape(self.top / "me/takes" / (take + ".mp4"))
        t = {"id": take, "sound": {"lufs": -20.0, "peak": -6.0, "words": []}, "pic": {"duration": end, "box": [0, 0, w, h]}}
        return f"import sys;sys.path.insert(0,{str(ROOT / 'pipeline')!r});import actor;from types import SimpleNamespace as N;actor.ACTORS={str(self.top)!r};actor.analyse=lambda *a,**k:{t!r};actor.cmd_export(N(actor='me',take={take!r},out='Copy',start=0.0,end={float(end)}))"

    def export(self, take, end):
        return subprocess.run([sys.executable, "-B", "-c", self.code(take, end)], capture_output=True, text=True)

    def test_stopped_while_it_is_made_again(self):
        film(self.top / "me/takes/long.mp4", 40, "1080x1920"); r = self.export("long", 2); self.assertEqual(r.returncode, 0, r.stderr)
        good = hashlib.sha256(self.copy.read_bytes()).digest(); before = self.copy.with_suffix(".json").read_bytes()
        p = subprocess.Popen([sys.executable, "-B", "-c", self.code("long", 40)]); end = time.time() + 60; busy = False
        while time.time() < end and p.poll() is None and not busy:       # until ffmpeg is really writing
            busy = any(f.stat().st_size != len(self.copy.read_bytes()) if f == self.copy else f.stat().st_size > 0 for f in self.copy.parent.glob("*.mp4*")); time.sleep(.02)
        self.assertIsNone(p.poll(), "it was finished before it could be stopped"); self.assertTrue(busy)
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True); p.wait()
        self.assertTrue(plays(self.copy)); self.assertEqual(hashlib.sha256(self.copy.read_bytes()).digest(), good); self.assertEqual(self.copy.with_suffix(".json").read_bytes(), before)

    def test_a_copy_that_fails_leaves_the_earlier_one(self):
        film(self.top / "me/takes/fine.mp4"); self.assertEqual(self.export("fine", 3).returncode, 0); good = self.copy.read_bytes()
        full = "import subprocess as s\ndef run(c,**k):\n open(c[-1],'wb').write(b'half');return s.CompletedProcess(c,1,'','No space left on device')\ns.run=run\nactor.cmd_export"      # what a full disk does
        code = self.code("fine", 3).replace("actor.cmd_export", "\n" + full)
        r = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True); self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.copy.read_bytes(), good); self.assertEqual([f.name for f in self.copy.parent.glob("*") if f.suffix not in (".mp4", ".json")], [])

    def test_never_over_the_copy_of_another_take(self):
        """A failed job that is tried again later: its file name may have been given to another take meanwhile."""
        for n in ("one", "two"):
            film(self.top / f"me/takes/{n}.mp4")
        self.assertEqual(self.export("one", 3).returncode, 0); good = self.copy.read_bytes()
        self.assertNotEqual(self.export("two", 3).returncode, 0); self.assertEqual(self.copy.read_bytes(), good); self.assertEqual(json.loads(self.copy.with_suffix(".json").read_text())["take"], "one")

    def test_no_place_in_the_copy(self):
        film(self.top / "me/takes/here.mp4", tags=("-metadata", "location=" + PLACE, "-metadata", "title=My street")); self.assertIn(PLACE, about(self.top / "me/takes/here.mp4"))
        self.assertEqual(self.export("here", 3).returncode, 0); text = about(self.copy); self.assertNotIn(PLACE, text); self.assertNotIn("My street", text); self.assertTrue(plays(self.copy))

    def test_a_turned_phone_video_stays_upright(self):
        film(self.top / "flat.mp4", size="568x320"); ff("-display_rotation", "90", "-i", self.top / "flat.mp4", "-c", "copy", self.top / "me/takes/turned.mp4")
        t = self.code("turned", 3).replace("[0, 0, 568, 320]", "[0, 0, 320, 568]"); self.assertIn("rotation", about(self.top / "me/takes/turned.mp4"))
        r = subprocess.run([sys.executable, "-B", "-c", t], capture_output=True, text=True); self.assertEqual(r.returncode, 0, r.stderr); self.assertEqual(shape(self.copy), (320, 568))


class Films(unittest.TestCase):
    def film(self, tracks, **more):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / "takes").mkdir(); a = "takes/a.mp4"; film(root / a, tags=("-metadata", "location=" + PLACE)); self.assertIn(PLACE, about(root / a))
            clip = {"source": a, "start": 0, "end": 2, "volume": 1} | ({"at": 0, "track": "t", "opacity": 1} if tracks else {})
            plan = {"title": "Film", "format": "vertical", "schemaVersion": 2, "projectId": None, "clips": [clip], **({"tracks": [{"id": "t", "visible": True, "mute": False, "lock": False}]} if tracks else {}), **more}
            code, saved = edit.save_plan(root, {"id": None, "revision": 0, "plan": plan}, {a}); self.assertEqual(code, 200, saved)
            out = edit.render(root, saved["id"], edit.prepare_export(root, saved["id"], saved["revision"], {a})); self.assertNotIn(PLACE, about(out))

    def test_no_place_in_a_timeline_film(self):
        self.film(True)

    def test_no_place_in_a_simple_cut(self):
        self.film(False)


if __name__ == "__main__":
    unittest.main()
