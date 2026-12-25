"""Taking turns on the graphics card: drawing, voices and renders share one lock."""
import os, subprocess, sys, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "selftape")]
import card, voice_worker

HOLD = "import sys,time; sys.path.insert(0,sys.argv[1]); import voice_worker as v; f=v.acquire_gpu(sys.argv[2]); print('held',flush=True)\nt=time.time()\nwhile time.time()-t<float(sys.argv[3]) and not v.render_waiting(sys.argv[2]): time.sleep(.1)\n"


@unittest.skipUnless(os.name == "nt", "Windows locks")
class Card(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.q = t.name; os.mkdir(os.path.join(self.q, "jobs"))

    def holder(self, seconds, code=HOLD):
        p = subprocess.Popen([sys.executable, "-B", "-c", code, str(ROOT / "selftape"), self.q, str(seconds)], stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.stdout.close); self.addCleanup(p.stdout.read); self.addCleanup(p.wait);      # read: python.exe may only be a launcher, so also wait for the program it started to let go of the lock
        self.addCleanup(p.kill); self.assertEqual(p.stdout.readline().strip(), "held"); return p

    def test_no_queue_means_no_waiting(self):
        with card.Turn(os.path.join(self.q, "none")) as mine: self.assertTrue(mine)

    def test_voices_wait_for_drawing_and_get_it_back(self):
        with card.Turn(self.q, 0) as mine:
            self.assertTrue(mine); self.assertIsNone(voice_worker.acquire_gpu(self.q, 0))
        f = voice_worker.acquire_gpu(self.q, 0); self.assertIsNotNone(f); f.close()

    def test_an_idle_voice_worker_steps_aside(self):
        self.holder(20); t = time.monotonic()
        with card.Turn(self.q, 10) as mine: self.assertTrue(mine)
        self.assertLess(time.monotonic() - t, 5); self.assertFalse(voice_worker.render_waiting(self.q))

    def test_a_busy_card_is_left_alone(self):
        self.holder(20, HOLD.replace("and not v.render_waiting(sys.argv[2])", ""))
        with card.Turn(self.q, 1) as mine: self.assertFalse(mine)
        self.assertFalse(os.path.exists(os.path.join(self.q, card.WANTED)))

    def test_an_old_request_is_ignored(self):
        p = os.path.join(self.q, card.WANTED); Path(p).write_text("1"); self.assertTrue(voice_worker.render_waiting(self.q))
        os.utime(p, (time.time() - 60,) * 2); self.assertFalse(voice_worker.render_waiting(self.q))


if __name__ == "__main__":
    unittest.main()
