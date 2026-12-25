"""Work finished while the cartoon was being changed is kept; directions are read as they are meant; what the script says happens isn't lost."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "selftape"), str(ROOT / "pipeline")]
import acting
import app
import rogqueue as Q
import script_import
import stage_job

A = "MOM = a warm voice\nDAD = a low voice\n\n[one.png | MOM center]\nMOM: Hello.\nMOM: Bye.\n\n[two.png | DAD center]\nDAD: Mine.\n"
END = "\n"


class Kept(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.top = Path(t.name).resolve()
        self.data, self.q = self.top / "data" / "pipeline", self.top / "q"
        self.live, self.job = self.data / "animate/film", self.q / "done/job1"
        for d in (self.live, self.job / "in/animate/film"):
            for s in ("art", "voices", "lines", "shots", "work"):
                (d / s).mkdir(parents=True)
            (d / "script.txt").write_text(A, "utf8")
            (d / "make.json").write_text('{"title": "Film", "owner": "performer"}', "utf8")
            for p in ("one", "two"):
                (d / f"art/{p}.png").write_bytes(p.encode())
        out = self.job / "out/animate/film"
        for rel in ("voices/MOM.wav", "voices/MOM.txt", "voices/DAD.wav", "voices/DAD.txt", "lines/001.wav", "lines/002.wav", "lines/003.wav",
                    "shots/shot_01.mp4", "shots/shot_02.mp4", "film_final.mp4"):
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            (out / rel).write_bytes(b"made " + rel.encode())
        for n, v in (("DATA", str(self.data)), ("QROOT", str(self.q))):
            p = patch.object(Q, n, v)
            p.start()
            self.addCleanup(p.stop)
        for s in Q.STATES + ("archive",):
            (self.q / s).mkdir(exist_ok=True)
        import socket
        guard = Q.release_guard()
        self.j = {"id": "job1", "kind": "animate_make", "project": "film", "opts": {}, "origin": {"host": socket.gethostname()}, "history": [],
                  "source_revision": guard.revision(self.live), "inputs": guard.input_files(self.job / "in", "film")}
        (self.job / "job.json").write_text(json.dumps(self.j), "utf8")

    def has(self):
        return sorted(p.relative_to(self.live).as_posix() for p in self.live.rglob("*") if p.is_file() and p.parent.name in ("voices", "lines", "shots") or p.name.endswith("_final.mp4"))

    def test_unchanged(self):
        Q.collect()
        self.assertIn("film_final.mp4", self.has())
        self.assertTrue((self.q / "archive/job1").is_dir())

    def test_a_change_keeps_what_fits(self):
        # the shots change places, one of Mom's lines is rewritten, and Dad's shot stays as it was
        (self.live / "script.txt").write_text("MOM = a warm voice\nDAD = a low voice\n\n[two.png | DAD center]\nDAD: Mine.\n\n[one.png | MOM center]\nMOM: Hello.\nMOM: See you.\n", "utf8")
        Q.collect()
        self.assertEqual(self.has(), ["lines/001.wav", "lines/002.wav", "shots/shot_01.mp4", "voices/DAD.txt", "voices/DAD.wav", "voices/MOM.txt", "voices/MOM.wav"])
        self.assertEqual((self.live / "lines/001.wav").read_bytes(), b"made lines/003.wav")          # Dad's line, at its new number
        self.assertEqual((self.live / "lines/002.wav").read_bytes(), b"made lines/001.wav")
        self.assertEqual((self.live / "shots/shot_01.mp4").read_bytes(), b"made shots/shot_02.mp4")
        kept = json.loads((self.q / "archive/job1/job.json").read_text("utf8"))
        self.assertEqual(kept["kept"], "2 voice lines and 1 shot")
        self.assertFalse((self.q / "failed/job1").exists())

    def test_nothing_of_hers_is_replaced(self):
        (self.live / "script.txt").write_text(A.replace("a low voice", "a squeaky voice"), "utf8")       # another voice for Dad
        (self.live / "lines/001.wav").write_bytes(b"her own")
        Q.collect()
        self.assertEqual((self.live / "lines/001.wav").read_bytes(), b"her own")
        self.assertEqual((self.live / "lines/002.wav").read_bytes(), b"made lines/002.wav")
        self.assertFalse((self.live / "lines/003.wav").exists())
        self.assertFalse((self.live / "voices/DAD.wav").exists())
        self.assertEqual(list((self.live / "shots").iterdir()), [])                                        # both have other audio now

    def test_nothing_fits(self):
        (self.live / "script.txt").write_text("CAT = a purr\n\n[new.png | CAT center]\nCAT: Meow.\n", "utf8")
        Q.collect()
        self.assertEqual(self.has(), [])
        self.assertIn("Withheld", json.loads((self.q / "failed/job1/job.json").read_text("utf8"))["error"])

    def test_a_voice_changed_meanwhile(self):
        """Nothing in the script changes when a saved voice does, so the old voice came home as if it were the new one."""
        self.j["created"] = "2026-12-24T09:42:32+00:00"
        (self.job / "job.json").write_text(json.dumps(self.j), "utf8")
        (self.live / "work/voices-changed.json").write_text(json.dumps({"DAD": time.time() + 9e7, "MOM": 1.0}), "utf8")      # Mom's was before the job
        Q.collect()
        self.assertEqual(self.has(), ["lines/001.wav", "lines/002.wav", "shots/shot_01.mp4", "voices/MOM.txt", "voices/MOM.wav"])

    def test_a_voice_changed_just_before(self):
        """Another voice, then Make the voices within the same second: the job already speaks with the new one."""
        for asked, changed in ((1000.9, 1000.2), (1000.2, 1000.9)):
            j = self.j | {"created": "1970-01-01T00:16:40+00:00", "asked": asked}
            (self.live / "work/voices-changed.json").write_text(json.dumps({"DAD": changed}), "utf8")
            self.assertEqual(Q.voices_changed(j), {"DAD"} if changed > asked else set())

    def test_the_pose_alone(self):
        """The commonest change of all: only scene.json is different, so every voice, line and shot still fits."""
        (self.live / "scene.json").write_text('{"shots": []}', "utf8")
        Q.collect()
        self.assertEqual(len([f for f in self.has() if f.startswith(("lines", "shots"))]), 5)


class DrawnMeanwhile(unittest.TestCase):
    def run_it(self, changes):
        """render() with a cartoon that is changed during the first so many rounds. Returns the shots drawn and the film's record."""
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        d = Path(t.name) / "animate/film"
        (d / "work").mkdir(parents=True)
        (d / "script.txt").write_text(A, "utf8")
        drew, left = [], [changes]

        def plan(project):
            text = (d / "script.txt").read_text("utf8")
            return str(d), [({"id": "s1"}, {}, "same"), ({"id": "s2"}, {}, text)]

        def draw(work, shot, p, key):
            drew.append(shot["id"])
            if left[0]:
                left[0] -= 1
                (d / "script.txt").write_text(A + "# " + str(left[0]) + END, "utf8")
            for e in (".mp4", ".wav"):
                Path(work, shot["id"] + e).write_bytes(b"x")
            Path(work, shot["id"] + ".json").write_text(json.dumps({"key": key, "frames": 1}), "utf8")
            return {"key": key}

        def join(work, done):
            tmp = Path(work, "film.making")
            tmp.mkdir(exist_ok=True)
            (tmp / "film.mp4").write_bytes(b"film")
            return str(tmp), 1.0
        with patch.object(stage_job, "HERE", t.name), patch.object(stage_job, "plan", plan), patch.object(stage_job, "draw", draw), \
                patch.object(stage_job, "join", join), patch.object(stage_job, "SETTLE", 0), patch.object(stage_job, "say", lambda *a: None), patch.dict(os.environ, {"VP_STAGE_JOB": "{}"}):
            stage_job.render("film")
        return drew, json.loads((d / "work/stage/film.json").read_text("utf8")), stage_job.release_guard.revision(d)

    def test_only_the_change_is_drawn_again(self):
        drew, film, now = self.run_it(1)
        self.assertEqual(drew, ["s1", "s2", "s2"])                 # changed after shot 2 was planned: only that one is drawn again
        self.assertEqual(film["revision"], now)

    def test_never_ending_changes(self):
        with self.assertRaisesRegex(ValueError, "finished shots are kept"):
            self.run_it(99)


