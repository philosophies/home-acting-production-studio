"""A first choice of face and gesture for every line of a script, for her to change.

quick()   at once, from what the script says: "(small smile)", "I don't know", punctuation.
helped()  the same, with the describe helper reading the whole conversation. What the writer wrote about a line still wins.

A choice is {"feel": [[0, feeling, strength 1 to 3]], "pose": gesture or ""}, as scene.json keeps them. "" is the natural pose:
not every line gets a gesture, or everybody waves all the time.
"""
import json
import re
import time
import urllib.request

NOTES = (       # what a direction says -> (feeling, strength). The first that fits.
    (r"hyster|losing it|panic", "hysterical", 3), (r"sobb|crying|\bcries|in tears|tearful|weep", "crying", 2),
    (r"terrif|horrif", "scared", 3), (r"scared|afraid|frighten|trembl|shak(?:y|ing)", "scared", 2),
    (r"\brage|furious|scream|yell|shout", "angry", 3), (r"angr|\bmad\b|slam|snap(?:s|ping)|through .*teeth|glar", "angry", 2),
    (r"embarrass|sheepish|blush|awkward|asham|guilt|caught", "embarrassed", 2),
    (r"excit|thrill|beam|can't wait|bouncing|eager", "excited", 2),
    (r"laugh|giggl|cheer|delight|joy|happ|grin|proud", "happy", 2), (r"smil|warm|gentl|\bkind(?:ly|ness)?\b|fond|tender|teas|playful|smirk|wink", "happy", 1),
    (r"annoy|irritat|roll(?:s|ing)? .*eyes|impatien|exasperat|sarcas|not stopping|wince|groan|scoff|dry(?:ly)?\b|flat(?:ly)?\b|deadpan", "annoyed", 1),
    (r"worr|nervous|anxious|hesita|uneas|unsure|stammer", "worried", 2),
    (r"surpris|shock|stunn|gasp|double take|\bstops\b|freez|startl|eyes wide", "surprised", 2),
    (r"\bsad|sigh|disappoint|hurt|heartbr|defeat|tired|exhaust|quiet", "sad", 1),
    (r"think|thought|ponder|consider|inspect|examin|study|curious|\bbeat\b|pause|looks (?:at|over)", "thoughtful", 1),
    (r"calm|even(?:ly)?\b|matter.of.fact|neutral|polite", "neutral", 2),
)
WORDS = (       # the same, from the line itself: only what is hard to mistake
    (r"\bhelp me\b|\bwe're (?:all )?(?:doomed|going to die)|\brun!", "scared", 2),
    (r"\b(?:i'm|i am|we're) (?:so |really )?sorry\b|\bmy bad\b|\boops\b", "embarrassed", 1),
    (r"\bi (?:hate|can't stand)\b|\bhow (?:dare|could) you\b|\bstop it\b|\bleave me alone\b", "angry", 2),
    (r"\bi (?:did|got|made) it\b|\bbest day\b|\bcan't wait\b|\byay\b|\bwoo+\b|\bamazing!|\bawesome!", "excited", 2),
    (r"\bthank you\b|\bi love\b|\bcongrat", "happy", 1), (r"\bi miss\b|\bit's over\b|\bgoodbye\b", "sad", 2),
    (r"\bwhat\?!|\bno way\b|\bwait, what\b|\bseriously\?|\breally\?!|\bwhat the\b", "surprised", 2),
    (r"\bi don't know\b|\bi wonder\b|\bmaybe\b|\bhmm+\b|\blet me think\b", "thoughtful", 1),
    (r"\bwhatever\b|\bugh\b|\bfor the last time\b|\bthat's the same thing\b|\bobviously\b", "annoyed", 1),
)
DOES = (        # what the direction says the body does
    (r"cross\w* .*arms", "crossed"), (r"hands? on .*hips", "hips"), (r"shrug", "shrug"), (r"thumbs? up", "thumb"),
    (r"scratch|rub\w* .*neck", "neck"), (r"fists?|clench", "fists"), (r"facepalm|head in .*hands|holds? .*head", "headhold"),
    (r"slump|shoulders (?:drop|sag)", "slump"), (r"begs?\b|plead", "plead"), (r"air quotes", "quotes"), (r"claps?|clasp", "clasp"),
)
SAYS = (        # and what the words go with
    (r"^(?:who, )?me\?", "me"), (r"\bta-?da\b|\bbehold\b|\bintroducing\b", "tada"),
    (r"\b(?:don't|didn't|do not) know\b|\bno idea\b|\bwho knows\b|\bwhatever\b", "shrug"),
    (r"\bplease\b|\bi'm begging\b|\bi beg\b", "plead"), (r"\bi (?:love|promise|swear)\b|\bthank you\b|\bfrom the bottom\b", "heart"),
    (r"\bsorry\b|\bmy bad\b|\boops\b", "neck"), (r"\bhmm+\b|\blet me think\b|\blet's see\b", "chin"),
    (r"\bdeal[.!]|\bgood job\b|\bnice work\b|\bsounds good\b", "thumb"), (r"[\u201c\"][^\u201d\"]{3,40}[\u201d\"]", "quotes"),
)
CALM = ("talk", "explain", "story")
BIG = {"cheer", "tada", "sparkle", "headhold", "fists"}          # too much for a feeling that only shows a little
CHUNK, AROUND = 24, 4           # lines the helper reads at once, and how many before them it is reminded of


