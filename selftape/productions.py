"""Optional shared production registry (Phase 6). Authorization is inherited from the studio handler.

One record per production, each with its own revision (compare-and-set), holding typed links to
existing scenes, takes, Make cartoons, saved edits and exports. Links are IDs, never paths. The
registry never creates, uploads, renders or deletes media and never touches the job queue.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import sys
import re
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / "data" / "productions.sqlite3"
SCHEMA = 2
MAX_PRODUCTIONS = 200
MAX_LINKS = 100
MAX_BODY = 200000
STATUSES = ("idea", "planning", "filming", "editing", "finished")
KINDS = ("scene", "take", "make", "edit", "export")
NOTES = ("scope", "shots", "assets", "review", "delivery")
FIELDS = {"title", "status", "next", "logline", "notes", "credits", "links"}
ID = re.compile(r"[a-f0-9]{32}")
REF = {"scene": re.compile(r"s\d{8}-\d{6}-[0-9a-f]{4}"),
       "take": re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}"),
       "make": re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,40}"),
       "edit": ID,
       "export": re.compile(r"[a-f0-9]{32}/[a-f0-9]{32}")}
CONFLICT = "This project was changed in another tab or on another device. Reload it to see the latest version."


class Invalid(ValueError):
    pass


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def text(value, name, limit=None, required=False):
    """Plain text: bounded, no NUL. Limit is in characters; default is the Academy's 8000 UTF-16 bytes."""
    if not isinstance(value, str) or "\x00" in value:
        raise Invalid(f"{name} must be text")
    if limit is None and len(value.encode("utf-16-le")) > 8000 or limit is not None and len(value) > limit:
        raise Invalid(f"{name} is too long")
    if required and not value.strip(" \t\r\n"):
        raise Invalid(f"{name} is required")
    return value


def checked(record):
    """Validates a complete legacy or workspace record and returns a normalized copy."""
    if type(record) is not dict or set(record) not in (FIELDS, FIELDS | {"workspace"}):
        raise Invalid("Project has settings this Studio version doesn't recognise. Refresh the page and try again")
    title = text(record["title"], "Title", 80, True).strip(" \t\r\n")
    if any(ord(c) < 32 for c in title):
        raise Invalid("Title must be one line")
    if record["status"] not in STATUSES:
        raise Invalid("Unknown status")
    notes = record["notes"]
    if type(notes) is not dict or set(notes) != set(NOTES):
        raise Invalid("Invalid project notes")
    links = record["links"]
    if type(links) is not list or len(links) > MAX_LINKS:
        raise Invalid(f"A project can link at most {MAX_LINKS} items")
    out_links, seen = [], set()
    for link in links:
        if type(link) is not dict or set(link) != {"kind", "ref", "note"} or link["kind"] not in KINDS:
            raise Invalid("Invalid link")
        if not isinstance(link["ref"], str) or not REF[link["kind"]].fullmatch(link["ref"]):
            raise Invalid(f"Invalid {link['kind']} reference")
        if link["kind"] == "make" and link["ref"].startswith("_"):
            raise Invalid("Invalid make reference")
        key = link["kind"], link["ref"]
        if key in seen:
            raise Invalid("That item is already linked")
        seen.add(key)
        out_links.append({"kind": link["kind"], "ref": link["ref"], "note": text(link["note"], "Link note", 80)})
    workspace = record.get("workspace")
    if "workspace" in record and workspace not in ("solo", "friends", "casting"):
        raise Invalid("Unknown workspace")
    if workspace == "casting" and any(l["kind"] not in ("scene", "take") for l in out_links):
        raise Invalid("Auditions accept scenes and takes only")
    return {**({"workspace": workspace} if workspace else {}),
            "title": title, "status": record["status"], "next": text(record["next"], "Next step", 200),
            "logline": text(record["logline"], "Logline"),
            "notes": {k: text(notes[k], k.capitalize()) for k in NOTES},
            "credits": text(record["credits"], "Credits"), "links": out_links}


