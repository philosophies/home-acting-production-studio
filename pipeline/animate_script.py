"""The cartoon script (animate\\PROJECT\\script.txt) and the project's files, with no heavy imports.

animate.py, rogqueue.py and the studio page (selftape\\app.py) all read scripts with this, so they agree on line
numbers and on which audio file belongs to which line.

Line audio lives in lines\\NNN.*, numbered from 001 in script order:
  NNN.mine.wav   recorded by a person on the studio page (always wins)
  NNN.m4a/.mp3/.flac/.ogg   recorded by a person and copied in by hand
  NNN.wav        made by the voices step
Shots render to shots\\shot_NN.mp4, with their resumable pieces in work\\shot_NN\\.

Because files are named by position, a script edit that inserts or removes a line would move every later line's
audio onto the wrong words. rekey() keeps files with their words (and shots with their content) when a script
is saved from the page; anything no longer used is moved to an _old folder, never deleted.
"""
import json, math, os, re, shutil, subprocess, time, wave

PERSON_EXTS = (".m4a", ".mp3", ".flac", ".ogg")
PAUSE = 0.35   # silence after each line (animate.py uses the same)


class ScriptError(ValueError):
    pass


def line_audio(pdir, n):
    """(path, recorded_by_a_person) for line n, or (None, False)."""
    base = os.path.join(pdir, "lines", f"{n:03d}")
    if os.path.exists(base + ".mine.wav"):
        return base + ".mine.wav", True
    if os.path.exists(base + ".wav"):
        return base + ".wav", False
    for ext in PERSON_EXTS:
        if os.path.exists(base + ext):
            return base + ext, True
    return None, False


def parse_text(text, pdir):
    chars, shots = {}, []
    for k, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("["):
            parts = [p.strip() for p in s.strip("[]").split("|")]
            if not parts[0]:
                raise ScriptError(f"line {k}: a shot needs a picture name first, like [kitchen.png | ...]")
            shot = {"image": parts[0], "cast": [], "pos": {}, "prompt": "", "draw": "", "dur": 0.0, "lines": [], "at": k}
            for p in parts[1:]:
                low = p.lower()
                if low.startswith("prompt:"):
                    shot["prompt"] = p.split(":", 1)[1].strip()
                elif low.startswith("draw:"):
                    shot["draw"] = p.split(":", 1)[1].strip()
                elif re.fullmatch(r"[\d.]+\s*s", low):
                    shot["dur"] = float(low.rstrip("s "))
                else:
                    for c in p.split(","):
                        w = c.split()
                        if w:
                            shot["cast"].append(w[0].upper())
                            shot["pos"][w[0].upper()] = w[1].lower() if len(w) > 1 else "center"
            shots.append(shot)
            continue
        m = re.match(r"^([A-Z][A-Z0-9_ ]*?)\s*=\s*(.+)$", s)
        if m:
            chars[m.group(1).strip()] = m.group(2).strip()
            continue
        m = re.match(r"^([A-Z][A-Z0-9_ ]*?)\s*(\(([^)]*)\))?\s*:\s*(.+)$", s)
        if m:
            if not shots:
                raise ScriptError(f"line {k}: a dialogue line comes before the first [shot]")
            shots[-1]["lines"].append({"who": m.group(1).strip(), "note": m.group(3) or "", "text": m.group(4).strip()})
            continue
        raise ScriptError(f"line {k}: can't read \"{s[:60]}\". Lines look like NAME: words, shots like [picture.png | NAME]")
    n = 0
    for sh in shots:
        for ln in sh["lines"]:
            n += 1
            ln["n"] = n
            wav, mine = line_audio(pdir, n)
            ln["wav"] = wav or os.path.join(pdir, "lines", f"{n:03d}.wav")   # where the voices step writes it
            ln["mine"] = mine
    return chars, shots


def parse(pdir):
    with open(os.path.join(pdir, "script.txt"), encoding="utf-8") as fh:
        return parse_text(fh.read(), pdir)


_LENGTHS = {}                                        # path: ((changed, size), seconds), so a page asks each file once


