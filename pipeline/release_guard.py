"""Worker-side checks. All paths are relative to the supplied pipeline root."""
import hashlib
import json, re
from pathlib import Path
import sqlite3
from contextlib import closing


def revision(directory):
    directory = Path(directory)
    meta = directory / "make.json"
    metadata = json.loads(meta.read_text("utf8")) if meta.exists() else {}
    payload = [directory.name, metadata, (directory / "script.txt").read_text("utf8")]
    scene = directory / "scene.json"                 # IDs and poses; older cartoons have none and keep their revision
    if scene.exists():
        payload.append(scene.read_text("utf8"))
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _digest(path):
    checksum = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def _scratch(rel):
    """Scratch folders the queue never copies or returns (work, _v*, _explore*)."""
    return any(p == "work" or p.startswith(("_v", "_explore")) or p == "__pycache__" for p in rel.split("/")[:-1])


def input_files(root, project):
    """Fingerprint of every cartoon file a job is given, keyed by its path under the pipeline root."""
    folder = Path(root) / "animate" / project
    files = {}
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder).as_posix()
        if path.is_file() and not _scratch(rel):
            files[f"animate/{project}/{rel}"] = _digest(path)
    return files


def check_inputs(root, job, outputs=(), published=False):
    """Withhold a result made from cartoon files that changed after the job was queued.

    Every file the job was given must still match. Before publication, no result may land where a file appeared
    meanwhile (a new drawing or recording would be overwritten). After publication the results themselves are
    skipped: they are meant to differ. Jobs queued before fingerprints existed carry none and are not checked here."""
    inputs = job.get("inputs")
    if inputs is None:
        return
    root = Path(root).resolve()
    outputs = set(outputs)
    changed = []
    for rel, digest in inputs.items():
        if published and rel in outputs:
            continue
        path = root / rel
        if not path.is_file() or _digest(path) != digest:
            changed.append(rel)
    if not published:
        changed += [rel for rel in outputs if rel not in inputs and not _scratch(rel) and (root / rel).exists()]
    if changed:
        names = ", ".join(rel.split("/", 2)[-1] for rel in sorted(changed)[:3])
        more = f" and {len(changed) - 3} more" if len(changed) > 3 else ""
        raise ValueError(f"Cartoon files changed while the job was waiting or running ({names}{more}). Submit again.")


def check(root, job):
    root = Path(root).resolve()
    kind = job.get("kind", "")
    if kind.startswith("animate_"):
        project = job["project"]
        if not job.get("source_revision") or revision(root / "animate" / project) != job["source_revision"]:
            raise ValueError("Storyboard changed or revision missing. Submit again.")
    tid = job.get("take") or job.get("clip")
    pid = job.get("production_id")
    # A playback copy stays with the take. It never enters a creative project.
    if (not tid or kind in ("casting_copy", "take_card", "take_preview")) and not pid:
        return
    db = root.parent / "data" / "productions.sqlite3"
    if not db.exists():
        if pid or (root.parent / "selftape" / "productions.py").is_file():
            raise ValueError("Project registry unavailable")
        return
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro", uri=True)) as con:
        if pid:
            row = con.execute("SELECT record FROM productions WHERE id=? AND archived=0", (pid,)).fetchone()
            rec = json.loads(row[0]) if row else {}
            if rec.get("workspace") == "casting" or not any(
                    l["kind"] == "make" and l["ref"] == job.get("project") for l in rec.get("links", [])):
                raise ValueError("Project no longer owns this storyboard")
        if tid:
            refs = {("take", tid.casefold())}
            for actor in (root / "actors").glob("*"):
                meta = actor / "analysis" / (tid + ".studio.json")
                if meta.is_file():
                    scene = json.loads(meta.read_text("utf8")).get("scene")
                    if scene:
                        refs.add(("scene", scene.casefold()))
            if any((k, v.casefold()) in refs for k, v in con.execute("SELECT kind,ref FROM casting_refs")):
                raise ValueError("Casting material is unavailable for creative jobs")


def check_edit(root, plan):
    for clip in plan["clips"]:
        parts = clip["source"].split("/")
        if any(part in ("", ".", "..") or chr(92) in part for part in parts):
            raise ValueError("Invalid creative source")
        if parts[0] == "edits" and len(parts)==4 and parts[1]=="neural" and re.fullmatch(r"[a-f0-9]{24}",parts[2]) and parts[3]=="result.mp4":
            file=Path(root).resolve()/"edits"/"neural"/parts[2]/"job.json"
            if file.resolve()!=file:raise ValueError("Invalid animation source")
            try: job=json.loads(file.read_text(encoding="utf-8"));source=job["selection"]["source"]
            except (OSError,ValueError,KeyError):raise ValueError("Animation receipt unavailable")
            if job.get("state") not in ("review","accepted") or source.startswith("edits/"):raise ValueError("Invalid animation origin")
            check_edit(root,{"clips":[{"source":source}]});continue
        if parts[0] == "animate":
            continue
        if parts[0] == "actors" and len(parts) == 4 and parts[2] == "takes":
            tid = Path(parts[-1]).stem
        elif parts[0] == "takes":
            tid = parts[1] if len(parts) > 2 else Path(parts[1]).stem
        else:
            raise ValueError("Unsupported creative source")
        check(root, {"take": tid})
