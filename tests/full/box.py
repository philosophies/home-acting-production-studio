"""A disposable, complete Studio for the full test suite: real pages, real server, real job runner, real speech (read
from this computer's model folders), and only made-up material. Nothing here can reach the live Studio:

- code is copied to a temporary folder, and every take, scene, cartoon, edit and queue lives there;
- VP_ROG_QUEUE and VP_STUDIO_JOBS point into that folder, so nothing is queued on the ROG or the Ryzen;
- there is no render-queue in that folder, so jobs that need the Ryzen's renderer stop with the Studio's own message;
- it listens on 127.0.0.1 only.

    <selftape venv python> tests/full/box.py [--port 0] [--run COMMAND ...]

--run gets the address added at the end and VP_BOX (the folder) and VP_SEED (JSON of what was made) in its environment.
"""
import argparse, json, math, os, shutil, socket, struct, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request, wave
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LIVE_TOOLS = Path(os.environ.get("VP_TOOLS_ROOT", r"C:\HomeActingStudio"))      # programs and models, read only
sys.dont_write_bytecode = True

SCENE = "INT. LIGHTHOUSE - NIGHT\n\nKEEPER: Someone left a bottle on the rocks.\nGULL: Open it, open it!\nKEEPER: It is a note about the lamp.\nGULL: That is tonight!\n"
SCENE2 = "EXT. BUS STOP - MORNING\n\nROBOT: Is this the stop for the moon?\nKID: Only on Tuesdays.\nROBOT: Then I will wait.\n"


def ff(*a):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, a)], check=True)


def tone(path, seconds=2, hz=330, rate=24000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * hz * i / rate))) for i in range(int(seconds * rate))))


def build(tmp):
    skip = shutil.ignore_patterns("__pycache__", "*.before-*", "cache", "takes", "scenes", "certs", "data", "server.json", "models", "venv", "vlo-runtime", "family")
    for part in ("selftape", "pipeline"):
        shutil.copytree(REPO / part, tmp / part, ignore=skip)
    if os.environ.get("VP_PAGES_FROM"):                      # pages that were open before an install, with this version answering them
        for f in ("index.html", "editor.html", "projects.html", "academy.html", "project-bar.js", "studio.css"):
            (tmp / "selftape" / f).write_bytes(subprocess.run(["git", "-C", str(REPO), "show", f"{os.environ['VP_PAGES_FROM']}:selftape/{f}"], capture_output=True, check=True).stdout)
    for d in ("rog-queue", "studio-jobs", "data", "media"):
        (tmp / d).mkdir()
    shutil.copytree(LIVE_TOOLS / "tools/facemodels", tmp / "tools/facemodels")
    runtime = os.environ.get("VP_VLO_RUNTIME")               # a copy of the installed timeline program
    if runtime:
        os.environ.update(VP_VLO_DEV_RUNTIME=runtime, VP_VLO_DEV_SOURCE_ARCHIVE=str(Path(runtime) / "Vlo-Corresponding-Source.zip"))
    os.environ.update(VP_ROG_QUEUE=str(tmp / "rog-queue"), VP_STUDIO_JOBS=str(tmp / "studio-jobs"), VP_ROOT=str(tmp), PYTHONDONTWRITEBYTECODE="1")
    import bugs
    import weather
    bugs.put_back(tmp)                                       # only for bugs.py: an old bug, to see whether it is noticed
    weather.files(tmp)
    sys.path.insert(0, str(tmp / "selftape"))
    import app
    weather.server(app)
    app.MODELS = str(LIVE_TOOLS / "selftape/models")
    app.PY_PIPE = str(LIVE_TOOLS / "tools/eval-venv/Scripts/python.exe")
    app.studio_jobs().PY = app.PY_PIPE
    assert app.HOST == "127.0.0.1" and not app.TLS and not app.PIN_ON
    assert Path(app.PIPE).resolve() == (tmp / "pipeline").resolve() and str(tmp) in app.rog_queue().QROOT
    for d in (app.CACHE, app.TAKES, app.NAT_CACHE, app.SCENES, app.CBG_DIR, app.BANK_DIR, os.path.join(app.PIPE, "backgrounds")):
        os.makedirs(d, exist_ok=True)
    return app


