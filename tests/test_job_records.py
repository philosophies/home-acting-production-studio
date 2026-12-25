"""A record is changed while a page is reading it. Windows refuses to replace an open file, so the change has to wait for it."""
import json, sys, tempfile, threading, unittest
from pathlib import Path
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
for d in ("pipeline", "selftape"):
    sys.path.insert(0, str(ROOT / d))
import studio_jobs as sj
import studio_edit as se
import app


class Records(unittest.TestCase):
    def while_read(self, path, change, seconds=.25):
        """The page has this file open when the change comes, and lets go a moment later."""
        page = open(path, encoding="utf-8")
        let_go = threading.Timer(seconds, page.close)
        let_go.start()
        try:
            return change()
        finally:
            let_go.join()
            page.close()

    def alone(self, path):
        self.assertEqual([p.name for p in Path(path).parent.iterdir()], [Path(path).name])      # nothing half-written is left behind

    def test_clearing_a_job(self):
        with tempfile.TemporaryDirectory() as root, patch.object(sj, "JROOT", root):
            for st in ("waiting", "running", "done", "failed"):
                (Path(root) / st).mkdir()
            sj.write(sj.path("done", "j1"), {"id": "j1", "kind": "place_shot"})
            self.assertTrue(self.while_read(sj.path("done", "j1"), lambda: sj.dismiss("j1")))
            self.assertTrue(sj.read(sj.path("done", "j1")).get("dismissed"))
            self.alone(sj.path("done", "j1"))

    def test_a_finished_job_leaves_the_running_ones(self):
        with tempfile.TemporaryDirectory() as root, patch.object(sj, "JROOT", root):
            for st in ("waiting", "running", "done", "failed"):
                (Path(root) / st).mkdir()
            j, rp = {"id": "j1", "kind": "place_shot", "history": []}, sj.path("running", "j1")
            sj.write(rp, j)
            self.while_read(rp, lambda: sj.Runner(log=lambda m: None).finish(j, rp, "done", ""))
            self.assertEqual((sj.jobs("running"), len(sj.jobs("done"))), ([], 1))

    def test_a_paused_job_goes_back_in_line(self):
        with tempfile.TemporaryDirectory() as root, patch.object(sj, "JROOT", root), patch.object(sj, "commands", lambda j: [["-c", "import sys; sys.exit(75)"]]), patch.object(sj, "PY", sys.executable):
            for st in ("waiting", "running", "done", "failed", "logs"):
                (Path(root) / st).mkdir()
            wp, rp, pages = sj.path("waiting", "j1"), sj.path("running", "j1"), []
            sj.write(wp, {"id": "j1", "kind": "place_shot", "history": []})
            real = sj.write

            def write(p, j):                             # a page looks at the record just as it is written for the last time
                real(p, j)
                if j.get("note") == "paused for another job":
                    pages.append(open(p, encoding="utf-8"))
                    threading.Timer(.25, pages[0].close).start()
            with patch.object(sj, "write", write):
                sj.Runner(log=lambda m: None).run(wp)
            self.assertEqual(len(pages), 1)
            self.assertEqual(([Path(p).stem for p in sj.jobs("waiting")], sj.jobs("running")), (["j1"], []))

    def test_saving_a_scene(self):
        with tempfile.TemporaryDirectory() as root, patch.object(app, "scene_file", lambda sid: str(Path(root) / f"{sid}.json")):
            app.scene_write({"id": "s1", "text": "ANN: Hello."})
            f = Path(root) / "s1.json"
            self.while_read(f, lambda: app.scene_write({"id": "s1", "text": "ANN: Goodbye."}))
            self.assertEqual(json.loads(f.read_text("utf8"))["text"], "ANN: Goodbye.")
            self.alone(f)

    def test_saving_a_cartoon(self):
        with tempfile.TemporaryDirectory() as root:
            f = Path(root) / "board" / "shots.json"
            app.jwrite(str(f), {"line": "one"})
            self.while_read(f, lambda: app.jwrite(str(f), {"line": "two"}))
            self.assertEqual(app.jread(str(f)), {"line": "two"})
            self.alone(f)

    def test_saving_an_edit(self):
        with tempfile.TemporaryDirectory() as root:
            f = Path(root) / "edits" / "e1.json"
            se.atomic_json(f, {"title": "one"})
            self.while_read(f, lambda: se.atomic_json(f, {"title": "two"}))
            self.assertEqual(se.read_json(f), {"title": "two"})
            self.alone(f)

    def test_a_file_that_never_comes_free_says_so(self):
        with tempfile.TemporaryDirectory() as root:
            f = Path(root) / "e1.json"
            se.atomic_json(f, {"title": "one"})
            with self.assertRaises(PermissionError):
                self.while_read(f, lambda: se.atomic_json(f, {"title": "two"}), 1.5)
            self.assertEqual(se.read_json(f), {"title": "one"})
            self.alone(f)


if __name__ == "__main__":
    unittest.main()
