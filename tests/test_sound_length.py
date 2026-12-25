"""The length of each voice: right, quick, and measured again when the file changes."""
import os, subprocess, sys, tempfile, unittest, wave
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import animate_script as A  # noqa: E402


def sound(path, s, rate=24000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(b"\0\0" * int(s * rate))


class Lengths(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(); self.addCleanup(self.dir.cleanup); self.f = os.path.join(self.dir.name, "001.wav"); A._LENGTHS.clear()

    def test_opening_a_cartoon_starts_no_program_for_each_voice(self):
        sound(self.f, 1.5)
        with mock.patch.object(A.subprocess, "run", side_effect=AssertionError("a program was started")):
            self.assertAlmostEqual(A.seconds(self.f), 1.5, 3)
            self.assertAlmostEqual(A.seconds(self.f), 1.5, 3)

    def test_a_new_recording_is_measured_again(self):
        sound(self.f, 1.5); A.seconds(self.f); sound(self.f, 2.25)
        self.assertAlmostEqual(A.seconds(self.f), 2.25, 3)

    def test_other_kinds_of_sound_are_still_measured_and_once(self):
        m = os.path.join(self.dir.name, "001.m4a"); sound(self.f, 2)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", self.f, m], check=True)
        self.assertAlmostEqual(A.seconds(m), 2, 1)
        with mock.patch.object(A.subprocess, "run", side_effect=AssertionError("asked twice")):
            self.assertAlmostEqual(A.seconds(m), 2, 1)

    def test_a_header_that_promises_too_much(self):
        r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=1.2:r=24000", "-f", "wav", "-"], capture_output=True, check=True)
        Path(self.f).write_bytes(r.stdout)
        self.assertAlmostEqual(A.seconds(self.f), 1.2, 1)

    def test_missing_or_half_written(self):
        self.assertEqual(A.seconds(self.f), 0.0)
        Path(self.f).write_bytes(b"RIFF"); self.assertEqual(A.seconds(self.f), 0.0)
        sound(self.f, 1); self.assertAlmostEqual(A.seconds(self.f), 1, 3)


if __name__ == "__main__":
    unittest.main()
