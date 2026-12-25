"""The PIN lock and changes asked for by another website, over real connections to a throwaway server. The PIN is made up."""
import hashlib, http.client, os, sys, threading, time, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "selftape"))
with patch.dict(sys.modules, soundfile=Mock()):
    import app

PIN = "424242"


class Server(unittest.TestCase):
    LOCAL = False

    def setUp(self):
        cfg = dict(pin_salt="00" * 16, cookie_secret=os.urandom(32).hex(), pin_hash=hashlib.pbkdf2_hmac("sha256", PIN.encode(), bytes(16), 200000).hex())
        for p in (patch.dict(app.CFG, cfg), patch.object(app, "PIN_ON", True), patch.object(app.H, "local", lambda s: self.LOCAL), patch.dict(app.FAILS, clear=True), patch.object(app.H, "log_message", lambda *a: None)):
            p.start(); self.addCleanup(p.stop)
        self.srv = app.StudioServer(("127.0.0.1", 0), app.H); threading.Thread(target=self.srv.serve_forever, daemon=True).start(); self.addCleanup(self.srv.server_close); self.addCleanup(self.srv.shutdown)

    def post(self, path, body, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=60)
        try:
            c.request("POST", path, body, headers); r = c.getresponse(); r.read(); return r.status
        finally:
            c.close()

    def enter(self, pin):
        return self.post("/login", "pin=" + pin)


class Lock(Server):
    def test_one_after_the_other(self):
        self.assertEqual([self.enter(f"{n:06}") for n in range(7)], [401] * 5 + [429] * 2); self.assertEqual(self.enter(PIN), 429)

    def test_forty_at_once(self):
        gate = threading.Barrier(40)

        def wrong(n):
            gate.wait(); return self.enter(f"{n:06}")
        with ThreadPoolExecutor(40) as ex:
            got = list(ex.map(wrong, range(40)))
        self.assertEqual((got.count(401), got.count(429)), (5, 35)); self.assertEqual(self.enter(PIN), 429)

    def test_four_mistakes_and_then_right(self):
        self.assertEqual([self.enter("000000") for _ in range(4)] + [self.enter(PIN)] + [self.enter("000000") for _ in range(4)] + [self.enter(PIN)], ([401] * 4 + [303]) * 2)

    def test_the_lock_ends(self):
        for _ in range(5):
            self.enter("000000")
        for v in app.FAILS.values():
            v[1] = time.time() - 1
        self.assertEqual([self.enter("000000"), self.enter(PIN)], [401, 303])


class Elsewhere(Server):
    """On the Studio's own computer no PIN is asked, so a page of another website must not be able to change anything there."""
    LOCAL = True

    def ask(self, **headers):
        return self.post("/api/parse", '{"text":"MAYA: Hello."}', **headers)

    def test_another_website(self):
        self.assertEqual([self.ask(Origin="https://example.com"), self.ask(Origin="http://127.0.0.1:1"), self.ask(**{"Origin": "null", "Sec-Fetch-Site": "cross-site"}), self.ask(**{"Sec-Fetch-Site": "same-site"})], [403] * 4)

    def test_the_last_save_of_a_page_that_closes(self):
        """The Studio's pages send no referrer, so a browser says Origin: null for what they send while closing."""
        self.assertEqual(self.ask(**{"Origin": "null", "Sec-Fetch-Site": "same-origin"}), 200)

    def test_the_studios_own_pages(self):
        port = self.srv.server_address[1]
        self.assertEqual([self.ask(), self.ask(**{"Sec-Fetch-Site": "same-origin"}, Origin=f"http://127.0.0.1:{port}"), self.ask(Origin="https://Family-PC.local:8650", Host="family-pc.local:8650"), self.ask(Origin="http://localhost:80", Host="localhost")], [200] * 4)


if __name__ == "__main__":
    unittest.main()
