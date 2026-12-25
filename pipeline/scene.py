"""scene.json: a cartoon's shots and lines with permanent IDs, and what stage.py needs to draw each shot.

    animate\\PROJECT\\scene.json   {"version": 1, "shots": [{"id": "s_...", "image": "shot1.png", "who": ["performer"], "where": "bg",
                                  "bg": "porch", "framing": "full", "lines": [{"id": "l_...", "who": "performer", "text": "Hi!", "pose": "tada"}]}]}

script.txt is still written and still decides line numbers, so an older Studio can open the same cartoon. scene.json adds
what script.txt can't hold: an ID that stays with a shot or line when it is moved or reworded, and the drawn pose for a line.
If the two disagree (the script was edited as text), sync() makes scene.json follow the script.

Standard library only: the studio page (selftape\\app.py) reads this too.
"""
import hashlib, json, os, re, struct, zlib

VERSION, ID = 1, re.compile(r"^[sl]_[0-9a-f]{10}$")
W, H = 1080, 1920
PROFILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "character_profile.json")
LEAD, GAP, TAIL, QUIET = .5, .35, .8, 3.0        # seconds before, between and after lines; length of a shot with none


def path(pdir):
    return os.path.join(pdir, "scene.json")


def read(pdir):
    """The saved scene, or None if there isn't one (or it can't be read: sync() then rebuilds it from the script)."""
    try:
        with open(path(pdir), encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return None
    ok = isinstance(doc, dict) and doc.get("version") == VERSION and isinstance(doc.get("shots"), list) and all(
        isinstance(s, dict) and isinstance(s.get("lines"), list) and all(isinstance(l, dict) for l in s["lines"]) for s in doc["shots"])
    return doc if ok else None


def write(pdir, doc):
    text = json.dumps(doc, indent=1, ensure_ascii=False)
    try:
        with open(path(pdir), encoding="utf-8") as fh:
            if fh.read() == text:
                return
    except (OSError, ValueError):
        pass
    tmp = path(pdir) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path(pdir))


def _new(prefix, used, *what):
    """An ID made from what it names, so a cartoon saved before scene.json gets the same IDs every time it is read."""
    n = 0
    while True:
        i = prefix + hashlib.sha256("\0".join([*map(str, what), str(n)]).encode()).hexdigest()[:10]
        if i not in used:
            used.add(i)
            return i
        n += 1


def assign(shots, old=None):
    """Give every shot and line an ID. One sent by the page is kept if this cartoon already had it and it isn't used
    twice (a copied shot); otherwise it is matched to the old scene by picture and words; otherwise it is new."""
    old_shots = (old or {}).get("shots", [])
    had = {s.get("id") for s in old_shots} | {l.get("id") for s in old_shots for l in s["lines"]}
    keep = lambda v, taken: isinstance(v, str) and ID.match(v) and v in had and v not in taken
    # IDs the page did send are settled first, so a guess never takes one away from its owner
    used = set()
    for s in shots:
        for x in (s, *s["lines"]):
            if keep(x.get("id"), used):
                used.add(x["id"])
            else:
                x["id"] = None
    never = set(used) | had                      # a brand new ID is never one that meant something else
    for s in shots:
        if not s["id"]:
            s["id"] = next((o["id"] for o in old_shots if o["image"] == s["image"] and keep(o.get("id"), used)), None) \
                or _new("s_", never, s["image"])
            used.add(s["id"])
        was = [l for o in old_shots if o.get("id") == s["id"] for l in o["lines"]]
        for l in s["lines"]:
            if not l["id"]:
                l["id"] = next((o["id"] for o in was if (o["who"], o["text"]) == (l["who"], l["text"]) and keep(o.get("id"), used)), None) \
                    or _new("l_", never, s["id"], l["who"], l["text"])
                used.add(l["id"])
    return {"version": VERSION, "shots": shots}


