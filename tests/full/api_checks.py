"""Every server route, its refusals, and what happens when the connection misbehaves. Run through box.py --run."""
import json, os, socket, sys, threading, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

URL = sys.argv[-1]
BOX, SEED = Path(os.environ["VP_BOX"]), json.loads(os.environ["VP_SEED"])
assert URL.startswith("http://127.0.0.1:") and BOX.name.startswith("vp-fullsuite-")
HOST, PORT = "127.0.0.1", int(URL.rsplit(":", 1)[1])
MEDIA, bad = BOX / "media", 0
toon, scene, take = SEED["cartoon"], SEED["scenes"]["The lighthouse message"], SEED["takes"]["a"]
ED, PR = {"X-Studio-Editor": "1"}, {"X-Studio-Productions": "1"}


def ok(name, passed, info=""):
    global bad
    bad += not passed
    print("PASS" if passed else "FAIL", name, "" if passed else str(info)[:300], flush=True)


def call(path, data=None, headers=None, raw=None, timeout=60):
    body = raw if raw is not None else json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(URL + path, data=body, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)
    except (OSError, TimeoutError) as e:
        return 0, repr(e).encode(), {}


def js(*a, **k):
    s, b, _ = call(*a, **k)
    try:
        return s, json.loads(b)
    except ValueError:
        return s, b[:200]


