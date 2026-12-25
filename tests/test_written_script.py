"""Scripts as people write them: a title page, a list of characters, names that aren't in the Library."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "selftape"))
import app
import script_import as si

SAMPLE = (ROOT / "tests" / "sample_script.txt").read_text("utf8")
who = lambda t: [(l["who"], l["spoken"]) for l in app.parse_script(t)["lines"]]


class Written(unittest.TestCase):
    def check_sample(self, text):
        p = si.plan(app, {"text": text, "cartoon": True})
        self.assertEqual((p["title"], p["characters"], p["issue"], p["skipped"]), ("The Umbrella Desk", ["GREG", "DENNIS"], "", []))
        lines = [l for s in p["shots"] for l in s["lines"]]
        self.assertEqual(len(lines), 18)
        self.assertEqual(lines[0]["text"], "It flew off with my sandwich. Not dropped\u2014recruited.")
        self.assertEqual({s["place"] for s in p["shots"]}, {"A small lost-property office. One lamp. No windows."})
        self.assertIn("holding a broken umbrella", p["about"]["GREG"])
        self.assertTrue(p["header"].replace("Title: ", "").startswith("The Umbrella") and p["header"].endswith("No windows."))

    def test_sample(self):
        self.check_sample(SAMPLE)
        self.check_sample(SAMPLE.replace("* ", ""))                                  # Word drops the bullets
        self.check_sample(SAMPLE.replace("\n", "\r\n"))
        self.check_sample("\n\n".join(l for l in SAMPLE.split("\n\n")[0].splitlines()) + "\n\n" + "\n\n".join(SAMPLE.split("\n\n")[1:]))
        self.check_sample(SAMPLE.replace("Title:", "**Title:**").replace("\nGREG\n", "\n**GREG**\n"))
        self.check_sample(SAMPLE.replace("Title: ", "", 1))                          # just the title, no label
        self.check_sample(SAMPLE.replace("SCENE START\n\n", ""))

    def test_no_words_lost(self):
        for t, want in [
            ("Characters: Greg, Dennis\n\nGREG: Hi.", [("GREG", "Hi.")]),
            ("Characters:\nGREG: tired\nDENNIS: calm\n\nGREG: Hi.\nNURSE: Next!", [("GREG", "Hi."), ("NURSE", "Next!")]),
            ("Characters:\nGREG: tired\n\nNURSE: Next!", [("NURSE", "Next!")]),
            ("CHARACTERS\nGREG\nDENNIS\n\nGREG\nHi.\nDENNIS\nBye.", [("GREG", "Hi."), ("DENNIS", "Bye.")]),
            ("Setting: A desk\nGREG: Hi.", [("GREG", "Hi.")]),
            ("Setting:\nA desk\n\nGREG\nHi.", [("GREG", "Hi.")]),
            ("TIME: I never stop.\nGREG: Oh.\nTIME: Never.", [("TIME", "I never stop."), ("GREG", "Oh."), ("TIME", "Never.")]),
            ("GREG: Hi.\nSETTING: is my name", [("GREG", "Hi."), ("SETTING", "is my name")]),
            ("THE LAST BUS\nby Jo\n\nGREG\nHi.", [("GREG", "Hi.")]),
            ("GREG\nHi.", [("GREG", "Hi.")]), ("Maya: Hi.\nJonah: Hey.", [("MAYA", "Hi."), ("JONAH", "Hey.")]),
        ]:
            self.assertEqual(who(t), want, t)
        self.assertEqual(app.scene_title("THE LAST BUS\nby Jo\n\nGREG\nHi."), "THE LAST BUS")
        self.assertEqual(app.scene_title("GREG\nHi.", ["GREG"]), "Greg")

    def test_long_direction(self):
        t = "GREG\n(" + "very slowly " * 12 + ")\nHi."
        p = si.plan(app, {"text": t, "cartoon": True})
        self.assertFalse(p["issue"])
        self.assertLessEqual(len(p["shots"][0]["lines"][0]["note"]), 60)

    def test_names_are_kept(self):
        lib = {"characters": [{"key": k, "voice": "@" + k} for k in ("dad", "uncle")]}
        with tempfile.TemporaryDirectory() as tmp, patch.multiple(app, ANIM=tmp, rog_queue=lambda: None, placing=lambda n: set(), library=lambda: lib):
            data = {"title": "W", "text": SAMPLE, "cartoon": True, "mapping": {"GREG": "dad", "DENNIS": "uncle"}}
            name = si.create(app, data, si.plan(app, data), {"dad", "uncle"})["id"]
            i = app.make_info(name)
            self.assertEqual((i["roles"], i["shotlist"][0]["where"]), ({"GREG": "dad", "DENNIS": "uncle"}, "draw"))
            self.assertTrue(i["front"].startswith("Title: The Umbrella"))
            shots = [{"who": ["dad"], "lines": [{"who": "dad", "text": "Hi."}]}]
            app.make_board(name, {"shots": shots})                                   # an ordinary save leaves them alone
            self.assertEqual(app.make_info(name)["roles"], i["roles"])
            app.make_board(name, {"shots": shots, "roles": {"Bob": "dad"}, "front": ""})
            self.assertEqual((app.make_info(name)["roles"], app.make_info(name)["front"]), ({"BOB": "dad"}, ""))
            with self.assertRaises(ValueError):
                app.make_board(name, {"shots": shots, "roles": {"BOB": "../x"}})


if __name__ == "__main__":
    unittest.main()
