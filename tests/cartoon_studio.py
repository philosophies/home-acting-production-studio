"""A disposable Studio for making a cartoon from nothing: real pages, real job runner, the real family. No live data or queue.

    <selftape venv python> tests/cartoon_studio.py FOLDER [port]      then: node tests/cartoon_walk.cjs PORT FOLDER

FOLDER is made new. Needs VP_TEST_CAST (a pipeline/cast folder). By default the painter and the describe helper are quick
stand-ins, so the page can be checked in a minute. With VP_REAL=1 the painter and helper are the real ones on this computer.
"""
import os, shutil, sys, time
TOOLS = os.environ.get("VP_ROOT", r"C:\HomeActingStudio")      # programs and models, read only
from pathlib import Path

REPO, box, port = Path(__file__).resolve().parents[1], Path(sys.argv[1]).resolve(), int((sys.argv[2:] or ["8793"])[0])
real = os.environ.get("VP_REAL") == "1"
box.mkdir(parents=True)                                  # refuses a folder that exists
skip = shutil.ignore_patterns("__pycache__", "*.before-*", "vlo-runtime", "cache", "takes", "scenes", "certs", "data", "models", "venv", "server.json", "_explore")
for part in ("selftape", "pipeline"):
    shutil.copytree(REPO / part, box / part, ignore=skip)
shutil.copytree(Path(os.environ["VP_TEST_CAST"]) / "family", box / "pipeline/cast/family", ignore=skip, dirs_exist_ok=True)
for k in ("performer", "sibling", "mom", "dad"):                # the portraits the character lists show, where the test cast has none
    have, want = Path(os.path.join(TOOLS, r"pipeline\cast\family")) / k, box / "pipeline/cast/family" / k
    for f in ("bust.png", "cutout.png"):
        if (have / f).is_file() and want.is_dir() and not (want / f).exists():
            shutil.copy(have / f, want / f)
place = box / "pipeline/cast/family/place.py"
if not place.exists():
    shutil.copy(os.path.join(TOOLS, r"pipeline\cast\family\place.py"), place)
if not real:
    with open(box / "pipeline/vp.py", "a", encoding="utf8") as f:
        f.write('''

def use(*a, **k):
    return "rog"


def gen_image(prompt, w, h, seed, prefix):                 # stand-in painter: a flat colour that depends on words and seed
    time.sleep(10)
    dst = os.path.join(DATA, f"_paint_{seed}.png")
    n = sum(map(ord, prompt)) * 31 + seed * 7919
    cv2.imwrite(dst, np.full((h, w, 3), (n % 200 + 40, n // 7 % 200 + 40, n // 49 % 200 + 40), np.uint8))
    return dst
''')
if real:
    with open(box / "pipeline/vp.py", "a", encoding="utf8") as f:
        f.write("\n\ndef use(*a, **k):                    # this computer's own renderer, never the family's\n    return 'rog'\n")
os.environ.setdefault("VP_ROOT", r"C:\HomeActingStudio")
os.environ.update(VP_STUDIO_JOBS=str(box / "studio-jobs"), VP_ROG_QUEUE=str(box / "rog-queue"), VP_DATA=str(box / "pipeline"), SELFTAPE_PORT=str(port), PYTHONDONTWRITEBYTECODE="1")
for d in ("studio-jobs", "rog-queue"):
    (box / d).mkdir()
sys.path[:0] = [str(box / "selftape"), str(REPO / "tests/full")]
import bugs, weather  # noqa: E402
bugs.put_back(box)
weather.files(box)
import app  # noqa: E402

assert app.HOST == "127.0.0.1" and not app.PIN_ON and Path(app.PIPE).resolve() == (box / "pipeline").resolve()
app.MODELS = os.path.join(TOOLS, r"selftape\models")
app.PY_PIPE = app.studio_jobs().PY = os.path.join(TOOLS, r"tools\eval-venv\Scripts\python.exe")
for d in (app.CACHE, app.TAKES, app.NAT_CACHE, app.SCENES, app.CBG_DIR, app.BANK_DIR, app.ANIM):
    os.makedirs(d, exist_ok=True)
if not real:
    def rewrite(d):
        time.sleep(11)                                    # longer than one job check, so the board is drawn again meanwhile
        return {"text": "Rewritten " + app.one_line(d["text"], 2000)}
    app.rewrite = rewrite
    import acting  # noqa: E402

    def ask(api, lines, about):                           # stand-in for the helper reading a script: every other line is surprised
        time.sleep(4)
        return {n: ("surprised", 3) for n in range(0, len(lines), 2)}
    if not os.environ.get("VP_FILM_FROM"):
        acting.ask = ask
    app.LLM_EXE = app.LLM_MODEL = __file__                # the page offers the helper only where it is installed
if os.environ.get("VP_JOURNEY"):                           # tests/full/journeys.cjs: made-up characters, and a stand-in Dad's Laptop
    sys.path.insert(0, str(REPO / "tests/full"))
    import journey_parts  # noqa: E402
    if os.environ.get("VP_FILM_FROM"):
        app.LLM_EXE, app.LLM_MODEL = os.path.join(TOOLS, r"tools\llama\llama-server.exe"), os.path.join(TOOLS, r"models\llm\Qwen3-4B-Instruct-2507-Q4_K_M.gguf")
        journey_parts.fit_film(app, box, os.environ["VP_FILM_FROM"])       # and the real helper chooses the faces
    else:
        journey_parts.fit(app, box)
app.studio_jobs().ensure_render_worker = lambda: True      # the renderer is this computer's own, or a stand-in
app.studio_jobs().Runner(log=lambda m: print(m, flush=True)).start()
weather.server(app)
srv = app.ThreadingHTTPServer(("127.0.0.1", port), app.H)
print(f"ready on {port}", flush=True)
srv.serve_forever()
