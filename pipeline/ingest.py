"""Camera/phone footage -> analysed, organised takes -> batch processing -> stitched back together.

  ingest.py ingest --input FILE_OR_FOLDER --project NAME [--fps 23.976] [--gap 4]
  ingest.py batch  --project NAME --do asset|bgswap|swap [--clips ID,ID] [vp.py options...]
  ingest.py stitch --project NAME [--variant original|bg:NAME|swap:NAME|greenscreen] [--logo FILE]

Ingest (no GPU needed):
  * inventory + checks: resolution, frame rate (variable-frame-rate phones), HDR, rotation, letterbox bars, audio
  * conform: one constant-frame-rate, standard-colour master per file (video) + WAV (audio)
  * analysis: transcript with word timings, slate call + clap, "action"/"cut", loudness, faces/people
  * separate sound files: speech-less -> room tone; otherwise synced to the matching camera file by waveform
  * takes: one clip per take (a long phone recording is split at "cut"/"action" or long pauses)
  * writes clips.csv (edit it: rename, change in/out, set status=skip) and review.html (contact sheet)
Batch runs vp.py steps on every kept clip; stitch rebuilds the whole thing in clips.csv order with the
original audio, using processed clips where they exist and the original footage where they don't.
"""
import argparse, csv, glob, html, json, math, os, re, shutil, subprocess, sys, time

import cv2
import numpy as np

import vp

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECTS = os.path.join(HERE, "projects")
STT_PY = os.path.join(vp.ROOT, "selftape", "venv", "Scripts", "python.exe")
VIDEO_EXT = {".mov", ".mp4", ".m4v", ".mts", ".mxf", ".mkv", ".avi", ".webm"}
AUDIO_EXT = {".wav", ".bwf", ".mp3", ".m4a", ".aac", ".flac"}
log = vp.log


# ---------------------------------------------------------------- probing
def ffprobe_json(path):
    return json.loads(vp.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path]))


def frac(s):
    n, d = (s or "0/1").split("/")
    return float(n) / float(d) if float(d) else 0.0


def inspect(path):
    j = ffprobe_json(path)
    v = next((s for s in j["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in j["streams"] if s["codec_type"] == "audio"), None)
    info = {"file": path, "duration": float(j["format"].get("duration", 0)), "has_audio": a is not None}
    if a:
        info.update(audio_rate=int(a.get("sample_rate", 48000)), audio_channels=a.get("channels", 1))
    if not v:
        return info
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(sd["rotation"])
    rot = rot or int((v.get("tags") or {}).get("rotate", 0))
    w, h = v["width"], v["height"]
    if abs(rot) % 180 == 90:
        w, h = h, w
    transfer = v.get("color_transfer", "") or ""
    info.update(width=w, height=h, rotation=rot, codec=v["codec_name"], pix_fmt=v.get("pix_fmt"),
                fps=frac(v.get("avg_frame_rate")), fps_nominal=frac(v.get("r_frame_rate")),
                hdr=transfer in ("smpte2084", "arib-std-b67"), transfer=transfer,
                timecode=(v.get("tags") or {}).get("timecode") or (j["format"].get("tags") or {}).get("timecode"))
    # variable frame rate check on the first 20 s of packet timestamps (phones drop to ~24 fps in low light)
    pts = vp.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-read_intervals", "%+20", "-show_entries",
                  "packet=pts_time", "-of", "csv=p=0", path]).split()
    t = np.array(sorted(float(x) for x in pts if x.replace(".", "", 1).replace("-", "", 1).isdigit()))
    if len(t) > 10:
        d = np.diff(t)
        info["vfr"] = bool(np.std(d) / max(np.median(d), 1e-6) > 0.08)
    else:
        info["vfr"] = False
    return info


def parse_name(path):
    """Scene/shot/take from camera-report style names: 3B-7, 12A_3, 1-2 SER, S03_T02 ..."""
    b = os.path.splitext(os.path.basename(path))[0]
    m = re.match(r"^\s*(\d+)([A-Za-z]{0,2})[\s_-]+(\d+)", b) or re.match(r"(?i)^s(\d+)([a-z]?)[_ -]*t(\d+)", b)
    if m:
        return m.group(1), m.group(2).upper(), int(m.group(3))
    return None, None, None


def detect_bars(path, info):
    """Black bars baked into the frame (scope letterbox / pillarbox). Rows whose brightest pixel stays dark."""
    cap = cv2.VideoCapture(path)
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    mx = None
    for k in range(16):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(n * (k + 0.5) / 16))
        ok, f = cap.read()
        if not ok:
            continue
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        mx = g if mx is None else np.maximum(mx, g)
    if mx is None:
        return [0, 0, info["width"], info["height"]]
    H, W = mx.shape
    rows = np.where(np.percentile(mx, 99, axis=1) > 24)[0]
    cols = np.where(np.percentile(mx, 99, axis=0) > 24)[0]
    if not len(rows) or not len(cols):
        return [0, 0, W, H]
    y0, y1, x0, x1 = int(rows[0]), int(rows[-1]) + 1, int(cols[0]), int(cols[-1]) + 1
    # only treat as bars if they are a real band (>2% of the frame) on both sides
    if y0 < H * 0.02 or H - y1 < H * 0.02:
        y0, y1 = 0, H
    if x0 < W * 0.02 or W - x1 < W * 0.02:
        x0, x1 = 0, W
    y0, x0 = y0 + (y0 % 2), x0 + (x0 % 2)
    return [x0, y0, (x1 - x0) // 2 * 2, (y1 - y0) // 2 * 2]


def loudness(path):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-map", "0:a:0", "-af", "ebur128=peak=true",
                        "-f", "null", "-"], capture_output=True, text=True).stderr
    i = re.findall(r"I:\s+(-?[\d.]+) LUFS", r)
    p = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", r)
    return (float(i[-1]) if i else None), (float(p[-1]) if p else None)


