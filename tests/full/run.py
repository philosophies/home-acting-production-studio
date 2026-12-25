"""The whole automatic check in one go: python tests/full/run.py [--phone] [--old] [--only NAME,...] [--skip NAME,...]
Each part gets its own disposable Studio; nothing here touches a real one.
Logs go to a new temp folder. Needs NODE_PATH (Playwright), VP_VLO_RUNTIME, and ADB for the phone. See README.md."""
import argparse, concurrent.futures as cf, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path

here, py = Path(__file__).resolve().parent, sys.executable
sys.stdout.reconfigure(errors="replace")      # a check may name an arrow or an emoji; an old Windows window can't show it, and the rest of the results would be lost
ap = argparse.ArgumentParser()
for f in ("phone", "old"):
    ap.add_argument("--" + f, action="store_true")
ap.add_argument("--skip", default=""); ap.add_argument("--only", default=""); ap.add_argument("--together", type=int, default=4)
a = ap.parse_args()
box = [py, str(here / "box.py"), "--run"]
A, B = "rehearse,script,projects,take,set", "cartoon,library,edit,learn,look,keyboard,offline"
jobs = {"api": (box + [py, str(here / "api_checks.py")], {}), "screens": (box + ["node", str(here / "screens.cjs")], {}), "book": (box + ["node", str(here / "book.cjs")], {}), "looks": (box + ["node", str(here / "looks.cjs")], {}), "rehearse": (box + ["node", str(here / "rehearse.cjs")], {})}
for name in ("handoffs", "jobbar"):       # these were only run by hand once, and so not run when it mattered
    jobs[name] = (box + ["node", str(here.parent / (name + ".cjs"))], {})
for name in ("prefreeze", "place_button"):
    jobs[name] = (["node", str(here.parent / (name + ".cjs"))], {})
if os.environ.get("VP_TEST_CAST"):
    for name in ("cartoon_flow", "cartoon_walk", "places_walk", "script_walk"):
        jobs[name] = ([py, str(here / "walk.py"), name], {})
for view in ("laptop", "desktop"):
    for n, flows in (("1", A), ("2", B)):
        jobs[f"{view}-{n}"] = (box + ["node", str(here / "flows.cjs")], {"VP_VIEW": view, "VP_FLOWS": flows})
if os.environ.get("VP_TEST_CAST"):      # whole journeys, each in its own cartoon Studio
    for part in ("cast", "voices", "shots", "jobs", "table", "reasons"):
        jobs["journey-" + part] = ([py, str(here / "journeys.py"), part], {})
jobs["kept"] = (box + ["node", str(here / "kept.cjs")], {})      # nothing she records is lost without a word
for part in ("act takes", "cartoons library", "edit projects learn home"):      # known input, expected result
    jobs["known-" + part.split()[0]] = (box + ["node", str(here / "known.cjs"), *part.split()], {})
W, H = "VP_WEATHER", "VP_HANDS"
for name, script, parts, env in (                                       # what earlier bugs had in common, and people who aren't tests
        ("people-devices", "people", "devices restart late", {}), ("people-odd", "people", "odd mic held library", {}), ("dialogs", "dialogs", "", {}), ("people-press", "people", "press", {H: "mouse"}), ("people-press-2", "people", "press", {"VP_LUCK": "4242", W: "slow"}),
        ("people-leave", "people", "leave", {}), ("people-mixed", "people", "mixed", {}), ("people-early", "people", "early twice", {H: "touch"}), ("people-typing", "people", "typing", {W: "busy"}), ("people-first", "people", "first", {"VP_EMPTY": "1"}),
        ("people-windows", "people", "windows", {}), ("people-next", "people", "next notices", {}),
        ("known-tablet", "known", "act takes cartoons library edit projects", {"VP_VIEW": "tablet"}), ("known-phone", "known", "act takes cartoons library edit projects", {"VP_VIEW": "phone"}),
        ("sign-in", "signin", "", {"VP_TEST_PIN": "2468"}), 
        ("hands-act", "known", "act takes learn", {H: "mouse"}), ("hands-cartoons", "known", "cartoons library home", {H: "touch"}), ("hands-edit", "known", "edit projects", {H: "mouse"}),
        ("busy-known", "known", "home takes edit projects learn", {W: "busy"}), ("slow-known", "known", "act takes", {W: "slow"}), ("slow-cartoons", "known", "cartoons library", {W: "slow"}),
        ("busy-flows", "flows", "", {W: "busy", "VP_VIEW": "laptop", "VP_FLOWS": "cartoon,script"}), ("slow-flows", "flows", "", {W: "slow", "VP_VIEW": "desktop", "VP_FLOWS": "cartoon,rehearse,take"}), ("hands-flows", "flows", "", {H: "mouse", "VP_VIEW": "laptop", "VP_FLOWS": "script,projects,library,learn"})):
    jobs[name] = (box + ["node", str(here / f"{script}.cjs"), *parts.split()], env)
jobs["things"] = ([py, str(here / "things.py")], {})      # what can people do on each device, from start to end
if a.phone:       # first, before the phone goes back to sleep
    jobs = {"phone": (box + ["node", str(here / "phone.cjs")], {}), "phone-things": ([py, str(here / "things.py"), "--only", "galaxy"], {}), **jobs}
