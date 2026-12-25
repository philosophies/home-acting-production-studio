"""Faces and gestures chosen from a script, pictures used in more than one shot, and the drawn version waiting for its voices."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "selftape"))
import acting
import app

PEOPLE = {"mom": {"poses": ["idle", "heart", "chin", "talk", "cheer", "slump", "crossed", "cheeks"], "holding": []},
          "dad": {"poses": ["explain", "shrug", "ready", "crossed", "chin", "talk", "cheeks", "neck"], "holding": ["explain", "shrug"]}}
line = lambda who, text, note="", shot="0": {"who": who, "text": text, "note": note, "shot": shot}


class Acting(unittest.TestCase):
    def setUp(self):
        p = patch.object(app.scene_mod(), "cast", lambda pipe: PEOPLE)
        p.start()
        self.addCleanup(p.stop)

    def feels(self, *lines):
        return [c["feel"][0][1:] for c in acting.quick(app, list(lines))]

    def test_directions_win(self):
        self.assertEqual(self.feels(line("mom", "Fine.", "furious"), line("mom", "Fine.", "small smile"), line("mom", "Fine.", "very sad"), line("mom", "Fine.")),
                         [["angry", 3], ["happy", 1], ["sad", 2], ["neutral", 2]])
        with patch.object(acting, "ask", lambda *a: {0: ("sad", 3), 1: ("excited", 2)}):
            got = acting.helped(app, [line("mom", "Fine.", "furious"), line("mom", "We are going out.")])
        self.assertEqual([c["feel"][0][1:] for c in got], [["angry", 3], ["excited", 2]])

    def test_gestures(self):
        said = [line("dad", f"I have something number {n} to tell you all about.", "worried") for n in range(6)]
        poses = [c["pose"] for c in acting.quick(app, said)]
        self.assertTrue(all(p in PEOPLE["dad"]["poses"] or not p for p in poses))
        self.assertFalse({"explain", "shrug"} & set(poses))                    # a mug that comes and goes
        self.assertTrue(all(a != b or not a for a, b in zip(poses, poses[1:])))      # never twice running
        calm = [c["pose"] for c in acting.quick(app, [line("mom", f"This is an ordinary thing to say number {n}.") for n in range(6)])]
        self.assertIn("", calm)
        self.assertNotIn("cheer", [c["pose"] for c in acting.quick(app, [line("mom", f"That is lovely to hear today {n}.", "small smile") for n in range(4)])])
        self.assertNotEqual(acting.quick(app, [line("mom", 'We call it "Please Do Not Call Corporate."')])[0]["pose"], "plead")
        self.assertEqual(acting.quick(app, [line("mom", "Me.")])[0]["pose"], "")

    def test_bad_requests(self):
        for bad in (None, "x", [1], [{}] * 2401):
            with self.assertRaises(ValueError):
                acting.quick(app, bad)
        self.assertEqual(acting.quick(app, []), [])
        with patch.object(app, "llm_start", side_effect=OSError), self.assertRaises(ValueError):
            acting.helped(app, [line("mom", "Hi.")])


class Pictures(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.top = Path(t.name)
        for n, v in (("ANIM", str(self.top)), ("placing", lambda name: set()), ("library", lambda: {"characters": [], "backgrounds": []})):
            p = patch.object(app, n, v)
            p.start()
            self.addCleanup(p.stop)
        for name, owner in (("one", "performer"), ("two", "performer"), ("fam", "family")):
            d = self.top / name
            for s in ("art", "lines", "voices", "shots", "work"):
                (d / s).mkdir(parents=True)
            (d / "script.txt").write_text(app.BOARD_HEAD, "utf8")
            (d / "make.json").write_text(json.dumps({"title": name, "owner": owner}), "utf8")
        self.shot = {"who": ["mom"], "where": "draw", "draw": "a hall", "lines": [{"who": "mom", "text": "Hi."}]}
        app.make_board("one", {"shots": [self.shot, self.shot]})
        self.art("one", "shot1", b"first")

    def art(self, name, stem, data):
        a = self.top / name / "art"
        (a / (stem + ".png")).write_bytes(data)
        (a / (stem + "_MOM.png")).write_bytes(b"mask" + data)
        (a / (stem + ".made.json")).write_text(json.dumps({"who": ["mom"], "bg": "", "draw": "a hall", "shot": "full", "place": "hall"}), "utf8")

    def shots(self, name):
        return app.make_info(name)["shotlist"]

    def test_same_cartoon(self):
        self.art("one", "shot2", b"second")
        (self.top / "one/art/shot2_DAD.png").write_bytes(b"old mask")
        s = self.shots("one")
        s[1]["from"] = {"cartoon": "", "image": "shot1.png"}
        app.make_board("one", {"shots": s})
        a = self.top / "one/art"
        self.assertEqual(((a / "shot2.png").read_bytes(), (a / "shot2_MOM.png").read_bytes()), (b"first", b"maskfirst"))
        self.assertFalse((a / "shot2_DAD.png").exists())
        self.assertEqual([x["pic"] for x in self.shots("one")], ["ok", "ok"])
        self.assertEqual([p.read_bytes() for p in (self.top / "one/work/_old").glob("*/art/shot2.png")], [b"second"])
        self.assertFalse(list(a.glob("*.new")))

    def test_other_cartoon_and_refusals(self):
        app.make_board("two", {"shots": [self.shot | {"from": {"cartoon": "one", "image": "shot1.png"}}]})
        self.assertEqual(self.shots("two")[0]["pic"], "ok")
        before = (self.top / "two/script.txt").read_text("utf8")
        self.art("fam", "shot1", b"theirs")
        for bad in ({"cartoon": "one", "image": "gone.png"}, {"cartoon": "one", "image": "../one/art/shot1.png"}, {"cartoon": "../one", "image": "shot1.png"},
                    {"cartoon": "fam", "image": "shot1.png"}, {"cartoon": 4, "image": 5}):
            with self.assertRaises(ValueError):
                app.make_board("two", {"shots": [self.shot | {"draw": "changed", "from": bad}]})
        self.assertEqual((self.top / "two/script.txt").read_text("utf8"), before)
        with patch.object(app, "placing", lambda name: {"shot1.png"}), self.assertRaises(ValueError):
            app.make_board("two", {"shots": [self.shot | {"from": {"cartoon": "one", "image": "shot1.png"}}]})


class Waiting(unittest.TestCase):
    def test_drawing_waits_for_voices(self):
        sj = app.studio_jobs()
        with tempfile.TemporaryDirectory() as t, patch.object(sj, "JROOT", t):
            for st in sj.STATES:
                os.makedirs(sj.path(st))
            r, j = sj.Runner(log=lambda m: None), {"id": "j1", "kind": "animate_stage", "project": "x", "wait_for": "v1"}
            sj.write(sj.path("waiting", "j1"), j)
            with patch.object(sj.Q, "find", lambda i: ("running", "")):
                self.assertFalse(r.ready(sj.path("waiting", "j1")))
            self.assertIn("make the voices", sj.read(sj.path("waiting", "j1"))["note"])
            with patch.object(sj.Q, "find", lambda i: ("archive", "")):
                self.assertTrue(r.ready(sj.path("waiting", "j1")))
            with patch.object(sj.Q, "find", lambda i: (None, None)):
                self.assertFalse(r.ready(sj.path("waiting", "j1")))
            self.assertIn("voices were cancelled", sj.read(sj.path("failed", "j1"))["error"])


if __name__ == "__main__":
    unittest.main()
