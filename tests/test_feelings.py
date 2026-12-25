"""Feelings on drawn faces: marks, how they change over time, and how a storyboard line carries them. Needs numpy only."""
import re, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import feelings, scene


class Feelings(unittest.TestCase):
    col = staticmethod(lambda rows, k: rows[:, feelings.KEYS.index(k)])

    def test_marks(self):
        self.assertEqual(feelings.mark("worried 3"), ("worried", 3))
        self.assertEqual(feelings.mark("sad"), ("sad", 2))
        for bad in ("heart", "worried 4", "worried 3 x", "", "sad three"):
            self.assertIsNone(feelings.mark(bad))

    def test_every_feeling_uses_known_names(self):
        for name, f in feelings.FEELINGS.items():
            self.assertLessEqual(set(f) - {"rest"}, set(feelings.KEYS), name)

    def test_the_menu_the_faces_and_the_drawing_agree(self):
        page = (Path(scene.__file__).resolve().parents[1] / "selftape" / "index.html").read_text("utf8")
        menu = re.search(r"const FEELS=\{(.*?)\};", page).group(1)
        self.assertEqual(re.findall(r"(\w+):'", menu), list(scene.FEELS))
        self.assertEqual(set(scene.FEELS), set(feelings.FEELINGS))

    def test_poses_alone_leave_the_face_as_it_was(self):
        self.assertIsNone(feelings.over_time([[1, "heart"]], 60, 30))

    def test_first_is_there_from_the_start_and_changes_ease(self):
        c = self.col(feelings.over_time([[1, "worried 3"], [3, "hysterical 3"]], 180, 30), "tears")
        w = self.col(feelings.over_time([[1, "worried 3"], [3, "hysterical 3"]], 180, 30), "curve")
        self.assertEqual((w[0], c[0], c[-1]), (-.5, 0, 1))
        self.assertLess(max(abs(c[1:] - c[:-1])), .2)

    def test_surprise_settles(self):
        rows = feelings.over_time([[1, "surprised 3"]], 180, 30)
        self.assertGreater(self.col(rows, "brow_in")[5], self.col(rows, "brow_in")[-1])
        self.assertEqual(tuple(rows[-1][len(feelings.KEYS):]), feelings.SHUT)

    def test_a_line_carries_them(self):
        t = scene.with_pose("I can't tell my mother.", "heart", [[0, "worried", 3], [3, "scared", 2]])
        self.assertEqual(t, "[worried 3] I can't tell [scared 2] my [heart] mother.")
        self.assertEqual(scene.with_pose("Hi there", "", [[9, "sad", 1], [0, "x]", 1], [0, "sad", 7], "sad"]), "Hi there")
        self.assertEqual(scene.with_pose("Hi there", "tada"), "Hi [tada] there")

    def test_gestures_change_within_a_line(self):
        line = {"moves": [[1, "heart"], [4, "sparkle"], [2, "nosuch"], "x", [-1, "heart"]]}
        got = scene.moves(line, ["heart", "sparkle"])
        self.assertEqual(got, [[1, "heart"], [4, "sparkle"]])
        self.assertEqual(scene.with_pose("I can't tell my mother.", "", [[4, "scared", 3]], got), "I [heart] can't tell my [scared 3] [sparkle] mother.")

    def test_a_feeling_brings_its_gesture(self):
        text = "I really did try to help. Nobody in this whole family ever listens to me, and the kitchen is on fire again."
        line = {"text": text, "feel": [[0, "worried", 1], [6, "sad", 3], [15, "hysterical", 2], [18, "hysterical", 3]]}
        got = scene.moves(line, ["idle", "slump", "headhold"])
        self.assertEqual([g for _, g in got], ["slump", "headhold"])
        self.assertTrue(9 <= got[0][0] < 15 < got[1][0], got)
        self.assertEqual(got, scene.moves(line, ["idle", "slump", "headhold"]))
        self.assertEqual(scene.moves(line, ["idle"]), [])
        self.assertEqual(scene.moves(line | {"pose": "idle"}, ["idle", "slump"]), [])
        self.assertEqual(scene.moves(line | {"moves": []}, ["idle", "slump"]), [])
        brief = {"text": text, "feel": [[0, "scared", 3], [2, "sad", 3]]}                                # over in two words: the face only
        self.assertEqual([g for _, g in scene.moves(brief, ["cheeks", "slump"])], ["slump"])
        kept = {"text": text, "feel": [[0, "worried", 3], [6, "scared", 3]]}                             # hands on the heart suit both
        self.assertEqual([g for _, g in scene.moves(kept, ["heart", "cheeks"])], ["heart"])

    def test_gestures_land_inside_a_sentence(self):
        said = ["You have got to be kidding me.", "Well, I baked a cake for the whole neighborhood today.", "Nobody in this family ever listens to a word I say.",
                "Wait. Did somebody leave the front door open last night?", "She hates when her customers overfeed the fish.", "I told the teacher that my homework flew away."]
        where = []
        for text in said:
            words = scene.spoken(text); k = scene.beat(text)
            starts = [0] + [i + 1 for i, w in enumerate(words) if w.group()[-1] in ".!?"]
            self.assertGreaterEqual(k - max(s for s in starts if s <= k), 3, text)
            self.assertLess(k, len(words) - 1, text)
            where.append(k)
        self.assertGreater(len(set(where)), 2, where)
        for text in ("", "Hi.", "Hi there", "No. Stop. Please."):
            self.assertTrue(0 <= scene.beat(text) < max(1, len(scene.spoken(text))))

    def test_props_are_put_down_for_a_whole_shot(self):
        people = {"dad": {"poses": ["explain", "ready", "slump"], "holding": ["explain"]}, "performer": {"poses": ["idle", "slump"]}, "mom": {"poses": ["slump"]}}
        rest = lambda who, **l: scene.resting({"lines": [{"who": who, "text": "I am so very sorry about it."} | l]}, who, people)
        self.assertEqual([rest("dad"), rest("dad", pose="explain"), rest("dad", pose="slump"), rest("dad", feel=[[0, "sad", 3]])], ["rest", "rest", "ready", "ready"])
        self.assertEqual([rest("performer", pose="slump"), rest("mom", pose="slump")], ["idle", "rest"])

    def test_hands_stay_full_or_free_for_a_whole_shot(self):
        people = {"dad": {"poses": ["explain", "proud", "ready", "crossed", "talk", "fists"], "holding": ["explain", "proud"]}}
        line = lambda f, **l: {"who": "dad", "text": "I really thought we agreed about the cake tonight.", "feel": [[0, f, 3]]} | l
        got = lambda *ls: {g for m in scene.gestures({"lines": list(ls)}, people) for _, g in m}
        self.assertEqual(got(*[line("angry")] * 4) & {"explain", "proud"}, set())
        self.assertLessEqual(got(line("angry", pose="explain"), line("annoyed"), line("angry")), {"explain", "proud"})      # a mug chosen by hand stays

    def test_gestures_vary_from_line_to_line(self):
        poses = ["idle", "crossed", "hips", "fists", "talk", "slump"]; people = {"performer": {"poses": poses}, "mom": {"poses": ["idle", "slump"]}}
        shot = lambda who, *fs, id="s_1": {"id": id, "lines": [{"who": who, "text": "I really thought we agreed about the cake tonight.", "feel": [[0, f, 3]]} for f in fs]}
        first = lambda s: [m[0][1] if m else None for m in scene.gestures(s, people)]
        got = first(shot("performer", "angry", "angry", "annoyed", "angry", "annoyed", "angry"))
        self.assertTrue(all(a != b for a, b in zip(got, got[1:])), got)
        self.assertGreaterEqual(len(set(got)), 3, got)
        self.assertEqual(got, first(shot("performer", "angry", "angry", "annoyed", "angry", "annoyed", "angry")))               # the same every time it is drawn
        self.assertEqual(first(shot("mom", "sad", "sad", "sad")), ["slump", None, "slump"])                                # only one fits: the face alone in between
        self.assertGreater(len({first(shot("performer", "angry", id=f"s_{n}"))[0] for n in range(12)}), 1)                      # shots don't all open alike

    def test_profile_names(self):
        import json
        p = json.loads(Path(scene.PROFILE).read_text("utf8"))
        self.assertEqual(set(p["feelings"]), set(feelings.FEELINGS) - {"neutral"})
        for g in ("headhold", "cheeks", "plead", "crossed", "slump", "cheer", "fists", "chin", "neck", "talk"):
            self.assertTrue(p["gestures"][g]["say"])
            self.assertTrue(any(g in v for v in p["feelings"].values()), g)


if __name__ == "__main__":
    unittest.main()
