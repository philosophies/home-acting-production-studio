"""Directed reader voices (VoxCPM2) for the Self-Tape Studio. Optional: only used when VoxCPM2 is on this computer.

Started by app.py in VoxCPM2's own environment, never by hand. It speaks the same way as voice_worker.py
(job files, "done KEY", "jobdone RC") and shares its graphics-card lock, so the two never load together.

Every voice is made up from the written description in reader_voices.json. Its first use speaks a short
sample, which is kept and used for every line after that, so a character stays the same person. No
recording of a real person is ever read here.

Asked for a big feeling, the model often answers with its calm voice: over eight tries a "scared" line rose
anywhere from nothing to a full scream. So each voice also has a scared, an angry and an excited sample of
itself (reader_samples), and those lines start from that one instead. Picked by the owner's ear, Dec 23.

Each line is checked before it's kept. One that is far too long or short, or whose pitch has wandered
away from the character, is spoken again, up to TRIES times, and the closest one wins.
"""
import json, os, re, sys, time

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TQDM_DISABLE", "1")          # progress bars would run into our own messages
import voice_worker as base

NEED_GB = 6.8          # measured peak on the ROG was 6.4
TRIES = 3
DRIFT = 7.0            # semitones a line may sit from the character's usual pitch
BIG_DRIFT = 14.5       # and above it when the feeling is big: the best excited take in the owner's listening test sat 13.9 up
BIG = re.compile(r"\b(furious|rage|raging|shout\w*|yell\w*|scream\w*|ecstatic|thrilled|terrified|panick?\w*|hysterical\w*)\b", re.I)
HELD = re.compile(r"whisper|under (?:her|his|their) breath|hold(?:ing)? (?:it|back)|trying not to|quiet|softly|calm", re.I)
# Sadness stays flat however it is described. A sigh first and real pauses is what worked (listening test, Dec 23).
SAD = re.compile(r"\b(sad|sadly|cry|crying|sob\w*|weep\w*|tears|tearful\w*|griev\w*|grief|heartbroken)\b", re.I)
CRYING = "crying, voice breaking, slow, sniffling"
# Fear only sounds like fear as outright panic, every sentence an exclamation (picked for two voices out of six ways, Dec 23).
SCARED = re.compile(r"(?<!not )\b(scared|afraid|frightened|terrified|panick?\w*|fearful\w*)\b", re.I)
PANIC = "terrified, panicking, breathing hard, voice shaking"
HUSHED = "whispering in panic, gasping, almost crying"       # a frightened whisper; the plain note came out calm
BREATH = .5            # VoxCPM2 never really whispers (it stays about 80% voiced), so half the voice becomes air (owner's pick, Dec 23)
WHISPER = re.compile(r"whisper|under (?:her|his|their) breath", re.I)
ANGRY = re.compile(r"(?<!not )\b(angry|angrily|mad|furious\w*|enraged|rage|raging|yell\w*)\b", re.I)
EXCITED = re.compile(r"(?<!not )\b(excited\w*|ecstatic|thrilled|overjoyed)\b", re.I)
# One plain word in a script gets a flat reading, so it is spelled out. A longer note is the writer's own and stays as it is.
PLAIN = {"angry": "furious, voice raised, sharp and fast", "mad": "furious, voice raised, sharp and fast",
         "excited": "ecstatic, breathless with excitement, loud", "happy": "delighted, laughing, bright and warm"}
MODEL = None


def say(*a):
    base.say("\n" + " ".join(map(str, a)))


def clean(text, n):
    """Brackets mark the direction for VoxCPM2, so none may come from the script itself."""
    return re.sub(r"\s+", " ", re.sub(r"[()\[\]{}<>（）\"]", " ", str(text or ""))).strip()[:n].strip()


def scared(item):
    how = clean(item.get("direction"), 200)
    return bool(SCARED.search(how)) and not HELD.search(how)      # a frightened whisper stays the writer's own


def hushed(item):
    how = clean(item.get("direction"), 200)
    return bool(SCARED.search(how) and WHISPER.search(how))


def mood(item):
    """Which of the voice's own samples this line starts from: scared, angry, excited, or None for the everyday one."""
    how = clean(item.get("direction"), 200)
    if HELD.search(how) or sad(item):
        return None
    return next((name for name, words in (("scared", SCARED), ("angry", ANGRY), ("excited", EXCITED)) if words.search(how)), None)


def feeling(item):
    """The direction as it is spoken to the model, and whether it asks for a big feeling."""
    how, m = clean(item.get("direction"), 200), mood(item)
    plain, own = PLAIN.get(how.lower().strip(" .,!")), (item.get("voice") or {}).get("moods", {})
    if hushed(item):
        return HUSHED, True
    if m == "scared" or m and plain:         # a longer angry or excited note is the writer's own
        return own.get(m) or (PANIC if m == "scared" else plain), True
    how = plain or how
    return how, bool(m) or bool(BIG.search(how)) and not HELD.search(how)