def wait(test, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        v = test()
        if v:
            return v
        time.sleep(.4)
    return None


def raw_send(path, declared, sent, headers="", hold=False):
    """A phone that promises `declared` bytes, sends `sent`, then goes quiet (hold) or drops off the Wi-Fi."""
    s = socket.create_connection((HOST, PORT), 10)
    s.sendall(f"POST {path} HTTP/1.1\r\nHost: x\r\nContent-Length: {declared}\r\n{headers}\r\n".encode() + sent)
    if hold:
        return s
    s.shutdown(socket.SHUT_WR)
    s.settimeout(20)
    out = b""
    try:
        while chunk := s.recv(65536):
            out += chunk
    except OSError as e:
        out += repr(e).encode()
    s.close()
    return out


# ---------- pages and reads
for p in ("/", "/index.html", "/edit", "/projects", "/academy", "/project-bar.js", "/studio.css", "/device", "/login"):
    s, b, h = call(p)
    ok(f"GET {p}", s == 200 and len(b) > 200 and h.get("X-Content-Type-Options") == "nosniff", (s, len(b)))
for p in ("/api/voices", "/api/queue", "/api/jobs", "/api/scenes", "/api/scenes/" + scene, "/api/takes", "/api/takes/" + take, "/api/settings", "/api/make",
          "/api/make/" + toon, "/api/library", "/api/backgrounds", "/api/editor", "/api/academy", "/api/productions", "/api/productions/casting",
          "/api/productions/creative-sources", "/api/productions/" + SEED["projects"]["Spring show"]):
    t = time.time(); s, d = js(p); ms = (time.time() - t) * 1000
    ok(f"GET {p.split('2026')[0]} ({ms:.0f} ms)", s == 200 and d is not None and ms < 1500, (s, d))
for p in ("/api/scenes/nope", "/api/takes/nope", "/api/make/nope", "/api/nothing", "/media/../selftape/app.py", "/media/takes/%2e%2e/%2e%2e/selftape/app.py", "/takes/nope.webm"):
    ok(f"GET {p} is a clean 404", call(p)[0] == 404, call(p)[:2])

# ---------- media: seeking and downloads
f = js("/api/takes/" + take)[1]["file"]
size = (BOX / "pipeline" / f).stat().st_size
s, b, h = call("/media/" + f, headers={"Range": "bytes=100-199"})
ok("video seeking sends just the piece asked for", s == 206 and len(b) == 100 and h.get("Content-Range") == f"bytes 100-199/{size}", (s, len(b), h))
ok("a range past the end is refused", call("/media/" + f, headers={"Range": f"bytes={size + 5}-"})[0] == 416)
ok("download link names the file", "attachment" in call("/media/" + f + "?dl=1")[2].get("Content-Disposition", ""))

# ---------- scenes, script reading, line check
s, d = js("/api/parse", {"text": "MAYA\n(quietly)\nHello there.\n\nJONAH: Hi."})
ok("script reading finds both characters", s == 200 and [l["who"] for l in d["lines"]] == ["MAYA", "JONAH"], d)
sc = js("/api/scenes/" + scene)[1]
s, d = js("/api/scenes", {**sc, "title": "Lighthouse, renamed"})
ok("scene saves", s == 200 and d["title"] == "Lighthouse, renamed", d)
ok("an older copy of a scene can't overwrite a newer one", js("/api/scenes", {**sc, "title": "stale"})[0] == 409)
s, d = js("/api/scenes", {"text": "A: One.\nB: Two.", "title": "To delete", "me": "A"})
ok("scene deletes", js("/api/scenes/delete", {"id": d["id"]})[1].get("deleted") and js("/api/scenes/" + d["id"])[0] == 404)
s, b, h = call("/api/tts", {"text": "Hello from the reader.", "voice": "af_heart", "speed": 1})
ok("the reader speaks", s == 200 and b[:4] == b"RIFF" and len(b) > 20000, (s, b[:200]))
parsed = js("/api/parse", {"text": sc["text"]})[1]
s, up = js("/api/upload", raw=(MEDIA / "speech.wav").read_bytes(), headers={"X-Ext": "wav"})
s, d = js("/api/check", {"id": up["id"], "lines": parsed["lines"], "me": "KEEPER", "scene": scene})
ok("a rehearsal is heard and scored", s == 200 and d["accuracy"] > .8, d)
s, b, h = call("/takes/" + up["id"], headers={"Range": "bytes=0-99"})
ok("rehearsal recordings can be sought (iPhone needs this)", s == 206 and len(b) == 100, (s, len(b)))

# ---------- takes
ok("line checks finish", wait(lambda: all(t["lines_state"] == "done" for t in js("/api/takes")[1])), [t["lines_state"] for t in js("/api/takes")[1]])
ok("check cards are made", wait(lambda: all(t["card"] for t in js("/api/takes")[1]), 90), js("/api/jobs")[1]["here"]["failed"])
s, d = js("/api/takes/preview", {"id": take}); ok("playable copy starts", s == 200 and d.get("id"), d)
ok("playable copy arrives", wait(lambda: js("/api/takes/" + take)[1].get("preview"), 60))
s, d = js("/api/takes/export", {"id": SEED["takes"]["c"], "start": 0, "end": 3}); ok("casting copy starts", s == 200, d)
ok("casting copy arrives", wait(lambda: js("/api/takes/" + SEED["takes"]["c"])[1]["versions"], 60), js("/api/jobs")[1]["here"]["failed"][:1])
ok("a casting take can't be put in a set", js("/api/takes/set", {"id": SEED["takes"]["c"], "background": "stage"})[0] == 400)
ok("trim times are checked", js("/api/takes/export", {"id": take, "start": "soon"})[0] == 400)
ok("settings save", js("/api/settings", {"casting_name": "Sample Name"})[0] == 200 and js("/api/settings")[1]["casting_name"] == "Sample Name")

# ---------- cartoons
info = js("/api/make/" + toon)[1]
wav = (MEDIA / "p0.wav").read_bytes()
ln = info["shotlist"][1]["lines"][0]
xl = {"X-Ext": "wav", "X-Line": urllib.parse.quote(json.dumps({"who": ln["who"], "text": ln["text"]}))}
s, d = js(f"/api/make/{toon}/record?n={ln['n']}", raw=wav, headers=xl); ok("her line records", s == 200, d)
mine = BOX / f"pipeline/animate/{toon}/lines/{ln['n']:03d}.mine.wav"
ok("the recording is kept", mine.is_file())
ok("a recording for a line that changed is refused", js(f"/api/make/{toon}/record?n={ln['n']}", raw=wav, headers={**xl, "X-Line": urllib.parse.quote('{"who":"X","text":"y"}')})[0] == 409)
s, d = js(f"/api/make/{toon}/art?image={info['shotlist'][1]['image']}", raw=(MEDIA / "tall.png").read_bytes()); ok("own picture uploads", s == 200, d)
s, d = js(f"/api/make/{toon}/bankvoice", {"char": "GULL", "bank": "captain"}); ok("saved voice is used", s == 200, d)
ok("an old copy of the board is refused", js(f"/api/make/{toon}/board", {"revision": "old", "shots": []})[0] == 409)
s, d = js(f"/api/make/{toon}/copy", {"revision": js("/api/make/" + toon)[1]["revision"], "title": "Copy to delete"}); ok("cartoon copies", s == 200, d)
if s == 200:
    ok("copy deletes", js(f"/api/make/{d['id']}/delete", {})[0] == 200 and js("/api/make/" + d["id"])[0] == 404)
s, d = js(f"/api/make/{toon}/run", {"what": "make", "revision": js("/api/make/" + toon)[1]["revision"]}); ok("making the cartoon joins the ROG line", s == 200 and d.get("where") == "rog", d)
if s == 200:
    ok("a waiting ROG job can be cancelled", js("/api/jobs/cancel", {"id": d["id"], "where": "rog"})[1].get("ok"))
s, d = js(f"/api/make/{toon}/place", {"image": info["shotlist"][0]["image"], "who": ["keeper", "gull"], "bg": "harbor"}); ok("a shot picture can be asked for", s == 200, d)
failed = wait(lambda: [j for j in js("/api/jobs")[1]["here"]["failed"] if j["kind"] == "place_shot"], 30)
ok("with no renderer, the job says so in plain words", failed and "renderer" in failed[0]["plain"], failed)
if failed:
    ok("a failed job can be cleared", js("/api/jobs/clear", {"id": failed[0]["id"]})[1].get("ok"))

# ---------- library
s, d = js("/api/library/voice", {"name": "space_captain", "describe": "a brave captain"}); ok("a new voice joins the ROG line", s == 200 and d.get("where") == "rog", d)
ok("voice upload needs the permission tick", js("/api/library/voice-upload?name=friend", raw=wav)[0] == 400)
s, d = js("/api/library/voice-upload?name=friend&ok=1", raw=(MEDIA / "speech.wav").read_bytes()); ok("voice from a recording", s == 200, d)
ok("library deletes", js("/api/library/delete", {"what": "voice", "key": "friend"})[0] == 200)
ok("family names are protected", js("/api/library/character", {"name": "mom", "look": "x"})[0] == 400)
ok("character edits save", js("/api/library/character-edit", {"key": "gull", "voice": "squeaky"})[0] == 200)

# ---------- editing and export
ed = next(e for e in js("/api/editor")[1]["edits"] if e["id"] == SEED["edit"])
s, d = js("/api/editor/export", {"id": ed["id"], "revision": ed["revision"]}, ED); ok("edit export starts", s == 200, d)
mp4 = wait(lambda: list((BOX / f"pipeline/edits/{ed['id']}/exports").glob("*.mp4")) if (BOX / f"pipeline/edits/{ed['id']}/exports").is_dir() else None, 90)
ok("edit export finishes", mp4, js("/api/jobs")[1]["here"]["failed"][:1])
ok("editing needs the page's own header", js("/api/editor/save", {"id": None, "revision": 0, "plan": ed["plan"]})[0] in (400, 403))

# ---------- bad input never crashes a request
for p in ("/api/scenes", "/api/parse", "/api/jobs", "/api/takes/export", "/api/settings", "/api/tts", "/api/check", f"/api/make/{toon}/board", "/api/library/character"):
    for body in (b"", b"[]", b"{", b'"x"'):
        s, b, _ = call(p, raw=body)
        if s in (0, 500):
            ok(f"{p} answers {body!r} properly", False, (s, b[:160])); break
    else:
        ok(f"{p} refuses nonsense politely", True)

# ---------- a connection that misbehaves
before = mine.read_bytes()
out = raw_send(f"/api/make/{toon}/record?n={ln['n']}", len(wav), wav[:len(wav) // 2], f"X-Ext: wav\r\nX-Line: {xl['X-Line']}\r\n")
ok("a recording cut off by the Wi-Fi never replaces the good one", mine.read_bytes() == before and b" 200 " not in out[:20], out[:200])
png = (MEDIA / "wide.png").read_bytes()
out = raw_send("/api/library/background-upload?name=cutoff&for=set", len(png) * 2, png, "")
ok("a picture cut off by the Wi-Fi isn't kept", not (BOX / "pipeline/backgrounds/cutoff.png").exists(), out[:200])
held = raw_send(f"/api/make/{toon}/record?n={ln['n']}", len(wav), wav[:2000], f"X-Ext: wav\r\nX-Line: {xl['X-Line']}\r\n", hold=True)
time.sleep(.5)
t = time.time(); s, b, _ = call("/api/make/" + toon, timeout=6)
ok("a stalled phone doesn't freeze the cartoon for everyone", s == 200, f"{s} after {time.time() - t:.1f} s {b[:80]}")
held.close()
held = raw_send("/api/library/character-drawing?name=slow", len(png), png[:500], "", hold=True)
time.sleep(.5)
s, b, _ = call("/api/library/character-edit", {"key": "gull", "voice": "calm"}, timeout=6)
ok("a stalled picture doesn't freeze the Library", s == 200, (s, b[:80]))
held.close()
for name, path, n, extra in (("too big a video", "/api/takes/upload", 3 * 1024 ** 3, "X-Ext: mp4\r\n"), ("the wrong kind of file", "/api/takes/upload", 5_000_000, "X-Ext: exe\r\n")):
    s = socket.create_connection((HOST, PORT), 10); s.settimeout(10)
    got = b""
    try:
        s.sendall(f"POST {path} HTTP/1.1\r\nHost: x\r\nContent-Length: {n}\r\n{extra}\r\n".encode())
        for _ in range(40):
            s.sendall(b"x" * 100_000)
    except OSError:
        pass
    try:
        got = s.recv(4000)
    except OSError as e:
        got = repr(e).encode()
    s.close()
    ok(f"{name} gets an answer, not a dropped connection", got.startswith(b"HTTP/"), got[:120])
hits = []
def hit(i):
    hits.append(call("/api/scenes" if i % 2 else "/", timeout=20)[0])
ts = [threading.Thread(target=hit, args=(i,)) for i in range(60)]
t = time.time(); [x.start() for x in ts]; [x.join() for x in ts]
ok(f"60 requests at once all answer ({time.time() - t:.1f} s)", hits.count(200) == 60, hits)

# ---------- page weight
for p in ("/", "/edit", "/academy", "/projects", "/studio.css", "/project-bar.js"):
    s, b, h = call(p, headers={"Accept-Encoding": "gzip"})
    ok(f"{p} travels compressed ({len(b) // 1024} KB)", h.get("Content-Encoding") == "gzip", len(b))
    tag = h.get("ETag")
    ok(f"{p} isn't sent again when unchanged", bool(tag) and call(p, headers={"If-None-Match": tag, "Accept-Encoding": "gzip"})[0] == 304, tag)
print(f"{bad} FAILED" if bad else "ALL PASS")
sys.exit(bool(bad))