if a.old:      # the suites that were here before
    t = here.parent
    for p in sorted([*t.glob("test_*.py"), t / "helper_checks.py", t / "script_checks.py", t / "browser.py"]):
        cv = os.environ.get('VP_PIPE_PY', r'C:\HomeActingStudio\tools\eval-venv\Scripts\python.exe')      # the pipeline's own Python
        tts = os.environ.get('VP_TTS_PY', r'C:\HomeActingStudio\tts\venv\Scripts\python.exe')      # the drawing tools' own Python
        jobs[p.stem] = ([tts if p.stem == 'test_newchar' else cv if p.stem == 'test_casting_copies' else py, str(p)] if '__main__' in p.read_text('utf8') or not p.stem.startswith('test_') else [py, '-m', 'unittest', '-v', 'tests/' + p.name], {})      # a file without its own start line would test nothing
    for p in sorted(t.glob("test_*.cjs")):
        jobs[p.stem + "-js"] = (["node", str(p)], {})
    kit = Path(os.environ.get("VP_ACCEPTANCE", t / "acceptance_studio.py"))      # Studio Edit's timeline has a Studio of its own
    if kit.exists() and os.environ.get("VP_VLO_RUNTIME"):
        tool, run = os.environ.get("VP_PIPE_PY", r"C:\HomeActingStudio\tools\eval-venv\Scripts\python.exe"), os.environ["VP_VLO_RUNTIME"]
        for n, (name, script, env) in enumerate((("timeline", "vlo_acceptance", {}), ("timeline-laptop", "vlo_laptop", {"VP_LAPTOP_PART": "layout,keys"}), ("timeline-effects", "vlo_effects", {"VP_EFFECT_PART": "controls,timeline"}), ("looks-lists", "vlo_themes", {}),
                *(("christmas-" + x, "christmas", {"VP_CHRISTMAS_PART": x, "VP_PY": py, "VP_STARTER_SOUNDS": "1"}) for x in ("green", "joins", "sound", "phone", "home")))):
            jobs[name] = ([tool, "-B", str(kit), "--port", str(8871 + n), "--code", str(t.parent), "--run", "node", str(t / (script + ".cjs"))], {"VP_VLO_VALIDATION_PYTHON": tool, "VP_VLO_DEV_RUNTIME": run, "VP_VLO_DEV_SOURCE_ARCHIVE": str(Path(run) / "Vlo-Corresponding-Source.zip"), **env})
unknown = [n for n in (a.only + "," + a.skip).split(",") if n and n not in jobs]
if unknown:                                                                 # a part that quietly doesn't run looks like one that passed
    sys.exit(f"No such part: {', '.join(unknown)} (or its flag is missing). There are: {', '.join(jobs)}")
if a.only:
    jobs = {k: v for k, v in jobs.items() if k in a.only.split(",")}
jobs = {k: v for k, v in jobs.items() if k not in a.skip.split(",")}
logs = Path(tempfile.mkdtemp(prefix="vp-full-logs-"))


def go(item):
    name, (cmd, env) = item
    t = time.time()
    try:
        r = subprocess.run(cmd, cwd=here.parents[1], env={**os.environ, "PYTHONIOENCODING": "utf-8", **env}, capture_output=True, text=True, encoding="utf8", errors="replace", timeout={'same': 3600, 'things': 1800, 'phone-things': 1800, 'people-leave': 1500, 'looks': 1500, 'screens': 1200}.get(name, 600))
        code, out = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as e:
        code, out = 1, f"FAIL {name} took too long\n" + str(e.stdout or "")
    (logs / f"{name}.log").write_text(out, encoding="utf8")
    fails = re.findall(r"^FAIL.*$", out, re.M)
    print(f"{'ok  ' if not code else 'FAIL'} {name:<24} {len(re.findall(r'^PASS', out, re.M)):>4} passed {len(fails):>3} failed  {time.time() - t:4.0f} s", flush=True)
    for f in fails[:12]:
        print("       " + f[:260], flush=True)
    return code


ALONE = ("things", "same", "looks", "people-leave", "screens")      # these fill the computer by themselves; next to others they, or the others, see pages that never open


if __name__ == "__main__":
    results = {k: go((k, jobs[k])) for k in ("phone", "phone-things") if k in jobs}      # one phone, one at a time, before it goes back to sleep
    side = {k: v for k, v in jobs.items() if k not in ALONE and k not in results}
    with cf.ThreadPoolExecutor(a.together) as ex:
        results.update(zip(side, ex.map(go, side.items())))
    results.update((k, go((k, v))) for k, v in jobs.items() if k in ALONE)
    shaky = []
    for k in [k for k, v in results.items() if v and k not in ALONE]:      # was it the part, or the company it had? Both answers are shown
        print(f"again, alone: {k}", flush=True)
        shutil.copy(logs / f"{k}.log", logs / f"{k}.first.log")
        results[k] = go((k, jobs[k]))
        if not results[k]:
            shaky.append(k)
            print(f"slow  {k}: NOT A CLEAN PASS, it failed first and then passed alone; the first log is {k}.first.log", flush=True)
    codes = [v or k in shaky for k, v in results.items()]
    print(f"{sum(map(bool, codes))} of {len(codes)} parts failed. Logs: {logs}" if any(codes) else f"ALL {len(codes)} PARTS PASS. Logs: {logs}")
    sys.exit(any(codes))