def find(table, text):
    return next((row[1:] for row in table if re.search(row[0], text, re.I)), None)


def tidy(lines):
    if not isinstance(lines, list) or len(lines) > 2400 or not all(isinstance(l, dict) for l in lines):
        raise ValueError("Choose the script again.")
    return [{k: re.sub(r"\s+", " ", str(l.get(k) or "")).replace("\u2019", "'").strip()[:n] for k, n in (("who", 40), ("text", 400), ("note", 200), ("shot", 8))} for l in lines]


LOUD = re.compile(r"scream|yell|shout", re.I)
IDIOM = re.compile(r"\b(?:kind|sort) of\b|\bshak(?:es|ing|e) (?:\w+ )?(?:head|hands?)\b", re.I)          # "kind of annoyed" isn't kind, a shaken head isn't fear
NOT = re.compile(r"(?<!trying )\b(?:not|never|without|no longer|hardly|isn't|doesn't|don't)\s+(?!stopping)(?:(?:at all|very|really|even|so|too|a|any|being|getting|feeling)\s+)*[\w']+", re.I)


def felt(note):
    """((feeling, strength) or None, whether that is certain): what a direction says, without what it says they do not feel."""
    said = NOT.sub(" ", IDIOM.sub(" ", note))
    all_ = [(f, k) for pattern, f, k in NOTES if re.search(pattern, said, re.I)]
    if len(all_) > 1 and LOUD.search(said):            # screaming with joy: how loud it is, and then what it is
        quiet = with_joy(said)
        all_ = [(f, 3) for f, _ in quiet] or all_
    names = {f for f, _ in all_ if f != "neutral"}
    return (all_[0] if all_ else None), len(names) == 1 and not NOT.search(note)


def with_joy(said):
    said = LOUD.sub(" ", said)
    return [("excited" if f == "happy" else f, k) for pattern, f, k in NOTES if f != "neutral" and re.search(pattern, said, re.I)]


def written(l):
    """The feeling the script itself gives a line, or None."""
    got = felt(l["note"])[0] if l["note"] else None
    if got and got[0] != "neutral":
        k = got[1] - 1 if re.search(r"\b(?:small|slight|little|half|almost|trying not)\b", l["note"], re.I) else got[1] + 1 if re.search(r"\b(?:very|really|so|extremely)\b", l["note"], re.I) else got[1]
        return got[0], max(1, min(3, k))
    return got


def guess(l):
    got = written(l) or find(WORDS, l["text"])
    if got:
        return got
    if re.search(r"\b[A-Z]{4,}\b.*!|!!", l["text"]):
        return "excited", 2
    return "neutral", 2