def connect(db):
    db = Path(db)
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db, timeout=10)
    con.execute("CREATE TABLE IF NOT EXISTS productions (id TEXT PRIMARY KEY, revision INTEGER NOT NULL, "
                "created TEXT NOT NULL, updated TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0, record TEXT NOT NULL)")
    con.execute("CREATE TABLE IF NOT EXISTS migrations (source TEXT NOT NULL, fingerprint TEXT PRIMARY KEY, "
                "production TEXT NOT NULL, at TEXT NOT NULL)")
    con.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    version = con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    if version and version[0] not in ("1", str(SCHEMA)):
        con.close()
        raise Invalid("Unsupported project database version")
    con.execute("CREATE TABLE IF NOT EXISTS casting_refs(kind TEXT, ref TEXT, PRIMARY KEY(kind,ref))")
    con.execute("INSERT INTO meta VALUES ('schema_version', ?) ON CONFLICT DO UPDATE SET value=excluded.value WHERE meta.value='1'", (str(SCHEMA),))
    con.commit()
    return con


def row_out(row):
    pid, rev, created, updated, archived, raw = row
    return {"id": pid, "revision": rev, "created": created, "updated": updated,
            "archived": bool(archived), "record": json.loads(raw)}


def fold(refs):
    """Casting matches ignore case, like Windows file names: TAKE1 and take1 are the same original."""
    return {(kind, str(ref).casefold()) for kind, ref in refs if ref}


def casting_refs(db=DB):
    if not Path(db).is_file():
        return set()
    with closing(sqlite3.connect(Path(db).resolve().as_uri()+"?mode=ro",uri=True)) as con:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='casting_refs'").fetchone():
            return set()
        return set(con.execute("SELECT kind,ref FROM casting_refs"))


def summaries(db=DB):
    with closing(connect(db)) as con:
        rows = con.execute("SELECT id,revision,created,updated,archived,record FROM productions").fetchall()
    out = []
    for row in rows:
        item = row_out(row)
        rec = item.pop("record")
        counts = {k: 0 for k in KINDS}
        for link in rec["links"]:
            counts[link["kind"]] += 1
        if "workspace" in rec:
            item["workspace"] = rec["workspace"]
        out.append(item | {"title": rec["title"], "status": rec["status"], "next": rec["next"], "links": counts})
    return sorted(out, key=lambda p: p["updated"], reverse=True)


def get(db, pid):
    if not isinstance(pid, str) or not ID.fullmatch(pid):
        return None
    with closing(connect(db)) as con:
        row = con.execute("SELECT id,revision,created,updated,archived,record FROM productions WHERE id=?",
                          (pid,)).fetchone()
    return row_out(row) if row else None


def resolve(links, resolvers):
    """Each link with its current title, or missing=True when the item is gone or hidden."""
    out = []
    for link in links:
        try:
            found = resolvers[link["kind"]](link["ref"])
        except (OSError, ValueError, KeyError, TypeError):
            found = None
        out.append(link | ({"title": found["title"], "missing": False} if found else {"title": "", "missing": True}))
    return out


def related_sources(links, resolvers):
    refs = {(l["kind"], l["ref"]) for l in links}
    for kind, ref in list(refs):
        if kind == "take":
            try:
                info = resolvers[kind](ref)
            except (OSError, ValueError, KeyError, TypeError):
                continue  # missing originals still reserve their own reference
            if info and info.get("scene"):
                refs.add(("scene", info["scene"]))
    return refs


