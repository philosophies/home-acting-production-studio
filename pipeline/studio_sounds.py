"""A few sound effects for Studio Edit, made from sums on this computer: no recordings, no downloads, nothing to credit.

ensure(root) writes them once into edits/audio/effects. A sound somebody deletes stays deleted (.starter remembers them)."""
import json
import os
from pathlib import Path
import wave

import numpy as np

RATE = 48000
VERSION = 1


def seconds(n):
    return np.arange(int(n * RATE)) / RATE


def noise(n, seed):
    return np.random.default_rng(seed).standard_normal(int(n * RATE))


def band(x, low, high):
    """Only the frequencies between low and high, with soft edges."""
    f = np.fft.rfftfreq(len(x), 1 / RATE)
    keep = 1 / (1 + (low / np.maximum(f, 1e-3)) ** 6) / (1 + (f / high) ** 6)
    return np.fft.irfft(np.fft.rfft(x) * keep, len(x))


def loudest(x):
    return x / max(1e-9, np.abs(x).max())


def bell(freq, length, fall, parts=((1, 1), (2.76, .5), (5.4, .25), (8.9, .12))):
    t = seconds(length)
    return sum(a * np.sin(2 * np.pi * freq * k * t) * np.exp(-t * fall * (1 + .4 * k)) for k, a in parts)


def put(into, x, at, gain=1.0):
    n = int(at * RATE)
    into[n:n + len(x)] += gain * x[:max(0, len(into) - n)]


def thump(length=.5, top=140, low=45, fall=9):
    t = seconds(length)
    return np.sin(2 * np.pi * (low * t + (top - low) / 30 * (1 - np.exp(-30 * t)))) * np.exp(-t * fall)


def whoosh():
    t, x = seconds(.9), noise(.9, 1)
    bright, dark = band(x, 900, 5000), band(x, 150, 900)
    swell = np.exp(-((t - .42) / .17) ** 2)
    return loudest(dark) * swell + .8 * loudest(bright) * swell ** 2


def ding():
    return bell(1318.5, 1.8, 2.2)


def sparkle():
    out, pick = np.zeros(int(2 * RATE)), np.random.default_rng(3)
    for k, f in enumerate([1568, 1976, 2349, 2637, 3136, 3951, 4699, 5274, 6272]):
        put(out, bell(f, .9, 5, ((1, 1), (2, .3))), .07 * k + .02 * pick.random(), .6 + .4 * pick.random())
    return out


def pop():
    t = seconds(.12)
    return np.sin(2 * np.pi * (380 * t + 2600 * t ** 2)) * np.exp(-t * 38)


def boing():
    t = seconds(1.1)
    wobble = 190 + 70 * np.sin(2 * np.pi * 9 * t) * np.exp(-3 * t)
    phase = 2 * np.pi * np.cumsum(wobble) / RATE
    return (np.sin(phase) + .4 * np.sin(2 * phase) + .2 * np.sin(3 * phase)) * np.exp(-t * 3.4)


def shutter():
    out = np.zeros(int(.35 * RATE))
    for at, gain, low in ((0, 1, 1800), (.045, .5, 900), (.16, .8, 1400)):
        put(out, loudest(band(noise(.05, int(at * 1000) + 5), low, 9000)) * np.exp(-seconds(.05) * 110), at, gain)
    return out


def cymbal(length, fall, seed):
    return loudest(band(noise(length, seed), 3500, 15000)) * np.exp(-seconds(length) * fall)


def drum_roll():
    out, pick, at = np.zeros(int(3.6 * RATE)), np.random.default_rng(8), 0.0
    hit = loudest(band(noise(.11, 9), 180, 6000)) * np.exp(-seconds(.11) * 42) + .5 * thump(.11, 260, 170, 30)
    while at < 2.2:
        put(out, hit, at, (.25 + .5 * (at / 2.2) ** 2) * (.85 + .3 * pick.random()))
        at += .045
    put(out, thump(.7), 2.25, 1.0)
    put(out, cymbal(1.3, 3, 10), 2.25, .55)
    return out


def ba_dum_tss():
    out = np.zeros(int(2.1 * RATE))
    put(out, thump(.3, 260, 150, 14), 0, .9)
    put(out, thump(.35, 190, 100, 12), .2, 1)
    put(out, cymbal(1.5, 3.2, 11), .52, .6)
    return out


def dun_dun_dun():
    out = np.zeros(int(3.4 * RATE))
    for at, root, length in ((0, 116.5, .5), (.55, 110, .5), (1.1, 82.4, 2.2)):
        t = seconds(length)
        note = sum(np.sin(2 * np.pi * root * m * k * t) / k for m in (1, 1.189, 1.414, 2) for k in range(1, 7))
        put(out, loudest(note) * np.minimum(1, t / .015) * np.exp(-t * (1.4 if length > 1 else 2)) * np.minimum(1, (length - t) / .05), at)
        put(out, thump(.4, 120, 50), at, .5)
    return out


def heartbeat():
    out = np.zeros(int(3.2 * RATE))
    for k in range(4):
        put(out, thump(.25, 90, 48, 16), k * .8, 1)
        put(out, thump(.25, 80, 42, 18), k * .8 + .22, .7)
    return out


def thunder():
    t, x = seconds(4.5), noise(4.5, 14)
    rumble = loudest(band(x, 25, 160)) * (.6 + .4 * loudest(band(noise(4.5, 15), .3, 3)))
    crack = loudest(band(x, 400, 5000)) * np.exp(-t * 7)
    return (rumble * np.exp(-t * .9) + .7 * crack) * np.minimum(1, t / .01)


def applause():
    out, pick = np.zeros(int(4 * RATE)), np.random.default_rng(16)
    claps = [loudest(band(noise(.03, 100 + k), 700 + 90 * k, 4500)) * np.exp(-seconds(.03) * 170) for k in range(12)]
    for at in np.sort(pick.random(1500)) * 3.9:
        put(out, claps[pick.integers(12)], at, .2 + .8 * pick.random() ** 2)
    t = seconds(4)
    return out * np.minimum(1, t / .5) * np.minimum(1, (4 - t) / 1.5)


SOUNDS = {"Applause": applause, "Ba dum tss": ba_dum_tss, "Boing": boing, "Camera click": shutter, "Ding": ding, "Drum roll": drum_roll,
          "Dun dun dun": dun_dun_dun, "Heartbeat": heartbeat, "Magic sparkle": sparkle, "Pop": pop, "Thunder": thunder, "Whoosh": whoosh}


def write(path, x):
    x = np.array(x, float)
    x[:48] *= np.linspace(0, 1, 48)           # 1 ms in and 10 ms out, so nothing clicks
    x[-480:] *= np.linspace(1, 0, 480)
    x = loudest(x) * .7
    part = path.with_suffix(".making")
    with wave.open(str(part), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes((x * 32767).astype("<i2").tobytes())
    os.replace(part, path)


def ensure(root):
    folder = Path(root) / "edits" / "audio" / "effects"
    note = folder / ".starter"
    try:
        had = set(json.loads(note.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        had = set()
    new = [name for name in SOUNDS if name not in had]
    if not new:
        return []
    folder.mkdir(parents=True, exist_ok=True)
    for name in new:
        if not (folder / f"{name}.wav").exists():       # never over a file somebody put there
            write(folder / f"{name}.wav", SOUNDS[name]())
    note.write_text(json.dumps(sorted(had | set(new))), encoding="utf-8")
    return new


if __name__ == "__main__":
    print(ensure(Path(__file__).resolve().parent))
