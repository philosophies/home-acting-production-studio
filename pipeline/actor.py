"""Actor kit: setup check + performance progress + take library, from an actor's takes. Offline.

  actor.py check ACTOR [--force]     analyse new takes in actors\\ACTOR\\takes, write actors\\ACTOR\\report.html
  actor.py card ACTOR TAKE           analyse one take and write its check card (analysis\\TAKE.card.json)
  actor.py export ACTOR TAKE --out NAME [--start S] [--end E]
                                     casting copy in actors\\ACTOR\\casting\\NAME.mp4: trimmed and levelled, nothing else
  actor.py prep ACTOR TAKE           make the take a vp.py take (takes\\TAKE), trimmed to the performance

Takes are named  YYYY-MM-DD_piece_label.ext  (e.g. 2026-10-08_lighthouse_day3.mp4).
A piece's script can be saved as actors\\ACTOR\\pieces\\<piece>.txt; without it the take with the most words
is used as the reference for line accuracy.
"""
import argparse, difflib, glob, html, json, math, os, re, subprocess, sys, time

import cv2
import numpy as np

import vp

HERE = os.path.dirname(os.path.abspath(__file__))
ACTORS = os.path.join(HERE, "actors")
STT_PY = os.path.join(vp.ROOT, "selftape", "venv", "Scripts", "python.exe")
VIDEO_EXT = (".mp4", ".mov", ".m4v", ".mkv", ".webm")
SR = 16000
STEP = 0.5          # seconds between analysed frames


# ---------------------------------------------------------------- helpers

def adir(actor, *sub):
    return os.path.join(ACTORS, actor, *sub)


def norm_words(text):
    t = text.lower().replace("\u2019", "'").replace("\u2014", " ").replace("-", " ")
    return [w.strip("'") for w in re.findall(r"[a-z0-9']+", t) if w.strip("'")]


def parse_take(path):
    stem = os.path.splitext(os.path.basename(path))[0]
    m = re.match(r"(\d{4}-\d{2}-\d{2})_([^_]+)_?(.*)", stem)
    return (m.group(1), m.group(2), m.group(3) or stem) if m else ("", stem, stem)


def pcm(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def db(x):
    return 20 * np.log10(np.maximum(x, 1e-6))


# ---------------------------------------------------------------- picture

def face_rows(det, img):
    h, w = img.shape[:2]
    det.setInputSize((w, h))
    _, faces = det.detect(img)
    return [] if faces is None else sorted(faces.tolist(), key=lambda f: -f[2] * f[3])


def has_bars(path):
    """True only if some rows stay black in every sampled frame (real letterbox, not dark hair or clothes)."""
    cap = cv2.VideoCapture(path)
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    mx = None
    for k in range(16):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(n * (k + 0.5) / 16))
        ok, f = cap.read()
        if ok:
            g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
            mx = g if mx is None else np.maximum(mx, g)
    if mx is None:
        return False
    dark = np.percentile(mx, 99, axis=1) <= 24
    return dark[:int(len(dark) * 0.03)].all() or dark[-int(len(dark) * 0.03):].all()


