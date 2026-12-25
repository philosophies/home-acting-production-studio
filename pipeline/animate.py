"""Animated shorts from 2D art: character voices (Qwen3-TTS) + lip-sync (InfiniteTalk, native ComfyUI).

  animate.py new    PROJECT            create animate\\PROJECT\\ with a starter script.txt
  animate.py art    PROJECT            Z-Image any shot image that is missing and has  draw: <prompt>
  animate.py voices PROJECT            design a voice for each character  -> voices\\NAME.wav (+ _2, _3 candidates)
  animate.py lines  PROJECT            speak every line in its character's voice -> lines\\NNN.wav
  animate.py render PROJECT [--shot N] lip-synced video per shot -> shots\\shot_NN.mp4   (resumable)
  animate.py stitch PROJECT            9:16 1080x1920 short with captions -> PROJECT_final.mp4
  animate.py all    PROJECT            voices + lines + render + stitch
  animate.py keep   PROJECT NAME [--as BANKNAME]   save a character's voice to the voice bank
  animate.py bank                      list the voice bank (voicebank\\)

Voice bank: voicebank\\NAME.wav (+ NAME.txt transcript, made automatically if missing, + NAME.about.txt).
A character reuses a banked voice with  HERO = @NAME  instead of a description.

Script format (animate\\PROJECT\\script.txt):

  PEARL  = an elderly woman in her eighties, warm raspy Southern drawl, slow and teasing
  LUTHER = an old man, deep gravelly voice, grumpy

  [hospital.png | PEARL left, LUTHER right | prompt: the old woman gestures with her hands]
  PEARL: Luther, I brought you a gift.
  LUTHER (annoyed): Where's my pudding?
  [pearl.png | draw: 2D cartoon of an elderly woman with curlers, hospital room]
  PEARL: You ate it yesterday, you old fool.
  [hallway.png | 3s | prompt: slow push in down the hallway]

Images live in animate\\PROJECT\\art\\. A pre-recorded line (e.g. Performer voicing a part) goes in
lines\\NNN.mine.wav (the studio page records it there) or lines\\NNN.m4a/.mp3, and is used as-is. NARRATOR (or anyone not listed in a shot's cast) is never lip-synced.
"""
import argparse, copy, json, math, os, re, shutil, subprocess, sys

import cv2
import numpy as np

import animate_script
import vp

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(os.environ.get("VP_DATA") or HERE, "animate")   # VP_DATA: see vp.py
TTS_PY = os.path.join(vp.ROOT, "tts", "venv", "Scripts", "python.exe")
STT_PY = os.path.join(vp.ROOT, "selftape", "venv", "Scripts", "python.exe")
BANK = os.path.join(os.environ.get("VP_DATA") or HERE, "voicebank")
BANK_EXTS = (".wav", ".mp3", ".m4a", ".flac", ".ogg")
BANK_README = """VOICE BANK - voices any animated short can reuse

Each voice is NAME.wav (or .mp3/.m4a/.flac/.ogg) plus NAME.txt, the exact words spoken in the clip.
If NAME.txt is missing it is written automatically by transcription - check it, the clone is only as
good as the match between clip and transcript. NAME.about.txt (optional) describes the voice.

Use one in a project's script.txt:   WIZARD = @old_wizard
Save a project's voice here:         animate.py keep PROJECT WIZARD --as old_wizard

Good clips: 8-20 seconds, one speaker, no music or room echo, and some range (a question, an
exclamation, a pause) - the clone copies the delivery of the clip, so a flat clip gives flat lines.

Only voices you have permission to clone. Studio rule: real people's voices are never cloned -
Performer's recordings go straight into a project's lines\\ instead.
"""
FPS = 25            # InfiniteTalk native rate
CHUNK = 81          # frames per generation (4n+1)
MOTION = 9          # frames of motion context carried between generations
SR = 24000          # project audio rate (Qwen3-TTS native)
PAUSE = 0.35        # silence after each line, seconds
W, H = 480, 832     # generation size (9:16)
OUT_W, OUT_H = 1080, 1920
STYLE = "2D cartoon animation, flat colors, clean line art, consistent character design."

