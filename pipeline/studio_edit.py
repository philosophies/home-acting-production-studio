"""Local, non-destructive short-film edit plans and FFmpeg exports.

Studio serves this module via authenticated routes. Only catalogued existing
video and explicitly curated audio assets can be selected. A queued export has its own immutable snapshot.
No upload, external service, model, GPU or arbitrary command arguments.
"""
import argparse
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parent
ID = re.compile(r"^[a-f0-9]{32}$")
FORMATS = {"vertical": (720, 1280), "landscape": (1280, 720)}
VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
LOCK = threading.RLock()
MAX_CLIPS, MAX_SECONDS = 12, 600   # CUT_LIMIT in editor.html is the same length
AUDIO = {".wav", ".mp3", ".m4a", ".ogg"}
AUDIO_LIMITS = {"music": 1, "effects": 6}
# Phase 5: burned-in text. Each item is plain text drawn from a generated UTF-8 file with
# expansion disabled, so no filter syntax or %{...} sequence in the text can reach FFmpeg.
TEXT_ROLES = {"title", "caption", "credits"}
TEXT_POSITIONS = {"top", "middle", "bottom"}
TEXT_SIZES = {"small": .045, "medium": .065, "large": .095}   # share of the frame's shorter side
TEXT_WRAP = {"small": 30, "medium": 21, "large": 14}            # characters per line before wrapping
MAX_TEXT, MAX_TEXT_CHARS, MAX_TEXT_LINES, MIN_TEXT_SECONDS = 20, 300, 8, .5
# Phase 5 transitions: optional per-clip fades to/from black. They never overlap clips, so the
# cut's length (and every text/audio placement in edit time) is unchanged.
MAX_FADE = 3.0
CLIP_KEYS = {"source", "start", "end", "volume"}
# Optional picture and time effects on a Vlo clip. Only settings that do something are kept, so an edit without
# them is stored and rendered exactly as before. editor.html uses the same names, limits and arithmetic.
#   speed      0.25-4; the clip lasts (end - start) / speed on the timeline
#   crossfade  seconds this clip dissolves in over the clip that ends where it starts, on the same track
#   crop       shares cut from the left, top, right and bottom of the picture
#   view       [zoom, x, y]: 1 fits the whole picture; x and y move its centre by a share of the frame
#   viewEnd    where the view arrives by the end of the clip (a slow zoom or move)
#   color      a look by name plus four sliders from -1 to 1
#   markers    times in the source, for lining up cuts; they never change the film
#   join       how a crossfade looks when it isn't a dissolve: the clips slide, whip past or meet in white
#   green      a green screen: its color, how much of it goes, and the picture behind ("" shows the track below)
#   style      a finish over the whole clip: a soft glow or an old film
EFFECT_KEYS = {"speed", "crossfade", "crop", "view", "viewEnd", "color", "markers", "join", "green", "style"}
JOINS, STYLES = ("slide", "whip", "white"), ("dream", "film")
PLACE = re.compile(r"(?:cast/)?backgrounds/[^/\\:*?\"<>|]{1,120}\.png")
SPILL = .75     # how far green light on skin and hair is held back to its red (the rest is its blue)
GLOW, GRAIN, SEPIA = .5, 16, ((.42, .55, .11, .03), (.36, .5, .1, .01), (.28, .4, .1, -.01))      # rows like color_matrix
SPEED, MAX_CROSSFADE, ZOOM, MAX_CROP, MAX_MARKERS = (.25, 4), 2.0, (.2, 5), .8, 50
LUMA = (.2126, .7152, .0722)
SLIDERS = ("brightness", "contrast", "saturation", "warmth")
LOOKS = {"none": (0, 0, 0, 0), "warm": (.05, .08, .1, .6), "cool": (0, .1, -.1, -.6), "vivid": (.05, .3, .45, .05),
         "faded": (.12, -.35, -.3, .2), "mono": (0, .2, -1, 0), "night": (-.4, .15, -.35, -.7)}
TEXT_MOVES = {"left", "right", "rise", "roll"}
SLIDE = .6      # seconds a title takes to slide in
TEXT_FONTS = {"title": ("segoeuib.ttf", "arialbd.ttf"), "credits": ("segoeui.ttf", "arial.ttf"),
              "caption": ("segoeui.ttf", "arial.ttf")}