def analyse_picture(path):
    if has_bars(path):
        box = vp.detect_content_box(path)
    else:
        cap0 = cv2.VideoCapture(path)
        box = (0, 0, int(cap0.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap0.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    x0, y0, W, H = box
    det = cv2.FaceDetectorYN.create(vp.YUNET, "", (320, 320), 0.6)
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    step = max(1, int(round(fps * STEP)))
    glare_blue = []
    faces, frontal, glare, sharp, light, clip = [], [], [], [], [], []
    clutter, motion, best = [], [], None
    prev = None
    for i in range(0, n, step):
        cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ok, f = cap.read()
        if not ok:
            break
        img = f[y0:y0 + H, x0:x0 + W]
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (160, int(160 * H / W)), interpolation=cv2.INTER_AREA).astype(np.float32)
        fr = face_rows(det, img)
        person = np.zeros(gray.shape, bool)
        if fr:
            fx, fy, fw, fh = [int(v) for v in fr[0][:4]]
            lm = np.array(fr[0][4:14]).reshape(5, 2)          # r-eye, l-eye, nose, r-mouth, l-mouth
            faces.append((fh, (fy) / H, (fx + fw / 2) / W))
            eye_d = np.linalg.norm(lm[1] - lm[0]) or 1
            yaw = (lm[2, 0] - (lm[0, 0] + lm[1, 0]) / 2) / eye_d
            frontal.append(abs(yaw) < 0.12)
            # person region: face box widened and extended to the bottom of frame (torso)
            px0, px1 = max(0, fx - fw), min(W, fx + 2 * fw)
            person[max(0, fy - fh // 2):, px0:px1] = True
            face = img[max(0, fy):fy + fh, max(0, fx):fx + fw]
            if face.size:
                fg = cv2.cvtColor(face, cv2.COLOR_BGR2GRAY)
                sharp.append(cv2.Laplacian(fg, cv2.CV_64F).var())
                light.append(float(fg.mean()))
                skin = np.percentile(fg, 90)
                # lens highlights: very bright, low-saturation pixels around the eyes
                r = int(eye_d * 0.32)
                hits = blue = tot = 0
                hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
                for ex, ey in lm[:2]:
                    ex, ey = int(ex), int(ey)
                    patch = hsv[max(0, ey - r):ey + r, max(0, ex - int(r * 1.4)):ex + int(r * 1.4)]
                    if patch.size:
                        v, s, hue = patch[..., 2].astype(int), patch[..., 1].astype(int), patch[..., 0].astype(int)
                        bright = v > max(skin + 35, 170)
                        bl = bright & (hue >= 95) & (hue <= 135) & (s >= 90)     # blue = a screen reflection
                        hits += int((bright & (s < 90)).sum() + bl.sum())
                        blue += int(bl.sum())
                        tot += v.size
                glare.append(hits / max(tot, 1))
                glare_blue.append(blue / max(hits, 1))
            score = fh * (1.5 if frontal[-1] else 1)
            if best is None or score > best[0]:
                best = (score, i)
        else:
            faces.append(None)
        clip.append(float(((gray > 250) | (gray < 5)).mean()))
        # background clutter: edge density away from the person
        edges = cv2.Canny(gray, 60, 160) > 0
        bg = ~person
        if bg.sum() > 0.1 * bg.size:
            clutter.append(float(edges[bg].mean()))
        # gesture energy: change in the body region, frame to frame (face excluded)
        if prev is not None:
            d = np.abs(small - prev)
            if fr:
                sx = 160 / W
                fx, fy, fw, fh = [int(v * sx) for v in fr[0][:4]]
                d[max(0, fy):fy + fh, max(0, fx):fx + fw] = 0
            motion.append(float(d.mean()))
        prev = small
    found = [f for f in faces if f]
    fh = np.array([f[0] for f in found]) if found else np.array([0.0])
    return {
        "box": [int(v) for v in box], "fps": fps, "frames": n, "duration": n / fps,
        "face_found": len(found) / max(len(faces), 1),
        "face_px": float(np.median(fh)), "face_px_p10": float(np.percentile(fh, 10)),
        "face_frac": float(np.median(fh) / H),
        "headroom": float(np.median([f[1] for f in found])) if found else None,
        "centre": float(np.median([f[2] for f in found])) if found else None,
        "facing_lens": float(np.mean(frontal)) if frontal else 0.0,
        "glare": float(np.percentile(glare, 75)) if glare else 0.0,
        "glare_blue": float(np.mean(glare_blue)) if glare_blue else 0.0,
        "sharpness": float(np.median(sharp)) if sharp else 0.0,
        "face_light": float(np.median(light)) if light else 0.0,
        "clipped": float(np.mean(clip)),
        "clutter": float(np.median(clutter)) if clutter else 0.0,
        "motion": [round(m, 2) for m in motion],
        "best_frame": best[1] if best else n // 2,
    }


# ---------------------------------------------------------------- sound + speech

def transcribe(paths, cache):
    todo = [p for p in paths if not os.path.exists(cache(p))]
    if todo:
        out = adir("_tmp_stt.json")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        r = subprocess.run([STT_PY, os.path.join(HERE, "stt_helper.py"), out, *todo], capture_output=True, text=True)
        if r.returncode:
            sys.exit("transcription failed:\n" + r.stderr[-2000:])
        res = json.load(open(out, encoding="utf-8"))
        for p in todo:
            json.dump(res[p], open(cache(p), "w", encoding="utf-8"), indent=1)
        os.remove(out)
    return {p: json.load(open(cache(p), encoding="utf-8")) for p in paths}


def pitch_track(x, words):
    """F0 (Hz) every 10 ms inside words, by normalised autocorrelation; unvoiced frames dropped."""
    win, hop = 640, 160
    lo, hi = SR // 500, SR // 75
    f0 = []
    for w in words:
        a, b = int(w["start"] * SR), int(w["end"] * SR)
        for s in range(a, b - win, hop):
            fr = x[s:s + win] - x[s:s + win].mean()
            e = (fr ** 2).sum()
            if e < 1e-4:
                continue
            ac = np.fft.irfft(np.abs(np.fft.rfft(fr, 2 * win)) ** 2)[:win]
            ac /= ac[0]
            k = lo + int(np.argmax(ac[lo:hi]))
            if ac[k] > 0.5:
                f0.append(SR / k)
    return np.array(f0)


def analyse_sound(path, tr):
    x = pcm(path)
    words = [w for s in tr["segments"] for w in s["words"]]
    lufs, peak = (None, None)
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-map", "0:a:0", "-af", "ebur128=peak=true",
                        "-f", "null", "-"], capture_output=True, text=True).stderr
    i = re.findall(r"I:\s+(-?[\d.]+) LUFS", r)
    p = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", r)
    lufs, peak = (float(i[-1]) if i else None), (float(p[-1]) if p else None)
    hop = SR // 20                                         # 50 ms
    n = len(x) // hop
    rms = db(np.sqrt((x[:n * hop].reshape(n, hop) ** 2).mean(1)))
    speech = np.zeros(n, bool)
    for w in words:
        speech[max(0, int((w["start"] - 0.15) * 20)):int((w["end"] + 0.15) * 20)] = True
    live = rms > -90                                       # ignore digital silence (edited / gated audio)
    quiet = rms[~speech & live] if (~speech & live).sum() > 20 else rms[live]
    floor = float(np.percentile(quiet, 20)) if len(quiet) else -90.0
    talk = float(np.percentile(rms[speech], 50)) if speech.any() else floor
    # loud non-speech moments (cat, door, bumps): nearly as loud as her voice, outside her words
    events, cur = [], None
    for k in np.where((~speech) & (rms > max(floor + 25, talk - 10)))[0]:
        if cur and k - cur[1] <= 4:
            cur[1] = k
        else:
            cur = [k, k]
            events.append(cur)
    kept = []
    for a, b in events:
        if b - a < 2:
            continue
        seg = x[a * hop:(b + 1) * hop]
        spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
        cent = float((spec * np.fft.rfftfreq(len(seg), 1 / SR)).sum() / max(spec.sum(), 1e-9))
        # breaths and 's' sounds at word edges are bright (>3 kHz) and not louder than her voice
        if rms[a:b + 1].max() >= talk - 3 and cent < 3000:
            kept.append((round(a / 20, 1), round((b + 1) / 20, 1)))
    events = kept
    # speaking pace, pauses
    pauses = []
    for a, b in zip(words, words[1:]):
        g = b["start"] - a["end"]
        if g >= 0.7:
            pauses.append({"t": round(a["end"], 2), "len": round(g, 2), "after": a["word"]})
    spoken = sum(w["end"] - w["start"] for w in words)
    span = (words[-1]["end"] - words[0]["start"]) if words else 0
    talk_time = span - sum(p["len"] for p in pauses)
    f0 = pitch_track(x, words)
    if len(f0) > 50:
        semis = 12 * np.log2(f0 / np.median(f0))
        prange = float(np.percentile(semis, 90) - np.percentile(semis, 10))
        pmed = float(np.median(f0))
    else:
        prange, pmed = None, None
    wl = [float(np.mean(rms[int(w["start"] * 20):max(int(w["start"] * 20) + 1, int(w["end"] * 20))])) for w in words]
    return {
        "lufs": lufs, "peak": peak, "noise_floor": round(floor, 1), "snr": round(talk - floor, 1),
        "noise_events": events,
        "words": len(words), "first_word": words[0]["start"] if words else None,
        "last_word": words[-1]["end"] if words else None,
        "wpm": round(len(words) / (talk_time / 60), 1) if talk_time > 0 else None,
        "pauses": pauses, "pitch_range_st": round(prange, 1) if prange else None,
        "pitch_median_hz": round(pmed) if pmed else None,
        "loud_var_db": round(float(np.std(wl)), 1) if wl else None,
        "transcript": " ".join(w["word"] for w in words),
        "word_times": [[w["word"], w["start"], w["end"]] for w in words],
    }


def accuracy(ref_text, heard_text):
    ref, heard = norm_words(ref_text), norm_words(heard_text)
    if not ref:
        return None
    sm = difflib.SequenceMatcher(None, ref, heard, autojunk=False)
    ok, missed, changed, added = 0, [], [], []
    for op, a0, a1, b0, b1 in sm.get_opcodes():
        if op == "equal":
            ok += a1 - a0
        elif op == "delete":
            missed.append(" ".join(ref[a0:a1]))
        elif op == "replace":
            changed.append((" ".join(ref[a0:a1]), " ".join(heard[b0:b1])))
        elif op == "insert":
            added.append(" ".join(heard[b0:b1]))
    return {"score": round(ok / len(ref), 3), "missed": missed, "changed": changed, "added": added}


# ---------------------------------------------------------------- judgements

F_ORIG = "Get the phone closer (chest-up), and use the phone's own file, not a TikTok download: swaps want your face 200+ px tall"
F_WALL = "Film against the plain wall, with nothing on it behind you"
F_SCREEN = "Dim the screen you read from and put it just below or beside the lens; tilt your glasses down a touch"
F_LAMP = "Move the lamp higher or further to the side; tilt your glasses down a touch"
F_NOISE = "Keep pets and doors quiet, or simply do the take again"
F_LOUD = "Use the clip-on mic (or get the phone closer): your voice is recording quietly"
F_ROOM = "Turn off fans and the heater or AC while you film"
F_CHEST = "Casting tapes: frame chest-up, not full body"
F_WAIST = "Takes for a cartoon character: step back to waist-up so your hands are in frame"
F_HEAD = "Raise the phone or tilt it so your eyes sit about a third from the top"
F_RES = "Set the phone camera to 1080p at 30 fps: bigger files take longer to send and the studio scales them down anyway"


def cards(p, s):
    """Readiness for each kind of job (name, colour, why) and the fixes for the next recording."""
    out, fixes = [], []
    fix = lambda f: fixes.append(f) if f not in fixes else None
    fpx, ff = p["face_px"], p["face_found"]
    H = p["box"][3]
    # character swap: face size drives distortion (>=200 px fine, <100 px breaks; 2x upscale helps 100-200)
    if fpx >= 200 and ff > 0.9:
        out.append(("Character swap", "green", f"face {fpx:.0f} px"))
    elif fpx >= 100:
        out.append(("Character swap", "amber", f"face {fpx:.0f} px - works with 2x upscale; 200+ px is clean"))
        fix(F_ORIG)
    else:
        out.append(("Character swap", "red", f"face {fpx:.0f} px - too small for a clean swap"))
        fix(F_ORIG)
    # background swap: matting needs a clear outline; clutter makes the edges and the 'plain wall' read worse
    if ff < 0.8:
        out.append(("Background swap", "red", f"face found in only {ff:.0%} of frames"))
    elif p["clutter"] > 0.02:
        out.append(("Background swap", "amber", "busy background behind you - matting works but edges suffer"))
        fix(F_WALL)
    elif H < 720:
        out.append(("Background swap", "amber", f"picture only {H} px tall - must be upscaled first"))
        fix(F_ORIG)
    else:
        out.append(("Background swap", "green", "plain background, clear outline"))
    # animation / driving an animated character: needs torso + hands in frame
    if p["face_frac"] > 0.25:
        out.append(("Drive an animated character", "amber", "close-up - only head and shoulders are in frame"))
        fix(F_WAIST)
    elif ff > 0.9 and fpx >= 60:
        out.append(("Drive an animated character", "green", "waist-up, face tracked throughout"))
    else:
        out.append(("Drive an animated character", "amber", f"face {fpx:.0f} px / found {ff:.0%} of the time"))
        fix(F_ORIG)
    # casting self-tape conventions
    probs = []
    if p["clutter"] > 0.02:
        probs.append("busy background")
        fix(F_WALL)
    if p["glare"] > 0.015:
        if p.get("glare_blue", 0) > 0.25:
            probs.append("blue screen reflections in your glasses")
            fix(F_SCREEN)
        else:
            probs.append("lamp glare in your glasses")
            fix(F_LAMP)
    if s["noise_events"]:
        probs.append(f"{len(s['noise_events'])} loud background noise(s) at " + ", ".join(f"{a:.0f}s" for a, _ in s["noise_events"][:4]))
        fix(F_NOISE)
    if s["lufs"] is not None and s["lufs"] < -26:
        probs.append(f"voice quiet ({s['lufs']:.0f} LUFS)")
        fix(F_LOUD)
    if s["snr"] < 25:
        probs.append(f"room noise high (speech only {s['snr']:.0f} dB above it)")
        fix(F_ROOM)
    if p["face_frac"] < 0.08:
        probs.append("very wide for a casting monologue")
        fix(F_CHEST)
    if p["headroom"] is not None and (p["headroom"] > 0.3 or p["headroom"] < 0.03):
        probs.append("eyes sit low in the frame")
        fix(F_HEAD)
    W, H = p["box"][2], p["box"][3]
    if min(W, H) > 1080 or p.get("fps", 30) > 31:
        fix(F_RES)
    out.append(("Casting self-tape", "green" if not probs else ("amber" if len(probs) <= 2 else "red"),
                "; ".join(probs) or "clean frame, sound and background"))
    return out, fixes


# ---------------------------------------------------------------- report

def spark(vals, w=260, h=40, color="#3b6fd9"):
    if not vals:
        return ""
    v = np.array(vals, float)
    k = max(1, len(v) // w)
    v = v[:len(v) // k * k].reshape(-1, k).mean(1)
    mx = max(v.max(), 1e-6)
    pts = " ".join(f"{i * w / max(len(v) - 1, 1):.1f},{h - v[i] / mx * (h - 2) - 1:.1f}" for i in range(len(v)))
    return f'<svg width="{w}" height="{h}"><polyline fill="none" stroke="{color}" stroke-width="1.5" points="{pts}"/></svg>'


def pause_map(s, dur, w=520):
    bars = "".join(f'<rect x="{wt[1] / dur * w:.1f}" y="4" width="{max(1, (wt[2] - wt[1]) / dur * w):.1f}" height="14" fill="#3b6fd9"/>'
                   for wt in s["word_times"])
    marks = "".join(f'<rect x="{a / dur * w:.1f}" y="0" width="{max(2, (b - a) / dur * w):.1f}" height="22" fill="#e0533d" opacity=".7"/>'
                    for a, b in s["noise_events"])
    return f'<svg width="{w}" height="22"><rect width="{w}" height="22" fill="#eef1f6"/>{bars}{marks}</svg>'


def write_report(actor, takes):
    C = {"green": "#2e9d5b", "amber": "#d89a1d", "red": "#d2463a"}
    pieces = {}
    for t in takes:
        pieces.setdefault(t["piece"], []).append(t)
    h = [f"""<!doctype html><meta charset="utf-8"><title>{actor} - actor kit</title>
<style>body{{font:14px system-ui,Segoe UI,sans-serif;margin:24px;color:#1d2330;max-width:1200px}}
h1{{margin:0 0 4px}}h2{{margin:28px 0 8px;border-bottom:2px solid #dde3ee;padding-bottom:4px}}
.take{{display:grid;grid-template-columns:220px 1fr;gap:16px;margin:14px 0;padding:14px;border:1px solid #dde3ee;border-radius:10px}}
.take img{{width:220px;border-radius:6px}}.card{{display:flex;gap:8px;margin:3px 0}}
.dot{{flex:none;width:11px;height:11px;border-radius:50%;margin-top:4px}}table{{border-collapse:collapse;margin:8px 0}}
td,th{{padding:5px 10px;border-bottom:1px solid #e5e9f1;text-align:right}}th:first-child,td:first-child{{text-align:left}}
.muted{{color:#69738a}}.better{{color:#2e9d5b;font-weight:600}}.worse{{color:#d2463a;font-weight:600}}
details{{margin:4px 0}}code{{background:#f2f4f8;padding:1px 4px;border-radius:4px}}</style>
<h1>{html.escape(actor.title())} — actor kit</h1><div class="muted">Generated offline from {len(takes)} take(s).
Blue bars = words, red = loud background noise.</div>"""]
    for piece, ts in pieces.items():
        ts.sort(key=lambda t: (t["date"], t["label"]))
        h.append(f"<h2>{html.escape(piece.replace('-', ' ').title())}</h2>")
        ref = ts[0].get("ref_name")
        if len(ts) > 1:
            rows = [("Run time (s)", lambda t: t["sound"]["last_word"] - t["sound"]["first_word"], None, "{:.0f}"),
                    ("Line accuracy", lambda t: t["acc"]["score"] if t.get("acc") else None, +1, "{:.0%}"),
                    ("Pace (words/min)", lambda t: t["sound"]["wpm"], None, "{:.0f}"),
                    ("Pauses over 0.7 s", lambda t: len(t["sound"]["pauses"]), None, "{:.0f}"),
                    ("Longest pause (s)", lambda t: max([p["len"] for p in t["sound"]["pauses"]] or [0]), None, "{:.1f}"),
                    ("Vocal range (semitones)", lambda t: t["sound"]["pitch_range_st"], +1, "{:.1f}"),
                    ("Volume variety (dB)", lambda t: t["sound"]["loud_var_db"], +1, "{:.1f}"),
                    ("Gesture energy", lambda t: float(np.mean(t["pic"]["motion"])) if t["pic"]["motion"] else 0, None, "{:.1f}"),
                    ("Facing the lens", lambda t: t["pic"]["facing_lens"], None, "{:.0%}")]
            h.append("<table><tr><th>Progress</th>" + "".join(f"<th>{html.escape(t['label'])}<br><span class=muted>{t['date']}</span></th>" for t in ts) + "</tr>")
            for name, fn, good, fmt in rows:
                vals = [fn(t) for t in ts]
                cells = []
                for k, v in enumerate(vals):
                    cls = ""
                    if name == "Line accuracy" and ts[k].get("is_ref"):
                        cells.append('<td class="muted">reference</td>')
                        continue
                    prev_ok = k and vals[k - 1] is not None and not (name == "Line accuracy" and ts[k - 1].get("is_ref"))
                    if good and prev_ok and v is not None and abs(v - vals[k - 1]) > 1e-9:
                        cls = "better" if (v - vals[k - 1]) * good > 0 else "worse"
                    cells.append(f'<td class="{cls}">{fmt.format(v) if v is not None else "-"}</td>')
                h.append(f"<tr><td>{name}</td>{''.join(cells)}</tr>")
            h.append("</table>")
            h.append(f'<div class="muted">Line accuracy is measured against {html.escape(ref)}; speech-to-text slips count against it, so read it as a guide, not a grade. '
                     "Green/red mark a change from the take before for measures where more is better; pace, pauses, "
                     "gestures and eyeline are choices, so they are shown without a verdict.</div>")
        for t in ts:
            p, s = t["pic"], t["sound"]
            cs = "".join(f'<div class="card"><span class="dot" style="background:{C[c]}"></span><div><b>{n}</b> — {html.escape(why)}</div></div>'
                         for n, c, why in t["cards"])
            acc = ""
            if t.get("acc") and t["acc"]["score"] < 1 and not t.get("is_ref"):
                a = t["acc"]
                acc = (f"<details><summary>Lines: {a['score']:.0%} vs reference — {len(a['missed'])} dropped, "
                       f"{len(a['changed'])} changed, {len(a['added'])} added</summary><ul>"
                       + "".join(f"<li>dropped: <i>{html.escape(m)}</i></li>" for m in a["missed"])
                       + "".join(f"<li>changed: <i>{html.escape(x)}</i> → <i>{html.escape(y)}</i></li>" for x, y in a["changed"])
                       + "".join(f"<li>added: <i>{html.escape(m)}</i></li>" for m in a["added"]) + "</ul></details>")
            dur = max(p["duration"], 1)
            h.append(f"""<div class="take"><img src="stills/{t['id']}.jpg"><div>
<b>{html.escape(t['label'])}</b> <span class=muted>{t['date']} · {p['duration']:.0f}s · picture {p['box'][2]}x{p['box'][3]} ·
face {p['face_px']:.0f}px · {s['lufs'] if s['lufs'] is not None else '-'} LUFS · pitch ~{s['pitch_median_hz'] or '-'} Hz</span>
<div style="margin:8px 0">{cs}</div>
<div class=muted>Speech and noise</div>{pause_map(s, dur)}
<div class=muted>Gesture energy over time</div>{spark(p['motion'])}
{acc}</div></div>""")
    h.append("<h2>Fix list for the next recording</h2><ul>")
    tips = {}
    for t in takes:
        for f in t["fixes"]:
            tips.setdefault(f, set()).add(t["label"])
    for tip, who in sorted(tips.items(), key=lambda kv: -len(kv[1])):
        h.append(f"<li>{html.escape(tip)} <span class=muted>({', '.join(sorted(who))})</span></li>")
    h.append("</ul>")
    open(adir(actor, "report.html"), "w", encoding="utf-8").write("\n".join(h))


# ---------------------------------------------------------------- command

def take_file(actor, take):
    for f in glob.glob(adir(actor, "takes", take + ".*")):
        if f.lower().endswith(VIDEO_EXT):
            return f
    sys.exit(f"no take called {take} in {adir(actor, 'takes')}")


def analyse(actor, f, force=False, trs=None):
    """The cached analysis of one take (picture, sound and speech), redone when the file is newer or with force."""
    an = adir(actor, "analysis")
    os.makedirs(an, exist_ok=True)
    tid = os.path.splitext(os.path.basename(f))[0]
    cache = os.path.join(an, tid + ".json")
    if os.path.exists(cache) and not force and os.path.getmtime(cache) > os.path.getmtime(f):
        return json.load(open(cache, encoding="utf-8"))
    if trs is None:
        trs = transcribe([f], lambda x: os.path.join(an, tid + ".transcript.json"))
    vp.log(f"analysing {os.path.basename(f)}")
    date, piece, label = parse_take(f)
    t = {"id": tid, "file": f, "date": date, "piece": piece, "label": label,
         "pic": analyse_picture(f), "sound": analyse_sound(f, trs[f])}
    json.dump(t, open(cache, "w", encoding="utf-8"), indent=1)
    return t


def save_still(actor, t):
    p = t["pic"]
    os.makedirs(adir(actor, "stills"), exist_ok=True)
    cap = cv2.VideoCapture(t["file"])
    cap.set(cv2.CAP_PROP_POS_FRAMES, p["best_frame"])
    ok, img = cap.read()
    if ok:
        x0, y0, W, H = p["box"]
        img = img[y0:y0 + H, x0:x0 + W]
        cv2.imwrite(adir(actor, "stills", t["id"] + ".jpg"), cv2.resize(img, (440, int(440 * H / W))))


def performance_span(t, pad_in=1.0, pad_out=1.5):
    """Start and end of the performance: from just before her first word to just after her last."""
    s, dur = t["sound"], t["pic"]["duration"]
    if s.get("first_word") is None:
        return 0.0, dur
    return max(0.0, s["first_word"] - pad_in), min(dur, s["last_word"] + pad_out)


def cmd_card(a):
    f = take_file(a.actor, a.take)
    t = analyse(a.actor, f, a.force)
    save_still(a.actor, t)
    cards_, fixes = cards(t["pic"], t["sound"])
    p, s = t["pic"], t["sound"]
    card = {"id": t["id"], "cards": [{"name": n, "colour": c, "why": w} for n, c, w in cards_], "fixes": fixes,
            "duration": round(p["duration"], 1), "size": p["box"][2:], "fps": round(p["fps"], 2),
            "face_px": round(p["face_px"]), "glare": round(p["glare"], 4), "lufs": s["lufs"], "peak": s["peak"],
            "snr": s["snr"], "wpm": s["wpm"], "words": s["words"], "span": [round(v, 2) for v in performance_span(t)],
            "noise_events": s["noise_events"], "still": f"actors/{a.actor}/stills/{t['id']}.jpg"}
    out = adir(a.actor, "analysis", t["id"] + ".card.json")
    json.dump(card, open(out, "w", encoding="utf-8"), indent=1)
    vp.log(f"card -> {out}")


LOUD_TARGET, PEAK_MAX = -16.0, -1.5   # casting platforms play tapes at about -16 LUFS


def cmd_preview(a):
    """Device playback only. Never trim, normalize or reserve for casting."""
    source = take_file(a.actor, a.take)
    original = os.stat(source)
    out = adir(a.actor, "analysis", a.take + ".preview.mp4")
    if os.path.isfile(out) and os.path.getmtime(out) >= original.st_mtime:
        return
    os.makedirs(os.path.dirname(out), exist_ok=True)
    part = out + ".part"
    try:
        # Copy compatible audio bit-for-bit. Other inputs need AAC for phone playback.
        codec = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "a:0",
            "-show_entries", "stream=codec_name", "-of", "csv=p=0", source], text=True).strip()
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-xerror", "-i", source,
            "-map", "0:v:0", "-map", "0:a:0?", "-vf",
            "scale='min(1920,iw)':'min(1920,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
            "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "20",
            "-pix_fmt", "yuv420p", "-c:a", "copy" if codec == "aac" else "aac",
            "-movflags", "+faststart", "-f", "mp4", part], check=True)
        current = os.stat(source)
        if not os.path.samestat(original, current) or original.st_mtime_ns != current.st_mtime_ns:
            raise ValueError("Take changed while making the preview.")
        os.replace(part, out)
    finally:
        if os.path.exists(part):
            os.remove(part)


