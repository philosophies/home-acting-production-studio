"""Shot pictures and their places, job times and names, and what the storyboard can start. No drawing engine, no live data."""
import json, os, shutil, sys, tempfile, unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
BOX = Path(tempfile.mkdtemp(prefix="vp-places-"))
skip = shutil.ignore_patterns("__pycache__", "vlo-runtime", "cache", "takes", "scenes", "certs", "data", "cast")
for part in ("selftape", "pipeline"):
    shutil.copytree(REPO / part, BOX / part, ignore=skip)
PIPE = BOX / "pipeline"
os.environ.update(VP_ROOT=str(BOX), VP_DATA=str(PIPE), VP_STUDIO_JOBS=str(BOX / "studio-jobs"), VP_ROG_QUEUE=str(BOX / "rog-queue"), PYTHONDONTWRITEBYTECODE="1")
(BOX / "studio-jobs").mkdir(), (BOX / "rog-queue").mkdir()
sys.path[:0] = [str(BOX / "selftape"), str(PIPE)]
import app, library  # noqa: E402

sj = app.studio_jobs()
CAST = [dict(key=k, name=k.capitalize(), state="ready", voice="calm") for k in ("mom", "dad")]


class Places(unittest.TestCase):
    def setUp(self):
        for d in (Path(library.CARTOON_BGS), PIPE / "animate", BOX / "studio-jobs"):
            shutil.rmtree(d, ignore_errors=True)
        (PIPE / "animate").mkdir(), (BOX / "studio-jobs").mkdir()
        patch = mock.patch.object(app, "library", lambda: {"characters": CAST, "backgrounds": []}); patch.start(); self.addCleanup(patch.stop)

    def paint(self):
        def background(a):
            Path(library.CARTOON_BGS).mkdir(parents=True, exist_ok=True)
            (Path(library.CARTOON_BGS) / (a.name + ".png")).write_bytes(b"x")
            library.write_json(os.path.join(library.CARTOON_BGS, a.name + ".json"), {"look": a.look, "seed": a.seed})
        return mock.patch.object(library, "cmd_background", side_effect=background)

    def story(self, shots):
        d = PIPE / "animate/story"
        for s in ("art", "voices", "lines", "shots", "work"):
            (d / s).mkdir(parents=True)
        (d / "script.txt").write_text(app.BOARD_HEAD, "utf8")
        (d / "make.json").write_text(json.dumps({"title": "Snow day", "owner": "performer"}), "utf8")
        app.make_board("story", {"shots": shots})
        return d

    def test_places_are_named_starred_put_away_and_deleted(self):
        d, png = self.story([{"who": ["mom"], "where": "bg", "bg": "pantry", "lines": []}, {"who": ["dad"], "where": "draw", "draw": "a porch", "lines": []}]), Path(library.CARTOON_BGS)
        png.mkdir(parents=True)
        for k in ("pantry", "the_pantry", "porch"):
            (png / f"{k}.png").write_bytes(b"x")
            (png / f"{k}.json").write_text(json.dumps({"look": k, "seed": 7, "by": "performer"}), "utf8")
        (d / "art/shot2.made.json").write_text(json.dumps({"who": ["dad"], "draw": "a porch", "place": "porch"}), "utf8")
        self.assertEqual({k: [u["shot"] for u in v] for k, v in app.place_uses().items()}, {"pantry": [1], "porch": [2]})
        app.place_note({"name": "the_pantry", "title": "  Grandma's   pantry ", "star": True})
        app.place_note({"name": "the_pantry", "away": True})
        self.assertEqual(app.places(), {"the_pantry": {"title": "Grandma's pantry", "star": True, "away": True}})
        for bad in ({"name": "pantry", "title": "grandma's PANTRY"}, {"name": "pantry", "title": " "}, {"name": "pantry", "title": "x" * 41}, {"name": "gone", "star": True},
                    {"name": "../pantry", "star": True}, {"name": None}):
            with self.assertRaises(ValueError):
                app.place_note(bad)
        with self.paint():
            library.room("the_pantry", 7, again=True)                     # reads every .json there: the notes file is no place
        app.library_delete({"what": "cartoon", "key": "the_pantry"})
        self.assertEqual(app.places(), {})
        app.places_file() and Path(app.places_file()).write_text("[1]", "utf8")
        self.assertEqual(app.places(), {})

    def test_a_described_place_is_kept_and_used_again(self):
        with self.paint() as painter:
            first = library.room("a big snowy garden with a fence", 7)
            self.assertEqual(first, ("snowy_garden_fence", 7))
            self.assertEqual(library.room("a big snowy garden with a fence", 7), first)
            self.assertEqual(painter.call_count, 1)
            self.assertEqual(library.room("a big snowy garden with a fence", 7, again=True), ("snowy_garden_fence_2", 8))      # another picture, the first is kept
            self.assertEqual(library.room("a snowy garden, a fence", 7)[0], "snowy_garden_fence_3")                       # other words never paint over it
            self.assertEqual(library.room("雪", 7)[0], "my_place")
            self.assertEqual(library.room("A weathered wooden front porch extends from a house", 7)[0], "weathered_wooden_front_porch")

    def test_pictures_button_makes_what_is_missing(self):
        self.story([{"who": ["mom"], "where": "draw", "draw": "a porch", "lines": [{"who": "mom", "text": "Hi"}]}, {"who": ["dad"], "where": "draw", "draw": "", "lines": []}])
        with mock.patch.object(app, "make_place", return_value={"id": "j"}) as place:
            self.assertEqual(app.make_run("story", "pictures")["count"], 1)
            self.assertEqual(place.call_args.args[1]["draw"], "a porch")

    def test_no_words_is_a_choice(self):
        self.story([{"who": ["mom"], "where": "own", "lines": []}])
        for what in ("make", "voices", "drawn"):
            with self.assertRaisesRegex(ValueError, "Write the script first"):
                app.make_run("story", what)

    def test_another_picture_of_the_same_words(self):
        d = self.story([{"who": ["mom"], "where": "draw", "draw": "a porch", "lines": []}])
        image = app.make_info("story")["shotlist"][0]["image"]
        with mock.patch.object(app, "lib_submit") as submit:
            app.make_place("story", {"image": image, "who": ["mom"], "draw": "a porch", "again": True}); self.assertIs(submit.call_args.args[2]["again"], True)
            app.make_place("story", {"image": image, "who": ["mom"], "draw": "a porch"}); self.assertNotIn("again", submit.call_args.args[2])
        self.assertTrue(d.is_dir())

    def test_drawn_version_takes_a_described_place(self):
        d = self.story([{"who": ["mom"], "where": "draw", "draw": "a porch", "lines": []}])
        S = app.scene_mod(); doc = S.read(str(d)); stem = os.path.splitext(doc["shots"][0]["image"])[0]
        people = {"mom": {"poses": []}}; Path(library.CARTOON_BGS).mkdir(parents=True); (Path(library.CARTOON_BGS) / "porch.png").write_bytes(b"x")
        self.assertEqual(S.problems(S.with_places(doc, str(d), str(PIPE))["shots"][0], [], people, str(PIPE)), ["make its picture first"])
        made = d / "art" / (stem + ".made.json"); made.write_text(json.dumps({"draw": "a porch", "place": "porch"}))
        s = S.with_places(doc, str(d), str(PIPE))["shots"][0]; self.assertEqual((s["bg"], S.problems(s, [], people, str(PIPE))), ("porch", []))
        made.write_text(json.dumps({"draw": "a beach", "place": "porch"})); self.assertEqual(S.with_places(doc, str(d), str(PIPE))["shots"][0]["bg"], "")      # words changed since


