"""A private Studio for trying the directed reader voices. Its own folder, scenes and takes; this computer only; never the live Studio.

    <selftape venv python> -B tests/reader_studio.py [--silent] [--port 8794] [--folder C:/HomeActingStudio-Validation/Reader-studio]

--silent shows everything but never makes a voice (quick voices still read). Speech tools are only read from VP_ROOT.
"""
import argparse, os, shutil, sys
from pathlib import Path

a = argparse.ArgumentParser(); a.add_argument('--silent', action='store_true'); a.add_argument('--port', type=int, default=8794)
a.add_argument('--folder', type=Path, default=Path('C:/HomeActingStudio-Validation/Reader-studio')); a = a.parse_args()
REPO, live = Path(__file__).resolve().parents[1], Path(os.environ.get('VP_ROOT') or 'C:/HomeActingStudio'); box = a.folder.resolve()
if live.resolve() in (box, *box.parents) or REPO in (box, *box.parents) or str(box).startswith('\\\\'): sys.exit('Choose a folder outside the Studio.')
if box.exists() and any(box.iterdir()) and not (box / 'reader-preview.txt').exists(): sys.exit('That folder already holds something else.')
box.mkdir(parents=True, exist_ok=True); (box / 'reader-preview.txt').write_text('Private reader preview. Safe to delete.\n')
skip = shutil.ignore_patterns('__pycache__', 'cache', 'takes', 'scenes', 'certs', 'data', 'models', 'venv')
for name in ('selftape', 'pipeline'): shutil.copytree(REPO / name, box / name, ignore=skip, dirs_exist_ok=True)      # code is refreshed, her scenes here stay
os.environ.update(VP_ROOT=str(box), VP_TTS_DIR=str(live / 'tts'), VP_STUDIO_JOBS=str(box / 'studio-jobs'), VP_ROG_QUEUE=str(box / 'rog-queue'), SELFTAPE_PORT=str(a.port), PYTHONDONTWRITEBYTECODE='1')
os.environ.setdefault('VP_VOX_DIR', 'C:/HomeActingStudio-Validation/Voice-test-1223')
sys.path.insert(0, str(box / 'selftape'))
import app  # noqa: E402

app.MODELS = str(live / 'selftape/models')
for d in (app.CACHE, app.TAKES, app.NAT_CACHE, app.SCENES): os.makedirs(d, exist_ok=True)
if a.silent: app.NATURAL.want = lambda items: None
srv = app.ThreadingHTTPServer(('127.0.0.1', a.port), app.H)
print(f'Private Studio: http://127.0.0.1:{a.port}  (close this window to stop it)' + ('  SILENT: makes no voices' if a.silent else ''), flush=True)
try: srv.serve_forever()
finally:
    p = getattr(app.NATURAL, 'proc', None)
    if p and p.poll() is None: p.stdin.close()
