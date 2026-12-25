"""Do drawn bodies keep their shape, and do they hold still? Reads the renderer's own warp, so nothing is guessed from pixels.

    <tts venv python> tests/motion_check.py [old]        needs the family art in pipeline/cast/family; about half a minute

shape: the most any part of a character is stretched or squeezed (turning and moving a solid piece counts as nothing).
still: how much of the time the head isn't travelling. "old" measures the earlier motion, which must fail.
"""
import json, sys, tempfile, wave
from pathlib import Path
import numpy as np, torch
R = Path(__file__).resolve().parents[1] / "pipeline"
sys.path.insert(0, str(R)); sys.dont_write_bytecode = True; torch.set_num_threads(4)
import stage as m, stage_sets
SHAPE, STILL, STEP = 5.0, 60, 8.0
old, grab, real = "old" in sys.argv, [], m.F.grid_sample


class Stop(Exception): pass
def stop(*a): raise Stop
stage_sets.load = stop


def measure(cast, poses):
    """Everyone says one 3.5 second line in turn, a word every 0.35 s, changing drawing on the third word."""
    got, spans, said, moves, t = {}, [], {}, {}, .5
    for k in cast:
        spans.append([k, t, t + 3.5]); said[k] = [{"word": "ta", "ph": "tˈa", "start": t + .35 * n, "end": t + .35 * n + .25} for n in range(10)]
        moves[k] = [[t + .7, poses[k]]]; t += 3.85
    tl = {"len": t + 1, "said": said, "moves": moves, "spans": spans}; N = int(tl["len"] * 30)
    scene = {"set": "x", "actors": [{"name": k, "x": 300 + 480 * n, "foot": 1745, "size": 1., "start": "rest"} for n, k in enumerate(cast)], "lines": []}
    if not old: scene["motion"] = "solid"

    class Cap(A):
        def __init__(s, *a): super().__init__(*a); got[a[0]["name"]] = s
        def hold(s, spans): super().hold(spans)
    m.Actor = Cap
    with tempfile.TemporaryDirectory() as d:
        with wave.open(d + "/scene.wav", "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000)
            w.writeframes((np.sin(np.arange(int(tl["len"] * 24000)) / 20) * 9000).astype("<i2").tobytes())
        class a: work = Path(d); cast = R / "cast/family"
        try: m.render(scene, tl, a)
        except Stop: pass
    for k, ac in got.items():
        Y, X = torch.meshgrid(torch.arange(0, ac.H, STEP), torch.arange(0, ac.W, STEP), indexing="ij"); D = []
        blank = ac.draw_face(0); ac.draw_face = lambda i: blank; ac.bodies = {n: (b[0].resize((8, 8)), b[1]) for n, b in ac.bodies.items()}
        m.F.grid_sample = lambda t, g, **o: (grab.append((g[0], t.shape)), torch.zeros(1, 4, *g.shape[1:3]))[1]
        for i in range(0, N, 2):
            grab.clear(); ac.frame(i, X, Y); g, s = grab[-1]
            D.append(torch.stack(((g[..., 0] + 1) / 2 * (s[-1] - 1) / m.S - m.PAD, (g[..., 1] + 1) / 2 * (s[-2] - 1) / m.S)))
        m.F.grid_sample = real; D = torch.stack(D)
        dx, dy = (D[:, :, :-1, 1:] - D[:, :, :-1, :-1]) / STEP, (D[:, :, 1:, :-1] - D[:, :, :-1, :-1]) / STEP
        J = torch.stack((dx, dy), -1).permute(0, 2, 3, 1, 4); bend = (torch.linalg.svdvals(J) - 1).abs().amax(-1); q = np.unravel_index(int(bend.argmax()), bend.shape)
        head = (D[:, 0, int(.12 * ac.H / STEP), X.shape[1] // 2]).numpy(); still = 100 * (np.abs(np.diff(head)) < .15).mean(); shape = 100 * float(bend.max())
        ok = shape <= SHAPE and still >= STILL; bad.append(not ok)
        print(f"{'PASS' if ok else 'FAIL'}  {k:8}{poses[k]:9} of {len(cast)}  shape {shape:4.1f}% (at {q[1] * STEP / ac.H:.2f} down, {q[2] * STEP / ac.W:.2f} across, {q[0] / 15:.1f} s)  still {still:3.0f}%  head travels {np.ptp(head):4.1f}", flush=True)


A, bad = m.Actor, []
for cast, poses in ((["performer", "dad"], {"performer": "tada", "dad": "shrug"}), (["sibling", "mom"], {"sibling": "quotes", "mom": "story"}), (["performer"], {"performer": "hips"}), (["dad", "mom", "performer"], {"dad": "explain", "mom": "heart", "performer": "me"})):
    measure(cast, poses)
print(f"{sum(bad)} FAILED" if any(bad) else "ALL PASS"); sys.exit(any(bad))