def reserve_casting_take(api, tid, db=DB):
    resolvers = studio_resolvers(api)
    refs = related_sources([{"kind": "take", "ref": tid}], resolvers)
    with closing(connect(db)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        for raw, in con.execute("SELECT record FROM productions"):
            rec = json.loads(raw)
            if rec.get("workspace") != "casting" and fold(refs) & fold(related_sources(rec["links"], resolvers)):
                raise Invalid("Remove this scene and its takes from creative projects before casting.")
        con.executemany("INSERT OR IGNORE INTO casting_refs VALUES (?,?)", sorted(refs))


# ---- Undo a casting reservation (owner decision: an in-app button behind a strong confirmation) ----
# A reservation is undone in the unit the guards use: a reserved scene together with its takes (a take is blocked
# through its scene), or a take that has no reserved scene. It is refused while a casting project still links any of
# it, because saving that project would reserve it again. The registry is backed up first, in the format
# `productions.py restore` reads.
UNCAST_CONFIRM = "undo casting reservation"
BACKUP_ROOT = None      # the sandbox points this at its own folder; otherwise _maintenance beside the data folder


def maintenance_root(db):
    return Path(BACKUP_ROOT) if BACKUP_ROOT else Path(db).resolve().parent.parent / "_maintenance"


def casting_groups(db, api, resolvers):
    """Reserved casting material as undo units, each with what would become available again."""
    refs = casting_refs(db)
    scenes = {ref.casefold(): ref for kind, ref in refs if kind == "scene"}
    groups = {("scene", key): {"kind": "scene", "ref": ref, "refs": {("scene", ref)}} for key, ref in scenes.items()}
    for kind, ref in sorted(refs):
        if kind != "take":
            continue
        try:
            scene = (resolvers["take"](ref) or {}).get("scene")
        except (OSError, ValueError, KeyError, TypeError):
            scene = None
        key = ("scene", str(scene).casefold()) if scene and str(scene).casefold() in scenes else ("take", ref.casefold())
        groups.setdefault(key, {"kind": "take", "ref": ref, "refs": set()})["refs"].add(("take", ref))
    try:
        studio_takes = [t for t in api.takes_list() if t.get("id")]
    except (OSError, ValueError, AttributeError):
        studio_takes = []
    with closing(connect(db)) as con:
        casting = [(json.loads(raw), bool(archived)) for raw, archived in con.execute("SELECT record,archived FROM productions")]
    casting = [(rec, archived) for rec, archived in casting if rec.get("workspace") == "casting"]
    out = []
    for key, g in sorted(groups.items()):
        take_ids = {ref for kind, ref in g["refs"] if kind == "take"}
        if g["kind"] == "scene":    # every take of the scene is blocked through it, so all of them come back
            take_ids |= {t["id"] for t in studio_takes if str(t.get("scene") or "").casefold() == key[1]}
        everything = fold(g["refs"] | {("take", t) for t in take_ids})
        scene_title = None
        if g["kind"] == "scene":
            found = resolve([{"kind": "scene", "ref": g["ref"]}], resolvers)[0]
            scene_title = found["title"] or "A scene that is no longer in the Studio"
        takes = [{"ref": l["ref"], "title": l["title"] or "A take that is no longer in the Studio"}
                 for l in resolve([{"kind": "take", "ref": t} for t in sorted(take_ids)], resolvers)]
        holding = [{"title": rec["title"], "archived": archived} for rec, archived in casting
                   if fold(related_sources(rec["links"], resolvers)) & everything]
        out.append({"kind": g["kind"], "ref": g["ref"], "scene": scene_title, "takes": takes,
                    "refs": sorted([k, r] for k, r in g["refs"]), "held_by": holding})
    return out


def uncast(db, api, resolvers, data):
    """Undo one reservation group after a backup. `refs` must be the group exactly as the page showed it."""
    if type(data) is not dict or set(data) != {"kind", "ref", "refs", "confirm"} or data["confirm"] != UNCAST_CONFIRM:
        raise Invalid("Confirm undoing the casting reservation")
    group = next((g for g in casting_groups(db, api, resolvers)
                  if g["kind"] == data["kind"] and g["ref"] == data["ref"]), None)
    if group is None:
        return 404, {"error": "That isn't reserved for casting any more."}
    if not isinstance(data["refs"], list) or sorted(map(tuple, data["refs"])) != sorted(map(tuple, group["refs"])):
        return 409, {"error": "This reservation changed. Look at it again before undoing it."}
    if group["held_by"]:
        names = ", ".join("“" + p["title"] + "”" + (" (archived)" if p["archived"] else "") for p in group["held_by"])
        raise Invalid("Unlink it from the casting project " + names + " first.")
    remove = fold(map(tuple, group["refs"]))
    folder = maintenance_root(db) / ("productions-uncast-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6])
    with closing(connect(db)) as con, con:
        con.execute("BEGIN IMMEDIATE")     # nothing else writes between the backup and the change
        folder.mkdir(parents=True, exist_ok=False)
        with closing(sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True)) as source, \
                closing(sqlite3.connect(folder / "productions.sqlite3")) as copy:
            source.backup(copy)            # a reader beside the held write lock: the registry as committed
        manifest = {"made": now(), "reason": "undo casting reservation", "undone": group["refs"], "academy": None,
                    "productions": str(Path(db).resolve()),
                    "files": {"academy.sqlite3": None,
                              "productions.sqlite3": hashlib.sha256((folder / "productions.sqlite3").read_bytes()).hexdigest()}}
        (folder / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        rows = [(k, r) for k, r in con.execute("SELECT kind,ref FROM casting_refs") if (k, r.casefold()) in remove]
        con.executemany("DELETE FROM casting_refs WHERE kind=? AND ref=?", rows)
    return 200, {"undone": sorted([k, r] for k, r in rows), "backup": folder.name,
                 "scene": group["scene"], "takes": [t["title"] for t in group["takes"]]}


def save(db, data, resolvers):
    """Create (id None, revision 0) or update with compare-and-set. New links must exist; links already
    saved may stay even if their item has since gone, so other fields can still be edited."""
    if type(data) is not dict or set(data) != {"id", "revision", "record"}:
        raise Invalid("Invalid save")
    pid, rev = data["id"], data["revision"]
    if type(rev) is not int or not 0 <= rev < 2 ** 53:
        raise Invalid("Invalid revision")
    record = checked(data["record"])
    with closing(connect(db)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        if pid is None:
            if rev != 0:
                raise Invalid("Invalid revision")
            if con.execute("SELECT COUNT(*) FROM productions").fetchone()[0] >= MAX_PRODUCTIONS:
                raise Invalid(f"The Studio holds at most {MAX_PRODUCTIONS} projects. Delete an archived one first")
            kept = set()
        else:
            if not isinstance(pid, str) or not ID.fullmatch(pid):
                raise Invalid("Invalid project")
            row = con.execute("SELECT revision,record FROM productions WHERE id=?", (pid,)).fetchone()
            if not row:
                return 404, {"error": "That project isn't here any more."}
            if row[0] != rev:
                return 409, {"error": CONFLICT, "revision": row[0]}
            prior = json.loads(row[1])
            if "workspace" in prior and prior["workspace"] != record.get("workspace"):
                raise Invalid("Keep the original workspace type")
            kept = {(l["kind"], l["ref"]) for l in prior["links"]}
        # A casting designation survives unlink and project deletion, like the original media.
        refs = related_sources(record["links"], resolvers)
        if record.get("workspace") == "casting":
            for other, data_json in con.execute("SELECT id,record FROM productions"):
                other_record = json.loads(data_json)
                if (other != pid and other_record.get("workspace") != "casting"
                        and fold(refs) & fold(related_sources(other_record["links"], resolvers))):
                    raise Invalid("Remove the item from creative projects before designating it for casting")
            con.executemany("INSERT OR IGNORE INTO casting_refs VALUES (?,?)", sorted(refs))
        elif fold(refs) & fold(con.execute("SELECT kind,ref FROM casting_refs")):
            raise Invalid("Casting material cannot be linked to creative projects")
        for link in resolve([l for l in record["links"] if (l["kind"], l["ref"]) not in kept], resolvers):
            if link["missing"]:
                raise Invalid(f"Can't link {link['kind']} {link['ref']}: it isn't in the Studio")
        stamp, raw = now(), json.dumps(record, ensure_ascii=False)
        if pid is None:
            pid = uuid.uuid4().hex
            con.execute("INSERT INTO productions VALUES (?,1,?,?,0,?)", (pid, stamp, stamp, raw))
            return 200, {"id": pid, "revision": 1, "updated": stamp}
        con.execute("UPDATE productions SET revision=revision+1,updated=?,record=? WHERE id=? AND revision=?",
                    (stamp, raw, pid, rev))
        return 200, {"id": pid, "revision": rev + 1, "updated": stamp}


def change(db, data, action):
    """Archive/unarchive (media and links untouched) or delete an archived record (registry row only)."""
    keys = {"id", "revision", "archived"} if action == "archive" else {"id", "revision"}
    if type(data) is not dict or set(data) != keys:
        raise Invalid("Invalid request")
    pid, rev = data["id"], data["revision"]
    if not isinstance(pid, str) or not ID.fullmatch(pid) or type(rev) is not int or not 0 <= rev < 2 ** 53:
        raise Invalid("Invalid project")
    if action == "archive" and type(data["archived"]) is not bool:
        raise Invalid("Invalid request")
    with closing(connect(db)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT revision,archived FROM productions WHERE id=?", (pid,)).fetchone()
        if not row:
            return 404, {"error": "That project isn't here any more."}
        if row[0] != rev:
            return 409, {"error": CONFLICT, "revision": row[0]}
        if action == "delete":
            if not row[1]:
                raise Invalid("Archive the project before deleting it")
            con.execute("DELETE FROM productions WHERE id=? AND revision=?", (pid, rev))
            return 200, {"deleted": pid}
        stamp = now()
        con.execute("UPDATE productions SET revision=revision+1,updated=?,archived=? WHERE id=? AND revision=?",
                    (stamp, int(data["archived"]), pid, rev))
        return 200, {"id": pid, "revision": rev + 1, "updated": stamp, "archived": data["archived"]}


def studio_resolvers(api):
    """Look-ups through the Studio's own helpers, so hidden or deleted items read as missing."""
    edits = Path(api.PIPE) / "edits"

    def scene(ref):
        sc = api.scene_read(ref)
        return {"title": sc.get("title") or "Untitled scene"} if sc else None

    def take(ref):
        path = api.take_path(ref)
        info = api.take_info(path) if hasattr(api, "take_info") else None
        if info:    # same wording as the Takes page: scene title, then date and take label
            return {"scene": info.get("scene"), "title": " · ".join(x for x in (info.get("title"), info.get("date"), info.get("label")) if x)}
        return {"title": ref.replace("_", " ")}

    def make(ref):
        meta = api.proj_meta(api.proj_dir(ref))
        return {"title": meta.get("title") or ref.replace("_", " ").capitalize()} if api.proj_visible(meta) else None

    def edit(ref):
        with open(edits / ref / "plan.json", encoding="utf-8") as fh:
            data = json.load(fh)
        if hasattr(api, "editor_mod") and "clips" in data["plan"]:
            api.editor_mod().release_guard().check_edit(api.PIPE, data["plan"])
        return {"title": data["plan"].get("title") or "Untitled edit"} if data.get("id") == ref else None

    def export(ref):
        e, x = ref.split("/")
        found = edit(e)
        if hasattr(api, "editor_mod") and not api.editor_mod().available_export(api.PIPE, edits / e / "exports" / (x + ".mp4")):
            return None
        return {"title": f"{found['title']} · export"} if found and os.path.isfile(edits / e / "exports" / f"{x}.mp4") else None

    return {"scene": scene, "take": take, "make": make, "edit": edit, "export": export}


def handle(api, h, db=None, resolvers=None):
    db = DB if db is None else db
    resolvers = studio_resolvers(api) if resolvers is None else resolvers
    path = h.path
    try:
        if h.command == "GET":
            if path == "/api/productions":
                return h.send(200, {"productions": summaries(db), "statuses": list(STATUSES), "kinds": list(KINDS),
                                    "migration": migration_info(db)})
            if path == "/api/productions/casting":
                return h.send(200, {"groups": casting_groups(db, api, resolvers)})
            if path == "/api/productions/creative-sources":
                protected = fold(casting_refs(db))
                return h.send(200, {
                    "scenes": [s for s in api.scenes_list() if not fold([("scene", s["id"])]) & protected],
                    "takes": [t for t in api.takes_list() if t.get("id")
                              and not fold([("take", t["id"]), ("scene", t.get("scene"))]) & protected]})
            if path.startswith("/api/productions/present/"):
                from html import escape
                pid = path.removeprefix("/api/productions/present/")
                project = get(db, pid) if ID.fullmatch(pid) else None
                if not project or project["archived"] or project["record"].get("workspace") != "friends":
                    return h.send(404, {"error": "Unavailable"})
                rec = project["record"]
                cards = "".join("<li>" + escape(link["title"]) + "</li>" for link in
                                resolve([l for l in rec["links"] if l["kind"] == "make"], resolvers)
                                if not link["missing"])
                page = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                        '<meta http-equiv="Content-Security-Policy" content="default-src &#39;none&#39;; style-src &#39;unsafe-inline&#39;">'
                        '<title>Project board</title><style>body{background:#202033;color:#fff;font:1.25rem system-ui;'
                        'max-width:42rem;margin:8vh auto;padding:1rem;overflow-wrap:anywhere}h2{color:#a5e5cd}'
                        'li{padding:1rem;background:#343451;margin:.5rem;border-radius:1rem}</style>'
                        '<main><h1>' + escape(rec["title"]) + '</h1><h2>Next</h2><p>' +
                        escape(rec["next"] or "Choose a next step together.") +
                        '</p><h2>Storyboards</h2><ol>' + cards + '</ol></main>')
                return h.send(200, page.encode(), "text/html; charset=utf-8")
            item = get(db, path.removeprefix("/api/productions/"))
            if not path.startswith("/api/productions/") or item is None:
                return h.send(404, {"error": "That project isn't here any more."})
            item["links"] = resolve(item["record"].pop("links"), resolvers)
            return h.send(200, item)
        size = int(h.headers.get("Content-Length", "0"))
        if not 0 < size <= MAX_BODY:
            if MAX_BODY < size <= 1000000 and hasattr(h, "rfile"):
                h.rfile.read(size)     # read a modestly oversized body before refusing, or Windows may reset the connection
            raise Invalid("Invalid request size")
        body = h.body(MAX_BODY)    # read before any refusal: an unread body can reset the connection on Windows
        if h.headers.get("X-Studio-Productions") != "1" or h.headers.get_content_type() != "application/json":
            raise Invalid("Invalid projects request")
        data = json.loads(body)
        if path == "/api/productions/save":
            return h.send(*save(db, data, resolvers))
        if path in ("/api/productions/archive", "/api/productions/delete"):
            return h.send(*change(db, data, path.rsplit("/", 1)[1]))
        if path == "/api/productions/uncast":
            return h.send(*uncast(db, api, resolvers, data))
        return h.send(404, {"error": "Unknown projects action"})
    except (Invalid, json.JSONDecodeError, UnicodeDecodeError) as exc:
        return h.send(400, {"error": str(exc)[:200] if isinstance(exc, Invalid) else "Invalid projects request"})
    except (ValueError, RecursionError):
        return h.send(400, {"error": "Invalid projects request"})
    except (OSError, sqlite3.Error):
        return h.send(503, {"error": "Projects storage unavailable"})


# ---- Academy v1 → registry migration (Phase 6.4). Owner-run, after approval; see docs/Phase6_Production_Registry_Plan.md ----
SOURCE = "academy-v1"
ACADEMY_FIELDS = ("title", "logline", "next", "scope", "shots", "assets", "review", "delivery")


def migration_info(db=DB):
    """When Academy projects were copied in, for the Academy planner's label; None before migration."""
    with closing(connect(db)) as con:
        at, count = con.execute("SELECT MIN(at), COUNT(*) FROM migrations WHERE source=?", (SOURCE,)).fetchone()
    return {"at": at, "count": count} if count else None


def fingerprint(project):
    raw = json.dumps([project[k] for k in ACADEMY_FIELDS], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def from_academy(project):
    """Maps one v1 Academy project to a registry record without losing text. Fields the registry keeps shorter
    (title 80 characters on one line, next step 200) are shortened, and the full original goes above the logline,
    or into credits if the logline has no room. Raises Invalid if it still can't fit."""
    raw_title, raw_next = project["title"], project["next"]
    title = " ".join(raw_title.split()) or "Untitled project"
    keep = []
    if len(title) > 80 or any(c in raw_title.strip() for c in "\r\n"):    # spacing tidied alone isn't worth a note
        keep.append("Full working title from the Academy: " + raw_title)
    if len(title) > 80:
        title = title[:79].rstrip() + "…"
    nxt = raw_next
    if len(nxt) > 200:
        nxt = nxt[:199].rstrip() + "…"
        keep.append("Full next action from the Academy: " + raw_next)
    record = {"title": title, "status": "planning", "next": nxt, "logline": project["logline"],
              "notes": {k: project[k] for k in NOTES}, "credits": "", "links": []}
    if keep:
        kept = "\n\n".join(keep)
        for field in ("logline", "credits"):
            candidate = kept + ("\n\n" + record[field] if record[field] else "")
            if len(candidate.encode("utf-16-le")) <= 8000:
                record[field] = candidate
                break
        else:
            raise Invalid(f"Project “{title}” is too long to copy without losing text")
    return checked(record)


def academy_projects(academy_db):
    """Reads the v1 learner record read-only and returns its projects (validated with academy.py's own rules)."""
    path = Path(academy_db)
    if not path.is_file():
        raise Invalid(f"No Academy record at {path}")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        row = con.execute("SELECT payload FROM learner WHERE id=1").fetchone()
    state = json.loads(row[0]) if row else None
    if state is None:
        return []
    spec = importlib.util.spec_from_file_location("academy_rules", Path(__file__).with_name("academy.py"))
    rules = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rules)
    if not rules.valid(state):
        raise Invalid("The Academy record isn't in the expected version-1 format; nothing was copied")
    return state["projects"]


def plan_migration(academy_db, db):
    """Dry run: what would be copied, with no writes to either database."""
    projects = academy_projects(academy_db)
    done, existing = set(), 0
    if Path(db).is_file():      # read-only look; a dry run never creates the projects database
        with closing(sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True)) as con:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if {"productions", "migrations"} <= tables:
                done = {r[0] for r in con.execute("SELECT fingerprint FROM migrations WHERE source=?", (SOURCE,))}
                existing = con.execute("SELECT COUNT(*) FROM productions").fetchone()[0]
    new, seen, duplicates, problems = [], set(), 0, []
    for p in projects:
        fp = fingerprint(p)
        if fp in done:
            continue
        if fp in seen:
            duplicates += 1
            continue
        seen.add(fp)
        try:
            new.append((fp, from_academy(p)))
        except Invalid as exc:
            problems.append(str(exc))
    if existing + len(new) > MAX_PRODUCTIONS:
        problems.append(f"Copying would exceed {MAX_PRODUCTIONS} projects")
    return {"academy_projects": len(projects), "already_copied": sum(fingerprint(p) in done for p in projects),
            "identical_duplicates": duplicates, "to_copy": new, "problems": problems}


def backup(academy_db, db, backup_root):
    """Consistent copies of both databases (SQLite backup API) plus a manifest, before any write."""
    folder = Path(backup_root) / ("productions-migration-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6])
    folder.mkdir(parents=True, exist_ok=False)
    manifest = {"made": now(), "academy": str(Path(academy_db).resolve()), "productions": str(Path(db).resolve()), "files": {}}
    for name, src in (("academy.sqlite3", Path(academy_db)), ("productions.sqlite3", Path(db))):
        if not src.is_file():
            manifest["files"][name] = None
            continue
        with closing(sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True)) as s, \
                closing(sqlite3.connect(folder / name)) as d:
            s.backup(d)
        manifest["files"][name] = hashlib.sha256((folder / name).read_bytes()).hexdigest()
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return folder


def apply_migration(academy_db, db, backup_root):
    plan = plan_migration(academy_db, db)
    if plan["problems"]:
        raise Invalid("Nothing was copied: " + "; ".join(plan["problems"]))
    folder = backup(academy_db, db, backup_root)
    copied = 0
    with closing(connect(db)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        done = {r[0] for r in con.execute("SELECT fingerprint FROM migrations WHERE source=?", (SOURCE,))}
        if con.execute("SELECT COUNT(*) FROM productions").fetchone()[0] + len(plan["to_copy"]) > MAX_PRODUCTIONS:
            raise Invalid(f"Nothing was copied: it would exceed {MAX_PRODUCTIONS} projects")
        stamp = now()
        for fp, record in plan["to_copy"]:
            if fp in done:      # copied by another run since the plan was made
                continue
            pid = uuid.uuid4().hex
            con.execute("INSERT INTO productions VALUES (?,1,?,?,0,?)", (pid, stamp, stamp, json.dumps(record, ensure_ascii=False)))
            con.execute("INSERT INTO migrations VALUES (?,?,?,?)", (SOURCE, fp, pid, stamp))
            copied += 1
    return plan, copied, folder


def restore(folder, db):
    """Puts the projects database back as it was before that migration. The Academy record is never restored here:
    migration doesn't change it, and restoring it would erase lesson progress saved since."""
    folder = Path(folder)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    target = Path(db)
    if target.is_file():    # keep what is being replaced, in case the restore itself was a mistake
        with closing(sqlite3.connect(target)) as s, closing(sqlite3.connect(folder / ("productions.before-restore-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6] + ".sqlite3"))) as d:
            s.backup(d)
    if manifest["files"]["productions.sqlite3"] is None:
        for suffix in ("", "-wal", "-shm", "-journal"):
            Path(str(target) + suffix).unlink(missing_ok=True)
        return "removed (there was no projects database before the migration)"
    copy = folder / "productions.sqlite3"
    if hashlib.sha256(copy.read_bytes()).hexdigest() != manifest["files"]["productions.sqlite3"]:
        raise Invalid("The backup copy doesn't match its manifest; nothing was restored")
    with closing(sqlite3.connect(copy.resolve().as_uri() + "?mode=ro", uri=True)) as s, closing(sqlite3.connect(target)) as d:
        s.backup(d)
    return "restored from " + str(copy)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Copy Academy v1 projects into the Studio projects registry.")
    sub = parser.add_subparsers(dest="command", required=True)
    m = sub.add_parser("migrate", help="Dry run by default; --apply backs up both databases, then copies")
    m.add_argument("--apply", action="store_true")
    r = sub.add_parser("restore", help="Put the projects database back from a migration backup folder")
    r.add_argument("folder")
    r.add_argument("--yes", action="store_true", help="Confirm the restore")
    for s in (m, r):
        s.add_argument("--db", default=str(DB))
    m.add_argument("--academy", default=str(DB.with_name("academy.sqlite3")))
    m.add_argument("--backup-dir", default=None, help="Default: _maintenance beside the data folder")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):    # Windows consoles and redirected output may not handle every title
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    try:
        if args.command == "restore":
            if not args.yes:
                print("Stop the Studio first, then run again with --yes to restore. The Academy record is not touched.")
                return 2
            print("Projects database", restore(args.folder, args.db) + ".")
            return 0
        backup_root = Path(args.backup_dir) if args.backup_dir else Path(args.db).resolve().parent.parent / "_maintenance"
        if not args.apply:
            plan = plan_migration(args.academy, args.db)
            print(f"Dry run - nothing written. Academy projects: {plan['academy_projects']}; already copied: "
                  f"{plan['already_copied']}; identical duplicates (copied once): {plan['identical_duplicates']}; "
                  f"would copy now: {len(plan['to_copy'])}.")
            for _, record in plan["to_copy"]:
                print("  +", record["title"])
            for problem in plan["problems"]:
                print("  PROBLEM:", problem)
            print("Run again with --apply to back up both databases and copy." if not plan["problems"] else "Fix the problems first.")
            return 1 if plan["problems"] else 0
        plan, copied, folder = apply_migration(args.academy, args.db, backup_root)
        print(f"Backed up both databases to {folder}")
        print(f"Copied {copied} project(s); already copied before: {plan['already_copied']}; identical duplicates: "
              f"{plan['identical_duplicates']}. The Academy record was not changed.")
        print(f'To undo (with the Studio stopped): "{sys.executable}" "{Path(__file__).resolve()}" restore "{folder}" --db "{Path(args.db).resolve()}" --yes')
        return 0
    except (Invalid, OSError, sqlite3.Error, ValueError, KeyError) as exc:
        print("Stopped:", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