class Directions(unittest.TestCase):
    def test_phrases(self):
        w = lambda note: (acting.written({"note": note}) or (None,))[0]
        for note, want in (("shaking her head", None), ("kind of annoyed", "annoyed"), ("screaming with joy", "excited"), ("not happy", None),
                           ("not angry, just sad", "sad"), ("his voice shaking", "scared"), ("shouting", "angry"), ("kindly", "happy"),
                           ("trying not to laugh", "happy"), ("shouting angrily", "angry"), ("not stopping", "annoyed"), ("very sad", "sad")):
            self.assertEqual(w(note), want, note)

    def test_the_helper_decides_unclear_ones(self):
        line = lambda note: {"who": "mom", "text": "Fine.", "note": note, "shot": "0"}
        with patch.object(acting, "ask", lambda *a: {0: ("worried", 2), 1: ("worried", 2), 2: ("worried", 2)}):
            got = [c["feel"][0][1] for c in acting.helped(app, [line("furious"), line("not happy"), line("laughing, then crying")])]
        self.assertEqual(got, ["angry", "worried", "worried"])


class Action(unittest.TestCase):
    TEXT = "INT. KITCHEN\n\nMia hides a key.\n\nMIA\nHello?\n\nShe listens.\n\nBEN\nHi.\n\nHe leaves.\n\nEXT. GARDEN\n\nMia buries the key.\n\nCUT TO:\n\nINT. HALL\n\nBEN\nWhere is it?\n"

    def test_kept_with_the_shots(self):
        p = script_import.plan(app, {"text": self.TEXT, "cartoon": True, "silent": True})
        self.assertEqual([(s["action"], s["who"], len(s["lines"])) for s in p["shots"]],
                         [("Mia hides a key. She listens. He leaves.", ["MIA", "BEN"], 2), ("Mia buries the key.", ["MIA"], 0), ("", ["BEN"], 1)])
        self.assertEqual(p["skipped"], [])
        p = script_import.plan(app, {"text": self.TEXT, "cartoon": True})
        self.assertEqual((len(p["shots"]), p["skipped"]), (2, ["EXT. GARDEN"]))

    def test_a_script_with_a_title_page(self):
        p = script_import.plan(app, {"text": (ROOT / "tests/sample_script.txt").read_text("utf8"), "cartoon": True, "silent": True})
        self.assertIn("GREG lays a bent green umbrella", p["shots"][0]["action"])
        self.assertTrue(all(s["lines"] for s in p["shots"]))

    def test_a_mug_does_not_come_and_go(self):
        people = {"dad": {"poses": ["shrug", "explain", "ready", "crossed", "talk", "chin"], "holding": ["shrug", "explain"]}}
        S = app.scene_mod()
        with patch.object(S, "cast", lambda pipe: people):
            line = lambda pose: {"who": "GREG", "text": "One two three four.", "pose": pose, "feel": [[0, "neutral", 2]]}
            shots = [{"lines": [line("shrug"), line("crossed"), line("explain")]}, {"lines": [line("shrug"), line("explain")]}]
            script_import.fits(app, shots, {"GREG": "dad"})
        self.assertFalse({"shrug", "explain"} & {l["pose"] for l in shots[0]["lines"]})
        self.assertEqual([l["pose"] for l in shots[1]["lines"]], ["shrug", "explain"])