def ident(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError("Invalid edit or export ID")
    return value


def edit_dir(root, edit):
    return Path(root) / "edits" / ident(edit)


def neural_module():
    import importlib.util
    spec=importlib.util.spec_from_file_location("studio_neural",Path(__file__).with_name("studio_neural.py"))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


def neural_media(root, name, accepted=False):
    match=re.fullmatch(r"edits/neural/([a-f0-9]{24})/result\.mp4",name)
    if not match:
        raise ValueError("Invalid animation media")
    path,job=neural_module().result(root,match[1],accepted)
    release_guard().check_edit(root,{"clips":[{"source":job["selection"]["source"]}]})
    return path


def source_file(root, name):
    if not isinstance(name, str) or len(name) > 400 or "\\" in name or ":" in name:
        raise ValueError("Invalid source")
    if name.startswith("edits/neural/"):
        return neural_media(root,name,True)
    parts = PurePosixPath(name).parts
    if not parts or parts[0] not in {"takes", "actors", "animate"} or any(x in (".", "..") for x in parts):
        raise ValueError("Source not in Studio video library")
    if PurePosixPath(name).as_posix() != name:
        raise ValueError("Invalid asset path")
    base = Path(root).resolve()
    full = (base / name).resolve()
    if not full.is_relative_to(base) or full.suffix.lower() not in VIDEO or not full.is_file():
        raise ValueError("Video source is unavailable")
    # Refuse aliases outside the selected source namespace, including reparse points.
    if not full.is_relative_to((base / parts[0]).resolve()) or not (base / parts[0]).resolve().is_relative_to(base):
        raise ValueError("Video source is outside the Studio library")
    return full


def audio_file(root, name):
    """Only flat, explicitly curated music/effect files; never voicebank or arbitrary paths."""
    if not isinstance(name, str) or len(name) > 400 or "\\" in name or ":" in name:
        raise ValueError("Invalid audio source")
    parts = PurePosixPath(name).parts
    if len(parts) != 4 or parts[:2] != ("edits", "audio") or parts[2] not in AUDIO_LIMITS or PurePosixPath(name).as_posix() != name or parts[3] in (".", ".."):
        raise ValueError("Choose an audio file from the Studio audio library")
    base = Path(root).resolve()
    folder = base.joinpath(*parts[:3])
    candidate = folder / parts[3]
    full = candidate.resolve()
    if folder.resolve() != folder or full != candidate or not full.is_file() or full.suffix.lower() not in AUDIO:
        raise ValueError("Audio source unavailable or outside the Studio audio library")
    return full


def audio_catalog(root):
    items = []
    for kind in AUDIO_LIMITS:
        folder = Path(root).resolve() / "edits" / "audio" / kind
        if folder.resolve() != folder or not folder.is_dir():
            continue
        for p in sorted(folder.iterdir(), key=lambda p: p.name.casefold()):
            name = f"edits/audio/{kind}/{p.name}"
            try:
                audio_file(root, name)
            except (ValueError, OSError):
                continue
            items.append({"source": name, "title": p.stem[:180], "kind": kind})
            if sum(a["kind"] == kind for a in items) >= 100:
                break
    return items


SOUND_LIMIT = 60 * 1024 ** 2
SOUND_FILES = "mp3,mov,mp4,m4a,3gp,3g2,mj2,wav,ogg,flac,aac,aiff,matroska,webm,w64,caf,asf"      # never a playlist, which names other files


def add_sound(root, kind, name, upload):
    """Her own music or sound, kept as a plain audio file. Returns (source, whether it was here already)."""
    import hashlib
    if kind not in AUDIO_LIMITS:
        raise ValueError("Choose music or a sound effect")
    stem = re.sub(r"[^\w '()&-]+", " ", Path(str(name).replace("\\", "/")).stem).strip(" .")[:60] or "My sound"
    if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", stem):
        stem = "My " + stem
    folder = Path(root).resolve() / "edits" / "audio" / kind
    folder.mkdir(parents=True, exist_ok=True)
    if len([p for p in folder.iterdir() if p.suffix.lower() in AUDIO]) >= 100:
        raise ValueError("The sound list is full (100). Ask a grown-up to clear some out")
    with tempfile.TemporaryDirectory(prefix="sound-", dir=folder.parent) as tmp:
        raw, made = Path(tmp) / "sent", Path(tmp) / "made.m4a"
        with open(raw, "wb") as out:
            while chunk := upload.read(1 << 20):
                out.write(chunk)
        try:        # sound only: no cover pictures, no video, and one format every device here can play
            command(["ffmpeg", "-v", "error", "-nostdin", "-y", "-protocol_whitelist", "file", "-format_whitelist", SOUND_FILES, "-i", str(raw), "-map", "0:a:0", "-vn", "-map_metadata", "-1",
                     "-fflags", "+bitexact", "-flags:a", "+bitexact", "-t", "1200", "-ar", "48000", "-ac", "2", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(made)], timeout=120)
            length = audio_duration(made)
        except (ValueError, subprocess.SubprocessError):
            raise ValueError("Couldn't read that sound. Use an MP3, M4A, WAV or OGG file") from None
        if length < .1:
            raise ValueError("That sound is too short to use")
        digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
        mine = digest(made)
        with LOCK:
            target, n = folder / f"{stem}.m4a", 2
            while target.exists():
                if digest(target) == mine:
                    return f"edits/audio/{kind}/{target.name}", True
                target, n = folder / f"{stem} {n}.m4a", n + 1
            os.replace(made, target)
    return f"edits/audio/{kind}/{target.name}", False


def audio_tracks(plan):
    mix = plan.get("audio", {})
    return [t for kind in AUDIO_LIMITS for t in mix.get(kind, [])]


TRACK_KEYS = {"source", "at", "start", "end", "volume", "fadeIn", "fadeOut"}


def placed(t):
    """Seconds a track occupies on the timeline. Optional `length` repeats the Source In-Out section to fill it."""
    return t.get("length", t["end"] - t["start"])


def checked_audio(mix, allowed, total):
    if type(mix) is not dict or set(mix) != {"dialogue", *AUDIO_LIMITS}:
        raise ValueError("Invalid audio mix")
    dialogue = number(mix["dialogue"])
    if not 0 <= dialogue <= 1:
        raise ValueError("Dialogue volume must be 0–100%")
    result = {"dialogue": dialogue}
    for kind, limit in AUDIO_LIMITS.items():
        tracks = mix[kind]
        if not isinstance(tracks, list) or len(tracks) > limit:
            raise ValueError(f"Use at most {limit} {kind} track(s)")
        result[kind] = []
        for t in tracks:
            if type(t) is not dict or set(t) not in (TRACK_KEYS, TRACK_KEYS | {"length"}):
                raise ValueError("Invalid audio track")
            name = t["source"]
            if not isinstance(name, str) or name not in allowed or not name.startswith(f"edits/audio/{kind}/"):
                raise ValueError("Choose an available audio source of the correct category")
            at, start, end, volume, fade_in, fade_out = map(number, (t[k] for k in ("at", "start", "end", "volume", "fadeIn", "fadeOut")))
            section = end - start
            length = number(t["length"]) if "length" in t else section
            if not (0 <= start < end <= 36000 and section >= .1 - 1e-9 and length >= .1 - 1e-9 and 0 <= at and at + length <= total + 1e-9 and 0 <= volume <= 1 and 0 <= fade_in and 0 <= fade_out and fade_in + fade_out <= length + 1e-9):
                raise ValueError("Audio timing, volume or fades exceed the source or cut; adjust the track")
            track = {"source": name, "at": at, "start": start, "end": end, "volume": volume, "fadeIn": fade_in, "fadeOut": fade_out}
            if "length" in t:
                track["length"] = length
            result[kind].append(track)
    return result


def span(clip):
    """Seconds a clip lasts on the timeline."""
    return (clip["end"] - clip["start"]) / clip.get("speed", 1)


def ranged(value, low, high, message):
    value = number(value)
    if not low <= value <= high:
        raise ValueError(message)
    return value


def checked_effects(item, n):
    """The effects of one clip, without any that are switched off."""
    out, bad = {}, f"Clip {n}: "
    if ranged(item.get("speed", 1), *SPEED, bad + "speed must be 0.25 to 4 times") != 1:
        out["speed"] = float(item["speed"])
    if ranged(item.get("crossfade", 0), 0, MAX_CROSSFADE, bad + "a crossfade can last up to 2 seconds"):
        out["crossfade"] = float(item["crossfade"])
    crop = item.get("crop", [0, 0, 0, 0])
    if type(crop) is not list or len(crop) != 4:
        raise ValueError(bad + "invalid crop")
    crop = [ranged(v, 0, MAX_CROP, bad + "crop at most 80% from an edge") for v in crop]
    if crop[0] + crop[2] > .9 + 1e-9 or crop[1] + crop[3] > .9 + 1e-9:
        raise ValueError(bad + "the crop leaves too little of the picture")
    if any(crop):
        out["crop"] = crop
    views = {}
    for key in ("view", "viewEnd"):
        view = item.get(key, views.get("view", [1, 0, 0]))
        if type(view) is not list or len(view) != 3:
            raise ValueError(bad + "invalid position")
        views[key] = [ranged(view[0], *ZOOM, bad + "zoom must be 20% to 500%")] + [ranged(v, -1, 1, bad + "invalid position") for v in view[1:]]
    if views["view"] != [1, 0, 0]:
        out["view"] = views["view"]
    if views["viewEnd"] != views["view"]:
        out["viewEnd"] = views["viewEnd"]
    if "color" in item:
        color = item["color"]
        if type(color) is not dict or set(color) != {"look", *SLIDERS} or not isinstance(color["look"], str) or color["look"] not in LOOKS:
            raise ValueError(bad + "invalid color")
        color = {"look": color["look"], **{k: ranged(color[k], -1, 1, bad + "invalid color") for k in SLIDERS}}
        if color["look"] != "none" or any(color[k] for k in SLIDERS):
            out["color"] = color
    if out.get("crossfade") and item.get("join") is not None:
        if not isinstance(item["join"], str) or item["join"] not in JOINS:
            raise ValueError(bad + "choose a transition from the list")
        out["join"] = item["join"]
    if "green" in item:
        green = item["green"]
        if type(green) is not dict or set(green) != {"key", "strength", "behind"} or type(green["key"]) is not list or len(green["key"]) != 3:
            raise ValueError(bad + "invalid green screen")
        key = [round(ranged(v, 0, 255, bad + "invalid green screen color")) for v in green["key"]]
        if key[1] < 40 or key[1] < 1.15 * max(key[0], key[2]):
            raise ValueError(bad + "that spot isn't green. Tap the green part of the picture")
        if not isinstance(green["behind"], str) or green["behind"] and not PLACE.fullmatch(green["behind"]):
            raise ValueError(bad + "choose a place from the Library")
        out["green"] = {"key": key, "strength": ranged(green["strength"], 0, 1, bad + "invalid green screen strength"), "behind": green["behind"]}
    if item.get("style") is not None:
        if not isinstance(item["style"], str) or item["style"] not in STYLES:
            raise ValueError(bad + "choose a finish from the list")
        out["style"] = item["style"]
    if "markers" in item:
        marks = item["markers"]
        if type(marks) is not list or len(marks) > MAX_MARKERS:
            raise ValueError(bad + f"use at most {MAX_MARKERS} markers")
        marks = sorted({ranged(v, 0, 36000, bad + "invalid marker") for v in marks})
        if marks:
            out["markers"] = marks
    return out


def adjustment(brightness, contrast, saturation, warmth):
    """Rows of [r, g, b, 1] weights: brightness, then contrast around mid grey, saturation and warmth."""
    gain, slope, colour = 1 + .5 * brightness, 1 + .5 * contrast, 1 + saturation
    shift = .5 * (1 - slope)
    return [[tint * gain * slope * ((1 - colour) * LUMA[j] + (colour if i == j else 0)) for j in range(3)] + [tint * shift]
            for i, tint in enumerate((1 + .2 * warmth, 1, 1 - .2 * warmth))]


def color_matrix(color):
    """The look first, then the sliders, as one matrix. Limited to the weights FFmpeg accepts."""
    first, then = adjustment(*LOOKS[color["look"]]), adjustment(*(color[k] for k in SLIDERS))
    return [[max(-2, min(2, sum(row[k] * first[k][j] for k in range(3)) + (row[3] if j == 3 else 0))) for j in range(4)] for row in then]


def color_filter(clip):
    """The picture's alpha channel supplies the constant part: full, except along the edge of a green screen."""
    if "color" not in clip:
        return ""
    return ",colorchannelmixer=" + ":".join(f"{out}{into}={value:.6f}" for out, row in zip("rgb", color_matrix(clip["color"])) for into, value in zip("rgba", row))


def place_file(root, name):
    """A picture from the Library's places, for behind a green screen."""
    if not isinstance(name, str) or not PLACE.fullmatch(name):
        raise ValueError("Choose a place from the Library")
    full = (Path(root).resolve() / name)
    if full.resolve() != full or not full.is_file():
        raise ValueError("The place behind this clip isn't in the Library any more. Choose another one")
    return full


def places(root):
    """What can stand behind a green screen: every place in the Library, named as it is there."""
    out = []
    try:
        notes = read_json(Path(root) / "cast" / "backgrounds" / "_places.json")
    except (OSError, ValueError):
        notes = {}
    for folder in ("cast/backgrounds", "backgrounds"):
        for p in sorted((Path(root) / folder).glob("*.png"), key=lambda p: p.name.casefold()):
            note = notes.get(p.stem) if folder.startswith("cast") and type(notes) is dict else None
            note = note if type(note) is dict else {}
            try:
                place_file(root, f"{folder}/{p.name}")
            except (ValueError, OSError):
                continue
            out.append({"file": f"{folder}/{p.name}", "title": str(note.get("title") or p.stem.replace("_", " "))[:80],
                        "star": bool(note.get("star")), "away": bool(note.get("away")), "stamp": int(p.stat().st_mtime)})
    return sorted(out, key=lambda p: not p["star"])


def key_filter(clip):
    """Take the green out: by its color only, so an unevenly lit screen still goes. The page's preview does the same sums."""
    if "green" not in clip:
        return ""
    green = clip["green"]
    return (f",format=yuva444p,chromakey=0x{''.join(f'{v:02x}' for v in green['key'])}:{.05 + .16 * green['strength']:.4f}:0.06,"
            f"format=rgba,despill=type=green:mix={SPILL}:expand=0")


def finish(i, clip, w, h):
    """The whole frame's finish. Its see-through parts stay see-through."""
    if "style" not in clip:
        return ""
    if clip["style"] == "dream":       # a small copy, softened by growing it back, brightens the picture
        look = (f"[l{i}]split[n{i}][o{i}];[o{i}]format=gbrap,premultiply=inplace=1,format=gbrp,scale={w // 12}:{h // 12}:flags=area,scale={w // 4}:{h // 4}:flags=bilinear,"
                f"scale={w}:{h}:flags=bilinear[q{i}];[n{i}]format=gbrp[u{i}];[u{i}][q{i}]blend=all_mode=screen:all_opacity={GLOW},format=rgba[y{i}]")
    else:
        weights = ":".join(f"{out}{into}={value}" for out, row in zip("rgb", SEPIA) for into, value in zip("rgba", row))
        look = (f"[l{i}]format=gbrp,format=rgba,colorchannelmixer={weights},format=rgb24,vignette=angle=PI/4.6,format=yuv444p,"
                f"noise=c0s={GRAIN}:c0f=t,format=rgba[y{i}]")
    return f",format=rgba,split[l{i}][m{i}];[m{i}]alphaextract[t{i}];{look};[y{i}][t{i}]alphamerge"


def fades(clip, length, kind):
    """Fade filters for one clip (numbers only); empty when the clip has no fades, so old plans encode as before."""
    out = ""
    if clip.get("fadeIn", 0) > 0:
        out += f",{kind}=t=in:st=0:d={clip['fadeIn']:.3f}"
    if clip.get("fadeOut", 0) > 0:
        out += f",{kind}=t=out:st={length - clip['fadeOut']:.3f}:d={clip['fadeOut']:.3f}"
    return out


def wrap_text(text, size):
    """Deterministic greedy word wrap; editor.html uses the same rule for its preview."""
    limit = TEXT_WRAP[size]
    lines = []
    for raw in text.split("\n"):
        line = ""
        for word in raw.split(" "):
            while len(word) > limit:                 # break a very long word rather than overflow the frame
                if line:
                    lines.append(line)
                    line = ""
                lines.append(word[:limit])
                word = word[limit:]
            if not line:
                line = word
            elif len(line) + 1 + len(word) <= limit:
                line += " " + word
            else:
                lines.append(line)
                line = word
        lines.append(line)
    return lines


def checked_text(items, total):
    if not isinstance(items, list) or len(items) > MAX_TEXT:
        raise ValueError(f"Use at most {MAX_TEXT} text items")
    result = []
    for i, t in enumerate(items, 1):
        if type(t) is not dict or set(t) - {"move"} != {"role", "text", "at", "duration", "position", "size"}:
            raise ValueError("Invalid text item")
        if t["role"] not in TEXT_ROLES or t["position"] not in TEXT_POSITIONS or t["size"] not in TEXT_SIZES or t.get("move", "left") not in TEXT_MOVES:
            raise ValueError(f"Text {i}: choose a role, position, size and movement from the list")
        text = t["text"]
        if not isinstance(text, str):
            raise ValueError(f"Text {i}: enter some text")
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
        # Trim only spaces and newlines, exactly like editor.html; anything else is checked below.
        text = "\n".join(re.sub(" +", " ", line).strip(" ") for line in text.split("\n")).strip("\n")
        if not 1 <= len(text) <= MAX_TEXT_CHARS or text.isspace():
            raise ValueError(f"Text {i}: use 1–{MAX_TEXT_CHARS} characters")
        if any((ord(ch) < 32 and ch != "\n") or 0x7f <= ord(ch) < 0xa0 or ord(ch) > 0xffff or 0xd800 <= ord(ch) <= 0xdfff
               or ch in "\u2028\u2029\ufeff" for ch in text):
            raise ValueError(f"Text {i}: remove emoji or control characters; they can't be drawn into the video yet")
        if len(wrap_text(text, t["size"])) > MAX_TEXT_LINES:
            raise ValueError(f"Text {i}: too many lines for this size; shorten it or choose a smaller size")
        at, length = number(t["at"]), number(t["duration"])
        if not (0 <= at and length >= MIN_TEXT_SECONDS - 1e-9 and at + length <= total + 1e-9):
            raise ValueError(f"Text {i}: must last at least {MIN_TEXT_SECONDS} s and fit inside the cut")
        result.append({"role": t["role"], "text": text, "at": at, "duration": length,
                       "position": t["position"], "size": t["size"], **({"move": t["move"]} if "move" in t else {})})
    return result


def font_file(role):
    folder = Path(os.environ.get("VP_FONT_DIR") or Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts")
    for name in TEXT_FONTS[role]:
        if (folder / name).is_file():
            return folder / name
    raise ValueError("Text needs the Segoe UI or Arial font on the Studio computer")


def text_place(t, x, y, h, block):
    """drawtext x and y expressions for a moving title; editor.html moves its preview the same way."""
    move, at, length = t.get("move"), f"{t['at']:.3f}", f"{t['duration']:.3f}"
    if move in ("left", "right"):      # slides in from that side and settles
        away = f"pow(1-min(1,(t-{at})/{min(SLIDE, t['duration'] / 2):.3f}),2)*w"
        return f"{x}{'-' if move == 'left' else '+'}{away}", str(y)
    if move == "rise":                 # drifts up through its place
        return x, f"{y}+{h * .06:.3f}*(1-2*(t-{at})/{length})"
    if move == "roll":                 # credits: from below the frame to above it, whatever their position
        top = y - t["top"]
        return x, f"{h + top}-(t-{at})/{length}*{h + block}"
    return x, str(y)


def text_filters(plan, work):
    """Write each wrapped line to its own file and return a drawtext chain using only relative names."""
    w, h = FORMATS[plan["format"]]
    filters = []
    fonts = {}
    for i, t in enumerate(plan.get("text", [])):
        role = t["role"]
        if role not in fonts:
            fonts[role] = f"font-{role}.ttf"
            (work / fonts[role]).write_bytes(font_file(role).read_bytes())
        size = round(min(w, h) * TEXT_SIZES[t["size"]])
        step = round(size * 1.35)
        lines = wrap_text(t["text"], t["size"])
        block = step * len(lines)
        top = {"top": round(h * .08), "middle": round((h - block) / 2),
               "bottom": round(h * (.84 if h > w else .90)) - block}[t["position"]]
        start, end = t["at"], t["at"] + t["duration"]
        t = {**t, "top": top}
        for j, line in enumerate(lines):
            if not line:
                continue
            name = f"text{i:02d}-{j}.txt"
            (work / name).write_text(line, encoding="utf-8")
            x, y = text_place(t, "(w-text_w)/2", top + j * step, h, block)
            filters.append(
                f"drawtext=fontfile={fonts[role]}:textfile={name}:expansion=none:fontsize={size}:fontcolor=white"
                f":box=1:boxcolor=black@0.6:boxborderw={max(4, round(size * .22))}"
                f":x='{x}':y='{y}':enable='between(t,{start:.3f},{end:.3f})'")
    return ",".join(filters)


def burn_text(plan, video, work):
    """Re-encode the joined cut once with its text items; audio is copied unchanged."""
    if not plan.get("text"):
        return video
    chain = text_filters(plan, work)
    if not chain:
        return video
    command(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", video.name, "-vf", chain, "-map", "0:v:0", "-map", "0:a:0",
             "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-threads", "2", "-pix_fmt", "yuv420p",
             "-c:a", "copy", "-map_metadata", "-1", "-movflags", "+faststart", "titled.mp4"], cwd=work, timeout=allowance(plan_duration(plan)))
    return work / "titled.mp4"


def catalog(api, root=ROOT):
    assets = {}
    def add(path, title, **origin):   # origin (take and scene, or make) lets a project-scoped page filter the list
        try:
            source_file(root, path)
        except (ValueError, OSError):
            return
        assets[path] = {"source": path, "title": str(title)[:180]} | {k: v for k, v in origin.items() if isinstance(v, str) and v}
    fold = lambda refs: {(kind, str(ref).casefold()) for kind, ref in refs if ref}   # casting ignores case
    protected = fold(api.protected_casting_refs() if hasattr(api, "protected_casting_refs") else ())
    for item in api.takes_list():
        if fold([("take", item.get("id")), ("scene", item.get("scene"))]) & protected:
            continue
        title = item.get("title", "Take")
        origin = {"take": item.get("id"), "scene": item.get("scene")}
        add(item.get("file"), title, **origin)
        for version in item.get("versions", []):
            if version.get("kind") == "set":   # Keep casting submissions distinct from creative edits.
                add(version.get("file"), f"{title} · {version.get('name','Virtual set')}", **origin)
    for item in api.make_list() if not hasattr(api, "ascript") or api.ascript() else []:
        films = [(item.get("final"), "rendered film", item.get("final_current")), (item.get("film"), "drawn version", item.get("film_current"))]
        for path, kind, _ in sorted(films, key=lambda f: not f[2]):          # an up-to-date one first: a project's new edit takes the first
            if path:
                add(path, item.get("title", "Animation") + " · " + kind, make=item.get("id"))
    for record in (Path(root)/"edits"/"neural").glob("*/job.json"):
        try:
            job=read_json(record); origin=assets.get(job["selection"]["source"])
            if job["state"]!="accepted" or origin is None:continue
            name=f"edits/neural/{record.parent.name}/result.mp4"
            neural_media(root,name,True)
            assets[name]={**origin,"source":name,"title":"Animated · "+origin["title"],"projectId":job["selection"].get("projectId")}
        except (OSError,ValueError,KeyError,TypeError):
            continue
    return list(assets.values())


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Use a finite number")
    return float(value)


def plan_duration(plan):
    if "tracks" in plan:
        return max((c["at"] + span(c) for c in plan["clips"]), default=0)
    return sum(c["end"] - c["start"] for c in plan["clips"])


def checked(data, allowed, audio_allowed=None):
    if type(data) is not dict or not {"title", "format", "clips"} <= set(data) <= {"title", "format", "clips", "audio", "text", "schemaVersion", "projectId", "tracks"}:
        raise ValueError("Invalid edit plan")
    title = data["title"]
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 80:
        raise ValueError("Enter a title up to 80 characters")
    if not isinstance(data["format"], str) or data["format"] not in FORMATS:
        raise ValueError("Choose vertical or landscape")
    clips = data["clips"]
    if not isinstance(clips, list) or not 0 <= len(clips) <= MAX_CLIPS:
        raise ValueError("Use at most 12 clips")
    layered = "tracks" in data
    tracks = []
    if layered:
        if data.get("schemaVersion") != 2 or type(data["tracks"]) is not list or not 1 <= len(data["tracks"]) <= 12:
            raise ValueError("A Vlo timeline needs one to twelve video tracks")
        for track in data["tracks"]:
            if type(track) is not dict or set(track) != {"id","visible","mute","lock"} or not isinstance(track["id"],str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}",track["id"]) or any(type(track[key]) is not bool for key in ("visible","mute","lock")) or any(t["id"]==track["id"] for t in tracks):
                raise ValueError("Invalid video track")
            tracks.append(track.copy())
    clean = []
    keys = CLIP_KEYS | ({"at","track","opacity"} if layered else set())
    for item in clips:
        extra = set(item) & EFFECT_KEYS if layered and type(item) is dict else set()
        if type(item) is not dict or set(item) - extra not in (keys, keys | {"fadeIn", "fadeOut"}):
            raise ValueError(f"Clip {len(clean)+1} has settings this Studio version doesn't recognise. Refresh the page and try again")
        src = item["source"]
        if not isinstance(src, str) or src not in allowed:
            raise ValueError("Choose a video from the Studio library")
        start, end, volume = map(number, (item["start"], item["end"], item["volume"]))
        if not 0 <= start < end <= 36000 or end - start < .1 - 1e-9 or not 0 <= volume <= 1:
            raise ValueError("Clip timings or volume are invalid")
        effects = checked_effects(item, len(clean) + 1) if extra else {}
        length = (end - start) / effects.get("speed", 1)
        if length < .1 - 1e-9:
            raise ValueError(f"Clip {len(clean)+1} is too short at this speed")
        clip = {"source": src, "start":start, "end":end, "volume":volume}
        if "fadeIn" in item:
            fade_in, fade_out = number(item["fadeIn"]), number(item["fadeOut"])
            if not (0 <= fade_in <= MAX_FADE and 0 <= fade_out <= MAX_FADE
                    and fade_in + fade_out <= length + 1e-9):
                raise ValueError(f"Clip {len(clean)+1}: fades must be 0–{MAX_FADE:g} s and fit inside the clip")
            clip.update(fadeIn=fade_in, fadeOut=fade_out)
        if layered:
            at, opacity = number(item["at"]), number(item["opacity"])
            track = item["track"]
            if not 0 <= at <= MAX_SECONDS or not 0 <= opacity <= 1 or track not in {t["id"] for t in tracks}:
                raise ValueError("Invalid Vlo clip placement")
            if any(c["track"]==track and min(c["at"]+span(c),at+length)-max(c["at"],at)>1e-6 for c in clean):
                raise ValueError("Clips on the same track must not overlap")
            clip.update(at=at,track=track,opacity=opacity,**effects)
        clean.append(clip)
    total = plan_duration({"clips":clean, **({"tracks":tracks} if layered else {})})
    if total > MAX_SECONDS + 1e-9:
        raise ValueError("An edit can be up to 10 minutes long")
    plan = {"title":title.strip(), "format":data["format"], "clips":clean}
    if "schemaVersion" in data:
        if type(data["schemaVersion"]) is not int or data["schemaVersion"] != 2:
            raise ValueError("Unsupported timeline schema")
        project = data.get("projectId")
        if project is not None:
            ident(project)
        plan.update(schemaVersion=2, projectId=project)
    elif "projectId" in data:
        raise ValueError("Project ownership requires the Vlo timeline schema")
    if layered:
        plan["tracks"] = tracks
    if "audio" in data:
        plan["audio"] = checked_audio(data["audio"], audio_allowed or set(), total)
    if "text" in data:
        plan["text"] = checked_text(data["text"], total)
    return plan


def validate_clip_durations(root, plan):
    """Validate each unique source before persisting or queuing a cut."""
    lengths = {}
    for i, clip in enumerate(plan["clips"], 1):
        name = clip["source"]
        if name not in lengths:
            try:
                lengths[name] = probe(source_file(root, name))[0]
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                raise ValueError(f"Clip {i}: could not read source duration; check the original video") from exc
        duration = lengths[name]
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError(f"Clip {i}: source has no usable duration")
        if clip.get("green", {}).get("behind"):
            try:
                place_file(root, clip["green"]["behind"])
            except ValueError as exc:
                raise ValueError(f"Clip {i}: {exc}") from None
        if clip["start"] >= duration or clip["end"] > duration + .035:
            raise ValueError(f"Clip {i}: source is {duration:.3f} seconds long. Set In and Out within that duration.")


def audio_duration(path):
    data = json.loads(command(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)], timeout=20))
    stream = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
    if stream is None:
        raise ValueError("Source has no audio stream")
    for raw in (stream.get("duration"), data.get("format", {}).get("duration")):
        try:
            duration = float(raw)
            if math.isfinite(duration) and duration > 0:
                return duration
        except (TypeError, ValueError):
            pass
    raise ValueError("Audio source has no usable duration")


