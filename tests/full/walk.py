"""One of the cartoon walks with a Studio of its own: walk.py cartoon_flow|cartoon_walk|places_walk|script_walk"""
import os, shutil, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

tests, name = Path(__file__).resolve().parents[1], sys.argv[1]
with socket.socket() as s:
    s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
box = Path(tempfile.mkdtemp(prefix="vp-walk-"))
studio = subprocess.Popen([sys.executable, "-B", str(tests / "cartoon_studio.py"), str(box / "studio"), str(port)], stdout=open(box / "studio.log", "w"), stderr=subprocess.STDOUT)
try:
    for _ in range(240):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2).read(1); break
        except OSError:
            if studio.poll() is not None:
                break
            time.sleep(.5)
    code = subprocess.run(["node", str(tests / (name + ".cjs")), str(port), str(box / "studio")]).returncode
finally:
    studio.kill(); studio.wait()
    if studio.returncode and code:
        print((box / "studio.log").read_text("utf8", "replace")[-1500:])
    shutil.rmtree(box, ignore_errors=True)
sys.exit(code)
