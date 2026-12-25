"""Single household learner. Authorization is inherited from the studio handler."""
import json
from contextlib import closing
from pathlib import Path
import sqlite3

DB = Path(__file__).resolve().parents[1] / "data" / "academy.sqlite3"
FIELDS = set("title logline next scope shots assets review delivery".split())


def valid(data):
    def text(value):
        return isinstance(value, str) and len(value.encode("utf-16-le")) <= 8000

    def skill(item):
        return (type(item) is dict and item.keys() == {"level", "note"}
                and type(item["level"]) is int and item["level"] in range(3)
                and text(item["note"]))

    return (type(data) is dict and data.keys() == {"version", "evidence", "projects"}
            and type(data["version"]) is int and data["version"] == 1
            and type(data["evidence"]) is list and len(data["evidence"]) == 12
            and all(type(pair) is list and len(pair) == 2 and all(map(skill, pair))
                    for pair in data["evidence"])
            and type(data["projects"]) is list and len(data["projects"]) <= 50
            and all(type(p) is dict and p.keys() == FIELDS and all(map(text, p.values()))
                    for p in data["projects"]))


def progress(update=None):
    DB.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS learner (id INTEGER PRIMARY KEY, revision INTEGER, payload TEXT)")
        db.execute("INSERT OR IGNORE INTO learner VALUES (1,0,'null')")
        if update is not None:
            result = db.execute("UPDATE learner SET revision=revision+1,payload=? WHERE id=1 AND revision=?",
                                (json.dumps(update["state"], ensure_ascii=False), update["revision"]))
            if not result.rowcount:
                return 409, {"error": "Newer work exists"}
            return 200, {"revision": update["revision"] + 1}
        rev, raw = db.execute("SELECT revision,payload FROM learner WHERE id=1").fetchone()
        return 200, {"revision": rev, "state": json.loads(raw)}


def handle(handler, write=False):
    try:
        update = None
        if write:
            size = int(handler.headers.get("Content-Length", "0"))
            if (not 0 < size <= 12000000 or handler.headers.get("X-Academy") != "1"
                    or handler.headers.get_content_type() != "application/json"):
                raise ValueError
            update = json.loads(handler.body(12000000))
            if (type(update) is not dict or type(update.get("revision")) is not int
                    or not 0 <= update["revision"] < 2**53 or not valid(update.get("state"))):
                raise ValueError
        response = progress(update)
    except (ValueError, RecursionError):
        response = 400, {"error": "Invalid Academy progress"}
    except (OSError, sqlite3.Error):
        response = 503, {"error": "Academy storage unavailable"}
    handler.send(*response)