def validate_audio_durations(root, plan):
    lengths = {}
    for t in audio_tracks(plan):
        name = t["source"]
        if name not in lengths:
            lengths[name] = audio_duration(audio_file(root, name))
        if t["start"] >= lengths[name] or t["end"] > lengths[name] + .015:
            raise ValueError("Audio trim exceeds its source duration")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name+"."+uuid.uuid4().hex+".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=True), encoding="utf-8")
        for wait in (.05, .1, .15, .2, None):      # Windows won't replace a file while a page is reading it
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if wait is None:
                    raise
                time.sleep(wait)
    finally:
        tmp.unlink(missing_ok=True)


def available_export(root, path):
    try:
        release_guard().check_edit(root, read_json(Path(path).with_suffix(".json"))["plan"])
        return True
    except (OSError, ValueError, KeyError, TypeError):
        return False


# release_guard's refusal for material reserved for casting. Edits that use it are hidden, not deleted; the page
# says how many (held=[...] collects their ids) so a reservation doesn't look like lost work.
CASTING_HELD = "Casting material is unavailable for creative jobs"


def list_edits(root=ROOT, held=None):
    out = []
    for path in sorted((Path(root)/"edits").glob("*/plan.json")):
        if not ID.fullmatch(path.parent.name):
            continue
        try:
            data = read_json(path)
            if data["id"] != path.parent.name:
                continue
            try:
                release_guard().check_edit(root, data["plan"])
            except ValueError as exc:
                if held is not None and str(exc) == CASTING_HELD:
                    held.append(data["id"])
                raise
            # Newest first, each with the saved version of the edit it was made from (None for older exports
            # whose snapshot predates the version stamp), so the page can say which export matches the edit.
            found = []
            for p in (path.parent/"exports").glob("*.mp4"):
                if ID.fullmatch(p.stem) and available_export(root, p):
                    try:
                        snap = read_json(p.with_suffix(".json"))
                    except (OSError, ValueError):
                        snap = {}
                    made = snap.get("requested") if isinstance(snap.get("requested"), (int, float)) else p.stat().st_mtime
                    version = snap.get("revision") if type(snap.get("revision")) is int else None
                    found.append((made, f"edits/{data['id']}/exports/{p.name}", version))
            found.sort(key=lambda x: (-x[0], x[1]))
            data["exports"] = [rel for _, rel, _ in found]
            data["export_versions"] = {rel: version for _, rel, version in found}
            out.append(data)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