def seconds(path):
    """Length of a sound. Asked for every line each time a cartoon is opened, so a .wav is read here instead of by ffprobe."""
    try:
        st = os.stat(path)
    except OSError:
        return 0.0
    mark, had = (st.st_mtime_ns, st.st_size), _LENGTHS.get(path)
    if had and had[0] == mark:
        return had[1]
    t = 0.0
    try:
        with wave.open(path, "rb") as w:
            if w.getnframes() * w.getnchannels() * w.getsampwidth() <= st.st_size:      # a stream's header can promise too much
                t = w.getnframes() / w.getframerate()
    except (OSError, EOFError, wave.Error, ZeroDivisionError):
        pass                                         # not a plain .wav
    if not t:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                           capture_output=True, text=True)
        try:
            t = float(r.stdout.strip())
        except ValueError:
            return 0.0                               # still being written, perhaps: ask again next time
    _LENGTHS[path] = (mark, t)
    return t


def shot_seconds(shot):
    """Length of a shot: its lines one after another with a short pause, or its fixed length."""
    t = sum(seconds(ln["wav"]) + PAUSE for ln in shot["lines"] if os.path.exists(ln["wav"]))
    return max(t, shot["dur"], 1.0)


# ---------------------------------------------------------------- captions

CAPTION = 44                                         # letters on screen at once: about two rows


def phrases(text):
    """A line in caption-sized pieces: whole sentences where they fit, long ones cut evenly, at a comma if one is near."""
    size = lambda ws: len(" ".join(ws))
    sentences, cur = [], []
    for w in text.split():
        cur.append(w)
        if re.search(r"[.?!][\"')\u2019\u201d]*$", w):
            sentences.append(cur)
            cur = []
    if cur:
        sentences.append(cur)
    out = []
    for s in sentences:
        for n in range(math.ceil(size(s) / CAPTION), len(s) + 1):
            left, got = s, []
            for m in range(n, 1, -1):
                fit = [q for q in range(1, len(left)) if size(left[:q]) <= CAPTION]
                if not fit:
                    break
                aim = size(left) / m
                q = min(fit, key=lambda q: abs(size(left[:q]) - aim) - (9 if left[q - 1].endswith((",", "...")) else 0))
                got.append(left[:q])
                left = left[q:]
            got.append(left)
            if all(size(g) <= CAPTION for g in got):
                break
        else:                                        # one endless word: nothing to cut at
            got = [[w] for w in s]
        if out and len(got) == 1 and size(out[-1]) < 16 and size(out[-1] + s) <= CAPTION:
            out[-1] = out[-1] + s                    # two short sentences share a caption
        else:
            out += got
    return out


def captions(text, start, end, heard=()):
    """[(start, end, words)] for one spoken line, so a long speech never covers the picture.
    heard: when each word was heard, in seconds; without it the time is shared out by length."""
    parts, words, k, at = phrases(text), text.split(), 0, []
    heard = [t for t in heard if start - .01 <= t <= end + .01]
    for p in parts:
        t = heard[min(len(heard) - 1, round(k * len(heard) / len(words)))] if heard else \
            start + (end - start) * len(" ".join(words[:k])) / max(1, len(" ".join(words)))
        at.append(max(t, at[-1]) if at else start)
        k += len(p)
    return [(a, b, " ".join(p)) for a, b, p in zip(at, at[1:] + [end], parts) if b > a]


# ---------------------------------------------------------------- keeping files with their content

def _old_dir(pdir, kind):
    d = os.path.join(pdir, "work", "_old", time.strftime("%Y%m%d-%H%M%S"), kind)
    os.makedirs(d, exist_ok=True)
    return d


def _line_files(pdir, n):
    d = os.path.join(pdir, "lines")
    pre = f"{n:03d}."
    return [os.path.join(d, f) for f in os.listdir(d) if f.startswith(pre)] if os.path.isdir(d) else []


def _shot_files(pdir, i):
    out = [os.path.join(pdir, "shots", f"shot_{i:02d}.mp4"), os.path.join(pdir, "work", f"shot_{i:02d}")]
    return [p for p in out if os.path.exists(p)]


def _sig_line(ln):
    return (ln["who"], ln["text"])


def _sig_shot(sh):
    return (sh["image"], tuple(sorted(sh["pos"].items())), sh["prompt"], sh["draw"], sh["dur"],
            tuple(_sig_line(l) for l in sh["lines"]))