def sync(old, shots, board):
    """The scene for these parsed script shots, keeping IDs and poses from the old scene wherever they still fit."""
    old_shots, out, taken = (old or {}).get("shots", []), [], set()
    for sh in shots:
        b = board.get(sh["image"], {})
        lines = [{"who": l["who"].lower(), "text": l["text"]} for l in sh["lines"]]
        o = next((s for s in old_shots if s["image"] == sh["image"] and s.get("id") not in taken), None)
        s = {"id": o and o.get("id"), "image": sh["image"], "who": [c.lower() for c in sh["cast"]],
             "where": b.get("where") or ("draw" if sh["draw"] else ""), "bg": b.get("bg", ""), "framing": b.get("shot", "full"), "lines": lines}
        if o:
            taken.add(o.get("id"))
            left, was = list(o["lines"]), {}
            for n, l in enumerate(lines):                    # the same words first
                hit = next((x for x in left if (x["who"], x["text"]) == (l["who"], l["text"])), None)
                if hit:
                    was[n] = hit
                    left.remove(hit)
            if len(lines) == len(o["lines"]):                # then a reworded line in the same place
                for n, l in enumerate(lines):
                    if n not in was and o["lines"][n] in left and o["lines"][n]["who"] == l["who"]:
                        was[n] = o["lines"][n]
            for n, x in was.items():
                lines[n]["id"] = x.get("id")
                for k in ("pose", "moves", "feel"):
                    if x.get(k):
                        lines[n][k] = x[k]
        out.append(s)
    return assign(out, old)


def matches(doc, shots):
    return bool(doc) and [(s["image"], [(l["who"], l["text"]) for l in s["lines"]]) for s in doc["shots"]] == \
        [(s["image"], [(l["who"].lower(), l["text"]) for l in s["lines"]]) for s in shots]


# ---------------------------------------------------------------- what stage.py draws

def drawn(pipe, waiting=False):
    """New characters (newchar.py), each in cast\\drawn\\KEY: {key: (rig.json, character.json)}. Only those someone looked at and
    kept, unless waiting. A new character never takes a family member's place."""
    top, out = os.path.join(pipe, "cast", "drawn"), {}
    for k in sorted(os.listdir(top)) if os.path.isdir(top) else []:
        if not re.match(r"^[a-z][a-z0-9_]{0,30}$", k) or os.path.isdir(os.path.join(pipe, "cast", "family", k)):
            continue
        try:
            with open(os.path.join(top, k, "rig.json"), encoding="utf-8") as fh:
                rig = json.load(fh)
            with open(os.path.join(top, k, "character.json"), encoding="utf-8") as fh:
                note = json.load(fh)
            if {"talk", "body"} <= set(rig) and (waiting or note.get("kept")):
                out[k] = (rig, note)
        except (OSError, ValueError, TypeError):
            continue
    return out


def art(pipe, k, pose=None):
    """The file of a character's drawing: the family's, or a new character's own."""
    new = os.path.join(pipe, "cast", "drawn", k)
    if os.path.isdir(os.path.join(pipe, "cast", "family", k)) or not os.path.isfile(os.path.join(new, "rig.json")):
        fam = os.path.join(pipe, "cast", "family")
        return os.path.join(fam, "poses", f"{k}_{pose}.png") if pose else os.path.join(fam, k, "cutout.png")
    return os.path.join(new, "poses", f"{k}_{pose}.png") if pose else os.path.join(new, "cutout.png")


def cast(pipe):
    """The characters stage.py can draw: {key: {"poses": [...], "w", "h", "tall"}}. Empty where the art isn't installed."""
    fam, out = os.path.join(pipe, "cast", "family"), {}
    try:
        got = []
        for n in ("talk_rig.json", "body_rig.json", "cast.json"):
            with open(os.path.join(fam, n), encoding="utf-8") as fh:
                got.append(json.load(fh))
        faces, bodies, people = got[0], got[1], got[2]["characters"]
    except (OSError, ValueError, KeyError):
        return {}
    for k, (rig, note) in drawn(pipe).items():
        faces[k], bodies[k], people[k] = rig["talk"], rig["body"], note
    for k, b in bodies.items():
        if k.startswith("_") or k not in faces or k not in people or not os.path.isfile(art(pipe, k)):
            continue
        poses = [p for p in b.get("poses", [])]
        if not all(os.path.isfile(art(pipe, k, p)) for p in poses):
            continue
        with open(art(pipe, k), "rb") as fh:
            w, h = struct.unpack(">II", fh.read(24)[16:24])
        out[k] = {"poses": poses, "holding": [p for p in b.get("holding", []) if p in poses], "w": w, "h": h, "tall": float(people[k].get("height", .9))}
    return out


def files(pipe, who):
    """Every file that changes how these characters look, for deciding whether a finished shot is still right."""
    fam = os.path.join(pipe, "cast", "family")
    out = [os.path.join(fam, f) for f in ("talk_rig.json", "body_rig.json")] + [os.path.join(pipe, f) for f in ("stage.py", "stage_sets.py", "talk.py", "feelings.py")]
    for k in who:
        own = os.path.join(pipe, "cast", "drawn", k, "rig.json")
        out += [art(pipe, k)] + [art(pipe, k, p) for p in cast(pipe).get(k, {}).get("poses", [])] + ([own] if os.path.isfile(own) else [])
    return out


