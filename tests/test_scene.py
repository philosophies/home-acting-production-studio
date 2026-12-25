"""scene.json: IDs that stay with shots and lines, poses, layout, the drawn job and its safety checks. No drawing is done here."""
import json, os, shutil, struct, subprocess, sys, tempfile, unittest, wave
from pathlib import Path
from unittest.mock import Mock, patch

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "selftape"), str(REPO / "pipeline")]
with patch.dict(sys.modules, numpy=Mock(), soundfile=Mock()):
    import app
import release_guard, scene, stage_job


def png(p, w=600, h=1200):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">II", w, h))


def wav(p, seconds=1.0):
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000), w.writeframes(b"\1\0" * int(24000 * seconds))


class Scene(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.pipe = Path(t.name) / "pipeline"
        self.d = self.pipe / "animate" / "story"
        for s in ("art", "voices", "lines", "shots", "work"):
            (self.d / s).mkdir(parents=True)
        for f in ("animate_script.py", "scene.py", "stage.py", "stage_sets.py", "talk.py", "feelings.py", "library.py"):
            shutil.copy(REPO / "pipeline" / f, self.pipe / f)
        fam = self.pipe / "cast" / "family"
        for k in ("performer", "dad"):
            png(fam / k / "cutout.png")
        png(fam / "poses" / "performer_tada.png"), png(fam / "poses" / "performer_idle.png"), png(self.pipe / "cast" / "backgrounds" / "porch.png")
        w = lambda n, v: (fam / n).write_text(json.dumps(v), "utf8")
        w("talk_rig.json", {"_note": "", "performer": {}, "dad": {}}), w("body_rig.json", {"_note": "", "performer": {"poses": ["idle", "tada"]}, "dad": {}})
        w("cast.json", {"characters": {k: {"name": k, "height": h, "voice": "warm"} for k, h in (("performer", .8), ("dad", 1.0))}})
        (self.d / "script.txt").write_text(app.BOARD_HEAD, "utf8")
        (self.d / "make.json").write_text(json.dumps({"title": "Story", "owner": "performer"}), "utf8")
        for o in (patch.object(app, "PIPE", str(self.pipe)), patch.object(app, "ANIM", str(self.pipe / "animate")), patch.object(app, "CAST_DIR", str(self.pipe / "cast")),
                  patch.object(app, "MINE_DIR", str(self.pipe / "cast" / "mine")), patch.object(app, "CBG_DIR", str(self.pipe / "cast" / "backgrounds")),
                  patch.object(app, "BANK_DIR", str(self.pipe / "voicebank")), patch.object(app, "_as", False), patch.object(app, "_scene", False),
                  patch.object(app, "studio_jobs", return_value=None), patch.object(app, "rog_queue", return_value=None), patch.object(stage_job, "HERE", str(self.pipe)),
                  patch.object(stage_job, "helper", side_effect=lambda cmd, *a: json.dumps({n: [440, 440] if "tada" in n else [300, 300] for n in a}))):
            o.start()
            self.addCleanup(o.stop)

    line = staticmethod(lambda who, text, **k: {"who": who, "text": text, **k})

    def shot(self, *lines, who=("performer", "dad"), **k):
        return {"image": "", "who": list(who), "where": "bg", "bg": "porch", "framing": "full", "lines": list(lines), **k}

    def save(self, *shots):
        app.make_board("story", {"shots": list(shots)})
        return self.board()

    def board(self):
        return app.make_info("story")["shotlist"]

    def two(self):
        return self.save(self.shot(self.line("performer", "Hello there my friend", pose="tada"), self.line("dad", "Hi.")), self.shot(self.line("dad", "Bye."), who=["dad"]))

    ids = staticmethod(lambda b: [(s["id"], [l["id"] for l in s["lines"]]) for s in b])

    def test_ids_stay(self):
        b = self.two()
        first = self.ids(b)
        flat = [i for s, ls in first for i in (s, *ls)]
        self.assertEqual(len(set(flat)), 5)
        self.assertTrue(all(scene.ID.match(i) for i in flat))
        self.assertEqual(self.ids(self.save(*b)), first)                      # saving again
        self.assertEqual(self.ids(self.save(b[1], b[0])), first[::-1])        # moving a shot
        b = self.board()[::-1]
        b[0]["lines"][0]["text"] = "Goodbye."                                 # rewording a line
        b[0]["lines"].reverse()                                               # and moving it
        self.assertEqual(self.ids(self.save(*b)), [(first[0][0], first[0][1][::-1]), first[1]])

    def test_ids_copy_and_forge(self):
        b = self.two()
        copy = json.loads(json.dumps(b[0])) | {"image": ""}
        got = self.ids(self.save(b[0], copy, b[1]))
        self.assertEqual((got[0], got[2]), tuple(self.ids(b)))
        self.assertFalse(set([got[1][0], *got[1][1]]) & {i for s, l in self.ids(b) for i in (s, *l)})
        b = self.board()
        b[0]["id"] = "../../x"
        b[0]["lines"][0]["id"] = "l_0123456789"
        again = self.ids(self.save(*b))
        self.assertEqual(again, got)                                          # matched by picture and words instead
        b = self.board()
        for s in b:                                                           # a page from before IDs existed
            s.pop("id"), [l.pop("id") for l in s["lines"]]
        self.assertEqual(self.ids(self.save(*b)), got)

    def test_deleted_id_is_not_reused(self):
        b = self.two()
        gone = b[0]["lines"][1]["id"]
        b[0]["lines"][1] = self.line("dad", "Something else.")
        self.assertNotEqual(self.save(*b)[0]["lines"][1]["id"], gone)

    def test_feelings_are_saved_with_the_line(self):
        self.save(self.shot(self.line("performer", "Hello there my friend", feel=[[0, "worried", 2]]), self.line("dad", "Hi.")))
        b = lambda: self.board()
        first = b()
        self.assertEqual([l["feel"] for l in first[0]["lines"]], [[[0, "worried", 2]], []])
        self.save(*first)                                                     # saving again, as the page does, keeps it
        self.assertEqual(b()[0]["lines"][0]["feel"], [[0, "worried", 2]])
        old = b()
        for l in old[0]["lines"]:
            del l["feel"]                                                     # a page opened before the menu existed
        self.save(*old)
        self.assertEqual(b()[0]["lines"][0]["feel"], [[0, "worried", 2]])
        now, r = b(), app.cartoon_revision("story")
        now[0]["lines"][0]["feel"] = [[0, "sad", 9], [0, "bored", 2], [0, "sad", True], [1, "crying", 3], [40, "happy", 2], "x", None]
        self.save(*now)
        self.assertEqual(b()[0]["lines"][0]["feel"], [[1, "crying", 3]])      # what can't be drawn is left out
        self.assertNotEqual(app.cartoon_revision("story"), r)                 # a feeling alone is a change
        now = b()
        now[0]["lines"][0]["feel"] = []
        self.save(*now)
        self.assertEqual(b()[0]["lines"][0]["feel"], [])

    def test_gestures_set_by_hand_stay_until_the_feeling_changes(self):
        self.save(self.shot(self.line("performer", "Hello there my friend")))
        d = Path(app.ANIM) / "story"
        doc = scene.read(str(d))
        doc["shots"][0]["lines"][0] |= {"feel": [[0, "happy", 2]], "moves": [[2, "tada"]]}
        scene.write(str(d), doc)
        line = lambda: scene.read(str(d))["shots"][0]["lines"][0]
        self.save(*self.board())
        self.assertEqual((line()["feel"], line()["moves"]), ([[0, "happy", 2]], [[2, "tada"]]))
        now = self.board()
        now[0]["lines"][0]["feel"] = [[0, "sad", 2]]
        self.save(*now)
        self.assertNotIn("moves", line())

    def test_pose(self):
        self.assertEqual(self.two()[0]["lines"][0]["pose"], "tada")
        b = self.board()
        b[0]["lines"][0]["pose"] = "backflip"
        b[0]["lines"][1]["pose"] = "tada"                                     # dad has no such drawing
        self.assertEqual([l["pose"] for l in self.save(*b)[0]["lines"]], ["", ""])
        self.assertNotIn("tada", (self.d / "script.txt").read_text("utf8"))   # never spoken or captioned
        self.assertEqual(scene.with_pose("Hello there my friend", "tada"), "Hello there my [tada] friend")
        self.assertEqual(scene.with_pose("Hi.", "tada"), "[tada] Hi.")
        self.assertEqual(scene.with_pose("Look [here]", ""), "Look (here)")

    def test_script_edit_keeps_ids(self):
        b = self.two()
        text = (self.d / "script.txt").read_text("utf8")
        app.make_save_script("story", text.replace("DAD: Hi.", "DAD: Hi there!"))
        after = self.board()
        self.assertEqual(self.ids(after), self.ids(b))
        self.assertEqual(after[0]["lines"][0]["pose"], "tada")
        self.assertTrue(scene.matches(scene.read(self.d), app.ascript().parse(str(self.d))[1]))

    def test_old_cartoon(self):
        self.two()
        (self.d / "scene.json").unlink()
        old = app.cartoon_revision("story")
        a, b = self.ids(self.board()), self.ids(self.board())
        self.assertEqual(a, b)                                                # the same IDs each time it is read
        self.assertFalse((self.d / "scene.json").exists())                    # opening it writes nothing
        self.assertEqual(old, release_guard.revision(self.d))
        (self.d / "scene.json").write_text("{broken", "utf8")
        self.assertEqual(self.ids(self.board()), a)                           # an unreadable file is rebuilt from the script

    def test_revision(self):
        b = self.two()
        r = app.cartoon_revision("story")
        self.assertEqual(r, release_guard.revision(self.d))
        b[0]["lines"][0]["pose"] = ""
        self.save(*b)
        self.assertNotEqual(app.cartoon_revision("story"), r)                 # a pose alone is a change
        self.assertEqual(app.cartoon_revision("story"), release_guard.revision(self.d))

    def test_layout(self):
        people = {k: {"w": 600, "h": 1200, "tall": t, "poses": []} for k, t in zip("abcd", (.8, 1, .9, .6))}
        for n in range(1, 5):
            for framing in ("full", "bust"):
                who = list("abcd")[:n]
                got = scene.layout(who, people, framing)
                self.assertEqual(len({f for _, f, _ in got}), 1)              # one floor
                px = {k: s * 1200 for k, (_, _, s) in zip(who, got)}
                for k in who:
                    self.assertAlmostEqual(px[k] / px["a"], people[k]["tall"] / .8, 2)      # true heights
                edges = [(x - 300 * s, x + 300 * s) for x, _, s in got]
                close = framing == "bust" and n < 3
                self.assertTrue(all(p[1] <= q[0] + (171 if close else 1) for p, q in zip(edges, edges[1:])))      # nobody hidden
                if close:
                    self.assertGreaterEqual(got[0][1], 1920)                  # feet out of the picture, never in mid-air
                    self.assertGreater(min(f - px[k] for k, (_, f, _) in zip(who, got)), 150)      # nor heads
                else:
                    self.assertTrue(edges[0][0] >= 0 and edges[-1][1] <= 1080)
        (x, _, s), _ = scene.layout(["a", "b"], people, "full", {"a": (440, 440)})
        self.assertGreaterEqual(x - 440 * s, 0)                               # an open arm stays in the picture

    def test_what_is_missing(self):
        self.save(self.shot(self.line("performer", "Hi."), who=["performer"]), self.shot(who=["performer"], where="draw", bg="", draw="a park"), self.shot(who=["robot"]), self.shot(who=["dad"], bg="gone"))
        why = app.make_info("story")["drawn"]["why"]
        self.assertEqual(len(why), 4)
        for w, t in zip(why, ("record your line", "make its picture first", "Robot is a picture only", "isn't in the Library")):
            self.assertIn(t, w)
        with patch.object(app, "studio_jobs", return_value=Mock(jobs=Mock(return_value=[]))) as sj:
            with self.assertRaises(ValueError):
                app.make_run("story", "drawn")
            sj.return_value.submit.assert_not_called()

    def test_not_installed(self):
        self.two()
        shutil.rmtree(self.pipe / "cast" / "family")
        self.assertIsNone(app.make_info("story")["drawn"])

    def voiced(self):
        self.two()
        for n in (1, 2, 3):
            wav(self.d / "lines" / f"{n:03d}.wav", n)

    def fake_draw(self, work, shot, p, key):
        self.drawn.append(shot["id"])
        base, frames = os.path.join(work, shot["id"]), 30
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=s=108x192:r=30", "-frames:v", "30", "-pix_fmt", "yuv420p", base + ".mp4"], check=True)
        wav(base + ".wav", 1.02)
        r = {"key": key, "frames": frames, "spans": [[.1, .5]] * len(shot["lines"])}
        Path(base + ".json").write_text(json.dumps(r), "utf8")
        return r

    def render(self):
        self.drawn = []
        with patch.object(stage_job, "draw", side_effect=self.fake_draw):
            stage_job.render("story")
        return self.drawn

    def test_render_reuses_shots(self):
        self.voiced()
        ids = [s["id"] for s in self.board()]
        self.assertEqual(self.render(), ids)
        film = self.d / "work" / "stage" / "film.mp4"
        got = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_entries", "stream=nb_read_frames,codec_type", "-of", "json", str(film)], capture_output=True, text=True)
        self.assertEqual([s["nb_read_frames"] for s in json.loads(got.stdout)["streams"] if s["codec_type"] == "video"], ["60"])
        self.assertTrue(app.make_info("story")["drawn"]["current"])
        self.assertEqual(self.render(), [])
        self.save(*self.board()[::-1])                                        # moved: files renumber, nothing is drawn again
        self.assertFalse(app.make_info("story")["drawn"]["current"])
        self.assertEqual(self.render(), [])
        b = self.board()
        b[1]["lines"][0]["pose"] = ""
        self.save(*b)
        self.assertEqual(self.render(), [ids[0]])                             # one pose changed: one shot
        wav(self.d / "lines" / "001.wav", 2)                                  # a new recording (shot 2 is now first)
        os.utime(self.d / "lines" / "001.wav", (2e9, 2e9))
        self.assertFalse(app.make_info("story")["drawn"]["current"])
        self.assertEqual(self.render(), [ids[1]])

    def test_changed_while_drawing(self):
        self.voiced()
        self.render()
        b = self.board()
        b[0]["framing"] = "bust"
        self.save(*b)

        def late(*a):
            if not self.drawn:                                   # she records a line again while shot 1 is drawn
                wav(self.d / "lines" / "003.wav", 2)
            return self.fake_draw(*a)
        self.drawn = []
        with patch.object(stage_job, "draw", side_effect=late), patch.object(stage_job, "SETTLE", 0):
            stage_job.render("story")
        self.assertEqual(self.drawn, [b[0]["id"], b[1]["id"]])   # the changed shot, then the one with the new recording
        self.assertTrue(app.make_info("story")["drawn"]["current"])

    def test_rog_jobs_ignore_it(self):
        self.voiced()
        before = release_guard.input_files(self.pipe, "story")
        self.render()
        self.assertEqual(release_guard.input_files(self.pipe, "story"), before)     # a waiting ROG job is not disturbed

    def test_overnight_copy_has_the_same_revision(self):
        self.voiced()
        import rogqueue
        with patch.object(rogqueue, "DATA", str(self.pipe)):
            rogqueue.gather_inputs("animate_render", {"project": "story"}, str(self.pipe.parent / "rog"))
        there = self.pipe.parent / "rog" / "animate" / "story"
        self.assertTrue((there / "scene.json").is_file())
        self.assertEqual(release_guard.revision(there), app.cartoon_revision("story"))      # or the ROG would refuse the job

    def test_job_is_allowed_and_narrow(self):
        import studio_jobs
        job = {"kind": "animate_stage", "project": "story", "opts": {}}
        with patch.object(studio_jobs, "HERE", str(self.pipe)):
            self.assertEqual(studio_jobs.commands(job), [["stage_job.py", "render", "story"]])
            for bad in ({"project": "../story"}, {"project": "story; del"}, {"opts": {"force": True}}):
                with self.assertRaises(ValueError):
                    studio_jobs.commands(job | bad)
        self.assertNotIn("animate_stage", studio_jobs.ROG_KINDS)

    def test_copy(self):
        self.voiced()
        self.render()
        new = app.make_copy("story")["id"]
        self.assertEqual(self.ids(app.make_info(new)["shotlist"]), self.ids(self.board()))
        self.assertIsNone(app.make_info(new)["drawn"]["film"])


if __name__ == "__main__":
    unittest.main()