# ---------------------------------------------------------------- audio analysis
SR_ENV = 100   # onset envelope rate (Hz)


def pcm(path, sr=16000):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(sr), "-af",
                          "highpass=f=150,lowpass=f=4000", "-f", "f32le", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.float32)


def onset_env(x, sr=16000):
    hop = sr // SR_ENV
    n = len(x) // hop
    e = np.sqrt((x[:n * hop].reshape(n, hop) ** 2).mean(1)) + 1e-5
    d = np.diff(np.log(e), prepend=np.log(e[0]))
    d[d < 0] = 0
    return d, e


def find_clap(env, energy, t0, t1):
    """Sharpest, loudest transient between t0 and t1 seconds (a slate clap). Returns time or None."""
    a, b = max(0, int(t0 * SR_ENV)), min(len(env), int(t1 * SR_ENV))
    if b - a < 10:
        return None
    seg = env[a:b] * np.sqrt(energy[a:b] / (np.median(energy) + 1e-6))
    k = int(np.argmax(seg))
    z = (seg[k] - np.median(seg)) / (np.std(seg) + 1e-6)
    return (a + k) / SR_ENV if z > 6 else None


def xcorr_env(a, b):
    """Offset (s) of b inside a, plus a confidence z-score."""
    a = (a - a.mean()) / (a.std() + 1e-9)
    b = (b - b.mean()) / (b.std() + 1e-9)
    n = 1 << int(math.ceil(math.log2(len(a) + len(b))))
    c = np.fft.irfft(np.fft.rfft(a, n) * np.conj(np.fft.rfft(b, n)), n)
    c = np.concatenate([c[-(len(b) - 1):], c[:len(a)]])
    k = int(np.argmax(c))
    return (k - (len(b) - 1)) / SR_ENV, float((c[k] - c.mean()) / (c.std() + 1e-9))


def words_of(tr):
    out = []
    for s in tr.get("segments", []):
        for w in s.get("words", []):
            out.append((w["start"], w["end"], re.sub(r"[^a-z']", "", w["word"].lower())))
    return out


def phrase_times(words, phrase):
    p = phrase.split()
    hits = []
    for i in range(len(words) - len(p) + 1):
        if all(words[i + j][2] == p[j] for j in range(len(p))):
            hits.append((words[i][0], words[i + len(p) - 1][1]))
    return hits


SLATE = ["mark it", "marker", "mark", "sticks", "slate"]
ACTION = ["action"]
# only "cut" is reliable: transcribers mistime chatter like "good stuff, thank you" inside long segments
END = ["cut", "cutting"]


