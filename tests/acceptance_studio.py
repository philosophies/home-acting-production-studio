"""Dec 19 acceptance kit: the real Studio on this computer only, filled with made-up material.

Runs a copy of the actual application code (selftape/app.py with Projects, Studio Edit and the Academy) from a
temporary folder, then fills it through the Studio's own APIs with fictional scenes, takes, a cartoon, edits and
projects, so every Dec 19 item can be tried by hand on a desktop and on a phone (USB port forwarding).

Nothing here touches the live Studio, its data, its PIN or its queue:
- only code files are copied; scenes, takes, cartoons, the registry and backups live in the temporary folder;
- every queue and job path points into that folder, and no job runner, speech model or health monitor is started,
  so exports and renders wait in the temporary queue and never reach the ROG;
- it listens on 127.0.0.1 only. Ctrl+C discards everything.

    .venv\\Scripts\\python.exe tests\\acceptance_studio.py [--port 8765]

To try staged port code instead of develop, layer code folders with --code (later folders win), for example
    --code <live checkout> --code <port dry run out>\\staged
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import types
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]

LIGHTHOUSE = """INT. LIGHTHOUSE - NIGHT

KEEPER: Someone left a bottle on the rocks.
GULL: Open it! Open it!
KEEPER: It's a note. "Light the lamp at midnight."
GULL: That's tonight!
"""
BUS_STOP = """EXT. BUS STOP - MORNING

ROBOT: Is this the stop for the moon?
KID: Only on Tuesdays.
ROBOT: Then I will wait.
"""
CARTOON = """# Characters: NAME = what their voice sounds like (age, accent, pitch, pace, mood).
# A character with no voice line here is voiced by you: record their lines on the Make page.
GULL = a cheeky seagull, quick squawky voice, always hungry