def sad(item):
    how = clean(item.get("direction"), 200)
    return bool(SAD.search(how)) and not BIG.search(how) and not re.search(r"\b(angry|angrily|happy|joy)\b", how, re.I)


def paused(text):
    """The same words with a real pause at every comma and full stop, but not after Mr. or Dr."""
    return re.sub(r"(?<!\bMr)(?<!\bMrs)(?<!\bMs)(?<!\bDr)(?<!\bSt)([,.!?])\s+(?=\w)", lambda m: m[1].strip(",.") + "... ", text)


def prompt(item, cue=True):
    how = [feeling(item)[0]]           # alone: anything about talking naturally takes the edge off it (listening test, Dec 23)
    if not how[0]:
        how = ["talking naturally to a scene partner, like a real conversation, not narrating"]
    if not feeling(item)[0] and cue and clean(item.get("cue"), 120):
        how.append("answering someone who just said: " + clean(item["cue"], 120))
    text = re.sub(r"[()（）]", " ", item["text"]).strip()
    if sad(item):
        held = HELD.search(how[0])                           # holding it in is the writer's choice: keep the note
        return f"({how[0] if held else CRYING})[sigh] {paused(text)}"
    if mood(item) or hushed(item):
        text = re.sub(r"(?<!\bMr)(?<!\bMrs)(?<!\bMs)(?<!\bDr)(?<!\bSt)(?<!\.)\.(?=\s|$)", "!", text)
    return f"({', '.join(how)}){text}"


def length_ok(text, seconds):
    words = max(1, len(text.split()))
    return 0.12 * words <= seconds <= 2.5 + 0.85 * words


def semitones(a, b):
    import math
    return abs(12 * math.log2(a / b)) if a and b else 0.0


def pitch(w, sr):
    """The voice's middle pitch in Hz, or None when too little of it is voiced to tell (a whisper)."""
    import librosa, numpy as np
    y = librosa.resample(np.asarray(w, dtype=np.float32), orig_sr=sr, target_sr=16000)
    p, voiced, _ = librosa.pyin(y, fmin=60, fmax=500, sr=16000, hop_length=512)
    return float(np.median(p[voiced])) if voiced.mean() >= .25 else None


def finish(w, sr):
    """Trim the silence at both ends and bring loudness most of the way to one level: quiet lines stay a bit quieter."""
    import numpy as np
    loud = np.flatnonzero(np.abs(w) > max(.004, .03 * np.abs(w).max()))
    w = w[max(0, loud[0] - int(.08 * sr)):loud[-1] + int(.2 * sr)]
    speech = w[np.abs(w) > .1 * np.abs(w).max()]
    gain = min((.09 / max(1e-4, float(np.sqrt((speech ** 2).mean())))) ** .7, .92 / float(np.abs(w).max()))
    return (w * gain).astype(np.float32)


def breathy(w, sr, amount=BREATH):
    """The same words and timing with part of the voice's buzz swapped for air. amount: 0 as spoken, 1 a full whisper."""
    import numpy as np
    n = 2048 if sr > 30000 else 1024
    hop, win = n // 8, .5 - .5 * np.cos(2 * np.pi * np.arange(n) / n)
    pad = np.pad(np.asarray(w, np.float64), (n, 2 * n))
    starts = range(0, len(pad) - n + 1, hop)
    split = lambda x: np.fft.rfft(np.stack([x[i:i + n] * win for i in starts]))
    S, N, f = split(pad), split(np.random.default_rng(7).standard_normal(len(pad))), np.fft.rfftfreq(n, 1 / sr)
    mag = np.abs(S) + 1e-7
    c = np.fft.irfft(np.log(mag))
    keep = int(sr * .0016)
    c[:, keep:1 - keep] = 0
    mouth = np.exp(np.fft.rfft(c).real)                         # the shape of the mouth, without the pitch
    air = N * mouth * np.interp(f, [0, 150, 500, 1500, 3000, 8000, sr / 2], [.05, .15, .5, 1.1, 1.5, 1.3, .8])
    air *= np.sqrt((mag ** 2).sum() / (np.abs(air) ** 2).sum())
    low = np.interp(f, [0, 200, 1000], [1 - amount * .6, 1 - amount * .5, 1])
    out, weight = np.zeros(len(pad)), np.zeros(len(pad)) + 1e-9
    for i, part in zip(starts, np.fft.irfft(np.sqrt(1 - amount) * S * low + np.sqrt(amount) * air, n)):
        out[i:i + n] += part * win
        weight[i:i + n] += win ** 2
    return (out / weight)[n:n + len(w)].astype(np.float32)


def speak(torch, m, text, seed, reference=None, steer=2.0):
    import numpy as np
    torch.manual_seed(seed)
    w = np.asarray(m.generate(text=text, reference_wav_path=reference, cfg_value=steer, inference_timesteps=10, max_len=60 + 16 * len(text.split())), dtype=np.float32).squeeze()
    if w.ndim != 1 or not len(w) or not np.isfinite(w).all() or np.abs(w).max() < 1e-3:
        raise ValueError("silent or broken audio")
    return w, m.tts_model.sample_rate