def rekey(pdir, old_text, new_text):
    """Moves line audio and rendered shots to their new numbers after a script edit. Returns what changed."""
    _, new_shots = parse_text(new_text, pdir)          # raises ScriptError: nothing is touched
    try:
        _, old_shots = parse_text(old_text, pdir)
    except ScriptError:
        return {"moved_lines": 0, "dropped_lines": 0, "redo_shots": len(new_shots)}
    old_lines = [l for sh in old_shots for l in sh["lines"]]
    new_lines = [l for sh in new_shots for l in sh["lines"]]
    # lines: same words at the same number stay; otherwise the first unused old line with the same words moves
    src, used = {}, set()
    for ln in new_lines:
        n = ln["n"]
        if n <= len(old_lines) and _sig_line(old_lines[n - 1]) == _sig_line(ln):
            src[n] = n
            used.add(n)
    for ln in new_lines:
        if ln["n"] in src:
            continue
        for ol in old_lines:
            if ol["n"] not in used and _sig_line(ol) == _sig_line(ln):
                src[ln["n"]] = ol["n"]
                used.add(ol["n"])
                break
    moving = [ol["n"] for ol in old_lines if src.get(ol["n"]) != ol["n"]]   # every old line not staying put
    stage = os.path.join(pdir, "lines", "_rekey")
    os.makedirs(stage, exist_ok=True)
    staged = {}
    for m in moving:
        for f in _line_files(pdir, m):
            dst = os.path.join(stage, os.path.basename(f))
            shutil.move(f, dst)
            staged.setdefault(m, []).append(dst)
    moved = 0
    for n, m in src.items():
        if m != n:
            for f in staged.pop(m, []):
                shutil.move(f, os.path.join(pdir, "lines", f"{n:03d}" + os.path.basename(f)[3:]))
                moved += 1
    dropped = sum(len(v) for v in staged.values())
    if dropped:
        old = _old_dir(pdir, "lines")
        for fs in staged.values():
            for f in fs:
                shutil.move(f, os.path.join(old, os.path.basename(f)))
    shutil.rmtree(stage, ignore_errors=True)
    # shots: one with the same picture, cast, prompts and words (all lines kept with their audio) keeps its render
    same_audio = lambda sh: all(src.get(l["n"]) is not None for l in sh["lines"])
    old_sigs = {i: _sig_shot(sh) for i, sh in enumerate(old_shots, 1)}
    ssrc, sused = {}, set()
    for j, sh in enumerate(new_shots, 1):
        if not same_audio(sh):
            continue
        sig = _sig_shot(sh)
        cand = [j] if old_sigs.get(j) == sig else []
        cand += [i for i, s in old_sigs.items() if s == sig and i != j]
        for i in cand:
            if i not in sused:
                ssrc[j] = i
                sused.add(i)
                break
    smoving = [i for i in old_sigs if ssrc.get(i) != i]
    sstage = os.path.join(pdir, "work", "_rekey")
    os.makedirs(sstage, exist_ok=True)
    sstaged = {}
    for i in smoving:
        for f in _shot_files(pdir, i):
            dst = os.path.join(sstage, os.path.basename(f))
            shutil.move(f, dst)
            sstaged.setdefault(i, []).append(dst)
    for j, i in ssrc.items():
        if i != j:
            for f in sstaged.pop(i, []):
                name = os.path.basename(f).replace(f"shot_{i:02d}", f"shot_{j:02d}")
                shutil.move(f, os.path.join(pdir, "shots" if f.endswith(".mp4") else "work", name))
    if any(sstaged.values()):
        old = _old_dir(pdir, "shots")
        for fs in sstaged.values():
            for f in fs:
                shutil.move(f, os.path.join(old, os.path.basename(f)))
    shutil.rmtree(sstage, ignore_errors=True)
    return {"moved_lines": moved, "dropped_lines": dropped, "redo_shots": len(new_shots) - len(ssrc)}


def redo_shots(pdir, numbers):
    """A shot whose picture or audio changed renders again: its old render is moved to work\\_old."""
    old = None
    for i in sorted(set(numbers)):
        for f in _shot_files(pdir, i):
            old = old or _old_dir(pdir, "shots")
            shutil.move(f, os.path.join(old, os.path.basename(f)))


def shots_with(shots, line_numbers):
    want = set(line_numbers)
    return [i for i, sh in enumerate(shots, 1) if any(l["n"] in want for l in sh["lines"])]
