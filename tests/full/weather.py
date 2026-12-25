"""Bad weather for a disposable Studio, so the same tests also run while other things happen. VP_WEATHER=busy, slow or busy,slow.

busy: something in the Library changes all the time and every page asks for news each second, so whatever is on screen is
      drawn again in the middle of everything a person does.
slow: every answer takes between a third of a second and one and a half, so there is a moment in which the old page is still
      on screen and can be pressed.
"""
import os, time
from pathlib import Path

KINDS = [k for k in os.environ.get("VP_WEATHER", "").split(",") if k]


def files(root):
    """In the copies of the pages, before the Studio starts: ask for news every second."""
    if "busy" in KINDS:
        for name, was, now in (("index.html", "busy?8000:30000", "900"), ("project-bar.js", ".length ? 8000 : 30000", ".length ? 900 : 900")):
            f = Path(root) / "selftape" / name
            s = f.read_bytes().decode("utf8")
            assert was in s, f"{name}: the page asks for news in another way now"
            f.write_bytes(s.replace(was, now).encode("utf8"))


def server(app):
    if "busy" in KINDS:
        stamp = app.library_stamp
        app.library_stamp = lambda: f"{stamp()}-{int(time.time() / 1.7)}"
    if "slow" in KINDS:
        get, turn = app.H.do_GET, [0]

        def later(self):
            if self.path.startswith("/api/"):
                turn[0] += 1
                time.sleep((.35, 1.5, .6, 1.1, .35, .9)[turn[0] % 6])
            return get(self)
        app.H.do_GET = later
    if KINDS:
        print("weather: " + ", ".join(KINDS), flush=True)
