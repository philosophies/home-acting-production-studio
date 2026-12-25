"""Disposable Windows puller and playback tests. VP_TEST_PY names the pipeline interpreter."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "selftape")]
import rogqueue as q
import studio_jobs as sj
with patch.dict(sys.modules, numpy=Mock(), soundfile=Mock()):
    import app


@unittest.skipUnless(os.name == "nt", "Windows puller")
class Recovery(unittest.TestCase):
    def setUp(self):
        import rog_puller as puller
        self.p = puller
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.enterContext(patch.multiple(q, QROOT=str(root / "queue"), DATA=str(root / "data")))
        self.enterContext(patch.multiple(puller, CACHE=str(root / "cache"), log=Mock()))
        Path(puller.CACHE).mkdir()
        self.script = root / "data/animate/fixture/script.txt"
        self.script.parent.mkdir(parents=True)
        self.script.write_text("[frame.png | A center]\nA: Hello.\n")
        self.jid = q.submit("animate_voices", {"project": "fixture"}, {})
        self.job = puller.claim()
        self.folder = Path(self.job["_dir"])

    def test_process_exit_during_claim_copy_and_cache(self):
        # Exit without cleanup at the same boundaries as the rehearsal puller.
        # No actual renderer starts. Each new process points only at this fixture.
        child = """
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path('pipeline').resolve()))
import rog_puller as p
p.CACHE = os.environ['TEST_CACHE']
p.log = p.beat = p.keep_awake = lambda *a, **k: None
j = p.claim()
assert j['id'] == os.environ['TEST_JOB']
stage = sys.argv[1]
if stage == 'claim':
    os._exit(71)
if stage == 'copy':
    p.snapshot = lambda root: os._exit(72)
class StandIn:
    def ensure(self):
        os._exit(73)