STARTER = """# Characters: NAME = voice description (age, accent, pitch, pace, mood)
#             or NAME = @bankname to reuse a saved voice from pipeline\\voicebank\\
HERO = a cheerful teenage girl, bright clear voice, quick and excited

# Shots: [image | cast with positions | prompt: motion | draw: Z-Image prompt if the image is missing]
[hero.png | HERO | draw: 2D cartoon illustration of a cheerful teenage girl with a ponytail in a sunny park, facing the viewer, vertical | prompt: she waves and smiles]
HERO: Hi! Welcome to our very first animated short.
HERO (excited): Let's see what this thing can do!
"""

HOWTO = {
    "HOW-TO.txt": """HOW TO MAKE THIS SHORT

1. art\\        Put your drawings, paintings or images here (png/jpg). Faces need a visible mouth and should
               look toward the viewer. Any shape works; each image is centre-cropped to 9:16.
2. script.txt  List the characters (NAME = voice description), then the shots and lines. See the example inside.
3. Optional:   your own recordings, music, voice choices (see the readme in each folder).
4. Run Animate.cmd (in the pipeline folder):
     option 2 = make the voices and lines (a few minutes); listen in voices\\ and lines\\
     option 3 = render and finish (about 2 hours per minute of film; it can run overnight and resumes if stopped)
   The finished film is <project>_final.mp4 in this folder.

Acting notes like (gently) are reminders for people reading the script; the generated voices can't hear them.
To steer delivery, use punctuation: ! for energy, ? to lift, ... for a pause.

To change one line later: delete lines\\NNN.wav and that shot's shots\\shot_NN.mp4, then run options 2 and 3 again.
""",
    os.path.join("art", "_put drawings here.txt"):
        "Drawings / paintings / images for the shots, named exactly as in script.txt, e.g. [bench.png | ...].\n"
        "Two characters in one image: write who is left and right, e.g. [bench.png | MAVIS left, HOWARD right].\n"
        "Custom speaker region (optional): bench_MAVIS.png = white where MAVIS is, black elsewhere.\n",
    os.path.join("lines", "_own recordings go here.txt"):
        "Recorded a line yourself? Name it with the line's number: 001 is the first line in script.txt,\n"
        "002 the second, and so on - 001.wav, 001.m4a (phone recording) or 001.mp3 all work.\n"
        "Trim silence at the start and end. Recorded lines are used exactly as they are; only missing lines are generated.\n",
    os.path.join("voices", "_voice choices go here.txt"):
        "After option 2 each character has NAME.wav plus NAME_2.wav and NAME_3.wav alternatives.\n"
        "To pick another, copy NAME_2.wav over NAME.wav and NAME_2.txt over NAME.txt, then delete lines\\*.wav and run option 2.\n"
        "Reuse a voice from another project: in script.txt write  NAME = @bankname  (see pipeline\\voicebank\\).\n"
        "Like a voice? Save it for other projects with Animate.cmd option 5 (animate.py keep PROJECT NAME).\n"
        "Only use voices you have permission to use. Studio rule: Performer's own voice is never put here to be\n"
        "cloned - her recordings go straight into lines\\ instead.\n",
}

# ---------------------------------------------------------------- script

def pdir(project, *sub):
    return os.path.join(ROOT, project, *sub)


def parse(project):
    try:
        return animate_script.parse(pdir(project))
    except animate_script.ScriptError as e:
        sys.exit(f"script.txt: {e}")


# ---------------------------------------------------------------- audio helpers

def read_audio(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def write_wav(path, x, sr=SR):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    p = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                        "-ar", str(sr), path], input=np.asarray(x, np.float32).tobytes(), capture_output=True)
    if p.returncode:
        sys.exit(p.stderr.decode()[-1000:])


