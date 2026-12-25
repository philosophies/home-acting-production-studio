"""What can people do on each device, and can they do it from start to end and get what they expected?
    python tests/full/things.py [--phone] [--out FOLDER] [--only DEVICE,...]      DEVICE: laptop tablet phone galaxy
Every job in things.cjs on a laptop, a tablet and a phone (each in its own Studio, side by side), with --phone also on the real one, and then
from one device to the other. After that: every control on every page has to be used by a job, or be named by another test, or stand in
things_reviewed.txt with the reason why nobody checks it from start to end. A new button that is in none of these fails.
FOLDER gets things.md (the devices side by side), the records and a picture of everything that went wrong."""
import argparse
import concurrent.futures as cf
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
GROUPS = (("act",), ("cartoons",), ("library", "edit"), ("projects",))


def run(out, *what):
    r = subprocess.run([sys.executable, "-B", str(HERE / "box.py"), "--run", *what], cwd=HERE.parents[1], env={**os.environ, "VP_THINGS_OUT": str(out), "PYTHONIOENCODING": "utf-8"},
                       capture_output=True, text=True, encoding="utf8", errors="replace", timeout=1500)
    lines = re.findall(r"^(?:PASS|FAIL|NOTE).*$", r.stdout + r.stderr, re.M)      # a note is part of the answer
    print("\n".join(lines), flush=True)
    if r.returncode and not any(x.startswith("FAIL") for x in lines):
        print(f"FAIL {' '.join(what[1:])} stopped: " + (r.stdout + r.stderr)[-600:], flush=True)
        print("Everything it said:\n" + "\n".join("  " + x for x in (r.stdout + r.stderr).splitlines()), flush=True)      # the start says where it stopped
    return r.returncode


def plain(name):
    """A control without what changes from day to day: “a Two spoons You play BOB · 2 lines” is “two spoons you play bob lines”."""
    return name if name.startswith("#") else " ".join(re.sub(r"[^a-z]+", " ", name.split(" ", 1)[-1].lower()).split())


def coverage(out):
    every = json.loads((out / "controls.json").read_text("utf8"))
    tests = {p.name: p.read_text("utf8") for p in [*HERE.glob("*.cjs"), *HERE.glob("*.py"), *HERE.parent.glob("*.cjs"), *HERE.parent.glob("*.py")] if p.name not in ("things.py", "things_list.cjs", "bugs.py")}
    reviewed = [re.split(r"\s+\|\s+", x.strip(), maxsplit=1) for x in (HERE / "things_reviewed.txt").read_text("utf8").splitlines() if x.strip() and not x.startswith("#!")]
    note, hit, open_ = [], set(), {}
    for device, pages in every.items():
        used = {plain(u) for p in out.glob(f"{device}-*.json") for u in json.loads(p.read_text("utf8"))["used"]}
        count = dict(job=0, test=0, reviewed=0, nobody=0)
        for page, controls in pages.items():
            for name, text in controls.items():
                key, short = plain(name), text.strip()[:24].strip()
                if key in used or any(len(u) > 5 and not u.startswith("#") and (key.startswith(u[:22]) or u.startswith(key) and len(key) > 5) for u in used):
                    count["job"] += 1
                elif any((name in t if name.startswith("#") else len(short) > 3 and short in t) or name.startswith("#") and re.search(r"['\"`(]" + re.escape(name[1:]) + r"['\"`)]", t) for t in tests.values()):
                    count["test"] += 1
                elif why := next((r for r in reviewed if re.search(r[0], f"{page} {name}")), None):
                    count["reviewed"] += 1; hit.add(why[0])
                else:
                    count["nobody"] += 1; open_.setdefault(page, {}).setdefault(name, []).append(device)
        note.append(f"{device}: {sum(count.values())} controls; {count['job']} used by a job, {count['test']} named by another test, {count['reviewed']} reviewed, {count['nobody']} unchecked")
        print(("PASS " if not count["nobody"] else "     ") + note[-1], flush=True)
    for page, names in open_.items():
        print(f"FAIL nobody checks these on {page} (give them a job in things.cjs, or a reason in things_reviewed.txt): " + " · ".join(n + ("" if len(on) == len(every) else f" ({', '.join(on)})") for n, on in names.items()))
    for r in reviewed:
        if r[0] not in hit:
            print(f"     things_reviewed.txt: “{r[0]}” matches nothing any more")
    return bool(open_), note


def table(out, note):
    rows, order = {}, []
    for p in sorted(out.glob("*-*.json")):
        for r in json.loads(p.read_text("utf8"))["rows"]:
            rows.setdefault((r["group"], r["can"]), {})[r["device"]] = r
    for r in rows:
        order.append(r)
    names = [d for d in ("laptop", "tablet", "phone", "galaxy") if any(d in v for v in rows.values())]
    title = dict(laptop="Laptop", tablet="Tablet", phone="Phone", galaxy="Galaxy (the real one)", act="Act", cartoons="Cartoons", library="Library", edit="Studio Edit", projects="Home, Projects, Learn and Activity", handover="From one device to the other")
    text = ["# What people can do on each device", "", "She starts at the front page, presses only what she can see, and gets what was written down before she started.", ""]
    for g in ("act", "cartoons", "library", "edit", "projects", "handover"):
        mine = [r for r in order if r[0] == g]
        if not mine:
            continue
        text += [f"## {title[g]}", "", "| She can… | Expected | " + " | ".join(title[n] for n in names) + " |", "|---|---|" + "---|" * len(names)]
        for r in mine:
            want = "; ".join(f"{k}: {next(iter(v.values())) if isinstance(v, dict) else v}" for k, v in next(iter(rows[r].values()))["expect"].items()).replace("|", "/").replace("\n", " ")[:150]
            text.append(f"| {r[1]} | {want} | " + " | ".join("" if n not in rows[r] else f"yes ({rows[r][n]['seconds']} s)" if rows[r][n].get("pass") else "**no**: " + rows[r][n].get("why", "").replace("|", "/")[:160] for n in names) + " |")
        text.append("")
    (out / "things.md").write_text("\n".join(text + ["## Every control", ""] + ["- " + n for n in note]) + "\n", "utf8")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--phone", action="store_true"); p.add_argument("--out"); p.add_argument("--only", default="laptop,tablet,phone"); p.add_argument("--together", type=int, default=5)
    a = p.parse_args()
    out = Path(a.out or tempfile.mkdtemp(prefix="vp-things-")).resolve(); out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.json"):
        old.unlink()
    node = ["node", str(HERE / "things.cjs")]
    phone = a.phone or a.only == "galaxy"
    jobs = [[*node, d, *g] for d in a.only.split(",") if d != "galaxy" for g in GROUPS]
    if a.only == p.get_default("only"):
        jobs += [[*node, "laptop", "handover"], ["node", str(HERE / "things_list.cjs"), str(out / "controls.json")]]
    with cf.ThreadPoolExecutor(a.together) as ex:
        codes = list(ex.map(lambda j: run(out, *j), jobs))
    if phone:      # one phone: one after the other
        codes += [run(out, *node, "galaxy", *g) for g in GROUPS]
    bad, note = coverage(out) if a.only == p.get_default("only") else (0, [])
    table(out, note)
    print(f"The devices side by side: {out / 'things.md'}")
    sys.exit(bool(bad or any(codes)))