def find_takes(tr, env, energy, duration, gap):
    """Split one recording into takes using slate calls, claps, 'action'/'cut' and long pauses."""
    words = words_of(tr)
    slates = sorted(t for p in SLATE for t, _ in phrase_times(words, p))
    actions = sorted(e for p in ACTION for _, e in phrase_times(words, p))
    ends = sorted(s for p in END for s, _ in phrase_times(words, p))
    # collapse slate words that belong to the same slate (within 6 s)
    starts = []
    for t in slates:
        if not starts or t - starts[-1] > 6:
            starts.append(t)
    takes = []
    if starts:
        for i, st in enumerate(starts):
            nxt = starts[i + 1] if i + 1 < len(starts) else duration
            clap = find_clap(env, energy, st - 1, min(st + 5, nxt))
            act = next((a for a in actions if st < a < nxt), None)
            t_in = act + 0.3 if act else (clap + 2.0 if clap else st + 3.0)
            cut = next((e for e in ends if t_in + 2 < e < nxt), None)
            t_out = cut - 0.2 if cut else nxt - (0.5 if nxt < duration else 0)
            takes.append({"in": t_in, "out": t_out, "clap": clap, "slate": st, "action": act, "cut": cut})
    else:
        # no slate call heard: only trust a clap right at the start, otherwise keep the whole recording
        clap = find_clap(env, energy, 0, min(10, duration * 0.3))
        segs = tr.get("segments", [])
        if duration > 120 and segs:
            # long phone recording without slates: a pause of >= gap seconds separates takes
            blocks, cur = [], [segs[0]["start"], segs[0]["end"]]
            for s in segs[1:]:
                if s["start"] - cur[1] >= gap:
                    blocks.append(cur); cur = [s["start"], s["end"]]
                else:
                    cur[1] = s["end"]
            blocks.append(cur)
            for b0, b1 in blocks:
                takes.append({"in": max(0, b0 - 1.0), "out": min(duration, b1 + 1.0), "clap": None, "slate": None,
                              "action": None, "cut": None})
        else:
            act = next(iter(actions), None)
            t_in = act + 0.3 if act else (clap + 2.0 if clap else 0.0)
            cut = next((e for e in ends if e > t_in + 2), None)
            takes.append({"in": t_in, "out": cut - 0.2 if cut else duration, "clap": clap, "slate": None,
                          "action": act, "cut": cut})
    for t in takes:
        t["in"], t["out"] = round(max(0.0, t["in"]), 2), round(min(duration, max(t["out"], t["in"] + 0.5)), 2)
        lines = [s["text"] for s in tr.get("segments", []) if t["in"] <= s["start"] < t["out"]]
        t["first_line"] = lines[0][:80] if lines else ""
        t["dialogue_lines"] = len(lines)
    return takes


# ---------------------------------------------------------------- video analysis
def faces_in(path, t0, t1, fps, samples=12):
    det = cv2.FaceDetectorYN.create(vp.YUNET, "", (320, 320), 0.6)
    cap = cv2.VideoCapture(path)
    heights, counts = [], []
    for k in range(samples):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int((t0 + (t1 - t0) * (k + 0.5) / samples) * fps))
        ok, f = cap.read()
        if not ok:
            continue
        det.setInputSize((f.shape[1], f.shape[0]))
        _, fs = det.detect(f)
        n = 0 if fs is None else len(fs)
        counts.append(n)
        if n:
            heights.append(float(max(fs[:, 3])))
    people = int(np.percentile(counts, 75)) if counts else 0
    if not people and counts and np.mean(np.array(counts) > 0) >= 0.25:
        people = 1                      # small/distant faces are missed in some frames
    return (round(float(np.median(heights)), 1) if heights else 0.0), people


def thumbs(path, times, out, box):
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 24
    x, y, w, h = box
    tiles = []
    for t in times:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * fps))
        ok, f = cap.read()
        if not ok:
            f = np.zeros((h, w, 3), np.uint8)
        else:
            f = f[y:y + h, x:x + w]
        tiles.append(cv2.resize(f, (320, int(320 * h / w))))
    cv2.imwrite(out, np.hstack(tiles), [cv2.IMWRITE_JPEG_QUALITY, 82])


# ---------------------------------------------------------------- ingest
def pdir(project, *sub):
    d = os.path.join(PROJECTS, project, *sub)
    os.makedirs(d, exist_ok=True)
    return d


def load_project(project):
    p = os.path.join(PROJECTS, project, "project.json")
    if not os.path.exists(p):
        sys.exit(f"no project '{project}' - run ingest first")
    return json.load(open(p, encoding="utf-8"))


def save_project(project, pj):
    json.dump(pj, open(os.path.join(PROJECTS, project, "project.json"), "w", encoding="utf-8"), indent=1)