def pairs():
    """Which gestures suit each feeling, best first."""
    try:
        with open(PROFILE, encoding="utf-8") as fh:
            return json.load(fh)["feelings"]
    except (OSError, ValueError, KeyError):
        return {}


SMALL = set("a an and are as at be been but by can could did do for from get got had has have he her him his i if in is it its just me my "
            "of on or our she should so some than that the their them then there they this to was we were what when will with would you your".split())


# The order is also the order of the faces in cast/family/faces (faces.py) and of the menu on the page.
FEELS = ("neutral", "happy", "excited", "worried", "scared", "hysterical", "sad", "crying", "angry", "annoyed", "surprised", "embarrassed", "thoughtful")


def feels(text, feel):
    """A line's feelings with anything that can't be drawn left out: [[word number from 0, feeling, strength 1 to 3], ...]."""
    count, out = max(1, len(spoken(text))), {}
    for f in feel if isinstance(feel, list) else ():
        if isinstance(f, (list, tuple)) and len(f) == 3 and type(f[0]) is int and 0 <= f[0] < count and f[1] in FEELS and type(f[2]) is int and 1 <= f[2] <= 3:
            out[f[0]] = [f[0], f[1], f[2]]
    return [out[k] for k in sorted(out)]


def spoken(text):
    """The words of a line, as stage.py counts them."""
    return [m for m in re.finditer(r"\S+", text) if re.search(r"\w", m.group())]


def beat(text, a=0, b=None, n=0):
    """The word a gesture lands on, between word a and word b. People move on a word that matters, somewhere inside a sentence, so: not
    the first three words of a sentence if there is a choice, a word with some weight, and a different spot from one time (n) to the next.
    The same line always gives the same answer."""
    words = spoken(text)
    b = min(len(words), a + 9 if b is None else b)                # a gesture that comes much later has lost its feeling
    if b - a < 2:
        return min(a, max(0, len(words) - 1))
    first = {0} | {k + 1 for k, w in enumerate(words) if re.search(r"[.!?][\"')\u2019\u201d]*$", w.group())}
    span = next((s for skip in (3, 2, 1) if (s := [k for k in range(a + 1, b) if not first & set(range(k - skip + 1, k + 1))])), [b - 1])
    span = [k for k in span if re.sub(r"[^a-z]", "", words[k].group().lower()) not in SMALL] or span
    span = [k for k in span if k < len(words) - 1] or span        # nor the very last word
    want = a + (b - a) * (.62, .35, .8, .5)[(zlib.crc32(text.encode("utf-8")) + n) % 4]
    return min(span, key=lambda k: (abs(k - want), k))


def pick(can, before, salt=""):
    """The gesture for a feeling, from those that suit it (best first), or None: the face alone. One used lately counts for less, and
    that wears off with each line. before: what this person did in the shot so far, oldest first. salt: a shot's ID, so that
    two shots with the same feelings don't open alike."""
    def score(n, g):
        ago = next((k for k, x in enumerate(reversed(before)) if x == g), None)
        luck = zlib.crc32(f"{salt}/{g}".encode("utf-8")) % 100 / 100 if salt else 0
        return (1 - .14 * n) * (1 - .25 * luck) * (1 if ago is None else 1 - .85 * .6 ** ago)
    best = max(((score(n, g), -n, g) for n, g in enumerate(can)), default=(0, 0, None))
    return best[2] if best[0] > .3 else None


def moves(line, poses, before=None, salt=""):
    """The line's gestures as [[word number from 0, drawing], ...]: "moves" if it has them, none if it has a "pose". With neither,
    each clear feeling (strength 2 or 3) brings a gesture from character_profile.json that this character has: see pick().
    It lands inside a sentence (beat()), after the face, which leads. A gesture that suits the next feeling too is kept
    if it has only just arrived. before: what they did in earlier lines; this line is added to it."""
    before = [] if before is None else before
    if "moves" in line or line.get("pose"):
        out = [m for m in line.get("moves") or [] if isinstance(m, list) and len(m) == 2 and type(m[0]) is int and m[0] >= 0 and m[1] in poses]
        before += [g for _, g in out] or [line.get("pose") or None]
        return out
    out, was, text = [], None, str(line.get("text") or "")
    count = len(spoken(text))
    felt = [f for f in line.get("feel") or [] if isinstance(f, list) and len(f) == 3 and type(f[0]) is int and 0 <= f[0] < max(1, count)]
    for i, f in enumerate(felt):
        if f[2] in (2, 3):
            can = [g for g in pairs().get(f[1], []) if g in poses]
            end = next((x[0] for x in felt[i + 1:] if x[1] != f[1]), count)
            if end < count and end - f[0] < 4:
                continue                                 # a feeling that passes in a few words shows on the face only
            if can and f[1] != was and not (out and out[-1][1] in can and f[0] - out[-1][0] < 5):
                g = pick(can, before, salt)
                before.append(g)
                if g:
                    out.append([beat(text, f[0], min(end, f[0] + 9), len(before) - 1), g])
            was = f[1]
    if not out:
        before.append(None)
    return out


