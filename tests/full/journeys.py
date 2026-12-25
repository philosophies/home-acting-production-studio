"""Whole journeys, from a newcomer's side: python tests/full/journeys.py [PART,...] [--shots FOLDER]
Every part gets its own disposable cartoon Studio (tests/cartoon_studio.py with stand-ins for the painter, the drawer and
Dad's Laptop) and runs beside the others. Needs NODE_PATH and VP_TEST_CAST, like the other cartoon walks. See README.md."""
import concurrent.futures as cf, os, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path

here = Path(__file__).resolve().parent
PARTS = ("cast", "voices", "shots", "jobs", "table", "reasons")
args = sys.argv[1:]
shots = args[args.index("--shots") + 1] if "--shots" in args else ""
want = [p for p in PARTS if p in (args[0].split(",") if args and not args[0].startswith("--") else PARTS)]
top = Path(tempfile.mkdtemp(prefix="vp-journeys-"))


def go(part):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env, box, t = {**os.environ, "VP_JOURNEY": "1", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}, top / part, time.time()
    run = env.get("VP_VLO_RUNTIME")                          # the timeline program: without it Studio Edit has another layout than the installed one
    if run:
        env.update(VP_VLO_DEV_RUNTIME=run, VP_VLO_DEV_SOURCE_ARCHIVE=str(Path(run) / "Vlo-Corresponding-Source.zip"))
    with open(top / f"{part}-studio.log", "w", encoding="utf8") as log:
        studio = subprocess.Popen([sys.executable, "-B", str(here.parent / "cartoon_studio.py"), str(box), str(port)], stdout=log, stderr=subprocess.STDOUT, env=env)
        try:
            for _ in range(240):
                if studio.poll() is not None or "ready on" in (top / f"{part}-studio.log").read_text("utf8", errors="replace"):
                    break
                time.sleep(.25)
            try:
                r = subprocess.run(["node", str(here / "journeys.cjs"), str(port), str(box), part, shots], capture_output=True, text=True, encoding="utf8", errors="replace", env=env, timeout=240)
                code, out = r.returncode, r.stdout + r.stderr
            except subprocess.TimeoutExpired as e:
                code, out = 1, (e.stdout.decode("utf8", "replace") if isinstance(e.stdout, bytes) else e.stdout or "") + f"\nFAIL {part} took longer than 4 minutes"
        finally:
            studio.kill()
            studio.wait()
    said = (top / f"{part}-studio.log").read_text("utf8", errors="replace")
    said = "\n".join(b for b in said.split("----------------------------------------") if "Traceback" in b and "Connection" not in b)      # a page she left, not an error
    if said:
        code, out = 1, out + "\nFAIL the Studio had an error:\n" + said[said.index("Traceback"):][:1500]
    print(f"--- {part} ({time.time() - t:.0f} s)\n{out.strip()}", flush=True)
    return code


if __name__ == "__main__":
    with cf.ThreadPoolExecutor(3) as ex:
        bad = [p for p, c in zip(want, ex.map(go, want)) if c]
    if bad:
        print("FAIL parts: " + ", ".join(bad) + f". Kept for a look: {top}")
    else:
        shutil.rmtree(top, ignore_errors=True)
        print("ALL PASS")
    sys.exit(bool(bad))