def save_plan(root, data, allowed, audio_allowed=None, origin=None):
    if type(data) is not dict or set(data) != {"id","revision","plan"}:
        raise ValueError("Invalid save")
    plan = checked(data["plan"], allowed, audio_allowed)
    validate_clip_durations(root, plan)
    validate_audio_durations(root, plan)
    with LOCK:
        if data["id"] is None:
            if type(data["revision"]) is not int or data["revision"] != 0 or len(list_edits(root)) >= 50:
                raise ValueError("Invalid new edit or edit library full")
            edit = uuid.uuid4().hex
            revision = 0
        else:
            edit = ident(data["id"])
            previous = read_json(edit_dir(root,edit)/"plan.json")
            revision = previous["revision"]
            if type(data["revision"]) is not int or data["revision"] != revision:
                return 409, {"error":"Another tab saved first. Reload before editing again."}
            old_plan = previous["plan"]
            if old_plan.get("schemaVersion") != plan.get("schemaVersion") or old_plan.get("projectId") != plan.get("projectId"):
                raise ValueError("Import into a new Vlo edit to change the schema or project")
            origin = previous.get("importedFrom")
        record = {"id":edit,"revision":revision+1,"plan":plan}
        if origin:
            record["importedFrom"] = origin
        atomic_json(edit_dir(root,edit)/"plan.json",record)
        return 200, record


