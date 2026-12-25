"""Pre-freeze server fixes (Dec 22): interrupted take checks, separate reader lock, script lines, old rehearsals."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "selftape"))
with patch.dict(sys.modules, numpy=Mock(), soundfile=Mock()):
    import app


class Prefreeze(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.takes, self.scenes = self.root / "takes", self.root / "scenes"
        self.takes.mkdir(), (self.scenes / "_deleted").mkdir(parents=True)
        for o in (patch.object(app, "PIPE", str(self.root)), patch.object(app, "ACTOR", "fixture"), patch.object(app, "TAKES", str(self.takes)),
                  patch.object(app, "SCENES", str(self.scenes)), patch.object(app, "studio_jobs", return_value=None)):
            o.start()
            self.addCleanup(o.stop)

    def take(self, tid, **meta):
        p = Path(app.adir("takes", tid + ".mp4"))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
        app.take_meta_set(tid, **meta)

    def test_resume(self):
        self.take("a", lines_state="checking"), self.take("b", lines_state="waiting"), self.take("c", lines_state="done")
        self.take("d", lines_state="checking", resumed=2), self.take("gone", lines_state="checking")
        os.remove(app.adir("takes", "gone.mp4"))
        with patch.object(app, "hear", return_value=([], [])) as hear:
            app.resume_takes()
        self.assertEqual(hear.call_count, 2)
        for t in "abc":
            self.assertEqual(app.take_meta(t)["lines_state"], "done")
        self.assertIsNone(app.take_meta("a")["resumed"])
        self.assertEqual(app.take_meta("d")["lines_state"], "failed")
        self.assertEqual(app.take_meta("gone")["lines_state"], "checking")

    def test_no_sound(self):
        self.take("a", lines_state="waiting")
        with patch.object(app, "hear", side_effect=subprocess.CalledProcessError(1, ["ffmpeg"])):
            app.process_take("a")
        m = app.take_meta("a")
        self.assertEqual(m["lines_state"], "failed")
        self.assertIn("has sound", m["lines_error"])
        self.assertNotIn("ffmpeg", m["lines_error"])

    def test_reader_not_held_up(self):
        started, release = threading.Event(), threading.Event()
        model = Mock()
        model.transcribe.side_effect = lambda *a, **k: (started.set(), release.wait(5), ([], None))[2]
        with patch.object(app, "decode"), patch.object(app, "stt_model", return_value=model):
            t = threading.Thread(target=app.hear, args=("x",))
            t.start()
            self.assertTrue(started.wait(5))
            free = app._lock.acquire(timeout=1)      # the reader voice's lock
            if free:
                app._lock.release()
            release.set(), t.join()
        self.assertTrue(free)

    def test_script_lines(self):
        who = lambda s: [(l["who"], l["spoken"]) for l in app.parse_script(s)["lines"]]
        self.assertEqual(who("MAYA\nListen: I don't care.\n\nJONAH\nFine."), [("MAYA", "Listen: I don't care."), ("JONAH", "Fine.")])
        self.assertEqual(who("MAYA\nHi.\nOne thing: go."), [("MAYA", "Hi. One thing: go.")])
        self.assertEqual(who("Maya: Hi.\nJonah: Hey."), [("MAYA", "Hi."), ("JONAH", "Hey.")])      # name: line scripts
        self.assertEqual(who("MAYA: Hi.\nJONAH: Hey."), [("MAYA", "Hi."), ("JONAH", "Hey.")])
        self.assertEqual(who("MAYA\nHi.\nJonah: Hey.\n\nJONAH\nBye."), [("MAYA", "Hi."), ("JONAH", "Hey."), ("JONAH", "Bye.")])
        self.assertEqual(who("MAYA\nHi.\nJONAH: Hey."), [("MAYA", "Hi."), ("JONAH", "Hey.")])

    def test_old_rehearsals(self):
        old = time.time() - 40 * 86400
        def rec(name, when=old):
            (self.takes / name).write_bytes(b"sound"), (self.takes / (name + ".json")).write_text("{}")
            os.utime(self.takes / name, (when, when))
        for n in ("take-1.webm", "take-2.webm", "take-3.webm"):
            rec(n)
        rec("take-4.webm", time.time())
        (self.scenes / "s1.json").write_text(json.dumps({"runs": [{"take": "take-1.webm"}]}))
        (self.scenes / "_deleted" / "s2.json").write_text(json.dumps({"runs": [{"take": "take-2.webm"}]}))
        (self.scenes / "s3.json").write_text("{broken")
        self.assertEqual(app.tidy_rehearsals(), 0)            # a scene can't be read: nothing moves
        (self.scenes / "s3.json").unlink()
        self.assertEqual(app.tidy_rehearsals(), 1)
        self.assertEqual((self.takes / "_deleted" / "take-3.webm").read_bytes(), b"sound")
        self.assertTrue((self.takes / "_deleted" / "take-3.webm.json").exists())
        for n in ("take-1.webm", "take-2.webm", "take-4.webm"):
            self.assertTrue((self.takes / n).exists())


if __name__ == "__main__":
    unittest.main()
