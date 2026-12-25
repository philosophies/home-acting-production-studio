import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import animate_script as A

LONG = ("A lot of people enjoy ice skating, Mandy. It's the most popular sport in the winter Olympics. There's nothing to be ashamed of. "
        "What are all those boxes, Mandy? Aren't you supposed to be selling them for your troop?")


class Captions(unittest.TestCase):
    def check(self, text, *a):
        got = A.captions(text, *a)
        self.assertEqual(" ".join(t for *_, t in got), " ".join(text.split()))      # every word, in order
        self.assertEqual((got[0][0], got[-1][1]), (a[0], a[1]))
        for (x, y, _), (x2, *_) in zip(got, got[1:]):
            self.assertEqual(y, x2)
        self.assertTrue(all(y > x for x, y, _ in got))
        return got

    def test_long_speech_is_split(self):
        got = self.check(LONG, 2.0, 21.5)
        self.assertGreater(len(got), 4)
        self.assertLessEqual(max(len(t) for *_, t in got), A.CAPTION)
        self.assertIn("There's nothing to be ashamed of.", [t for *_, t in got])

    def test_short_line_is_one_caption(self):
        self.assertEqual(A.captions("Did you eat them all?", 1, 3), [(1, 3, "Did you eat them all?")])

    def test_follows_the_voice(self):
        n = len(LONG.split())
        heard = [i * .2 for i in range(n)]                                            # all the words early, then a long silence
        got = self.check(LONG, 0, 60, heard)
        self.assertLess(got[-1][0], n * .2)
        self.assertEqual([x for x, *_ in got], sorted(x for x, *_ in got))
        self.check(LONG, 0, 60, heard[: n // 2])                                      # words it did not catch
        self.check(LONG, 0, 60, [99.0])                                               # nothing usable: shared out by length

    def test_odd_text(self):
        for t in ("x" * 200, "a " * 90, "Wait" + "." * 60 + " what", 'He said "no." Then "yes!" and left. OK?', "\u00bfQu\u00e9 pasa? S\u00ed."):
            self.check(t.strip(), 0, 9)
        self.assertEqual(A.captions("", 0, 1), [])


if __name__ == "__main__":
    unittest.main()