def gestures(api, lines, feels):
    """A gesture for each line, from those that suit the feeling, different from the ones that person has just used."""
    S = api.scene_mod()
    people, pairs = (S.cast(api.PIPE), S.pairs()) if S else ({}, {})
    out, before, shot = [], {}, None
    for l, (feel, how) in zip(lines, feels):
        if l["shot"] != shot:
            shot, before = l["shot"], {}
        who, k = l["who"].lower(), len(re.findall(r"\w[\w']*", l["text"]))
        p, did = people.get(who), before.setdefault(who, [])
        if p:       # somebody with a mug or a clipboard in some drawings: the ones with free hands, so that it doesn't come and go
            can = [g for g in p["poses"] if g not in p["holding"]] if "ready" in p["poses"] else p["poses"]
        else:       # not cast yet, or somebody who isn't drawn with gestures
            can = [g for v in pairs.values() for g in v] + list(CALM) + ["shrug", "me", "tada", "thumb"]
        own = find(DOES, l["note"]) if l["note"] else None
        aloud = re.sub(r"[\u201c\"][^\u201d\"]*[\u201d\"]", " ", l["text"])         # words somebody only quotes aren't theirs
        own = own or find(SAYS[:-1], aloud) or find(SAYS[-1:], l["text"])
        g = own[0] if own and own[0] in can and own[0] not in did[-1:] else None
        if not g and k > 3 and S and not (feel == "neutral" and did[-1:] not in ([], [None])):       # calm: not on every line
            suits = pairs.get(feel) or (CALM if k > 13 else CALM[:2])
            g = S.pick([x for x in suits if x in can and (how > 1 or x not in BIG)], did, l["shot"] + who + l["text"][:20])
        did.append(g)
        out.append(g or "")
    return out


def choices(api, lines, feels):
    return [{"feel": [[0, f, k]], "pose": g} for (f, k), g in zip(feels, gestures(api, lines, feels))]


def quick(api, lines):
    lines = tidy(lines)
    return choices(api, lines, [guess(l) for l in lines])


ASK = ("You direct actors in a short cartoon. For every numbered line, choose the face the speaker makes while saying it, from the whole "
       "conversation: what they want, what was just said to them, and whether they are joking, hiding something or upset. "
       "Faces: neutral, happy, excited, worried, scared, hysterical, sad, crying, angry, annoyed, surprised, embarrassed, thoughtful. "
       "Then how strong: 1 a little, 2 clearly, 3 a lot. Most lines are 1 or 2. Use neutral only when nothing else fits. "
       "Reply with one row per line and nothing else: number face strength. For example: 7 annoyed 1")
ROW = re.compile(r"^\s*(\d+)\s+([a-z]+)\s+([123])\s*$", re.M)


def ask(api, lines, about):
    """{line number: (feeling, strength)} from the describe helper, for up to CHUNK lines at a time."""
    S, got = api.scene_mod(), {}
    faces = " | ".join(json.dumps(f) for f in S.FEELS)
    for a in range(0, len(lines), CHUNK):
        part = range(a, min(len(lines), a + CHUNK))
        say = lambda n: f"{n + 1}. {lines[n]['who']}{' (' + lines[n]['note'] + ')' if lines[n]['note'] else ''}: {lines[n]['text']}"
        text = (f"About the script: {about}\n\n" if about else "") + ("Just before:\n" + "\n".join(say(n) for n in range(max(0, a - AROUND), a)) + "\n\n" if a else "") \
            + "Lines:\n" + "\n".join(say(n) for n in part)
        rows = " ".join(f'"{n + 1} " face " " how "\\n"' for n in part)
        body = {"messages": [{"role": "system", "content": ASK}, {"role": "user", "content": text}], "temperature": 0, "max_tokens": 12 * len(part) + 20,
                "grammar": f'root ::= {rows}\nface ::= {faces}\nhow ::= "1" | "2" | "3"'}
        with api._llm_lock:             # one question at a time, and "Help me describe it" gets its turn in between
            api._llm["last"] = time.time()
            try:
                api.llm_start()
                req = urllib.request.Request(f"http://127.0.0.1:{api.LLM_PORT}/v1/chat/completions", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=180) as r:
                    said = json.load(r)["choices"][0]["message"]["content"]
            finally:
                api._llm["last"] = time.time()
        got |= {int(n) - 1: (f, int(k)) for n, f, k in ROW.findall(said) if int(n) - 1 in part and f in S.FEELS}
    return got


def helped(api, lines, about=""):
    """quick(), improved by the helper. Raises ValueError when it can't be asked: the page keeps what quick() chose."""
    lines = tidy(lines)
    try:
        got = ask(api, lines, re.sub(r"\s+", " ", str(about or ""))[:900])
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("The helper didn't answer.") from exc
    # a direction that says one feeling wins; one with two of them, or a "not", is the helper's to read
    return choices(api, lines, [(written(l) if felt(l["note"])[1] else None) or got.get(n) or guess(l) for n, l in enumerate(lines)])