class Finished(unittest.TestCase):
    def test_drawn_film_in_the_list_and_after_a_new_name(self):
        app.ascript(), app.scene_mod()
        with tempfile.TemporaryDirectory() as t, patch.object(app, "ANIM", t), patch.object(app, "PIPE", os.path.dirname(t)), \
                patch.object(app, "library", lambda: {"characters": [], "backgrounds": []}):
            d = Path(t) / "one"
            (d / "work/stage").mkdir(parents=True)
            (d / "script.txt").write_text(app.BOARD_HEAD, "utf8")
            (d / "make.json").write_text('{"title": "One", "owner": "performer"}', "utf8")
            app.make_board("one", {"shots": [{"who": ["mom"], "lines": [], "action": "She waits."}]})
            (d / "work/stage/film.mp4").write_bytes(b"x")
            (d / "work/stage/film.json").write_text(json.dumps({"revision": app.cartoon_revision("one")}), "utf8")
            item = app.make_list()[0]
            self.assertTrue(item["film_current"])
            self.assertTrue(item["film"].endswith("one/work/stage/film.mp4"))
            app.make_save_script("one", None, "Another name")
            self.assertTrue(app.make_list()[0]["film_current"])
            self.assertEqual(app.make_info("one")["shotlist"][0]["action"], "She waits.")
            app.make_board("one", {"shots": [{"image": "shot1.png", "who": ["dad"], "lines": []}]})       # an older page: the note stays
            self.assertEqual(app.make_info("one")["shotlist"][0]["action"], "She waits.")
            self.assertFalse(app.make_list()[0]["film_current"])


if __name__ == "__main__":
    unittest.main()