def cmd_export(a):
    """A casting copy: the original performance, trimmed, with one overall volume change. No filters, no edits."""
    f = take_file(a.actor, a.take)
    t = analyse(a.actor, f)
    s0, s1 = performance_span(t)
    start = s0 if a.start is None else max(0.0, a.start)
    end = s1 if a.end is None else min(t["pic"]["duration"], a.end)
    if end - start < 1:
        sys.exit("that trim leaves less than a second")
    lufs, peak = t["sound"]["lufs"], t["sound"]["peak"]
    gain = 0.0
    if lufs is not None and lufs > -70:
        gain = LOUD_TARGET - lufs
        if peak is not None:
            gain = min(gain, PEAK_MAX - peak)          # never push the loudest moment into distortion
    gain = max(-20.0, min(20.0, gain))
    x0, y0, W, H = t["pic"]["box"]
    vf, cap = [], cv2.VideoCapture(f)
    full = (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    cap.release()
    if (x0, y0) != (0, 0) or (W, H) != full:
        vf.append(f"crop={W}:{H}:{x0}:{y0}")             # only black bars around the picture are removed
    if min(W, H) > 1080:                                  # 4K -> 1080p: casting sites play 1080p at most
        k = 1080 / min(W, H)
        vf.append(f"scale={int(W * k) // 2 * 2}:{int(H * k) // 2 * 2}:flags=lanczos")
    out_dir = adir(a.actor, "casting")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, a.out + ".mp4")
    note, part = out[:-4] + ".json", out + ".part"      # made beside the copy that is there, and swapped in when it is finished
    if os.path.exists(note):
        with open(note, encoding="utf-8") as fh:
            owner = json.load(fh).get("take")
        if owner != t["id"]:
            sys.exit("that file name belongs to the casting copy of another take. Ask for this copy again")
    cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", f, "-t", f"{end - start:.3f}"]
    if vf:
        cmd += ["-vf", ",".join(vf)]
    cmd += ["-c:v", "libx264", "-crf", "17", "-preset", "medium", "-pix_fmt", "yuv420p",
            "-af", f"volume={gain:.2f}dB", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-map_metadata", "-1",                        # a phone can write in the video where it was filmed: the copy leaves the house
            "-movflags", "+faststart", "-f", "mp4", part]
    info = {"take": t["id"], "start": round(start, 2), "end": round(end, 2), "gain_db": round(gain, 1),
            "loudness_before": lufs, "made": time.strftime("%Y-%m-%d %H:%M")}
    try:
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            sys.exit("export failed: " + r.stderr[-1500:])
        with open(note + ".part", "w", encoding="utf-8") as fh:
            json.dump(info, fh, indent=1)
        for attempt in range(40):                         # Windows won't replace a file while a device is still playing it
            try:
                os.replace(part, out)
                break
            except PermissionError:
                if attempt == 39:
                    sys.exit("the earlier copy is open on another device. Close it there and try again")
                time.sleep(.25)
        os.replace(note + ".part", note)
    finally:
        for p in (part, note + ".part"):
            if os.path.exists(p):
                os.remove(p)
    vp.log(f"casting copy {start:.1f}-{end:.1f} s, volume {gain:+.1f} dB -> {out}")