class Jobs(unittest.TestCase):
    def test_names_on_screen(self):
        self.assertEqual(sj.home_names("waiting for the ROG to prepare the take"), "waiting for Dad’s Laptop to prepare the take")
        self.assertEqual(sj.home_names("The Ryzen is busy; ROG next. program rog-queue"), "The Family Desktop is busy; Dad’s Laptop next. program rog-queue")

    def test_running_notes_are_for_people(self):
        self.assertEqual(sj.progress("step 1/2: 10:22:31 placing mom, dad"), "placing mom, dad")
        for n in ("step 1/1: wrote C:\\HomeActingStudio\\x.png", "step 1/1: ValueError: bad", "== 2025"):
            self.assertEqual(sj.progress(n), "")

    def test_time_and_link(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(sj, "JROOT", t):
            for st in sj.STATES if hasattr(sj, "STATES") else ("waiting", "running", "done", "failed"):
                os.makedirs(os.path.join(t, st), exist_ok=True)
            job = dict(kind="place_shot", project="story", opts={"image": "shot1.png", "draw": "a porch"})
            self.assertEqual(sj.usual(job), 150)
            for i, s in enumerate((90, 100, 5, 110)):
                sj.write(sj.path("done", f"d{i}"), job | {"id": f"d{i}", "duration_s": s})
            self.assertEqual(sj.usual(job), 100)                       # the 5 s one had its room already
            started = (datetime.now().astimezone() - timedelta(seconds=40)).isoformat(timespec="seconds")
            sj.write(sj.path("running", "r"), job | {"id": "r", "started": started})
            r, = sj.summary()["running"]
            self.assertEqual((r["usual_s"], r["open"]), (100, "/#project/story")); self.assertTrue(38 <= r["gone_s"] <= 45)
        self.assertEqual(sj.page({"take": "t1"}), "/#take/t1"); self.assertEqual(sj.page({"edit": "e1"}), "/edit?edit=e1"); self.assertEqual(sj.page({"bgname": "x"}), "/#library")


if __name__ == "__main__":
    unittest.main()