def save(path, w, sr):
    import soundfile as sf
    os.makedirs(os.path.dirname(path), exist_ok=True)
    sf.write(path + ".part.wav", w, sr)
    os.replace(path + ".part.wav", path)


def best(attempts, wanted):
    """The first good take, or the closest of them. attempts yields (audio, sr, pitch, length fits)."""
    found = None
    for w, sr, hz, fits in attempts:
        if not fits:
            continue
        off = wanted(hz)
        if found is None or off < found[0]:
            found = (off, w, sr)
        if off == 0:
            break
    return found


def character(torch, m, voice):
    """The voice's sample clip, made from its description the first time, and that clip's pitch."""
    note = voice["ref"] + ".json"
    if not (os.path.exists(voice["ref"]) and os.path.exists(note)):
        low, high = voice["pitch"]

        def attempts():
            for seed in range(11, 11 + TRIES + 1):
                w, sr = speak(torch, m, f"({clean(voice['design'], 300)}){voice['sample']}", seed)
                yield w, sr, pitch(w, sr), length_ok(voice["sample"], len(w) / sr)
        got = best(attempts(), lambda hz: 99.0 if hz is None else 0 if low <= hz <= high else min(semitones(hz, low), semitones(hz, high)))
        if not got:
            raise ValueError("could not make this voice")
        w = finish(got[1], got[2])
        save(voice["ref"], w, got[2])
        with open(note, "w", encoding="utf-8") as fh:
            json.dump({"pitch": pitch(w, got[2])}, fh)
        say("batch voice made:", voice["id"])
    with open(note, encoding="utf-8") as fh:
        return json.load(fh)["pitch"]


def sample(item, usual):
    """The clip this line starts from, and how many semitones above the everyday voice it should at least land."""
    ref, name = item["voice"]["ref"], mood(item)
    clip = f"{os.path.splitext(ref)[0]}-{name}.wav" if name else ""
    if not name or not os.path.exists(clip):
        return ref, 0.0
    try:
        with open(clip + ".json", encoding="utf-8") as fh:
            hz = json.load(fh)["pitch"]
    except (OSError, ValueError, KeyError):
        hz = None
    return clip, min(4.0, semitones(hz, usual) / 2) if hz and usual and hz > usual else 0.0


def line(torch, m, item, usual):
    quiet = WHISPER.search(str(item.get("direction") or ""))
    ref, least = sample(item, usual)

    big = feeling(item)[1]

    def attempts():
        for n in range(TRIES):            # the cue is dropped after one bad take, in case it was read out loud
            w, sr = speak(torch, m, prompt(item, cue=n == 0), 11 + n, ref, 3.0 if big else 2.0)
            yield w, sr, None if quiet else pitch(w, sr), length_ok(item["text"], len(w) / sr)
    def off(hz):
        if quiet or not hz or not usual:
            return 0
        up = semitones(hz, usual) * (1 if hz > usual else -1)
        if up < least:
            return least - up                # it fell back to the everyday voice
        return 0 if abs(up) <= (BIG_DRIFT if big and up > 0 else DRIFT) else abs(up)
    got = best(attempts(), off)
    if not got:
        raise ValueError("no take had a sensible length")
    return finish(breathy(got[1], got[2]) if quiet else got[1], got[2]), got[2], got[0]


def load(torch, path):
    global MODEL
    rc = base.wait_for_card(torch, NEED_GB)
    if rc:
        return rc
    from voxcpm import VoxCPM
    t0 = time.time()
    MODEL = VoxCPM.from_pretrained(path, load_denoiser=False, optimize=False)
    say(f"loaded VoxCPM2 in {time.time() - t0:.0f}s")
    return 0


def run_job(path):
    with open(path, encoding="utf-8") as fh:
        job = json.load(fh)
    items = [i for i in job["items"] if not os.path.exists(i["out"])]
    if not items:
        return 0
    import torch
    if MODEL is None:
        rc = load(torch, job["model"])
        if rc:
            return rc
    t, usual = time.time(), {}
    for item in items:
        if base.render_waiting(base.FOLDER):
            say("yield to render")
            return 3                       # finished lines are kept; the rest are asked for again
        try:
            ref = item["voice"]["ref"]
            if ref not in usual:
                usual[ref] = character(torch, MODEL, item["voice"])
            w, sr, off = line(torch, MODEL, item, usual[ref])
            save(item["out"], w, sr)
            say("done", item["key"], f"{len(w) / sr:.1f}s" + (f", {off:.0f} semitones off" if off else ""))
        except Exception as e:
            say("fail", item["key"], type(e).__name__, str(e)[:200].replace("\n", " "))
    say(f"batch of {len(items)} in {time.time() - t:.1f}s")
    return 0


if __name__ == "__main__":
    base.start(run_job)