def with_pose(text, pose, feel=(), more=()):
    """stage.py's text: the pose lands on a word inside the line (beat()): a change at the start of every line looks mechanical.
    feel: [[word number from 0, feeling, strength 1 to 3], ...], the way the face changes along the line (feelings.py)."""
    text = text.replace("[", "(").replace("]", ")")
    words = spoken(text)
    marks = [(beat(text), pose)] if pose else []
    marks += [(k, p) for k, p in more if k < max(1, len(words))]
    for f in feel if isinstance(feel, list) else ():
        if isinstance(f, list) and len(f) == 3 and type(f[0]) is int and 0 <= f[0] < max(1, len(words)) and re.match(r"^[a-z]+$", str(f[1])) and f[2] in (1, 2, 3):
            marks.append((f[0], f"{f[1]} {f[2]}"))
    for k, name in sorted(marks, reverse=True):
        at = words[k].start() if words else 0
        text = f"{text[:at]}[{name}] {text[at:]}"
    return text


def closer(who, framing):
    return framing == "bust" and len(who) < 3            # three or more only fit at full length


def layout(who, people, framing, reach=None):
    """Where everyone stands: one floor, true heights, left to right. [(x, foot, size)]
    reach: how far each one's drawings go left and right of their middle, in art pixels, so an open arm stays in the picture."""
    unit = [people[k]["tall"] / people[k]["h"] for k in who]
    half = [people[k]["w"] / 2 for k in who]
    close = closer(who, framing)
    if close:                                            # waist up alone, knees up for two; arms may leave the picture
        sides, room, most, lap = [(h, h) for h in half], (W, 1220)[len(who) - 1], (2300, 1450)[len(who) - 1], (9999, 170)[len(who) - 1]
    else:
        sides, room, most, lap = [(reach or {}).get(k, (h, h)) for k, h in zip(who, half)], W - 90, (1380, 1240, 1240, 1240)[len(who) - 1], 0
    wide = [(l * u, r * u) for (l, r), u in zip(sides, unit)]
    total = sum(l + r for l, r in wide)
    tall = min(most, (room + lap) / total)
    foot = (235 + tall * people[who[0]]["tall"] if len(who) == 1 else 2040) if close else 1745
    gap = max(0, room - tall * total) / (len(who) + 1)
    squeeze = max(0, tall * total - room) / max(1, len(who) - 1) if len(who) > 1 else 0
    x, out = (W - (room if len(who) > 1 or not close else max(room, tall * total))) / 2 + gap, []
    for (l, r), u in zip(wide, unit):
        out.append((round(x + tall * l, 1), round(foot, 1), round(tall * u, 4)))
        x += tall * (l + r) + gap - squeeze
    return out


def by_hand(line):
    """The gestures someone chose for a line."""
    return {line["pose"]} if line.get("pose") else {m[1] for m in line.get("moves") or [] if isinstance(m, list) and len(m) == 2}


def gestures(shot, people):
    """moves() for each line of a shot, picked with the lines before in mind. Whoever holds something in some drawings (a mug, a
    clipboard: "holding" in body_rig.json) has either full or free hands for the whole shot, or it would vanish and come back."""
    out, before, allowed = [], {}, {}
    for l in shot["lines"]:
        k = l["who"]
        if k not in people:
            out.append([])
            continue
        if k not in allowed:
            poses, full = people[k]["poses"], set(people[k].get("holding", []))
            chosen = {g for x in shot["lines"] if x["who"] == k for g in by_hand(x)} & set(poses)
            allowed[k] = [p for p in poses if p in full] if chosen and chosen <= full else [p for p in poses if p not in full] if "ready" in poses else poses
        out.append(moves(l, people[k]["poses"] if by_hand(l) else allowed[k], before.setdefault(k, []), str(shot.get("id") or "")))
    return out