def fingerprint(path):
    s = path.stat()
    return [s.st_size,s.st_mtime_ns]


def behind(plan):
    return sorted({c["green"]["behind"] for c in plan["clips"] if c.get("green", {}).get("behind")})


def prepare_export(root, edit, revision, allowed, audio_allowed=None):
    with LOCK:
        folder=edit_dir(root,edit)
        current=read_json(folder/"plan.json")
        if type(revision) is not int or current["revision"] != revision:
            raise ValueError("Save the current edit before exporting")
        plan=checked(current["plan"],allowed,audio_allowed)
        if not plan["clips"]:
            raise ValueError("Add at least one clip")
        validate_clip_durations(root, plan)
        validate_audio_durations(root, plan)
        sources={c["source"]: fingerprint(source_file(root,c["source"])) for c in plan["clips"]}
        audio_sources={t["source"]: fingerprint(audio_file(root,t["source"])) for t in audio_tracks(plan)}
        pictures={name: fingerprint(place_file(root,name)) for name in behind(plan)}
        for role in {t["role"] for t in plan.get("text", [])}:
            font_file(role)      # fail before queueing if the computer lacks a usable font
        export=uuid.uuid4().hex
        atomic_json(folder/"exports"/(export+".json"), {"plan":plan,"sources":sources,"audio_sources":audio_sources,"pictures":pictures,
                                                        "revision":revision,"requested":time.time()})
        return export


def allowance(seconds):
    """Time limit for one FFmpeg pass over this much film. A pass took about 0.6 s per second of 1080p on the ROG."""
    return 300 + 4*seconds


def command(args, cwd=None, timeout=300):
    result=subprocess.run(args,cwd=cwd,capture_output=True,text=True,timeout=timeout,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if result.returncode:
        raise ValueError("Media processing failed; inspect local job diagnostics")
    return result.stdout


def probe(path):
    raw=command(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(path)],timeout=20)
    data=json.loads(raw)
    video = next((s for s in data["streams"] if s["codec_type"]=="video"), None)
    if video is None:
        raise ValueError("Source has no video")
    for raw_duration in (video.get("duration"), data.get("format", {}).get("duration")):
        try:
            duration = float(raw_duration)
        except (TypeError, ValueError):
            continue
        if math.isfinite(duration) and duration > 0:
            return duration, any(s["codec_type"]=="audio" for s in data["streams"])
    raise ValueError("Source has no usable duration")


def mix_audio(root, plan, snapshot, video, output):
    """Remix only the audio; the rendered video stream is copied unchanged."""
    mix = plan.get("audio")
    if not mix or (mix["dialogue"] == 1 and not audio_tracks(plan)):
        return video
    tracks = audio_tracks(plan)
    total = plan_duration(plan)
    args = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(video)]
    filters = [f"[0:a:0]aresample=48000,aformat=channel_layouts=stereo,volume={mix['dialogue']:.6f},apad,atrim=duration={total:.6f},asetpts=PTS-STARTPTS[dialogue]"]
    labels = ["[dialogue]"]
    for i, t in enumerate(tracks, 1):
        path = audio_file(root, t["source"])
        if fingerprint(path) != snapshot["audio_sources"][t["source"]]:
            raise ValueError("An audio source changed since export was requested; save a new export")
        args += ["-i", str(path)]
        section, length = t["end"]-t["start"], placed(t)
        chain = f"[{i}:a:0]atrim=start={t['start']:.6f}:end={t['end']:.6f},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo"
        if length > section + 1e-6:
            # Repeat the trimmed section (held in memory: at most MAX_SECONDS of 48 kHz stereo) and cut to the placed length.
            chain += f",aloop=loop=-1:size={math.ceil(section*48000)},atrim=duration={length:.6f},asetpts=PTS-STARTPTS"
        elif length < section - 1e-6:
            chain += f",atrim=duration={length:.6f}"
        chain += f",volume={t['volume']:.6f}"
        if t["fadeIn"] > 0:
            chain += f",afade=t=in:st=0:d={t['fadeIn']:.6f}"
        if t["fadeOut"] > 0:
            chain += f",afade=t=out:st={max(0,length-t['fadeOut']):.6f}:d={t['fadeOut']:.6f}"
        label = f"[aud{i}]"
        filters.append(chain+f",adelay={round(t['at']*1000)}:all=1"+label)
        labels.append(label)
    if tracks:
        filters.append("".join(labels)+f"amix=inputs={len(labels)}:duration=first:normalize=0,alimiter=limit=0.95:level=0:latency=1[mixed]")
        label = "[mixed]"
    else:
        label = "[dialogue]"
    args += ["-filter_complex", ";".join(filters), "-map", "0:v:0", "-map", label,
             "-c:v", "copy", "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
             "-t", f"{total:.6f}", "-map_metadata", "-1", "-movflags", "+faststart", str(output)]
    command(args, timeout=allowance(total))
    for t in tracks:
        if fingerprint(audio_file(root, t["source"])) != snapshot["audio_sources"][t["source"]]:
            raise ValueError("An audio source changed while exporting")
    return output