def cmd_prep(a):
    """The take as a vp.py take (for Put me in a set), cut to the performance so no time is spent on the run-up."""
    f = take_file(a.actor, a.take)
    t = analyse(a.actor, f)
    s0, s1 = performance_span(t)
    r = subprocess.run([sys.executable, os.path.join(HERE, "vp.py"), "prep", "--video", f, "--take", a.take,
                        "--start", f"{s0:.2f}", "--duration", f"{s1 - s0:.2f}"])
    sys.exit(r.returncode)


def cmd_check(a):
    takes_dir = adir(a.actor, "takes")
    an = adir(a.actor, "analysis")
    st = adir(a.actor, "stills")
    os.makedirs(an, exist_ok=True)
    os.makedirs(st, exist_ok=True)
    files = sorted(f for f in glob.glob(os.path.join(takes_dir, "*")) if f.lower().endswith(VIDEO_EXT))
    if not files:
        sys.exit(f"no takes in {takes_dir}")
    tid = lambda f: os.path.splitext(os.path.basename(f))[0]
    trs = transcribe(files, lambda f: os.path.join(an, tid(f) + ".transcript.json"))
    takes = []
    for f in files:
        t = analyse(a.actor, f, a.force, trs)
        t["file"] = f
        save_still(a.actor, t)
        takes.append(t)
    # line accuracy against the piece's script, or the fullest take
    for piece in {t["piece"] for t in takes}:
        ts = [t for t in takes if t["piece"] == piece]
        sp = adir(a.actor, "pieces", piece + ".txt")
        if os.path.exists(sp):
            ref_text, ref_name = open(sp, encoding="utf-8").read(), "the script (pieces\\" + piece + ".txt)"
        else:
            r = max(ts, key=lambda t: t["sound"]["words"])
            ref_text, ref_name = r["sound"]["transcript"], f"the fullest take ({r['label']}) - add pieces\\{piece}.txt for the real script"
        for t in ts:
            t["acc"] = accuracy(ref_text, t["sound"]["transcript"])
            t["ref_name"] = ref_name
            t["is_ref"] = (not os.path.exists(sp)) and t is r
    for t in takes:
        t["cards"], t["fixes"] = cards(t["pic"], t["sound"])
    write_report(a.actor, takes)
    lib = [{k: t[k] for k in ("id", "file", "date", "piece", "label")} |
           {"duration": round(t["pic"]["duration"], 1), "face_px": round(t["pic"]["face_px"]),
            "ready": {n: c for n, c, _ in t["cards"]}, "transcript": t["sound"]["transcript"]} for t in takes]
    json.dump(lib, open(adir(a.actor, "library.json"), "w", encoding="utf-8"), indent=1)
    vp.log(f"report -> {adir(a.actor, 'report.html')}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["check", "card", "export", "preview", "prep"])
    ap.add_argument("actor")
    ap.add_argument("take", nargs="?")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--out", help="export: file name without .mp4")
    ap.add_argument("--start", type=float, help="export: start (s); default just before her first word")
    ap.add_argument("--end", type=float, help="export: end (s); default just after her last word")
    a = ap.parse_args()
    if a.cmd != "check" and not a.take:
        ap.error(f"{a.cmd} needs a take")
    if a.cmd == "export" and not (a.out and re.match(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$", a.out)):
        ap.error("export needs --out: letters, numbers, - or _")
    globals()["cmd_" + a.cmd](a)


if __name__ == "__main__":
    main()
