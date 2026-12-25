"""Offline HTTP handler regressions. No server, microphone, model or job runner."""
import errno
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "selftape"))
with patch.dict(sys.modules, numpy=Mock(), soundfile=Mock()):
    import app

VIDEO = "/api/takes/upload"
AUDIO = "/api/upload"


class Uploads(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for override in (patch.object(app, "PIPE", str(self.root)),
                         patch.object(app, "TAKES", str(self.root)),
                         patch.object(app, "ACTOR", "fixture"),
                         patch.object(app.threading, "Thread")):
            self.worker = override.start()
            self.addCleanup(override.stop)

    def post(self, path, size, data=b"abc"):
        h = app.H.__new__(app.H)
        h.path = path
        h.headers = {"Content-Length": str(size)}
        h.rfile, h.wfile, h.connection = io.BytesIO(data), io.BytesIO(), Mock()
        h.authed = lambda: True
        h.send = lambda status, response: (status, response)
        return h.do_POST()

    def assert_unpublished(self):
        self.worker.assert_not_called()
        self.assertFalse([p for p in self.root.rglob("*") if p.is_file()])

    def test_short_body(self):
        for path in (AUDIO, VIDEO):
            for length in (1, 5, 9):
                with self.subTest(path=path, length=length):
                    status, result = self.post(path, 10, b"x" * length)
                    self.assertEqual(status, 400)
                    self.assertNotIn("id", result)
                    self.assert_unpublished()

    def test_invalid_sizes(self):
        for path in (AUDIO, VIDEO):
            for size in (0, -1, "invalid", app.MAX_UPLOAD + 1):
                with self.subTest(path=path, size=size):
                    self.assertEqual(self.post(path, size, b"")[0],
                                     413 if size == app.MAX_UPLOAD + 1 else 400)
                    self.assert_unpublished()
        with self.assertRaises(ValueError):
            app.receive_take(io.BytesIO(), 0, "mp4", None)

    def test_storage_errors(self):
        original = open
        for path in (AUDIO, VIDEO):
            for stage in ("reserve", "write", "publish", "permission"):
                with self.subTest(path=path, stage=stage):
                    full = OSError(errno.ENOSPC, "private details")

                    def failing_open(*args):
                        if stage == "reserve":
                            raise full
                        if stage == "permission":
                            raise PermissionError("private details")
                        f = original(*args)
                        f.write = Mock(side_effect=full)
                        return f

                    failure = (patch.object(app.os, "rename", side_effect=full)
                               if stage == "publish" else patch.object(app, "open", failing_open, create=True))
                    with failure:
                        status, result = self.post(path, 3)
                    self.assertEqual(status, 500 if stage == "permission" else 507)
                    self.assertIn("Keep your original", result["error"])
                    if stage != "permission":
                        self.assertIn("storage is full", result["error"])
                    self.assertNotIn("private details", result["error"])
                    self.assertNotIn("Wi-Fi", result["error"])
                    self.assert_unpublished()

    def test_complete_uploads_preserve_bytes_and_previous_takes(self):
        data = b"x" * (2**20 + 11)
        for path in (AUDIO, VIDEO):
            status, result = self.post(path, len(data), data)
            self.assertEqual(status, 200)
            name = result["id"]
            target = self.root / name if path == AUDIO else Path(app.adir("takes", name + ".mp4"))
            self.assertEqual(self.post(path, 3)[0], 200)
            self.assertEqual(target.read_bytes(), data)
        self.assertEqual(self.worker.return_value.start.call_count, 2)
        self.assertFalse(list(self.root.rglob("*.uploading")))


if __name__ == "__main__":
    unittest.main()
