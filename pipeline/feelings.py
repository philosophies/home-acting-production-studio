"""How a face shows a feeling, for stage.py. Everything is relative to the character's own face, so one table fits everyone.

Lengths are in eye heights (half the height of the character's eye). "strength" 1 to 3 scales the whole face.
    brow_in, brow_out   the end of the eyebrow by the nose, and the outer end; up is positive
    squeeze             eyebrows towards each other
    lid, slant, low     top lid down (1 is shut); lid slope (+ is cross, - is sad); bottom lid up
    wide, pupil         eye size and pupil size, 0 is as drawn
    gx, gy, dart        where the eyes look, and how much they jump about
    curve               mouth: 1 is the drawn smile, 0 flat, -1 a frown
    width, open         mouth width and how far it opens on words, 0 is as drawn
    rest                the mouth between words, if not closed: half-width, up, down, top teeth, bottom teeth, tongue, roundness
    wobble, tears, sweat, blush     0 to 1
    tilt, drop, shake   the head: degrees, art pixels down, trembling
"""
import numpy as np

KEYS = ('brow_in', 'brow_out', 'squeeze', 'lid', 'slant', 'low', 'wide', 'pupil', 'gx', 'gy', 'dart', 'curve', 'width', 'open',
        'wobble', 'tears', 'sweat', 'blush', 'tilt', 'drop', 'shake')
SHUT = (43, 0, 0, 0, 0, 0, 0)                    # the closed mouth, as talk.py has it
FEELINGS = {
    'neutral': {},
    'happy': dict(brow_in=.16, brow_out=.22, low=.36, curve=1.9, width=.08),
    'excited': dict(brow_in=.36, brow_out=.4, wide=.08, pupil=.12, curve=1.8, width=.1, open=.25, rest=(40, 3, 17, 5, 0, 5, 0)),
    'worried': dict(brow_in=.36, brow_out=-.14, squeeze=.06, lid=.05, slant=-.16, curve=-.5, width=-.2, tilt=1),
    'scared': dict(brow_in=.46, brow_out=.2, wide=.13, pupil=-.36, dart=.5, curve=-.8, width=-.08, open=.15, rest=(35, 4, 7, 5, 4, 0, 0), sweat=1, shake=.45, drop=3),
    'hysterical': dict(brow_in=.62, brow_out=.02, squeeze=.05, wide=.16, pupil=-.46, dart=1, curve=-1, width=.1, open=.4, rest=(41, 6, 14, 6, 5, 0, 0), wobble=.7, tears=1, sweat=1, blush=.5, shake=1),
    'sad': dict(brow_in=.36, brow_out=-.22, lid=.26, slant=-.3, gy=.14, curve=-1, width=-.25, open=-.15, tilt=2, drop=7),
    'crying': dict(brow_in=.5, brow_out=-.2, squeeze=.05, lid=.2, slant=-.36, low=.3, curve=-1.2, width=-.05, rest=(36, 3, 9, 4, 0, 2, 0), wobble=1, tears=1, blush=.7, tilt=1.5, drop=6, shake=.4),
    'angry': dict(brow_in=-.46, brow_out=.32, squeeze=.24, lid=.2, slant=.46, low=.14, pupil=-.1, curve=-.8, open=.25, tilt=-1, drop=3),
    'annoyed': dict(brow_in=-.16, brow_out=.04, squeeze=.06, lid=.36, slant=.08, low=.08, curve=-.4, width=-.12, tilt=2),
    'surprised': dict(brow_in=.5, brow_out=.5, wide=.13, pupil=-.2, curve=.1, open=.2, rest=(17, 6, 13, 0, 0, 2, 1)),
    'embarrassed': dict(brow_in=.3, brow_out=-.04, lid=.2, slant=-.1, gx=.16, gy=.2, curve=.3, width=-.3, wobble=.35, blush=1, tilt=3, drop=5),
    'thoughtful': dict(brow_in=.05, brow_out=.3, lid=.14, gx=-.22, gy=-.24, curve=.2, width=-.25, tilt=-3),
}
SHORT = {'surprised': 1.1}                       # a start, not a mood: after this many seconds it settles to its mildest
STRENGTH = {1: .5, 2: .78, 3: 1.}


def mark(name):
    """'worried', 'worried 3' -> (feeling, strength), or None when it is not a feeling."""
    part = name.split()
    if not part or part[0] not in FEELINGS or len(part) > 2 or (len(part) == 2 and part[1] not in ('1', '2', '3')): return None
    return part[0], int(part[1]) if len(part) == 2 else 2


def values(name, strength):
    k, f = STRENGTH[strength], FEELINGS[name]
    if name in SHORT and strength == 1: f = {n: v for n, v in f.items() if n != 'rest'}      # the mouth closes again
    base = {'curve': 1.}
    return np.array([base.get(n, 0.) + (f.get(n, base.get(n, 0.)) - base.get(n, 0.)) * k for n in KEYS] + [a + (b - a) * k for a, b in zip(SHUT, f.get('rest', SHUT))])


def over_time(moves, N, fps, change=.4):
    """One row per frame. The first feeling is already there at the start; each lasts until the next, easing over."""
    marks = [(t, *mark(n)) for t, n in sorted(moves) if mark(n)]
    if not marks: return None
    for (t, name, s), after in zip(marks[:], [x[0] for x in marks[1:]] + [N / fps]):
        if name in SHORT and s > 1 and max(0, t) + SHORT[name] < after: marks.append((max(0, t) + SHORT[name], name, 1))
    marks.sort(key=lambda x: x[0])
    now = values(*marks[0][1:]); out = np.tile(now, (N, 1))
    for t, name, s in marks[1:]:
        a = max(0, int((t - .1) * fps)); u = np.clip((np.arange(a, N) / fps - (t - .1)) / change, 0, 1)[:, None]; u = u * u * (3 - 2 * u)
        if len(u): out[a:] = out[a:] * (1 - u) + values(name, s) * u
    return out