j['_label'] = 'fixture'
p.run_job(j, StandIn())
"""
        self.p.move(self.job, "waiting")
        env = dict(os.environ, VP_ROG_QUEUE=q.QROOT, VP_DATA=q.DATA,
                   TEST_CACHE=self.p.CACHE, TEST_JOB=self.jid)
        for code, stage in enumerate(("claim", "copy", "cached"), 71):
            with self.subTest(stage=stage):
                exit_code = subprocess.run([sys.executable, "-B", "-c", child, stage],
                                           cwd=ROOT, env=env, timeout=15).returncode
                self.assertEqual(exit_code, code)
                self.assertEqual(q.find(self.jid)[0], "running")
                self.assertEqual(self.p.recover_running(), [])
                self.assertEqual(self.p.recover_running(), [])
                self.assertEqual(q.find(self.jid)[0], "waiting")
                job = q.load_job(q.find(self.jid)[1])
                self.assertEqual(sum(h["event"] == "recovered" for h in job["history"]), code - 70)
                self.assertEqual((Path(job["_dir"]) / "in/animate/fixture/script.txt").read_bytes(),
                                 self.script.read_bytes())

    def test_restart_once_keeps_inputs_and_chunks(self):
        cache = Path(self.p.CACHE) / self.jid
        cache.mkdir()
        (cache / ".snapshot.json").write_text("{}")
        (cache / "chunk").write_bytes(b"complete")
        self.job["steps_done"] = [0]
        q.save_job(self.job)
        for _ in range(2):
            self.assertEqual(self.p.recover_running(), [])
        self.assertEqual(q.find(self.jid)[0], "waiting")
        job = self.p.claim()
        self.assertIsNone(self.p.claim())
        self.assertEqual(job["steps_done"], [0])
        self.assertEqual(sum(h["event"] == "recovered" for h in job["history"]), 1)
        self.assertEqual((cache / "chunk").read_bytes(), b"complete")
        self.assertEqual((self.folder / "in/animate/fixture/script.txt").read_bytes(), self.script.read_bytes())

    def test_surviving_child_excludes_restart(self):
        child = self.p.launch_step(self.jid, [sys.executable, "-B", "-c", "import time;time.sleep(30)"])
        try:
            self.assertEqual(self.p.recover_running(), [self.jid])
            self.assertIsNone(self.p.recover_running(wait_for_renderer=True))
            self.assertEqual(q.find(self.jid)[0], "running")
        finally:
            child.terminate()
            child.wait(timeout=10)
        self.assertEqual(self.p.recover_running(), [])
        self.assertEqual(q.find(self.jid)[0], "waiting")

    def test_unknown_owner_stop_and_missing_checkpoint_are_held(self):
        for record in ({"puller_host": "other-host"}, {"puller_host": None}, {"steps_done": [0]}):
            q.save_job(self.job | record)
            self.assertEqual(self.p.recover_running(), [self.jid])
        q.save_job(self.job)
        (self.folder / "stop").touch()
        self.assertEqual(self.p.recover_running(), [self.jid])
        self.assertEqual(q.find(self.jid)[0], "running")

    def test_completed_job_only_finishes_rename(self):
        self.job["result"] = {"files": [], "finished": q.now()}
        q.history(self.job, "done")
        q.save_job(self.job)
        self.assertEqual(self.p.recover_running(), [])
        self.assertEqual(q.find(self.jid)[0], "done")
        self.assertIsNone(self.p.claim())


class Preview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.multiple(app, PIPE=str(self.root), ACTOR="fixture", _sj=sj))
        self.enterContext(patch.multiple(sj, HERE=str(self.root), JROOT=str(self.root / "jobs")))
        self.take = self.root / "actors/fixture/takes/demo.mp4"
        self.take.parent.mkdir(parents=True)
        self.out = self.take.parents[1] / "analysis/demo.preview.mp4"
        self.h = app.H.__new__(app.H)
        self.h.path = "/api/takes/preview"
        self.h.command = "POST"
        self.h.headers = {"Host": "127.0.0.1", "Sec-Fetch-Site": "same-origin"}      # what a browser sends from the Studio's own page
        self.h.connection = Mock()
        self.h.refuse = lambda code, message: (code, {"error": message})
        self.h.authed = lambda: True
        self.h.send = lambda code, data: (code, data)
        self.h.body = lambda: b'{"id":"demo"}'

    def test_preview_is_authenticated_and_deduplicated(self):
        # Installed layout checks the registry even before the first project exists.
        pipeline = self.root / "pipeline"
        pipeline.mkdir()
        (self.root / "selftape").mkdir()
        (self.root / "selftape/productions.py").touch()
        sj.Q.release_guard().check(pipeline, {"kind": "take_preview", "clip": "demo"})
        with self.assertRaisesRegex(ValueError, "registry"):
            sj.Q.release_guard().check(pipeline, {"kind": "put_in_set", "clip": "demo"})
        self.take.write_bytes(b"fixture")
        self.h.authed = lambda: False
        self.assertEqual(self.h.do_POST()[0], 401)
        self.h.authed = lambda: True
        with patch.dict(sys.modules, productions=Mock()) as modules:
            code, receipt = self.h.do_POST()
            self.assertEqual(code, 200)
            self.assertEqual(self.h.do_POST()[1]["id"], receipt["id"])
            modules["productions"].reserve_casting_take.assert_not_called()
        self.assertEqual(len(sj.jobs("waiting")), 1)
        self.assertEqual(sj.commands(sj.read(sj.jobs("waiting")[0])),
                         [["actor.py", "preview", "fixture", "demo"]])

    def render(self):
        worker = os.environ.get("VP_TEST_PY")
        if not worker:
            self.skipTest("Set VP_TEST_PY for the real FFmpeg integration")
        code = "import actor,sys;actor.ACTORS=sys.argv.pop(1);actor.main()"
        return subprocess.run([worker, "-B", "-c", code, str(self.root / "actors"),
                               "preview", "fixture", "demo"], cwd=ROOT / "pipeline",
                              env=dict(os.environ, VP_ROOT=str(self.root), VP_DATA=str(self.root)),
                              capture_output=True, timeout=45)

    def test_hevc_copy_preserves_audio_and_original(self):
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=320x240:rate=24:duration=1", "-f", "lavfi", "-i",
                        "sine=duration=1", "-c:v", "libx265", "-x265-params", "pools=2:log-level=error",
                        "-c:a", "aac", str(self.take)], check=True)
        original = self.take.read_bytes()
        result = self.render()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(original, self.take.read_bytes())
        self.assertTrue(self.out.samefile(app.media_path(app.take_info(str(self.take), True)["preview"])))
        self.assertFalse((self.take.parents[1] / "casting").exists())
        codec = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=codec_name,pix_fmt,nb_frames", "-of", "csv=p=0", str(self.out)])
        self.assertEqual(codec.strip(), b"h264,yuv420p,24")
        def audio(f):
            return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(f),
                "-map", "0:a:0", "-c", "copy", "-f", "hash", "-"])
        self.assertEqual(audio(self.out), audio(self.take))
        stamp = self.out.stat().st_mtime_ns
        self.assertEqual(self.render().returncode, 0)
        self.assertEqual(self.out.stat().st_mtime_ns, stamp)

    def test_broken_video_publishes_nothing(self):
        self.take.write_bytes(b"broken")
        self.assertNotEqual(self.render().returncode, 0)
        self.assertFalse(self.out.exists())
        self.assertFalse(Path(str(self.out) + ".part").exists())
        self.assertEqual(self.take.read_bytes(), b"broken")
