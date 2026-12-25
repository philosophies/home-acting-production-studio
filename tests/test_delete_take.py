"""A take can be deleted while the Studio is still working on it, and nothing of that work comes back."""
import json, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
for d in ("pipeline", "selftape"):
    sys.path.insert(0, str(ROOT / d))
import app
import studio_jobs as sj

HOLD = "import sys,time\nf=open(sys.argv[1],'rb')\nprint('open',flush=True)\ntime.sleep(60)"      # a program of the Studio that has the video open, as the check card has


class Deleting(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(t.cleanup); self.top = Path(t.name)
        for d in ("takes", "analysis", "stills"):
            (self.top / "a" / d).mkdir(parents=True)
        for d in ("waiting", "running", "done", "failed"):
            (self.top / "jobs" / d).mkdir(parents=True)
        self.runner = sj.Runner(log=lambda m: None)
        for p in (patch.object(app, "adir", lambda *n: str(self.top.joinpath("a", *n))), patch.object(sj, "JROOT", str(self.top / "jobs")), patch.object(app, "studio_jobs", lambda: sj), patch.object(app, "RUNNER", self.runner), patch.object(app, "_gone", set())):
            p.start(); self.addCleanup(p.stop)

    def take(self, n=1):
        tid = f"2026-12-25_boat_take{n}"; f = self.top / "a/takes" / (tid + ".mp4"); f.write_bytes(b"film %d" % n); return tid, f

    def works(self, tid, f, kind):
        """The job runs and has the video open, like the real one. The runner's own end of a stopped job is done here."""
        j = {"id": "j1", "kind": kind, "clip": tid, "history": []}; p = sj.path("running", "j1"); sj.write(p, j)
        self.runner.current, self.runner.proc = j, subprocess.Popen([sys.executable, "-c", HOLD, str(f)], stdout=subprocess.PIPE, text=True); proc = self.runner.proc; proc.stdout.readline()
        self.addCleanup(proc.stdout.close); self.addCleanup(proc.wait); self.addCleanup(proc.kill)

        def ends():
            proc.wait()
            if j.get("stopped"):
                self.runner.finish(j, p, "failed", "stopped")
        threading.Thread(target=ends, daemon=True).start(); return proc

    def test_while_its_check_card_is_made(self):
        tid, f = self.take(); proc = self.works(tid, f, "take_card"); self.assertTrue(app.take_delete(tid))
        self.assertFalse(f.exists()); self.assertEqual((self.top / "a/_deleted" / f.name).read_bytes(), b"film 1"); self.assertIsNotNone(proc.poll())

    def test_a_card_that_is_still_in_line_is_taken_out(self):
        tid, f = self.take(); sj.write(sj.path("waiting", "j2"), {"id": "j2", "kind": "take_card", "clip": tid}); sj.write(sj.path("waiting", "j3"), {"id": "j3", "kind": "take_card", "clip": "another"})
        self.assertTrue(app.take_delete(tid)); self.assertEqual([Path(p).stem for p in sj.jobs("waiting")], ["j3"])

    def test_while_a_page_reads_the_record_of_its_card(self):
        for st in ("waiting", "running"):
            tid, f = self.take({"waiting": 1, "running": 2}[st])
            if st == "running":
                self.works(tid, f, "take_card"); name = "j1"
            else:
                name = "j2"; sj.write(sj.path(st, name), {"id": name, "kind": "take_card", "clip": tid})
            page = open(sj.path(st, name), encoding="utf-8"); let_go = threading.Timer(.25, page.close); let_go.start()
            self.assertTrue(app.take_delete(tid), st); let_go.join(); self.assertFalse(f.exists()); self.assertEqual(sj.jobs(st), [])

    def test_while_its_sound_is_read_for_a_few_seconds(self):
        tid, f = self.take(); sound = open(f, "rb"); let_go = threading.Timer(5, sound.close); let_go.start()
        self.assertTrue(app.take_delete(tid)); let_go.join(); self.assertFalse(f.exists())

    def test_her_casting_copy_is_not_stopped(self):
        tid, f = self.take(); proc = self.works(tid, f, "casting_copy")
        with self.assertRaisesRegex(ValueError, "making something from this take"):
            app.take_delete(tid)
        self.assertTrue(f.exists()); self.assertIsNone(proc.poll()); app.take_meta_set(tid, note="kept"); self.assertEqual(app.take_meta(tid)["note"], "kept")      # the take is as it was, and can still change

    def test_the_line_check_writes_nothing_back(self):
        tid, f = self.take()

        def hear(path):                                  # she deletes it while the Studio listens
            app.take_delete(tid); return "hello", []
        with patch.object(app, "hear", hear):
            app.process_take(tid)
        self.assertEqual(list((self.top / "a/analysis").iterdir()), []); self.assertEqual(sj.jobs("waiting"), [])

    def test_two_deleted_takes_are_both_kept(self):
        for words in (b"one", b"two"):
            with patch.object(app.time, "strftime", lambda f: "2026-12-25"):
                tid = app.take_new_id("boat")
            (self.top / "a/takes" / (tid + ".mp4")).write_bytes(words); app.take_delete(tid)
        self.assertEqual(sorted(p.read_bytes() for p in (self.top / "a/_deleted").glob("*.mp4")), [b"one", b"two"])


if __name__ == "__main__":
    unittest.main()
