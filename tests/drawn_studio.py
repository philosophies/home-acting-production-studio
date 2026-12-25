"""A disposable Studio for the drawn version: real pages, real job runner, real stage.py; no live data and no live queue.

    <selftape venv python> tests/drawn_studio.py FOLDER VOICES [port]     then: node tests/drawn_walk.cjs PORT [screenshot folder]

FOLDER is made new. VOICES holds living_room.png and performer.wav, sibling.wav, performer2.wav, dad.wav (stock voices). They are only sound to
draw mouths to and do not say what the captions do: this walk shows the drawing. The character
art comes from this worktree's git-ignored pipeline/cast/family, or from the pipeline/cast folder named in VP_TEST_CAST. Speech tools are read from VP_ROOT and never written to.
"""
import json, os, shutil, sys, threading
from pathlib import Path

REPO, box, voices, port = Path(__file__).resolve().parents[1], Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), int((sys.argv[3:] or ["8791"])[0])
box.mkdir(parents=True)                                  # refuses a folder that exists
skip = shutil.ignore_patterns("__pycache__", "checks", "*.before-*", "vlo-runtime", "cache", "takes", "scenes", "certs", "data")
shutil.copytree(REPO / "selftape", box / "selftape", ignore=skip)
shutil.copytree(REPO / "pipeline", box / "pipeline", ignore=skip)
if os.environ.get("VP_TEST_CAST"):
    shutil.copytree(Path(os.environ["VP_TEST_CAST"]) / "family", box / "pipeline/cast/family", ignore=skip, dirs_exist_ok=True)
os.environ.setdefault("VP_ROOT", r"C:\HomeActingStudio")
os.environ.update(VP_STUDIO_JOBS=str(box / "studio-jobs"), VP_ROG_QUEUE=str(box / "rog-queue"), SELFTAPE_PORT=str(port), PYTHONDONTWRITEBYTECODE="1")
sys.path.insert(0, str(box / "selftape"))
import app  # noqa: E402

for d in (app.CACHE, app.TAKES, app.NAT_CACHE, app.SCENES):
    os.makedirs(d, exist_ok=True)
(box / "pipeline/cast/backgrounds").mkdir(parents=True)
shutil.copy(voices / "living_room.png", box / "pipeline/cast/backgrounds")
story = box / "pipeline/animate/attic"
for s in ("art", "voices", "lines", "shots", "work"):
    (story / s).mkdir(parents=True)
(story / "script.txt").write_text(app.BOARD_HEAD, "utf8")
(story / "make.json").write_text(json.dumps({"title": "The attic camera", "owner": "performer"}), "utf8")
say = lambda who, text: {"who": who, "text": text}
app.make_board("attic", {"shots": [
    {"who": ["performer", "sibling"], "where": "bg", "bg": "living_room", "lines": [say("performer", "I found the old camera in the attic, and it still works!"), say("sibling", "Then we have one hour, two actors, and zero script.")]},
    {"who": ["performer", "dad"], "where": "bg", "bg": "living_room", "lines": [say("performer", "Perfect. I'll be the hero, and also the dragon."), say("dad", "Did somebody say dragon? I brought my own sound effects.")]}]})
for n, v in enumerate(("performer", "sibling", "performer2", "dad"), 1):
    shutil.copy(voices / f"{v}.wav", story / "lines" / f"{n:03d}.wav")
app.studio_jobs().Runner(log=lambda m: print(m, flush=True)).start()
srv = app.ThreadingHTTPServer(("127.0.0.1", port), app.H)
print(f"ready on {port}", flush=True)
srv.serve_forever()