def resting(shot, k, people, did=None):
    """How someone stands between gestures: "ready", with empty hands, in a shot where a gesture needs them free, if there is a drawing for it."""
    poses = people[k]["poses"]
    if "idle" in poses:
        return "idle"
    did = gestures(shot, people) if did is None else did
    used = {g for l, m in zip(shot["lines"], did) if l["who"] == k for g in by_hand(l) | {p for _, p in m}} & set(poses)
    if "hold" in poses and used and used <= set(people[k].get("holding", [])):       # newchar.py: "rest" has empty hands, so what they hold is there from the start
        return "hold"
    return "ready" if "ready" in poses and used - set(people[k].get("holding", [])) else "rest"


def drawings(shot, people):
    """The drawings each character uses in this shot: {key: [pose, ...]}."""
    did = gestures(shot, people)
    return {k: sorted({resting(shot, k, people, did)} | {l["pose"] for l in shot["lines"] if l["who"] == k and l.get("pose") in people[k]["poses"]}
                      | {p for l, m in zip(shot["lines"], did) if l["who"] == k for _, p in m})
            for k in shot["who"]}


def with_places(doc, project, pipe):
    """The scene with each described place turned into the background its picture was made with (library.py keeps that room),
    so a shot can be drawn whether its place was picked or described. Only while the picture still fits the description."""
    def load(*p):
        try:
            with open(os.path.join(project, *p), encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}
    board, shots = load("make.json").get("board", {}), []
    for s in doc["shots"]:
        if s["where"] == "draw":
            made, words = load("art", os.path.splitext(s["image"])[0] + ".made.json"), (board.get(s["image"]) or {}).get("draw")
            s = s | {"bg": made.get("place", "") if words and made.get("draw") == words else ""}
        shots.append(s)
    return doc | {"shots": shots}


def called(pipe, key):
    """A character's own name, for a sentence."""
    try:
        with open(os.path.join(pipe, "cast", "mine", key, "character.json"), encoding="utf-8") as fh:
            name = json.load(fh).get("name")
    except (OSError, ValueError, AttributeError):
        name = ""
    return name or key.replace("_", " ").title()


def problems(shot, wavs, people, pipe):
    """Why this shot can't be drawn yet, in words for the page. Empty: it can."""
    out = []
    if not shot["who"]:
        out.append("choose who's in it")
    for k in shot["who"]:
        if k not in people:
            out.append(f"{called(pipe, k)} is a picture only and hasn't learned to act yet")
    off = sorted({l["who"] for l in shot["lines"]} - set(shot["who"]))
    if off:
        out.append(" and ".join(called(pipe, k) for k in off) + " must be in the shot to speak")
    if shot["where"] == "draw" and not shot["bg"]:
        out.append("make its picture first")
    elif shot["where"] not in ("bg", "draw") or not shot["bg"]:
        out.append("pick a saved place under Where")
    elif not re.match(r"^[a-z][a-z0-9_]{0,30}$", shot["bg"]) or not os.path.isfile(os.path.join(pipe, "cast", "backgrounds", shot["bg"] + ".png")):
        out.append("its place isn't in the Library any more")
    silent = sum(not os.path.isfile(w) for w in wavs)
    if silent:
        out.append(f"{silent} line{'s have' if silent > 1 else ' has'} no voice yet (“Make the voices” makes them)")
    return out


def compile_shot(shot, wavs, people, seconds, reach=None):
    """stage.py's scene for one shot. wavs: the audio file of each line; seconds: about how long the shot runs."""
    actors, did = [], gestures(shot, people)
    for k, (x, foot, size) in zip(shot["who"], layout(shot["who"], people, shot["framing"], reach)):
        actors.append({"name": k, "x": x, "foot": foot, "size": size, "start": resting(shot, k, people, did)})
    push = .08 if len(actors) == 1 else .04
    return {"set": shot["bg"] + ".png", "lead": LEAD if wavs else 1.0, "tail": TAIL if wavs else QUIET - 1.0, "motion": "solid", "actors": actors,
            "lines": [{"who": l["who"], "wav": w, "text": with_pose(l["text"], l.get("pose") if l.get("pose") in people[l["who"]]["poses"] else "", l.get("feel"), m), "gap": GAP}
                      for l, w, m in zip(shot["lines"], wavs, did)],
            "camera": [[0, 0, 0, 0], [round(max(1.0, seconds), 2), push, 0, -10]]}