def tts(cmd, job, project):
    path = pdir(project, "work", f"tts_{cmd}.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(job, open(path, "w", encoding="utf-8"), indent=1)
    r = subprocess.run([TTS_PY, os.path.join(HERE, "tts_helper.py"), cmd, path], capture_output=True, text=True)
    for l in r.stdout.splitlines():
        if l.startswith("wrote"):
            vp.log("  " + l)
    if r.returncode:
        sys.exit("voice generation failed:\n" + r.stderr[-3000:])


def timeline(shot):
    """Shot timeline: [(line, start_s, end_s)], total frames."""
    t, out = 0.0, []
    for ln in shot["lines"]:
        d = len(read_audio(ln["wav"])) / SR
        out.append((ln, t, t + d))
        t += d + PAUSE
    total = max(t, shot["dur"], 1.0)
    return out, int(math.ceil(total * FPS))


# ---------------------------------------------------------------- commands

SUBDIRS = ("art", "voices", "lines", "shots", "work")


def cmd_new(a):
    d = pdir(a.project)
    for sub in SUBDIRS:
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    sp = os.path.join(d, "script.txt")
    if not os.path.exists(sp):
        open(sp, "w", encoding="utf-8").write(STARTER)
    for name, text in HOWTO.items():
        p = os.path.join(d, name)
        if not os.path.exists(p):
            open(p, "w", encoding="utf-8").write(text)
    vp.log(f"project ready: {d}\n  edit script.txt, put drawings in art\\")


def cmd_art(a):
    _, shots = parse(a.project)
    need = [sh for sh in shots if sh["draw"] and not os.path.exists(pdir(a.project, "art", sh["image"]))]
    if need:
        vp.use("vp_02_generate_image", len(need))
    for i, sh in enumerate(shots, 1):
        dst = pdir(a.project, "art", sh["image"])
        if os.path.exists(dst) or not sh["draw"]:
            continue
        vp.log(f"shot {i}: drawing {sh['image']}")
        src = vp.gen_image(sh["draw"], 768, 1344, 1000 + i, f"vp/animate/{a.project}_art")
        shutil.copyfile(src, dst)


def bank_names():
    if not os.path.isdir(BANK):
        return []
    return sorted({os.path.splitext(f)[0] for f in os.listdir(BANK)
                   if f.lower().endswith(BANK_EXTS) and not f.startswith("_")})


def bank_clip(key):
    for ext in BANK_EXTS:
        p = os.path.join(BANK, key + ext)
        if os.path.exists(p):
            return p
    names = bank_names()
    sys.exit(f"voice bank has no '{key}'" + (f" - it has: {', '.join(names)}" if names else
             f" - put {key}.wav (+ {key}.txt) in {BANK}"))


def bank_transcript(clip):
    """The clip's transcript, written by faster-whisper the first time if nobody supplied one."""
    txt = os.path.splitext(clip)[0] + ".txt"
    if not os.path.exists(txt):
        vp.log(f"  transcribing {os.path.basename(clip)} (check {os.path.basename(txt)} afterwards)")
        out = os.path.join(BANK, "_transcribe.json")
        r = subprocess.run([STT_PY, "-I", os.path.join(HERE, "stt_helper.py"), out, clip],
                           capture_output=True, text=True)
        if r.returncode:
            sys.exit(f"transcription failed - write {txt} yourself:\n" + r.stderr[-2000:])
        segs = json.load(open(out, encoding="utf-8"))[clip]["segments"]
        os.remove(out)
        text = " ".join(s["text"] for s in segs).strip()
        if not text:
            sys.exit(f"no speech found in {clip}")
        open(txt, "w", encoding="utf-8").write(text + "\n")
    return open(txt, encoding="utf-8").read().strip()


def use_banked(key, wav):
    """Copy a voice-bank voice into the project as voices\\NAME.wav + .txt (24 kHz mono)."""
    clip = bank_clip(key)
    text = bank_transcript(clip)
    x = read_audio(clip)
    d = len(x) / SR
    if d > 30:
        vp.log(f"  warning: {key} is {d:.0f}s long - clips over ~20s clone worse; trim it to its best 8-20s")
    elif d < 4:
        vp.log(f"  warning: {key} is only {d:.1f}s - 8-20s clones much better")
    write_wav(wav, x)
    open(wav[:-4] + ".txt", "w", encoding="utf-8").write(text)


def cmd_voices(a):
    chars, shots = parse(a.project)
    for name, desc in chars.items():
        wav = pdir(a.project, "voices", f"{name}.wav")
        if os.path.exists(wav) and not a.force:
            continue
        if desc.startswith("@"):
            vp.log(f"voice {name}: from the voice bank ({desc[1:].strip()})")
            use_banked(desc[1:].strip(), wav)
            continue
        # Every line is cloned from this one sample, and cloning copies its delivery as well as the voice.
        # So the sample strings together the character's own lines (questions, exclamations, pauses)
        # to give the clone a range of delivery instead of one calm sentence.
        sample = ""
        for t in (ln["text"] for sh in shots for ln in sh["lines"] if ln["who"] == name):
            if len(sample) + len(t) > 260:
                break
            sample = f"{sample} {t}".strip()
        sample = sample or "Hello there! This is how I sound when I'm talking... can you hear me?"
        if len(sample) < 60:   # a longer reference clip clones better
            sample += " And that's exactly what I meant to say, every single word of it."
        vp.log(f"voice {name}: {desc}")
        outs = [wav] + [pdir(a.project, "voices", f"{name}_{k}.wav") for k in (2, 3)]
        tts("design", {"instruct": desc, "text": sample, "outs": outs, "seed": a.seed}, a.project)
        for o in outs:
            open(o[:-4] + ".txt", "w", encoding="utf-8").write(sample)
    vp.log("listen in voices\\ - to use a different candidate, copy NAME_2.wav over NAME.wav (and its .txt)")


def cmd_lines(a):
    chars, shots = parse(a.project)
    job = {"voices": {}, "lines": []}
    for sh in shots:
        for ln in sh["lines"]:
            if os.path.exists(ln["wav"]) and not a.force:
                continue
            v = ln["who"]
            vw = pdir(a.project, "voices", f"{v}.wav")
            if v not in chars and not os.path.exists(vw):   # no voice description: a person voices this part
                vp.log(f"line {ln['n']}: {v} is voiced by a person - waiting for the recording (lines\\{ln['n']:03d}.mine.wav)")
                continue
            if not os.path.exists(vw):
                sys.exit(f"line {ln['n']}: no voice for {v} - add '{v} = <description>' and run voices, "
                         f"or record lines\\{ln['n']:03d}.wav yourself")
            job["voices"][v] = {"wav": vw, "text": open(vw[:-4] + ".txt", encoding="utf-8").read().strip()}
            job["lines"].append({"voice": v, "text": ln["text"], "out": ln["wav"], "seed": a.seed + ln["n"]})
    if job["lines"]:
        vp.log(f"speaking {len(job['lines'])} line(s)")
        tts("lines", job, a.project)
    vp.log("lines ready")


def prep_image(project, shot, i):
    src = pdir(project, "art", shot["image"])
    if not os.path.exists(src):
        sys.exit(f"shot {i}: missing art\\{shot['image']} (add it, or give 'draw: <prompt>' and run art)")
    img = cv2.imread(src, cv2.IMREAD_COLOR)
    h, w = img.shape[:2]
    s = max(W / w, H / h)                      # cover-crop to 9:16, centred
    img = cv2.resize(img, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
    y, x = (img.shape[0] - H) // 2, (img.shape[1] - W) // 2
    return img[y:y + H, x:x + W]


def char_mask(project, shot, name):
    """White = this character. art\\<image stem>_<NAME>.png overrides the left/right/center default."""
    custom = pdir(project, "art", f"{os.path.splitext(shot['image'])[0]}_{name}.png")
    m = np.zeros((H, W), np.uint8)
    if os.path.exists(custom):
        c = cv2.imread(custom, cv2.IMREAD_GRAYSCALE)
        return cv2.resize(c, (W, H), interpolation=cv2.INTER_NEAREST)
    pos = shot["pos"].get(name, "center")
    if pos == "left":
        m[:, :W // 2] = 255
    elif pos == "right":
        m[:, W // 2:] = 255
    else:
        m[:, W // 4:3 * W // 4] = 255
    return m


def char_track(shot, tl, name, total):
    x = np.zeros(int(math.ceil(total / FPS * SR)) + SR, np.float32)
    for ln, t0, _ in tl:
        if ln["who"] == name:
            y = read_audio(ln["wav"])
            i = int(t0 * SR)
            x[i:i + len(y)] += y[:len(x) - i]
    return x


def who_prompt(shot, on_screen, talker):
    """Say explicitly who speaks and who keeps their mouth shut - otherwise listeners mouth along."""
    def where(c):
        p = shot["pos"].get(c, "center")
        return "in the center" if p == "center" else f"on the {p}"
    quiet = [c for c in on_screen if c != talker]
    parts = []
    if talker:
        parts.append(f"The character {where(talker)} is speaking." if len(on_screen) > 1 else "The character is speaking.")
    for c in quiet:
        parts.append(f"The character {where(c)} is silent and listening, with mouth closed." if len(on_screen) > 1
                     else "The character is silent, with mouth closed.")
    return " ".join(parts)


def write_frames(path, frames):
    p = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}",
                        "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-crf", "8", "-pix_fmt", "yuv420p", path],
                       input=b"".join(np.ascontiguousarray(f).tobytes() for f in frames), capture_output=True)
    if p.returncode:
        sys.exit(p.stderr.decode()[-1000:])


def len4(n):
    return max(5, min(CHUNK, 4 * math.ceil((n - 1) / 4) + 1))


def cmd_render(a):
    _, shots = parse(a.project)
    todo = [a.shot] if a.shot else range(1, len(shots) + 1)
    vp.use("vp_05_talk_chunk")
    for i in todo:
        sh = shots[i - 1]
        dst = pdir(a.project, "shots", f"shot_{i:02d}.mp4")
        if os.path.exists(dst) and not a.force:
            vp.log(f"shot {i}: done already")
            continue
        for ln in sh["lines"]:
            if not os.path.exists(ln["wav"]):
                sys.exit(f"line {ln['n']} has no audio - run lines first")
        work = pdir(a.project, "work", f"shot_{i:02d}")
        if a.force and os.path.isdir(work):
            shutil.rmtree(work)
        os.makedirs(work, exist_ok=True)
        tl, total = timeline(sh)
        start = prep_image(a.project, sh, i)
        cv2.imwrite(os.path.join(work, "start.png"), start)
        start_name = vp.stage(os.path.join(work, "start.png"), f"vp_talk_{a.project}_{i}_start.png")

        on_screen = [c for c in sh["cast"]] or sorted({ln["who"] for ln in sh["lines"]} - {"NARRATOR"})[:1]
        two = len(on_screen) >= 2
        tracks = {c: char_track(sh, tl, c, total) for c in on_screen}
        silence = np.zeros_like(next(iter(tracks.values()))) if tracks else \
            np.zeros(int(math.ceil(total / FPS * SR)) + SR, np.float32)
        masks = {}
        if two:
            on_screen = on_screen[:2]
            for c in on_screen:
                p = os.path.join(work, f"mask_{c}.png")
                cv2.imwrite(p, char_mask(a.project, sh, c))
                masks[c] = vp.stage(p, f"vp_talk_{a.project}_{i}_m_{c}.png")
            sil = os.path.join(work, "silence.wav")
            write_wav(sil, np.zeros(SR // 2, np.float32), 16000)
            sil_name = vp.stage(sil, f"vp_talk_{a.project}_{i}_sil.wav")

        # segments: one per line (talker changes at line boundaries), plus trailing silent time
        segs, f = [], 0
        for ln, t0, t1 in tl:
            e = min(total, int(round((t1 + PAUSE) * FPS)))
            segs.append((f, e, ln["who"]))
            f = e
        if segs and total - f < FPS // 2:      # a few leftover frames: fold into the last line's pause
            segs[-1] = (segs[-1][0], total, segs[-1][2])
        elif f < total:
            segs.append((f, total, None))
        prompt = " ".join(x for x in (STYLE, sh["prompt"]) if x)
        vp.log(f"shot {i}: {total} frames ({total / FPS:.1f}s), {'two-speaker' if two else 'single'} mode, "
               f"{len(segs)} segment(s)")

        chunks, done, recent = [], 0, []     # (file, keep_from, keep_to); last kept frames
        for s0, s1, who in segs:
            while done < s1:
                first = not chunks
                need = s1 - done
                length = len4(need if first else need + MOTION)
                pre = 0 if first else MOTION
                k = len(chunks)
                out = os.path.join(work, f"c{k:03d}.mp4")
                talker = who if who in on_screen else None
                if not os.path.exists(out):
                    track = tracks.get(talker, silence) if two else \
                        (tracks.get(on_screen[0], silence) if on_screen and talker else silence)
                    a0 = int((done - pre) / FPS * SR)
                    want = int(length / FPS * SR) + SR // 10
                    piece = track[max(0, a0):a0 + want]
                    piece = np.pad(piece, (0, want - len(piece)))
                    aw = os.path.join(work, f"a{k:03d}.wav")
                    write_wav(aw, piece, 16000)
                    g = vp.wf("vp_05_talk_chunk.api.json")
                    g["4"]["inputs"]["text"] = f"{prompt} {who_prompt(sh, on_screen, talker)}"
                    g["9"]["inputs"]["audio"] = vp.stage(aw, f"vp_talk_{a.project}_{i}_a.wav")
                    g["13"]["inputs"]["image"] = start_name
                    g["16"]["inputs"].update(width=W, height=H, length=length)
                    g["22"]["inputs"]["noise_seed"] = a.seed + i
                    g["26"]["inputs"]["filename_prefix"] = f"vp/animate/{a.project}_s{i:02d}"
                    if two:
                        listener = [c for c in on_screen if c != talker][0] if talker else on_screen[1]
                        spk = talker or on_screen[0]
                        g["14"]["inputs"]["image"] = masks[spk]
                        g["15"]["inputs"]["image"] = masks[listener]
                        g["11"]["inputs"]["audio"] = sil_name
                    else:
                        for n in ("11", "12", "14", "15"):
                            g.pop(n)
                        inp = g["16"]["inputs"]
                        for key in ("mode.audio_encoder_output_2", "mode.mask_1", "mode.mask_2"):
                            inp.pop(key)
                        inp["mode"] = "single_speaker"
                    if first:
                        g.pop("17"), g.pop("18"), g["16"]["inputs"].pop("previous_frames")
                    else:
                        prev = os.path.join(work, "prev.mp4")
                        write_frames(prev, recent[-MOTION:])
                        g["17"]["inputs"]["file"] = vp.stage(prev, f"vp_talk_{a.project}_{i}_prev.mp4")
                    res = vp.comfy(g, f"shot {i} chunk {k} ({who or 'silent'}, {length}f)")
                    shutil.copyfile(res["26"][0], out)
                keep = min(length - pre, s1 - done)
                chunks.append((out, pre, pre + keep))
                recent = (recent + vp.read_frames(out)[pre:pre + keep])[-MOTION:]
                done += keep

        # assemble the exact frame range of every chunk
        parts = []
        for k, (fpath, k0, k1) in enumerate(chunks):
            p = os.path.join(work, f"keep{k:03d}.mp4")
            vp.ff("-i", fpath, "-vf", f"select='between(n\\,{k0}\\,{k1 - 1})',setpts=N/({FPS}*TB)", "-r", str(FPS),
                  "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", p)
            parts.append(p)
        lst = os.path.join(work, "parts.txt")
        open(lst, "w").write("".join(f"file '{p.replace(os.sep, '/')}'\n" for p in parts))
        vp.ff("-f", "concat", "-safe", "0", "-i", lst, "-vf", f"setpts=N/({FPS}*TB)", "-r", str(FPS),
              "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", dst)
        vp.log(f"shot {i} -> {dst} ({vp.probe(dst)[3]} frames)")


def heard(wavs, out):
    """When each word is spoken in each recording, by the studio's own speech recognition: [[seconds, ...], ...].
    Captions still work without it, only less exactly, so a problem here never stops a film."""
    try:
        subprocess.run([STT_PY, "-I", os.path.join(HERE, "stt_helper.py"), out, *wavs], capture_output=True, timeout=1800, check=True)
        with open(out, encoding="utf-8") as fh:
            got = json.load(fh)
        return [[w["start"] for s in got[p]["segments"] for w in s["words"]] for p in wavs]
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        vp.log("captions: word times unavailable, sharing each line's time by length")
        return [[] for _ in wavs]


def ass_time(t):
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def cmd_stitch(a):
    import release_guard
    import uuid
    job = json.loads(os.environ.get("VP_STITCH_JOB", "{}"))
    if not job:
        job = {"kind": "animate_stitch", "project": a.project, "source_revision": release_guard.revision(pdir(a.project))}
    if job.get("project") != a.project:
        raise ValueError("Stitch request does not match storyboard")
    release_guard.check(os.path.dirname(ROOT), job)
    # What this film is made from: the shots, recordings and music as they are now. The film replaces the old one
    # only if none of them changed while it was being made (a redrawn shot or a new recording would be lost).
    inputs = release_guard.input_files(os.path.dirname(ROOT), a.project)
    _, shots = parse(a.project)
    work = pdir(a.project, "work")
    videos, audio, spoken, t = [], [], [], 0.0
    for i, sh in enumerate(shots, 1):
        v = pdir(a.project, "shots", f"shot_{i:02d}.mp4")
        if not os.path.exists(v):
            sys.exit(f"shot {i} not rendered yet")
        tl, total = timeline(sh)
        n = vp.probe(v)[3]
        x = np.zeros(int(round(n / FPS * SR)), np.float32)
        for ln, t0, t1 in tl:
            y = read_audio(ln["wav"])
            j = int(t0 * SR)
            x[j:j + len(y)] += y[:max(0, len(x) - j)]
            spoken.append((t + t0, t + t1, ln))
        videos.append(v)
        audio.append(x)
        t += n / FPS
    words = [] if a.no_captions else heard([ln["wav"] for _, _, ln in spoken], os.path.join(work, "words.json"))
    subs = [c for (t0, t1, ln), w in zip(spoken, words) for c in animate_script.captions(ln["text"], t0, t1, [t0 + x for x in w])]
    mix = np.concatenate(audio)
    music = next((pdir(a.project, f) for f in ("music.mp3", "music.wav") if os.path.exists(pdir(a.project, f))), None)
    if music:
        m = read_audio(music)
        m = np.resize(m, len(mix)) * 0.12
        fade = min(len(m), 2 * SR)
        m[-fade:] *= np.linspace(1, 0, fade)
        mix = mix + m
    peak = np.abs(mix).max() or 1
    mix = mix * min(1.0, 0.95 / peak)
    wav = os.path.join(work, "mix.wav")
    write_wav(wav, mix)

    lst = os.path.join(work, "shots.txt")
    open(lst, "w").write("".join(f"file '{v.replace(os.sep, '/')}'\n" for v in videos))
    ass = os.path.join(work, "captions.ass")
    with open(ass, "w", encoding="utf-8") as f:
        f.write("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n\n"
                "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
                "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
                "Alignment, MarginL, MarginR, MarginV, Encoding\n"
                "Style: Cap,Arial Black,64,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,6,2,"
                "2,80,80,330,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
        for t0, t1, text in subs:
            f.write(f"Dialogue: 0,{ass_time(t0)},{ass_time(t1)},Cap,,0,0,0,,{text}\n")
    final = pdir(a.project, f"{a.project}_final.mp4")
    dst = os.path.join(work, uuid.uuid4().hex + ".mp4")
    vf = f"setpts=N/({FPS}*TB),scale={OUT_W}:{OUT_H}:flags=lanczos"
    if not a.no_captions:
        vf += ",subtitles=captions.ass"
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-i", wav,
                        "-map", "0:v", "-map", "1:a", "-vf", vf, "-r", str(FPS), "-c:v", "libx264", "-crf", "16",
                        "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest", dst],
                       cwd=work, capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stderr[-2000:])
    release_guard.check(os.path.dirname(ROOT), job)
    try:
        release_guard.check_inputs(os.path.dirname(ROOT), {"inputs": inputs},
                                   [f"animate/{a.project}/{os.path.basename(final)}"])
    except ValueError as exc:
        os.remove(dst)
        sys.exit(f"The film was not replaced. {exc}")
    os.replace(dst, final)
    vp.log(f"final -> {final} ({t:.1f}s)")


def cmd_keep(a):
    if not a.name:
        sys.exit("usage: animate.py keep PROJECT NAME [--as BANKNAME]")
    name = a.name.upper()
    wav = pdir(a.project, "voices", f"{name}.wav")
    if not os.path.exists(wav):
        sys.exit(f"{a.project} has no voices\\{name}.wav - run voices first")
    key = a.bank_as or f"{a.project}_{name.lower()}"
    if not re.fullmatch(r"[A-Za-z0-9_-]+", key):
        sys.exit("bank names use letters, digits, _ and - only")
    os.makedirs(BANK, exist_ok=True)
    readme = os.path.join(BANK, "_README.txt")
    if not os.path.exists(readme):
        open(readme, "w", encoding="utf-8").write(BANK_README)
    dst = os.path.join(BANK, key + ".wav")
    if any(os.path.exists(os.path.join(BANK, key + e)) for e in BANK_EXTS) and not a.force:
        sys.exit(f"voice bank already has '{key}' - pick another --as name, or add --force to replace it")
    shutil.copyfile(wav, dst)
    shutil.copyfile(wav[:-4] + ".txt", dst[:-4] + ".txt")
    chars, _ = parse(a.project)
    desc = chars.get(name, "")
    if desc and not desc.startswith("@"):
        open(dst[:-4] + ".about.txt", "w", encoding="utf-8").write(f"{desc}\n(from {a.project} / {name})\n")
    vp.log(f"saved -> {dst}\n  use it in any script.txt as:  {name} = @{key}")


def cmd_bank(a):
    names = bank_names()
    if not names:
        vp.log(f"voice bank is empty ({BANK}) - save one with: animate.py keep PROJECT NAME")
        return
    for k in names:
        about = os.path.join(BANK, k + ".about.txt")
        line = open(about, encoding="utf-8").readline().strip() if os.path.exists(about) else ""
        has_txt = os.path.exists(os.path.join(BANK, k + ".txt"))
        print(f"  @{k:<24} {line}{'' if has_txt else '  (no transcript yet - made on first use)'}")


def cmd_all(a):
    cmd_art(a)
    cmd_voices(a)
    cmd_lines(a)
    cmd_render(a)
    cmd_stitch(a)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["new", "art", "voices", "lines", "render", "stitch", "all", "keep", "bank"])
    ap.add_argument("project", nargs="?")
    ap.add_argument("name", nargs="?", help="keep: the character whose voice to save")
    ap.add_argument("--as", dest="bank_as", help="keep: name in the voice bank (default PROJECT_name)")
    ap.add_argument("--shot", type=int, help="render only this shot number")
    ap.add_argument("--force", action="store_true", help="redo even if output exists")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--no-captions", action="store_true")
    a = ap.parse_args()
    if a.cmd == "bank":
        return cmd_bank(a)
    if not a.project:
        ap.error("PROJECT is required")
    if a.cmd != "new" and not os.path.exists(pdir(a.project, "script.txt")):
        sys.exit(f"no project {a.project} - run: animate.py new {a.project}")
    for sub in SUBDIRS:          # a copy (e.g. a ROG job's inputs) leaves out empty folders such as a new cartoon's shots\
        os.makedirs(pdir(a.project, sub), exist_ok=True)
    globals()["cmd_" + a.cmd](a)


if __name__ == "__main__":
    main()