def safe_id(path):
    return re.sub(r"[^A-Za-z0-9_-]+", "_", os.path.splitext(os.path.basename(path))[0]).strip("_")


def cmd_ingest(a):
    files = [a.input] if os.path.isfile(a.input) else sorted(
        p for p in glob.glob(os.path.join(a.input, "**", "*"), recursive=True) if os.path.isfile(p))
    vids = [f for f in files if os.path.splitext(f)[1].lower() in VIDEO_EXT]
    auds = [f for f in files if os.path.splitext(f)[1].lower() in AUDIO_EXT]
    skipped = [f for f in files if f not in vids and f not in auds]
    if not vids:
        sys.exit("no video files found in " + a.input)
    P = a.project
    masters, audio_dir, work = pdir(P, "masters"), pdir(P, "audio"), pdir(P, "work")
    log(f"{len(vids)} video, {len(auds)} audio file(s); ignoring {len(skipped)} other file(s)")

    infos = []
    for f in vids:
        info = inspect(f)
        info["id"] = safe_id(f)
        info["scene"], info["shot"], info["take_no"] = parse_name(f)
        infos.append(info)
    fps = a.fps or max(set(round(i["fps"], 3) for i in infos), key=lambda r: sum(round(i["fps"], 3) == r for i in infos))
    log(f"project frame rate {fps:g} fps")

    # 1. conform every camera file: constant frame rate, standard colour, rotation applied
    for info in infos:
        m, wav = os.path.join(masters, info["id"] + ".mp4"), os.path.join(audio_dir, info["id"] + ".wav")
        info["master"], info["wav"] = m, wav if info["has_audio"] else None
        notes = []
        if info["vfr"]:
            notes.append("variable frame rate -> conformed")
        if info["hdr"]:
            notes.append("HDR -> tone-mapped to SDR")
        if info["rotation"]:
            notes.append(f"rotated {info['rotation']} deg")
        if abs(info["fps"] - fps) > 0.01:
            notes.append(f"{info['fps']:.3f} fps -> {fps:g}")
        info["notes"] = notes
        if os.path.exists(m) and not a.force:
            continue
        vf = []
        if info["hdr"]:
            vf.append("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
                      "zscale=t=bt709:m=bt709:r=tv")
        vf.append("format=yuv420p")
        log(f"conform {info['id']} ({', '.join(notes) or 'ok'})")
        vp.ff("-i", info["file"], "-map", "0:v:0", "-vf", ",".join(vf), "-fps_mode", "cfr", "-r", f"{fps:.6f}",
              "-c:v", "libx264", "-crf", "14", "-preset", "medium", "-colorspace", "bt709", "-color_primaries", "bt709",
              "-color_trc", "bt709", "-an", m)
        if info["has_audio"]:
            vp.ff("-i", info["file"], "-map", "0:a:0", "-ar", "48000", "-c:a", "pcm_s24le", wav)

    # 2. speech: transcribe camera audio + separate sound files in one model load
    tr_path = os.path.join(work, "transcripts.json")
    tr = json.load(open(tr_path, encoding="utf-8")) if os.path.exists(tr_path) else {}
    todo = [i["wav"] for i in infos if i["wav"] and i["wav"] not in tr] + [f for f in auds if f not in tr]
    if todo:
        log(f"transcribing {len(todo)} audio track(s) (offline, CPU)")
        tmp = tr_path + ".new"
        r = subprocess.run([STT_PY, "-I", os.path.join(HERE, "stt_helper.py"), tmp, *todo])
        if r.returncode:
            sys.exit("transcription failed")
        tr.update(json.load(open(tmp, encoding="utf-8")))
        os.remove(tmp)
        json.dump(tr, open(tr_path, "w", encoding="utf-8"), indent=1)

    # 3. separate sound: room tone if speech-less, else sync to the best-matching camera file
    envs = {}
    for info in infos:
        if info["wav"]:
            envs[info["id"]] = onset_env(pcm(info["wav"]))
    sound = []
    for f in auds:
        has_speech = sum(len(s["text"]) for s in tr.get(f, {}).get("segments", [])) > 20
        entry = {"file": f, "speech": has_speech, "role": "room tone / ambience", "synced_to": None}
        if has_speech and envs:
            e, _ = onset_env(pcm(f))
            scores = sorted(((*xcorr_env(ce, e), vid) for vid, (ce, _) in envs.items()), key=lambda r: -r[1])
            off, z, vid = scores[0]
            second = scores[1][1] if len(scores) > 1 else 0
            if z >= 12 and z > 1.4 * second:
                entry.update(role="production sound", synced_to=vid, offset_s=round(off, 3), confidence=round(z, 1))
                info = next(i for i in infos if i["id"] == vid)
                synced = os.path.join(audio_dir, vid + "_sound.wav")
                # place the recorder's audio on the camera clock
                if off >= 0:
                    af = f"adelay={int(off * 1000)}:all=1"
                else:
                    af = f"atrim=start={-off}"
                vp.ff("-i", f, "-af", f"{af},apad", "-t", f"{info['duration']:.3f}", "-ar", "48000",
                      "-c:a", "pcm_s24le", synced)
                info["wav"] = synced
                info["notes"].append(f"sound from {os.path.basename(f)} (sync z={z:.0f})")
            else:
                entry["role"] = "speech, no matching camera take"
        sound.append(entry)
        log(f"sound file {os.path.basename(f)}: {entry['role']}" + (f" -> {entry['synced_to']}" if entry["synced_to"] else ""))

    # 4. one letterbox for the whole project (per-file detection varies by a few px -> jitter when stitched)
    for info in infos:
        W, H, _, info["frames"] = vp.probe(info["master"])
        info["bars"] = detect_bars(info["master"], {"width": W, "height": H})
    for size in set((i["width"], i["height"]) for i in infos):
        same = [i for i in infos if (i["width"], i["height"]) == size]
        barred = [i["bars"] for i in same if i["bars"][1] > 0 or i["bars"][0] > 0]
        if len(barred) >= max(1, len(same) // 2):
            box = [int(np.median([b[k] for b in barred])) // 2 * 2 for k in range(4)]
            for i in same:
                i["bars"] = box

    # 5. takes, faces, loudness, thumbnails
    clips = []
    tdir = pdir(P, "review", "thumbs")
    for info in infos:
        if info["wav"]:
            env, energy = envs.get(info["id"]) or onset_env(pcm(info["wav"]))
            cam_wav = os.path.join(audio_dir, info["id"] + ".wav")
            takes = find_takes(tr.get(cam_wav, {}), env, energy, info["duration"], a.gap)
            info["lufs"], info["peak_db"] = loudness(info["wav"])
        else:
            takes = [{"in": 0.0, "out": round(info["duration"], 2), "clap": None, "slate": None, "action": None,
                      "cut": None, "first_line": "", "dialogue_lines": 0}]
            info["lufs"] = info["peak_db"] = None
        for k, t in enumerate(takes):
            cid = info["id"] if len(takes) == 1 else f"{info['id']}_t{k + 1:02d}"
            face, people = faces_in(info["master"], t["in"], t["out"], fps)
            thumbs(info["master"], [t["in"] + 0.1, (t["in"] + t["out"]) / 2, max(t["in"], t["out"] - 0.2)],
                   os.path.join(tdir, cid + ".jpg"), info["bars"])
            clips.append({
                "clip": cid, "status": "keep", "source": info["id"], "scene": info["scene"] or "", "shot": info["shot"] or "",
                "take": info["take_no"] or (k + 1), "in_s": t["in"], "out_s": t["out"],
                "length_s": round(t["out"] - t["in"], 2), "people": people, "face_px": face,
                "first_line": t["first_line"], "clap_s": t["clap"] if t["clap"] is not None else "",
                "notes": "; ".join(info["notes"]),
            })
        log(f"{info['id']}: {len(takes)} take(s), bars {info['bars']}, faces ~{clips[-1]['face_px']} px")

    clips.sort(key=lambda c: (int(c["scene"]) if str(c["scene"]).isdigit() else 999, c["shot"], c["take"], c["clip"]))
    with open(os.path.join(PROJECTS, P, "clips.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(clips[0].keys()))
        w.writeheader(); w.writerows(clips)
    pj = {"project": P, "fps": fps, "created": time.strftime("%Y-%m-%d %H:%M"), "sources": infos,
          "sound_files": sound, "ignored": skipped}
    save_project(P, pj)
    write_review(P, pj, clips, tr)
    log(f"ingest done: {len(clips)} clip(s). Review: {os.path.join(PROJECTS, P, 'review.html')}")
    log(f"Edit {os.path.join(PROJECTS, P, 'clips.csv')} to change order, in/out or set status=skip.")


def write_review(P, pj, clips, tr):
    src = {s["id"]: s for s in pj["sources"]}
    rows = []
    for c in clips:
        s = src[c["source"]]
        warn = []
        if s.get("peak_db") is not None and s["peak_db"] > -1:
            warn.append("audio may clip")
        if s.get("lufs") is not None and s["lufs"] < -38:
            warn.append("audio very quiet")
        if not s.get("wav"):
            warn.append("no audio")
        if c["people"] and c["face_px"] and c["face_px"] < 100:
            warn.append(f"small faces ({c['face_px']:.0f} px): swap needs a crop/close-up")
        cam = os.path.join(PROJECTS, P, "audio", s["id"] + ".wav")
        lines = [x["text"] for x in tr.get(cam, {}).get("segments", []) if float(c["in_s"]) <= x["start"] < float(c["out_s"])]
        rows.append(f"""<tr><td><b>{html.escape(c['clip'])}</b><br>scene {html.escape(str(c['scene']))}{html.escape(c['shot'])}
 take {c['take']}<br>{c['in_s']}–{c['out_s']} s ({c['length_s']} s)<br>{c['people']} people, face {c['face_px']} px</td>
<td><img src="review/thumbs/{html.escape(c['clip'])}.jpg"></td>
<td>{'<br>'.join(html.escape(l) for l in lines[:6]) or '<i>no dialogue</i>'}</td>
<td>{html.escape(c['notes'])}<br><span class=w>{html.escape('; '.join(warn))}</span></td></tr>""")
    snd = "".join(f"<li>{html.escape(os.path.basename(s['file']))}: {html.escape(s['role'])}"
                  f"{' → ' + html.escape(s['synced_to']) if s['synced_to'] else ''}</li>" for s in pj["sound_files"])
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{html.escape(P)} – takes</title>
<style>body{{font:14px system-ui;margin:24px;color:#222}}table{{border-collapse:collapse}}td{{border-top:1px solid #ddd;
padding:8px;vertical-align:top}}img{{height:90px}}.w{{color:#b00}}</style></head><body>
<h1>{html.escape(P)}</h1><p>{len(clips)} takes at {pj['fps']:g} fps. Edit <code>clips.csv</code> to reorder, trim or skip.</p>
<ul>{snd}</ul><table>{''.join(rows)}</table></body></html>"""
    open(os.path.join(PROJECTS, P, "review.html"), "w", encoding="utf-8").write(page)


# ---------------------------------------------------------------- clips -> vp.py takes
def read_clips(P):
    with open(os.path.join(PROJECTS, P, "clips.csv"), encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def take_name(P, clip):
    return f"{P}__{clip}"


def make_take(P, pj, c, seg_seconds):
    """Turn one clip (frame range of a master, bars cropped) into a vp.py take with 5 s segments."""
    take = take_name(P, c["clip"])
    mpath = os.path.join(vp.TAKES, take, "manifest.json")
    if os.path.exists(mpath):
        return take
    s = next(x for x in pj["sources"] if x["id"] == c["source"])
    fps = pj["fps"]
    f0, f1 = int(round(float(c["in_s"]) * fps)), int(round(float(c["out_s"]) * fps))
    x, y, w, h = s["bars"]
    d = vp.take_dir(take, "source")
    src = os.path.join(d, "take.mp4")
    args = ["-i", s["master"]]
    if s.get("wav"):
        args += ["-i", s["wav"]]
    vf = f"trim=start_frame={f0}:end_frame={f1},setpts=PTS-STARTPTS,crop={w}:{h}:{x}:{y},setsar=1"
    out = ["-filter_complex", f"[0:v]{vf}[v]" + (f";[1:a]atrim=start={f0 / fps}:end={f1 / fps},asetpts=PTS-STARTPTS[a]"
                                                    if s.get("wav") else ""), "-map", "[v]"]
    if s.get("wav"):
        out += ["-map", "[a]", "-c:a", "aac", "-b:a", "256k"]
    vp.ff(*args, *out, "-c:v", "libx264", "-crf", "12", "-preset", "medium", "-pix_fmt", "yuv420p", src)
    W, H, _, n = vp.probe(src)
    seg = int(round(seg_seconds * fps))
    segs = []
    for i, s0 in enumerate(range(0, n, seg)):
        s1 = min(n, s0 + seg)
        p = os.path.join(d, f"seg{i:03d}.mp4")
        vp.ff("-i", src, "-vf", f"trim=start_frame={s0}:end_frame={s1},setpts=PTS-STARTPTS", "-an",
              "-c:v", "libx264", "-crf", "12", "-preset", "medium", "-pix_fmt", "yuv420p", p)
        segs.append({"file": p, "start": s0, "frames": s1 - s0})
    m = {"take": take, "video": s["master"], "content_box": [x, y, w, h], "trim_start": f0 / fps, "fps": fps,
         "frames": n, "size": [W, H], "segments": segs,
         # track up to 4 people: face counts miss backs of heads and partial bodies in drama coverage
         "people": 4, "detect_threshold": 0.35,
         "project": P, "clip": c["clip"], "created": time.strftime("%Y-%m-%d %H:%M")}
    vp.save_manifest(take, m)
    return take


def cmd_batch(a):
    P = a.project
    pj = load_project(P)
    clips = [c for c in read_clips(P) if c["status"].strip().lower() != "skip"]
    if a.clips:
        want = set(a.clips.split(","))
        clips = [c for c in clips if c["clip"] in want]
    for k, c in enumerate(clips):
        if int(c["people"] or 0) == 0:
            log(f"[{k + 1}/{len(clips)}] {c['clip']}: no people detected, left as original")
            continue
        log(f"[{k + 1}/{len(clips)}] {c['clip']} ({c['length_s']} s)")
        take = make_take(P, pj, c, a.seg_seconds)
        m = vp.load_manifest(take)
        if a.do in ("asset", "bgswap", "swap") and "asset" not in m:
            vp.cmd_asset(argparse.Namespace(take=take, force=False))
        if a.do == "bgswap":
            vp.cmd_bgswap(argparse.Namespace(take=take, background=a.background, harmonize=a.harmonize))
        elif a.do == "swap":
            vp.cmd_swap(argparse.Namespace(take=take, ref=a.ref, prompt=a.prompt, start=None, duration=None,
                                           out=a.out, seed=a.seed, force=False, max_aspect=a.max_aspect, height=a.height))
    log("batch done")


# ---------------------------------------------------------------- stitch
def processed_for(take, variant):
    d = os.path.join(vp.TAKES, take)
    if variant == "original":
        return None
    kind, _, name = variant.partition(":")
    pats = {"bg": f"bgswap/{take}_{name}.mp4", "swap": f"swap/{take}_{name}.mp4", "greenscreen": "asset/greenscreen.mp4"}
    p = os.path.join(d, pats.get(kind, "_none_"))
    return p if os.path.exists(p) else None


def tc(frames, fps):
    r = int(round(fps))
    f = int(round(frames))
    return f"{f // (3600 * r):02d}:{f // (60 * r) % 60:02d}:{f // r % 60:02d}:{f % r:02d}"


def cmd_stitch(a):
    P = a.project
    pj = load_project(P)
    fps = pj["fps"]
    src = {s["id"]: s for s in pj["sources"]}
    clips = [c for c in read_clips(P) if c["status"].strip().lower() != "skip"]
    out_dir = pdir(P, "stitched")
    tmp = pdir(P, "work", "stitch")
    W, H = max(s["width"] for s in src.values()), max(s["height"] for s in src.values())
    parts, used, edl, rec = [], [], [], 0
    pre = []
    if a.logo:
        pre.append(("logo", a.logo))
    for c in clips:
        s = src[c["source"]]
        f0, f1 = int(round(float(c["in_s"]) * fps)), int(round(float(c["out_s"]) * fps))
        n = f1 - f0
        take = take_name(P, c["clip"])
        proc = processed_for(take, a.variant)
        if proc and vp.probe(proc)[3] < n - 2:
            log(f"{c['clip']}: processed file shorter than the clip (partial run?) - using original")
            proc = None
        p = os.path.join(tmp, f"{len(parts):03d}_{c['clip']}.mp4")
        x, y, w, h = s["bars"]
        if proc:
            # processed clips are the bars-cropped picture: scale back and put the bars back
            vf = (f"scale={w}:{h}:flags=lanczos,pad={s['width']}:{s['height']}:{x}:{y}:black,"
                  f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,"
                  f"trim=end_frame={n},setsar=1,fps={fps:.6f}")
            vp.ff("-i", proc, "-vf", vf, "-an", "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", p)
        else:
            vf = (f"trim=start_frame={f0}:end_frame={f1},setpts=PTS-STARTPTS,"
                  f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1")
            vp.ff("-i", s["master"], "-vf", vf, "-an", "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", p)
        parts.append(p)
        used.append((c, s, f0, f1, bool(proc)))
        edl.append(f"{len(edl) + 1:03d}  {c['clip'][:8]:8s} V     C        {tc(f0, fps)} {tc(f1, fps)} {tc(rec, fps)} {tc(rec + n, fps)}\n"
                   f"* FROM CLIP NAME: {os.path.basename(s['file'])}\n")
        rec += n
    # audio: slices of each source's WAV at exactly the same frame ranges (silence where a clip has none)
    a_in, a_f = [], []
    for k, (c, s, f0, f1, _) in enumerate(used):
        if s.get("wav"):
            a_in += ["-i", s["wav"]]
            a_f.append(f"[{len(a_in) // 2 - 1}:a]atrim=start={f0 / fps:.6f}:end={f1 / fps:.6f},asetpts=PTS-STARTPTS,"
                       f"aresample=48000,aformat=channel_layouts=stereo[a{k}]")
        else:
            a_f.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={(f1 - f0) / fps:.6f}[a{k}]")
    audio = os.path.join(tmp, "audio.wav")
    a_f.append("".join(f"[a{k}]" for k in range(len(used))) + f"concat=n={len(used)}:v=0:a=1[aout]")
    vp.ff(*a_in, "-filter_complex", ";".join(a_f), "-map", "[aout]", "-c:a", "pcm_s24le", audio)
    name = a.variant.replace(":", "_")
    video = os.path.join(tmp, "video.mp4")
    vp.concat(parts, video)
    dst = os.path.join(out_dir, f"{P}_{name}.mp4")
    # re-time every frame to N/fps: concat leaves tiny timestamp gaps at each join that add up to lip-sync drift
    vp.ff("-i", video, "-i", audio, "-map", "0:v", "-map", "1:a", "-vf", f"setpts=N/({fps:.6f}*TB)", "-r", f"{fps:.6f}",
          "-c:v", "libx264", "-crf", "14", "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", dst)
    if a.logo:
        logo_part = os.path.join(tmp, "logo.mp4")
        vp.ff("-i", a.logo, "-vf", f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,"
              f"setsar=1,fps={fps:.6f}", "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", "-ar", "48000",
              "-ac", "2", "-c:a", "aac", "-b:a", "256k", logo_part)
        body = dst + ".body.mp4"
        os.replace(dst, body)
        vp.ff("-i", body, "-i", logo_part, "-filter_complex", "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]",
              "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", "-c:a", "aac",
              "-b:a", "256k", dst)
        os.remove(body)
    with open(os.path.join(out_dir, f"{P}_{name}.edl"), "w", encoding="utf-8") as fh:
        fh.write(f"TITLE: {P} {name}\nFCM: NON-DROP FRAME\n\n" + "\n".join(edl))
    done = sum(u[4] for u in used)
    log(f"stitched {len(used)} clip(s) ({done} processed, {len(used) - done} original) -> {dst}")


# ---------------------------------------------------------------- cli
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("ingest"); p.add_argument("--input", required=True); p.add_argument("--project", required=True)
    p.add_argument("--fps", type=float, help="project frame rate (default: most common in the footage)")
    p.add_argument("--gap", type=float, default=4.0, help="pause (s) that separates takes in long un-slated recordings")
    p.add_argument("--force", action="store_true")
    p = sp.add_parser("batch"); p.add_argument("--project", required=True)
    p.add_argument("--do", required=True, choices=["asset", "bgswap", "swap"])
    p.add_argument("--clips", help="comma-separated clip ids (default: all with status keep)")
    p.add_argument("--seg-seconds", type=float, default=5)
    p.add_argument("--background"); p.add_argument("--harmonize", type=float, default=0.15)
    p.add_argument("--ref"); p.add_argument("--prompt"); p.add_argument("--out"); p.add_argument("--seed", type=int, default=1)
    p.add_argument("--max-aspect", type=float, default=1.0); p.add_argument("--height", type=int, default=vp.SWAP_H)
    p = sp.add_parser("stitch"); p.add_argument("--project", required=True)
    p.add_argument("--variant", default="original", help="original | bg:NAME | swap:NAME | greenscreen")
    p.add_argument("--logo", help="clip appended at the end (e.g. the EditStock credit logo)")
    a = ap.parse_args()
    {"ingest": cmd_ingest, "batch": cmd_batch, "stitch": cmd_stitch}[a.cmd](a)


if __name__ == "__main__":
    main()
