"""Line Check: the words that were really said go in, what she is told about them comes out.
A rehearsal can be heard three ways: only her (headphones on), her and the reader (out loud), or her with a slip in it."""
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "selftape"))
import app

BOAT = [("CAPTAIN", "The paper boat is sinking."), ("LILY", "Then we need a bigger spoon."), ("CAPTAIN", "Nobody packed a spoon."), ("LILY", "I found one under the anchor.")]


def check(said, lines=BOAT, me="LILY"):
    """said: the words as heard, in order; one every 0.4 seconds."""
    heard = [(w, round(i * .4, 2), round(i * .4 + .3, 2)) for i, w in enumerate(said.split())]
    return app.check_take(None, [{"who": w, "text": t, "spoken": t} for w, t in lines], me, heard=heard)


def wrong(result):
    return [[w["w"] for w in r["words"] if w["s"] != "ok"] for r in result["lines"] if r["mine"]]


class Lines(unittest.TestCase):
    def test_only_her_voice(self):
        r = check("Then we need a bigger spoon. I found one under the anchor.")
        self.assertEqual((r["perfect"], r["her_lines"], r["accuracy"], wrong(r)), (2, 2, 1, [[], []]))
        self.assertFalse(r["heard_reader"])          # nobody else was heard, so there is no pick-up to measure either
        self.assertIsNone(r["pickup_avg"])

    def test_the_reader_heard_too(self):
        r = check(" ".join(t for _, t in BOAT))
        self.assertEqual((r["perfect"], r["accuracy"], r["heard_reader"]), (2, 1, True))
        self.assertAlmostEqual(r["pickup_avg"], .1)

    def test_a_word_left_out(self):
        self.assertEqual(wrong(check("Then we need a spoon. I found one under the anchor.")), [["bigger"], []])
        self.assertEqual(wrong(check("The paper boat is sinking. Then we need a bigger. Nobody packed a spoon. I found one under the anchor.")), [["spoon"], []])

    def test_a_line_left_out(self):
        self.assertEqual(wrong(check("Then we need a bigger spoon.")), [[], "i found one under the anchor".split()])
        self.assertEqual(wrong(check("")), ["then we need a bigger spoon".split(), "i found one under the anchor".split()])

    def test_another_word_and_one_too_many(self):
        r = check("Then we want a bigger spoon. I found one right under the anchor.")
        self.assertEqual([(w["w"], w["said"]) for w in r["lines"][1]["words"] if w["s"] == "changed"], [("need", "want")])
        self.assertEqual((r["lines"][3]["added"], r["perfect"]), (["right"], 0))

    def test_every_word_she_says_counts(self):
        # Few different words, so the reader and she share most of them: the scenes where matching goes wrong.
        rnd = random.Random(5)
        for n in range(400):
            lines = [(rnd.choice(["ANN", "BOB"]), " ".join(rnd.choice("oh no yes you know the boat spoon".split()) for _ in range(rnd.randint(1, 6)))) for _ in range(rnd.randint(1, 9))]
            hers = " ".join(t for w, t in lines if w == "ANN")
            for said in (hers, " ".join(t for _, t in lines)):
                r = check(said, lines, "ANN")
                self.assertEqual(r["perfect"], r["her_lines"], (n, lines, said, wrong(r)))

    def test_a_long_play(self):
        lines = [("ANN" if i % 2 else "BOB", f"line {i} of the long play we do tonight") for i in range(600)]
        self.assertEqual(check(" ".join(t for w, t in lines if w == "ANN"), lines, "ANN")["accuracy"], 1)


if __name__ == "__main__":
    unittest.main()
