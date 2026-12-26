import http.client
import json
import re
import socket
import threading
import unittest
from unittest import mock

from offload import server, thumbs
from offload.app import App
from offload.config import Config
from offload.paths import home
from offload.server import Handler, Server
from tests.test_copy_and_jobs import Temp


class ServerTests(Temp):
    def setUp(self):
        super().setUp()
        self.app = App(Config(path=self.tmp / "offload.toml"))
        self.srv = Server(("127.0.0.1", 0), type("H", (Handler,), {"app": self.app}))
        self.port = self.srv.server_port
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers or {})
        r = conn.getresponse()
        data = r.read()
        conn.close()
        return r.status, r.getheader("Content-Type"), data

    def test_pages_and_state(self):
        status, ctype, body = self.request("GET", "/api/state")
        self.assertEqual((status, ctype), (200, "application/json"))
        self.assertIn("cards", json.loads(body))
        about = json.loads(self.request("GET", "/api/about")[2])
        self.assertEqual(set(about["previews"]), {"photos", "videos"})
        self.assertTrue(about["version"])
        self.assertEqual(self.request("GET", "/")[:2], (200, "text/html; charset=utf-8"))
        self.assertEqual(self.request("GET", "/static/js/main.js")[:2], (200, "text/javascript; charset=utf-8"))
        self.assertEqual(self.request("GET", "/static/../server.py")[0], 404)

    def test_every_page_in_the_sidebar_exists(self):
        page = (server.WEB / "index.html").read_text(encoding="utf-8")
        added = set(re.findall(r'addPage\("(\w+)"', (server.WEB / "js" / "main.js").read_text(encoding="utf-8")))
        links = set(re.findall(r'data-page="(\w+)"', page))
        self.assertEqual(links, {"dashboard", "settings", "logs", "about"})
        self.assertEqual(links, added)
        for name in links:
            self.assertIn(f'id="page-{name}"', page)

    def test_the_about_page_can_open_offloads_own_folder(self):
        headers = {"Content-Type": "application/json"}
        with mock.patch.object(server, "open_folder") as opened:
            self.assertEqual(self.request("POST", "/api/open", {"data": True}, headers)[0], 200)
        opened.assert_called_once_with(str(home()))

    def test_a_burst_of_requests_can_wait_while_offload_is_busy(self):
        busy = Server(("127.0.0.1", 0), Handler)  # never answers: like a server that's busy
        self.addCleanup(busy.server_close)
        for _ in range(24):
            waiting = socket.create_connection(busy.server_address, timeout=5)
            self.addCleanup(waiting.close)

    def test_requests_for_other_hosts_are_refused(self):
        self.assertEqual(self.request("GET", "/api/state", headers={"Host": f"evil.example:{self.port}"})[0], 403)

    def test_posts_must_be_json_from_this_page(self):
        ok = {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{self.port}"}
        self.assertEqual(self.request("POST", "/api/next-shoot", {"shoot": "Trip"}, ok)[0], 200)
        self.assertEqual(self.app.next_shoot, "Trip")
        other_app = {**ok, "Origin": "http://127.0.0.1:9999"}
        self.assertEqual(self.request("POST", "/api/next-shoot", {"shoot": "x"}, other_app)[0], 403)
        form = {**ok, "Content-Type": "text/plain"}
        self.assertEqual(self.request("POST", "/api/next-shoot", {"shoot": "x"}, form)[0], 403)
        self.assertEqual(self.app.next_shoot, "Trip")

    def test_previews(self):
        self.assertEqual(self.request("GET", "/api/thumb/0123456789abcdef.jpg")[0], 404)
        thumbs.path_for("0123456789abcdef").write_bytes(b"\xff\xd8\xff\xd9")
        self.assertEqual(self.request("GET", "/api/thumb/0123456789abcdef.jpg")[:2], (200, "image/jpeg"))
        self.assertEqual(self.request("GET", "/api/thumb/../../x.jpg")[0], 404)


if __name__ == "__main__":
    unittest.main()