# Shots: [picture | who is in it, left or right | draw: what to draw if there's no picture yet | prompt: how they move]
[lamp.png | KEEPER left, GULL right | draw: 2D cartoon illustration, flat colors, a lighthouse keeper and a seagull at the lamp, night, vertical | prompt: the keeper turns the lamp and the gull hops]
KEEPER: Midnight. Time to light the lamp.
GULL: Can I press the button?
"""


def copy_code(dst, roots):
    """Code only: the page files and Python modules, never data, settings, PIN or certificates."""
    for sub, patterns in (("selftape", ("*.py", "*.html", "*.js", "*.css")), ("pipeline", ("*.py",))):
        (dst / sub).mkdir(parents=True)
        for root in roots:                            # later folders replace earlier ones
            for pattern in patterns:
                for f in (root / sub).glob(pattern):
                    shutil.copy2(f, dst / sub / f.name)
    for root in roots:
        if (root / "selftape/fonts").is_dir():
            shutil.copytree(root / "selftape/fonts", dst / "selftape/fonts", dirs_exist_ok=True)


def clip(path, color, freq, seconds=4):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=360x640:r=30",
                    "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000", "-t", str(seconds),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8765, help="port on 127.0.0.1 (default 8765)")
    parser.add_argument("--code", type=Path, action="append", help="code folder to run instead of develop; repeat to layer")
    parser.add_argument("--run", nargs=argparse.REMAINDER, help="after filling, run this command with the kit's URL added, "
                        "then stop and discard the kit (exit code is the command's); --port 0 picks a free port")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vp-acceptance-") as tmp:
        base = Path(tmp).resolve()
        roots = [p.resolve() for p in args.code] if args.code else [ROOT]
        for root in roots:
            if not (root / "selftape").is_dir() and not (root / "pipeline").is_dir():
                sys.exit(f"--code {root}: no selftape or pipeline folder")
        copy_code(base, roots)
        os.environ.update(VP_ROG_QUEUE=str(base / "rog-queue"), VP_ROOT=str(base), VP_STUDIO_JOBS=str(base / "studio-jobs"),
                          VP_DATA=str(base / "pipeline"))
        for d in ("rog-queue", "studio-jobs", "data"):
            (base / d).mkdir()
        sys.path.insert(0, str(base / "selftape"))
        sys.modules.setdefault("soundfile", types.ModuleType("soundfile"))   # speech features are not part of this kit
        spec = importlib.util.spec_from_file_location("app", base / "selftape/app.py")
        app = importlib.util.module_from_spec(spec)
        sys.modules["app"] = app
        spec.loader.exec_module(app)
        assert Path(app.PIPE) == base / "pipeline" and not app.PIN_ON and not app.TLS and app.HOST == "127.0.0.1"
        app.PY_PIPE = sys.executable                  # "New cartoon" runs animate.py with this Python

        class NotInThisKit(Exception):
            pass

        def no_hearing(_file):
            raise NotInThisKit("line checking isn't part of the acceptance kit")
        app.hear = no_hearing                         # takes say so plainly instead of a missing-module error
        for d in (app.CACHE, app.TAKES, app.SCENES):
            os.makedirs(d, exist_ok=True)
        if os.environ.get("VP_STARTER_SOUNDS"):      # what the Studio itself does when it starts
            app.starter_sounds()

        server = app.ThreadingHTTPServer(("127.0.0.1", args.port), app.H)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.server_port
        url = f"http://127.0.0.1:{port}"

        def call(path, data=None, headers=None, raw=None):
            body = raw if raw is not None else (json.dumps(data).encode() if data is not None else None)
            req = urllib.request.Request(url + path, data=body, headers={"Content-Type": "application/json", **(headers or {})})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    return json.loads(r.read() or b"null")
            except urllib.error.HTTPError as e:
                raise SystemExit(f"Filling the kit failed at {path}: {e.code} {e.read().decode(errors='replace')[:300]}")

        print("Filling the acceptance Studio with made-up material...", flush=True)
        scenes = {name: call("/api/scenes", {"text": text, "title": name, "me": me})
                  for name, text, me in (("The lighthouse message", LIGHTHOUSE, "KEEPER"), ("Robot at the bus stop", BUS_STOP, "KID"))}
        media = base / "media"
        media.mkdir()
        takes = {}
        for key, scene, color, freq in (("lh1", "The lighthouse message", "navy", 330), ("lh2", "The lighthouse message", "teal", 392),
                                        ("bus", "Robot at the bus stop", "orange", 494)):
            clip(media / f"{key}.mp4", color, freq)
            takes[key] = call("/api/takes/upload", raw=(media / f"{key}.mp4").read_bytes(),
                              headers={"Content-Type": "video/mp4", "X-Ext": "mp4", "X-Scene": scenes[scene]["id"]})["id"]
        clip(base / "Sample take to upload.mp4", "purple", 587)   # for "Link to this project" after an upload

        # The Studio's own New cartoon, so the cartoon belongs to her under whichever IDs the code uses.
        cartoon = Path(app.ANIM) / call("/api/make/new", {"title": "Lantern keeper"})["id"]
        for sub in ("art", "voices", "lines", "shots", "work"):
            (cartoon / sub).mkdir(parents=True, exist_ok=True)
        (cartoon / "script.txt").write_text(app.BOARD_HEAD + CARTOON, encoding="utf-8")
        (cartoon / "work/source.txt").write_text(CARTOON, encoding="utf-8")

        editor = call("/api/editor")
        source = {k: next(m["source"] for m in editor["assets"] if takes[k] in m["source"]) for k in takes}
        edit_h = {"X-Studio-Editor": "1"}

        def edit(title, keys):
            plan = {"title": title, "format": "vertical", "clips": [{"source": source[k], "start": 0, "end": 4, "volume": 1} for k in keys]}
            return call("/api/editor/save", {"id": None, "revision": 0, "plan": plan}, edit_h)

        lighthouse_cut = edit("Lighthouse cut", ["lh1", "lh2"])
        edit("Bus stop cut", ["bus"])                 # hidden once its take is reserved for casting below

        prod_h = {"X-Studio-Productions": "1"}
        notes = dict.fromkeys(("scope", "shots", "assets", "review", "delivery"), "")

        def project(title, workspace, links, nxt=""):
            rec = {"title": title, "workspace": workspace, "status": "planning", "next": nxt, "logline": "", "notes": notes,
                   "credits": "", "links": [{"kind": k, "ref": r, "note": ""} for k, r in links]}
            return call("/api/productions/save", {"id": None, "revision": 0, "record": rec}, prod_h)

        project("Spring show", "solo", [("scene", scenes["The lighthouse message"]["id"]), ("take", takes["lh1"]),
                                        ("make", cartoon.name), ("edit", lighthouse_cut["id"])], "Add titles to the lighthouse cut")
        project("Park film", "friends", [("take", takes["lh2"])])
        project("Audition tape", "casting", [("scene", scenes["Robot at the bus stop"]["id"])])

        if args.run:
            try:
                code = subprocess.run([*args.run, url], env=dict(os.environ,
                    VP_ACCEPTANCE_SAMPLE=str(base / "Sample take to upload.mp4"))).returncode
            finally:
                server.shutdown()
            sys.exit(code)
        print(f"""
Acceptance Studio (real code, made-up material): {url}/
  Projects: {url}/projects    Studio Edit: {url}/edit    Academy: {url}/academy
  A video to upload for "Link to this project": {base / 'Sample take to upload.mp4'}
Phone: Chrome on the computer > chrome://inspect > Port forwarding > {port} to 127.0.0.1:{port}; then open
  http://localhost:{port}/ on the phone. The checklist is docs/Dec19_Acceptance_Checklist.md.
Not in this kit: line checking, speech, picture making and renders (they wait in the temporary queue).
Everything is discarded when you press Ctrl+C.""", flush=True)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
