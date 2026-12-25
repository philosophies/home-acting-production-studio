"""Loopback only. Allow only Academy, static studio and synthetic lists."""
import sys, tempfile, threading, subprocess
from pathlib import Path
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root/'selftape'))
assert not (root/'selftape/server.json').exists()
import app, academy


class TestHandler(app.H):
    def authed(self):
        return self.headers.get("X-Deny") != "1"

    def do_GET(self):
        if self.path in ('/', '/academy', '/api/academy'):
            return super().do_GET()
        if self.path in ('/api/jobs','/api/settings'):
            return self.send(200, {})
        if self.path == '/api/voices':
            return self.send(200, [])
        if self.path.startswith(('/api/make/', '/api/scenes/')) or self.path=='/api/library':
            return super().do_GET()
        if self.path=='/api/scenes':
            return self.send(200,app.scenes_list())
        if self.path=='/api/make':
            return self.send(200, app.make_list())
        if self.path=='/api/editor':
            return self.send(200, {"edits":[{"id":"a"*32,"plan":{"title":"Key mystery"}}]})
        if self.path=='/api/takes':
            return self.send(200, [{"id":"demo","title":"First draft"}])
        self.send(404, {})

    def do_POST(self):
        if self.path in ('/api/academy','/api/scripts/preview','/api/scripts/cartoon','/api/scripts/word','/api/scenes','/api/parse'):
            return super().do_POST()
        self.send(403, {})

    def log_message(self, *args):
        pass


with tempfile.TemporaryDirectory() as folder, app.ThreadingHTTPServer(('127.0.0.1',0),TestHandler) as server:
    app.SCENES = str(Path(folder)/'scenes')
    app.ANIM = str(Path(folder)/'animate')
    app.placing = lambda name: set()
    app.rog_queue = lambda: None
    app.library = lambda: dict(characters=[dict(key='river',name='River',voice='@river',speaks='@river',state='ready')],backgrounds=[],voices=[])
    app.scene_save(dict(title="First draft",text="MAYA: Did you hear that?\nMAX: Yes."))
    academy.DB = Path(folder)/'test.sqlite3'
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        if '--preview' in sys.argv or '--scripts' in sys.argv:
            import webbrowser
            url = f'http://127.0.0.1:{server.server_port}/' + ('#make' if '--scripts' in sys.argv else 'academy')
            print('Synthetic demo only. Closing this window discards demo progress.',url)
            webbrowser.open(url)
            input('Press Enter to close the preview. ')
        else:
            subprocess.run(['node',str(root/'tests/browser.cjs'),str(server.server_port)],check=True,timeout=70)
    finally:
        server.shutdown()
