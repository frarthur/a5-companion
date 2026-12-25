import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from a5companion.backends.mock import MockBackend
from a5companion.controller import AppController
from a5companion.server import make_handler


def request(url, method="GET", body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    with urllib.request.urlopen(req, timeout=5) as res:
        return res.status, res.read()


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.backend = MockBackend("locked_ipod", step_delay=0)
        self.ctl = AppController(self.backend, allow_write=False)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.ctl))
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_index_and_state(self):
        status, body = request(self.base + "/")
        self.assertEqual(status, 200)
        self.assertIn(b"A5 Companion", body)
        status, body = request(self.base + "/api/state")
        state = json.loads(body)
        self.assertEqual(state["backend"], "mock")
        self.assertFalse(state["allow_write"])

    def test_scan_and_read_only_hacktivation_rejected(self):
        status, body = request(self.base + "/api/scan", "POST", {})
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertTrue(state["snapshot"]["connected"])
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            request(self.base + "/api/hacktivate", "POST", {})
        self.assertEqual(ctx.exception.code, 403)

    def test_hacktivation_in_write_mode(self):
        self.ctl.allow_write = True
        request(self.base + "/api/scan", "POST", {})
        status, body = request(self.base + "/api/hacktivate", "POST", {})
        self.assertEqual(status, 202)
        for _ in range(50):
            _, body = request(self.base + "/api/state")
            state = json.loads(body)
            if state["snapshot"]["activation_state"] == "Activated" and not state["busy"]:
                break
            time.sleep(0.02)
        self.assertEqual(state["snapshot"]["activation_state"], "Activated")


if __name__ == "__main__":
    unittest.main()