def release_guard():
    import importlib.util
    import os
    spec = importlib.util.spec_from_file_location("release_guard", os.path.join(os.path.dirname(__file__), "release_guard.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def picture_size(path):
    """Width and height as shown: turned like the player turns it, with square pixels."""
    raw = command(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_streams", "-of", "json", str(path)], timeout=20)
    stream = json.loads(raw)["streams"][0]
    w, h = stream["width"], stream["height"]
    turned = next((d["rotation"] for d in stream.get("side_data_list", []) if "rotation" in d), 0)
    if round(abs(float(turned)) / 90) % 2:
        w, h = h, w
    num, _, den = stream.get("sample_aspect_ratio", "1:1").partition(":")
    shape = int(num) / int(den) if num.isdigit() and den.isdigit() and int(num) and int(den) else 1
    return (max(2, round(w * shape)), h, shape != 1)


def dissolves(plan):
    """{clip index: (index of the clip before it, seconds)} for each crossfade that has a neighbour to dissolve from."""
    out = {}
    for i, b in enumerate(plan["clips"]):
        for j, a in enumerate(plan["clips"]):
            if b.get("crossfade") and a is not b and a["track"] == b["track"] and abs(a["at"] + span(a) - b["at"]) < .002:
                out[i] = (j, min(b["crossfade"], span(a), span(b)))
    return out


def framed(i, clip, size, frame, length, backing):
    """Filters that crop, zoom, move and color one clip on a frame-sized canvas. None when nothing of it is in the frame."""
    (sw, sh, stretch), (w, h) = size, frame
    left, top, right, bottom = clip.get("crop", (0, 0, 0, 0))
    cx, cy = round(sw * left), round(sh * top)
    cw, ch = max(2, round(sw * (1 - left - right))), max(2, round(sh * (1 - top - bottom)))
    fit = min(w / cw, h / ch)
    one = clip.get("view", [1, 0, 0]); two = clip.get("viewEnd", one)
    # Keep only the part of the picture that is ever seen, so a deep zoom never scales a huge image.
    seen = []
    for step in range(41):
        zoom, x, y = (a + (b - a) * step / 40 for a, b in zip(one, two))
        scale = fit * zoom
        box = [w * (.5 + x) - cw * scale / 2, h * (.5 + y) - ch * scale / 2]
        part = (max(0, -box[0] / scale), max(0, -box[1] / scale), min(cw, (w - box[0]) / scale), min(ch, (h - box[1]) / scale))
        if part[2] > part[0] and part[3] > part[1]:
            seen.append(part)
    if not seen:
        return None
    ux, uy = max(0, math.floor(min(p[0] for p in seen)) - 4), max(0, math.floor(min(p[1] for p in seen)) - 4)
    uw, uh = min(cw, math.ceil(max(p[2] for p in seen)) + 4) - ux, min(ch, math.ceil(max(p[3] for p in seen)) + 4) - uy
    moving = one != two
    grid = 2 if moving else 1          # a moving picture is placed on a double-size canvas, or slow moves would shake
    p = f"min(1,t/{length:.6f})"
    now = [f"({a:.6f}+{b - a:.6f}*{p})" if a != b else f"{a:.6f}" for a, b in zip(one, two)]
    size_of = lambda n: f"max(2,round({n * fit * grid:.6f}*{now[0]}))"
    place = lambda full, shift, n, off: f"round({grid * full / 2:.6f}+{grid * full}*{shift}+{grid * fit * (off - n / 2):.6f}*{now[0]})"
    pre = f",scale={sw}:{sh},setsar=1" if stretch else ""
    return (f"{pre},crop={uw}:{uh}:{cx + ux}:{cy + uy}{key_filter(clip)}{color_filter(clip)},"
            f"scale=w='{size_of(uw)}':h='{size_of(uh)}'{':eval=frame' if moving else ''},setsar=1[p{i}];"
            f"color=c=black@{backing}:s={w * grid}x{h * grid}:r=30:d={length + MAX_CROSSFADE + 1:.6f},format=rgba[c{i}];"
            f"[c{i}][p{i}]overlay=format=rgb:shortest=1:x='{place(w, now[1], cw, ux)}':y='{place(h, now[2], ch, uy)}'"
            + (f",scale={w}:{h}" if moving else "") + ",format=rgba")


def tempo(speed):
    """FFmpeg slows sound by half at most in one step."""
    return ",atempo=0.5" * (speed < .5) + (f",atempo={speed * 2 if speed < .5 else speed:.6f}" if speed != 1 else "")


def render_layers(root, plan, snapshot, work):
    """Full-quality composite at canonical placements, with a silent bed and per-track audio."""
    total = plan_duration(plan)
    w, h = FORMATS[plan["format"]]
    tracks = {t["id"]: t for t in plan["tracks"]}
    order = {t["id"]: i for i, t in enumerate(plan["tracks"])}
    args = ["ffmpeg","-v","error","-nostdin","-y","-filter_complex_threads","2"]
    graph = [f"color=c=black:s={w}x{h}:r=30:d={total:.6f}[base0]",
             f"anullsrc=r=48000:cl=stereo,atrim=duration={total:.6f}[silence]"]
    audio = ["[silence]"]
    visible, pictures = [], []
    joins = dissolves(plan)
    leaving = {a: (b, seconds) for b, (a, seconds) in joins.items()}
    shown = [order[c["track"]] for c in plan["clips"] if tracks[c["track"]]["visible"] and c["opacity"]]
    clear = lambda c: "green" in c and not c["green"]["behind"]            # the track below shows through it
    solid = lambda b: (order[plan["clips"][b]["track"]] == max(shown) and plan["clips"][b]["opacity"] == plan["clips"][joins[b][0]]["opacity"] == 1
                       and not clear(plan["clips"][b]) and not clear(plan["clips"][joins[b][0]]))
    style_of = lambda b: plan["clips"][b].get("join")
    shift, wait = {}, {}                                   # how far each clip is from its place while two of them slide or whip
    info = {}
    for clip in plan["clips"]:
        if clip["source"] not in info:
            info[clip["source"]] = probe(source_file(root, clip["source"]))
    ends = {}
    for i, clip in enumerate(plan["clips"]):
        source = source_file(root,clip["source"])
        if fingerprint(source) != snapshot["sources"][clip["source"]]:
            raise ValueError("Source changed since export was requested")
        duration, has_audio = info[clip["source"]]
        if clip["end"] > duration+.035:
            raise ValueError("Clip end exceeds video duration")
        args += ["-i", str(source)]
        start, end, at, speed = clip["start"], clip["end"], clip["at"], clip.get("speed", 1)
        length = span(clip)
        track = tracks[clip["track"]]
        # A clip that the next one dissolves over plays on underneath, or holds its last frame if the video ends.
        tail = leaving[i][1] if i in leaving else 0
        ends[i] = at + length + tail
        if track["visible"] and clip["opacity"]:
            chain = (f"[{i}:v:0]trim=start={start:.6f}:end={end + tail * speed:.6f},setpts=" + ("PTS-STARTPTS" if speed == 1 else f"(PTS-STARTPTS)/{speed:.6f}")
                     + ",fps=30" + (f",tpad=stop_mode=clone:stop_duration={tail + .1:.6f},trim=duration={length + tail:.6f}" if tail else "") + ",format=rgba")
            back = clip.get("green", {}).get("behind")
            over = i in joins and solid(i) and not back      # black bars cover the clip underneath, so the dissolve is even everywhere
            if clip.keys() & {"crop", "view", "viewEnd"}:
                picture = framed(i, clip, picture_size(source), (w, h), length, int(over))
                if picture is None:
                    picture = f",scale={w}:{h},colorchannelmixer=aa=0"
            else:
                picture = (f",scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2{key_filter(clip)}{color_filter(clip)},"
                           f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black@{int(over)},setsar=1")
            chain += picture
            if back:       # the place fills the frame behind them, however small or far to the side they are
                place = place_file(root, back)
                if fingerprint(place) != snapshot.get("pictures", {}).get(back):
                    raise ValueError("The place behind a clip changed since export was requested; export again")
                pictures.append(place)
                graph.append(chain + f"[k{i}]")
                graph.append(f"[{len(plan['clips']) + len(pictures) - 1}:v:0]scale={w}:{h}:force_original_aspect_ratio=increase:flags=bicubic,crop={w}:{h},setsar=1,"
                             f"format=rgba,loop=loop=-1:size=1,setpts=N/30/TB,fps=30,trim=duration={length + tail:.6f}[b{i}]")
                chain = f"[b{i}][k{i}]overlay=format=rgb:shortest=1,format=rgba"
            chain += finish(i, clip, w, h)
            chain += f",colorchannelmixer=aa={clip['opacity']:.6f}"
            for key, kind, when in (("fadeIn","in",0),("fadeOut","out",length-clip.get("fadeOut",0))):
                if clip.get(key,0):
                    chain += f",fade=t={kind}:st={when:.6f}:d={clip[key]:.6f}:alpha=1"
            coming, going, moves = (style_of(i) if i in joins else None), (style_of(leaving[i][0]) if tail else None), []
            if i in joins and coming is None:
                chain += f",fade=t=in:st=0:d={joins[i][1]:.6f}:alpha=1"
            if tail and going is None and not solid(leaving[i][0]):
                chain += f",fade=t=out:st={length:.6f}:d={tail:.6f}:alpha=1"
            # White: the first clip bleaches out in the first half, the next one appears out of it in the second.
            if coming == "white":
                half = joins[i][1] / 2
                chain += f",fade=t=in:st={half:.6f}:d={half:.6f}:color=white"
                wait[i] = half
            if going == "white":
                chain += f",fade=t=out:st={length:.6f}:d={tail / 2:.6f}:color=white"
                ends[i] = at + length + tail / 2
            # Slide and whip: both clips move left together, the next one right behind the first.
            for name, begin, seconds, side in ((coming, at, joins[i][1] if i in joins else 0, 1), (going, at + length, tail, 0)):
                if name in ("slide", "whip"):
                    p = f"clip((t-{begin:.6f})/{seconds:.6f},0,1)"
                    eased = f"({p}*{p}*(3-2*{p}))" if name == "slide" else f"if(lt({p},.5),4*pow({p},3),1-pow(2-2*{p},3)/2)"
                    moves.append(f"{w}*({side}-{eased})" if side else f"-{w}*{eased}")
                    if name == "whip":
                        local = 0 if side else length
                        chain += f",avgblur=sizeX={w // 12}:sizeY=1:enable='between(t,{local + seconds * .15:.6f},{local + seconds * .85:.6f})'"
            if moves:
                shift[i] = "+".join(f"({m})" for m in moves)
            graph.append(chain+f",setpts=PTS+{at:.6f}/TB[v{i}]")
            visible.append(i)
        if has_audio and not track["mute"] and clip["volume"]:
            # Sound crosses over only while the first video still has some; otherwise the next clip starts at full level.
            room = lambda k: max(0, min(joins[k][1], (info[plan["clips"][joins[k][0]]["source"]][0] - plan["clips"][joins[k][0]]["end"]) / plan["clips"][joins[k][0]].get("speed", 1)))
            on, off = room(i) if i in joins else 0, room(leaving[i][0]) if tail else 0
            chain = (f"[{i}:a:0]atrim=start={start:.6f}:end={end + off * speed:.6f},asetpts=PTS-STARTPTS,aresample=48000,"
                     f"aformat=channel_layouts=stereo{tempo(speed)},apad,atrim=duration={length + off:.6f},volume={clip['volume']:.6f}") + fades(clip,length,"afade")
            if on > .02:
                chain += f",afade=t=in:st=0:d={on:.6f}"
            if off > .02:
                chain += f",afade=t=out:st={length:.6f}:d={off:.6f}"
            graph.append(chain + f",adelay={round(at*1000)}:all=1[a{i}]")
            audio.append(f"[a{i}]")
    base = "[base0]"
    for j,i in enumerate(sorted(visible,key=lambda i:(-order[plan["clips"][i]["track"]],plan["clips"][i]["at"],i)),1):
        label=f"[base{j}]"
        graph.append(f"{base}[v{i}]overlay=" + (f"x='{shift[i]}':" if i in shift else "") + f"eof_action=pass:repeatlast=0:enable='gte(t,{plan['clips'][i]['at'] + wait.get(i, 0):.6f})*lt(t,{ends[i]:.6f})'{label}")
        base=label
    graph.append("".join(audio)+f"amix=inputs={len(audio)}:duration=first:normalize=0,alimiter=limit=.95:level=0:latency=1[mix]")
    for place in pictures:
        args += ["-i", str(place)]
    output=work/"layered.mp4"
    args += ["-filter_complex",";".join(graph),"-map",base,"-map","[mix]","-map_metadata","-1","-t",f"{total:.6f}","-c:v","libx264","-preset","fast","-crf","20","-threads","2","-pix_fmt","yuv420p","-c:a","aac","-ar","48000","-ac","2","-movflags","+faststart",str(output)]
    command(args,timeout=max(1800,10*total))   # one pass over the whole film, decoding every layer
    for clip in plan["clips"]:
        if fingerprint(source_file(root,clip["source"])) != snapshot["sources"][clip["source"]]:
            raise ValueError("Source changed while exporting")
    for name in behind(plan):
        if fingerprint(place_file(root, name)) != snapshot["pictures"][name]:
            raise ValueError("The place behind a clip changed while exporting")
    return output


def render(root, edit, export):
    folder=edit_dir(root,edit)/"exports"
    export=ident(export)
    target=folder/(export+".mp4")
    snapshot=read_json(folder/(export+".json"))
    plan=checked(snapshot["plan"],set(snapshot["sources"]),set(snapshot.get("audio_sources",{})))
    if not plan["clips"]:
        raise ValueError("Empty edit")
    guard = release_guard()
    guard.check_edit(root, plan)
    if target.is_file():  # Queue retries must not overwrite a completed export.
        return target
    validate_audio_durations(root, plan)
    for t in audio_tracks(plan):
        if fingerprint(audio_file(root,t["source"])) != snapshot["audio_sources"][t["source"]]:
            raise ValueError("An audio source changed since export was requested; save a new export")
    w,h=FORMATS[plan["format"]]
    with tempfile.TemporaryDirectory(prefix="cut-",dir=folder) as tmp:
        work=Path(tmp)
        if "tracks" in plan:
            output = render_layers(root, plan, snapshot, work)
        else:
            for i, clip in enumerate(plan["clips"]):
                src=source_file(root,clip["source"])
                if fingerprint(src)!=snapshot["sources"][clip["source"]]:
                    raise ValueError("A source changed since export was requested; save a new export")
                duration,has_audio=probe(src)
                if not math.isfinite(duration) or clip["start"] >= duration or clip["end"] > duration+.035:
                    raise ValueError("Clip end exceeds video duration")
                length=clip["end"]-clip["start"]
                args=["ffmpeg","-v","error","-nostdin","-y","-ss",f"{clip['start']:.6f}","-i",str(src)]
                if not has_audio:
                    args += ["-f","lavfi","-i","anullsrc=r=48000:cl=stereo"]
                args += ["-t",f"{length:.6f}","-map","0:v:0","-map","0:a:0" if has_audio else "1:a:0",
                    "-vf",f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30"+fades(clip,length,"fade"),
                    "-af",f"volume={clip['volume']:.6f},aresample=48000,apad"+fades(clip,length,"afade"),"-c:v","libx264","-preset","fast","-crf","20",
                    "-threads","2","-pix_fmt","yuv420p","-c:a","aac","-ar","48000","-ac","2","-b:a","160k",str(work/f"clip{i:02d}.mp4")]
                command(args, timeout=allowance(length))
                if fingerprint(src)!=snapshot["sources"][clip["source"]]:
                    raise ValueError("Source changed while exporting")
            (work/"list.txt").write_text("".join(f"file clip{i:02d}.mp4\n" for i in range(len(plan["clips"]))),encoding="ascii")
            output=work/"output.mp4"
            command(["ffmpeg","-v","error","-nostdin","-y","-f","concat","-safe","1","-i","list.txt","-c","copy","-map_metadata","-1","-movflags","+faststart","output.mp4"],cwd=work)
        output = burn_text(plan, output, work)
        output = mix_audio(root, plan, snapshot, output, work/"mixed.mp4")
        probe(output)
        # A new UUID is allocated on each export. No original media or prior export is overwritten.
        guard.check_edit(root, plan)
        os.replace(output,target)
    return target


def project_sources(root, plan, items):
    """A versioned cut belongs to one project; private and solo work use the owner's catalog."""
    project = plan.get("projectId")
    if project is None:
        return {item["source"] for item in items if item.get("projectId") is None}
    ident(project)
    import sqlite3
    from contextlib import closing
    db = Path(root).parent / "data" / "productions.sqlite3"
    if not db.is_file():
        raise ValueError("Project unavailable")
    with closing(sqlite3.connect(db)) as con:
        row = con.execute("SELECT record,archived FROM productions WHERE id=?", (project,)).fetchone()
    if not row or row[1]:
        raise ValueError("Project unavailable")
    record = json.loads(row[0]); workspace = record.get("workspace")
    if workspace == "casting":
        raise ValueError("Casting projects cannot create creative edits")
    if workspace != "friends":
        return {item["source"] for item in items if item.get("projectId") in (None,project)}
    refs = {(link["kind"], link["ref"].casefold()) for link in record.get("links", [])}
    return {item["source"] for item in items if item.get("projectId") in (None,project) and any((kind, str(item.get(kind, "")).casefold()) in refs for kind in ("take", "scene", "make"))}


def import_legacy(root, data, items, audio_allowed):
    if type(data) is not dict or set(data) != {"id", "revision", "projectId"}:
        raise ValueError("Invalid legacy import")
    with LOCK:
        source = read_json(edit_dir(root, data["id"])/"plan.json")
        if source["revision"] != data["revision"] or source["plan"].get("schemaVersion") is not None:
            return 409, {"error": "The original changed. Refresh legacy edits."}
        release_guard().check_edit(root, source["plan"])
        plan = {**source["plan"], "schemaVersion":2, "projectId":data["projectId"]}
        allowed = project_sources(root, plan, items)
        origin = {"id": source["id"], "revision": source["revision"]}
        for edit in list_edits(root):
            if edit.get("importedFrom") == origin and edit["plan"].get("projectId") == data["projectId"]:
                return 200, edit
        return save_plan(root, {"id":None,"revision":0,"plan":plan}, allowed, audio_allowed, origin)


def neural_action(api,root,action,data,items):
    neural=neural_module()
    with LOCK:
        if action=="start":
            if type(data) is not dict or set(data)!={"id","revision","index","character","background"}:
                raise ValueError("Invalid animation selection")
            saved=read_json(edit_dir(root,data["id"])/"plan.json");plan=saved["plan"]
            if saved["revision"]!=data["revision"] or plan.get("schemaVersion")!=2:
                raise ValueError("Save the current Vlo edit before animating")
            allowed=project_sources(root,plan,items);index=data["index"]
            if type(index) is not int or not 0<=index<len(plan["clips"]):raise ValueError("Select a speech clip")
            name=plan["clips"][index]["source"]
            if name not in allowed:raise ValueError("Speech source unavailable in this project")
            release_guard().check_edit(root,plan)
            library=api.library()
            char=next((c for c in library["characters"] if c["key"]==data["character"] and (c.get("ready") or c.get("family"))),None)
            if not char or not char.get("image"):raise ValueError("Select a ready character")
            image=neural.reference(root,char["image"].split("?",1)[0]);background=None
            if data["background"]:
                bg=next((b for b in library["backgrounds"] if b["file"].split("?",1)[0]==data["background"]),None)
                if not bg:raise ValueError("Select a Studio background")
                background=neural.reference(root,bg["file"].split("?",1)[0])
            job=neural.start(root,plan,saved["id"],saved["revision"],index,source_file(root,name),image,background)
        else:
            if type(data) is not dict or set(data)!={"job"}:raise ValueError("Invalid animation request")
            key=data["job"];job=neural.read(neural.folder(root,key)/"job.json");selected=job["selection"]
            release_guard().check_edit(root,{"clips":[{"source":selected["source"]}]})
            if selected["source"] not in project_sources(root,{"projectId":selected["projectId"]},items):raise ValueError("Speech source unavailable in this project")
            if action=="status":job=neural.status(root,key)
            elif action=="cancel":job=neural.cancel(root,key)
            elif action=="accept":
                saved=read_json(edit_dir(root,selected["edit"])/"plan.json")
                if saved["revision"]!=selected["revision"]:raise ValueError("The edit changed; reopen the original revision before accepting")
                if neural.digest(source_file(root,selected["source"]))!=selected["sourceHash"]:raise ValueError("Original speech changed")
                job=neural.accept(root,key)
            else:raise ValueError("Unknown animation action")
        return {"id":job["id"],"state":job["state"],"message":job.get("message",""),"source":f"edits/neural/{job['id']}/result.mp4" if job["state"] in ("review","accepted") else None,"duration":job["selection"]["frames"]/30,"index":job["selection"]["index"],"revision":job["selection"]["revision"]}


def handle(api,h,root=ROOT):
    """Authenticated Studio handler; queue only after explicit export request."""
    try:
        items=catalog(api,root)
        allowed={item["source"] for item in items}
        audio_items=audio_catalog(root)
        audio_allowed={item["source"] for item in audio_items}
        if h.path=="/api/editor":
            held=[]
            edits=list_edits(root,held)
            animations=[]
            for file in (Path(root)/"edits"/"neural").glob("*/job.json"):
                try:
                    job=read_json(file);selection=job["selection"]
                    if selection["source"] not in allowed:continue
                    animations.append({"id":job["id"],"edit":selection["edit"],"revision":selection["revision"],"state":job["state"],"created":job["created"]})
                except (OSError,ValueError,KeyError):continue
            return h.send(200,{"assets":items,"audioAssets":audio_items,"places":places(root),"edits":edits,"held_for_casting":len(held),"neuralAvailable":neural_module().online(),"animations":animations})
        if h.path.split("?",1)[0]=="/api/editor/sound":
            if h.headers.get("X-Studio-Editor")!="1":
                raise ValueError("Invalid editor request")
            from urllib.parse import parse_qs
            ask=parse_qs(h.path.partition("?")[2])
            source,known=add_sound(root,(ask.get("kind") or [""])[0],(ask.get("name") or [""])[0],h.whole(SOUND_LIMIT))
            return h.send(200,{"source":source,"known":known,"audioAssets":audio_catalog(root)})
        if h.headers.get("X-Studio-Editor")!="1" or h.headers.get_content_type()!="application/json":
            raise ValueError("Invalid editor request")
        size=int(h.headers.get("Content-Length","0"))
        if not 0<size<=100000:
            raise ValueError("Invalid request size")
        data=json.loads(h.body(100000))
        if h.path.startswith("/api/editor/neural/"):
            return h.send(200,neural_action(api,root,h.path.rsplit("/",1)[-1],data,items))
        if h.path=="/api/editor/save":
            allowed = project_sources(root, data["plan"], items)
            return h.send(*save_plan(root,data,allowed,audio_allowed))
        if h.path=="/api/editor/import":
            return h.send(*import_legacy(root,data,items,audio_allowed))
        if h.path=="/api/editor/export":
            if type(data) is not dict or set(data)!={"id","revision"}:
                raise ValueError("Invalid export")
            jobs=api.studio_jobs()
            if jobs is None:
                return h.send(503,{"error":"Studio export queue unavailable"})
            record=read_json(edit_dir(root,data["id"])/"plan.json")
            allowed=project_sources(root,record["plan"],items)
            export=prepare_export(root,data["id"],data["revision"],allowed,audio_allowed)
            result=jobs.submit("editor_export",{"edit":data["id"],"export":export},{},who="page")
            return h.send(200,result)
        return h.send(404,{"error":"Unknown editor action"})
    except (OSError,ValueError,KeyError,TypeError,RecursionError,subprocess.SubprocessError) as exc:
        return h.send(400,{"error":str(exc)[:200] if isinstance(exc,ValueError) else "Edit or source unavailable"})


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("command",choices=["render"])
    parser.add_argument("edit")
    parser.add_argument("export")
    args=parser.parse_args()
    print(render(ROOT,args.edit,args.export))