def seed(app, tmp, url):
    def call(path, data=None, headers=None, raw=None):
        body = raw if raw is not None else json.dumps(data).encode() if data is not None else None
        r = urllib.request.Request(url + path, data=body, headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(r, timeout=90) as f:
                return json.loads(f.read() or b"null")
        except urllib.error.URLError as e:                    # never tried again: it still fails, but says what Windows knew (WinError 10060, rare, cause unknown)
            if isinstance(getattr(e, "reason", None), OSError):
                port = url.rsplit(":", 1)[1]
                lines = subprocess.run(["netstat", "-an", "-p", "tcp"], capture_output=True, text=True).stdout.splitlines()
                try:
                    socket.create_connection(("127.0.0.1", int(port)), 5).close(); then = "a new connection worked at once"
                except OSError as e2:
                    then = f"a new connection failed too: {e2}"
                print(f"no answer at {time.strftime('%H:%M:%S')} for {path}: {e.reason}; {then}; {sum('TIME_WAIT' in x for x in lines)} finished connections kept; this port:", *[x for x in lines if f":{port} " in x][:60], sep="\n  ", flush=True)
            raise

    made = {"scenes": {}, "takes": {}}
    for title, text, me in (("The lighthouse message", SCENE, "KEEPER"), ("Robot at the bus stop", SCENE2, "KID")):
        made["scenes"][title] = call("/api/scenes", {"text": text, "title": title, "me": me})["id"]
    media = tmp / "media"
    # A take that really speaks the scene, in stock reader voices, so the line check has something true to hear.
    parts = [("af_heart", "Someone left a bottle on the rocks."), ("am_adam", "Open it, open it!"), ("af_heart", "It is a note about the lamp."), ("am_adam", "That is tonight!")]
    for i, (voice, text) in enumerate(parts):
        (media / f"p{i}.wav").write_bytes(app.synth(text, voice, 1.0))
    (media / "list.txt").write_text("".join(f"file 'p{i}.wav'\n" for i in range(len(parts))))
    ff("-f", "concat", "-safe", 0, "-i", media / "list.txt", "-ar", 48000, media / "speech.wav")
    ff("-f", "lavfi", "-i", "testsrc2=s=360x640:r=30", "-i", media / "speech.wav", "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", media / "take.mp4")
    ff("-f", "lavfi", "-i", "color=c=teal:s=640x360:r=30", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", 4, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", media / "wide.mp4")
    ff("-f", "lavfi", "-i", "gradients=s=768x1344:c0=navy:c1=orange", "-frames:v", 1, media / "tall.png")
    ff("-f", "lavfi", "-i", "gradients=s=1280x720:c0=green:c1=yellow", "-frames:v", 1, media / "wide.png")
    for key, file, scene in (("a", "take.mp4", "The lighthouse message"), ("b", "wide.mp4", "The lighthouse message"), ("c", "wide.mp4", "Robot at the bus stop")):
        made["takes"][key] = call("/api/takes/upload", raw=(media / file).read_bytes(), headers={"Content-Type": "video/mp4", "X-Ext": "mp4", "X-Scene": made["scenes"][scene]})["id"]
    call("/api/library/background-upload?name=harbor&for=cartoon", raw=(media / "tall.png").read_bytes())
    call("/api/library/background-upload?name=stage&for=set", raw=(media / "wide.png").read_bytes())
    # A finished library character and a saved voice, as the renderer and the ROG would have left them.
    for key, name in (("gull", "Gull"), ("keeper", "Keeper")):
        d = Path(app.MINE_DIR) / key
        d.mkdir(parents=True)
        ff("-f", "lavfi", "-i", f"color=c={'white' if key == 'gull' else 'brown'}:s=400x800", "-frames:v", 1, d / "cutout.png")
        for f in ("bust.png", "model_full.png"):
            shutil.copy(d / "cutout.png", d / f)
        (d / "character.json").write_text(json.dumps({"name": name, "by": "performer", "look": "a made-up character", "voice": "a cheerful voice", "height": .8, "state": "ready"}))
    shutil.copy(media / "p1.wav", Path(app.BANK_DIR) / "captain.wav")
    (Path(app.BANK_DIR) / "captain.json").write_text(json.dumps({"describe": "a brave captain", "by": "performer"}))
    toon = call("/api/make/new", {"title": "Lantern keeper"})["id"]
    info = call("/api/make/" + toon)
    line = lambda who, text: {"who": who, "text": text}
    info = call(f"/api/make/{toon}/board", {"revision": info["revision"], "shots": [
        {"who": ["keeper", "gull"], "where": "bg", "bg": "harbor", "framing": "full", "prompt": "the keeper turns", "lines": [line("keeper", "Midnight. Time to light the lamp."), line("gull", "Can I press the button?")]},
        {"who": ["performer"], "where": "own", "framing": "bust", "lines": [line("performer", "I will do it.")]}]})
    made["cartoon"] = toon
    lib = call("/api/editor")
    src = {k: next(a["source"] for a in lib["assets"] if t in a["source"]) for k, t in made["takes"].items()}
    plan = {"title": "Lighthouse cut", "format": "vertical", "schemaVersion": 2, "projectId": None, "tracks": [{"id": "v1", "visible": True, "mute": False, "lock": False}],
            "clips": [{"track": "v1", "at": at, "source": src[k], "start": 0, "end": 3, "volume": 1, "opacity": 1} for k, at in (("a", 0), ("b", 3))]}
    made["edit"] = call("/api/editor/save", {"id": None, "revision": 0, "plan": plan}, {"X-Studio-Editor": "1"})["id"]
    notes = dict.fromkeys(("scope", "shots", "assets", "review", "delivery"), "")
    made["projects"] = {}
    for title, ws, links in (("Spring show", "solo", [("scene", made["scenes"]["The lighthouse message"]), ("take", made["takes"]["a"]), ("make", toon), ("edit", made["edit"])]), ("Park film", "friends", [("take", made["takes"]["b"])])):
        rec = {"title": title, "workspace": ws, "status": "planning", "next": "", "logline": "", "notes": notes, "credits": "", "links": [{"kind": k, "ref": r, "note": ""} for k, r in links]}
        made["projects"][title] = call("/api/productions/save", {"id": None, "revision": 0, "record": rec}, {"X-Studio-Productions": "1"})["id"]
    return made


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--run", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="vp-fullsuite-", ignore_cleanup_errors=True) as folder:
        tmp = Path(folder).resolve()
        app = build(tmp)
        app.RUNNER = app.studio_jobs().Runner(log=lambda m: print("  " + m, flush=True)).start()
        srv = getattr(app, "StudioServer", app.ThreadingHTTPServer)(("127.0.0.1", a.port), app.H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_port}"
        t = time.time()
        made = {"scenes": {}, "takes": {}, "projects": {}} if os.environ.get("VP_EMPTY") else seed(app, tmp, url)      # VP_EMPTY: the first day
        if os.environ.get("VP_TEST_PIN"):                   # signin.cjs: from here on this computer has to sign in as well
            import hashlib
            salt = "00" * 16
            app.CFG.update(pin_salt=salt, cookie_secret=os.urandom(32).hex(), pin_hash=hashlib.pbkdf2_hmac("sha256", os.environ["VP_TEST_PIN"].encode(), bytes.fromhex(salt), 200_000).hex())
            app.PIN_ON = True
            app.H.local = lambda self: False                     # this computer has to sign in too, like every other device
        print(f"Studio ready at {url} in {time.time() - t:.0f} s", flush=True)
        code = 0

        def off_and_on():                                    # people.cjs: the Studio is gone for a few seconds, as after every install
            nonlocal srv
            while True:
                time.sleep(.2)
                if (tmp / "off").exists():
                    port = srv.server_port
                    srv.shutdown(); srv.server_close()
                    while (tmp / "off").exists():
                        time.sleep(.1)
                    srv = type(srv)(("127.0.0.1", port), app.H)
                    threading.Thread(target=srv.serve_forever, daemon=True).start()
        threading.Thread(target=off_and_on, daemon=True).start()
        try:
            if a.run:
                code = subprocess.run([*a.run, url], env=dict(os.environ, VP_BOX=str(tmp), VP_SEED=json.dumps(made))).returncode
            else:
                (Path(tempfile.gettempdir()) / "vp-fullsuite.json").write_text(json.dumps({"url": url, "box": str(tmp), "seed": made}))
                print(json.dumps(made)); threading.Event().wait()
        except KeyboardInterrupt:
            pass
        finally:
            app.RUNNER.stop = True
            if app.RUNNER.proc and app.RUNNER.proc.poll() is None:
                app.RUNNER.proc.kill()
            srv.shutdown()
        sys.exit(code)


if __name__ == "__main__":
    main()
