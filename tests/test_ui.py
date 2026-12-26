import io
import json
import os
import plistlib
import struct
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer

from a5companion.backends.mock import MockBackend
from a5companion.controller import AppController
from a5companion.preflight import CommandResult
from a5companion.server import make_handler


def make_ipa_bytes(bits=32, cputype=12, subtype=9, minimum_os="8.0", bundle_id="com.example.game"):
    if bits == 32:
        binary = b"\xce\xfa\xed\xfe" + struct.pack("<II", cputype, subtype) + b"\x00" * 64
    else:
        binary = b"\xcf\xfa\xed\xfe" + struct.pack("<II", cputype, subtype) + b"\x00" * 64
    info = {
        "CFBundleIdentifier": bundle_id,
        "CFBundleName": "Test Game",
        "CFBundleShortVersionString": "1.9.13",
        "CFBundleVersion": "4129",
        "MinimumOSVersion": minimum_os,
        "CFBundleExecutable": "Game",
        "CFBundleSupportedPlatforms": ["iPhoneOS"],
        "UIDeviceFamily": [1, 2],
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("Payload/Game.app/Info.plist", plistlib.dumps(info, fmt=plistlib.FMT_BINARY))
        zf.writestr("Payload/Game.app/Game", binary)
    return buf.getvalue()


def healthy_preflight():
    return {
        "ok": True,
        "has_warnings": False,
        "failures": 0,
        "warnings": 0,
        "checks": [
            {
                "id": "usbipd_device",
                "title": "Appareil Apple visible dans usbipd",
                "status": "ok",
                "detail": "iPad attaché (busid 2-2).",
                "fix": [],
                "action": None,
                "busid": None,
                "elevated": False,
            }
        ],
        "devices": [],
        "apple_device": None,
        "environment": {
            "wsl": True,
            "distro": "Ubuntu",
            "socket_path": "/var/run/usbmuxd",
            "backend": "mock",
            "usbipd_path": "usbipd.exe",
        },
        "generated_at": "2026-01-01T00:00:00+00:00",
    }


class FakePreflightRunner:
    def __init__(self):
        self.calls = []
        self.fail = False

    def run(self, argv, timeout=None):
        argv = [str(a) for a in argv]
        self.calls.append(argv)
        if self.fail:
            return CommandResult(argv, 1, "", "simulated failure")
        return CommandResult(argv, 0, "ok", "")


def request(url, method="GET", body=None, raw=None, headers=None):
    if raw is not None:
        data = raw
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
    else:
        data = None
    hdrs = dict(headers or {})
    if data is not None and "Content-Type" not in hdrs:
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    with urllib.request.urlopen(req, timeout=10) as res:
        return res.status, dict(res.headers), res.read()


class ServerFixture:
    def __init__(self, allow_write=True, scenario="locked_ipod"):
        self.tmp = tempfile.TemporaryDirectory()
        self.backend = MockBackend(scenario, step_delay=0)
        self.runner = FakePreflightRunner()
        self.ctl = AppController(
            self.backend,
            allow_write=allow_write,
            preflight_runner=self.runner,
            preflight_fn=lambda **kwargs: healthy_preflight(),
            ipa_workdir=self.tmp.name,
        )
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.ctl))
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()


class UiAssetTests(unittest.TestCase):
    def setUp(self):
        self.fx = ServerFixture()

    def tearDown(self):
        self.fx.close()

    def test_index_contains_wizard_steps_and_no_remote_scripts(self):
        status, headers, body = request(self.fx.base + "/")
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertIn("A5 Companion", html)
        self.assertIn("Parcours guidé", html)
        self.assertIn("Brancher l’appareil", html)
        self.assertIn("Pré-vol Windows / WSL", html)
        self.assertIn("Scan &amp; validation", html)
        self.assertIn("Hacktivation locale", html)
        self.assertIn("Assistant jailbreak", html)
        self.assertIn("Installer un IPA", html)
        self.assertIn("Limites importantes", html)
        self.assertIn('src="/static/app.js"', html)
        self.assertNotIn("http://", html.replace("http://carbon.sep.lol", ""))
        self.assertNotIn("https://", html)

    def test_static_assets_served_with_types(self):
        status, headers, body = request(self.fx.base + "/static/app.js")
        self.assertEqual(status, 200)
        self.assertIn("text/javascript", headers.get("Content-Type", ""))
        js = body.decode("utf-8")
        for marker in ("/api/preflight", "/api/preflight/fix", "/api/ipa/upload", "/api/ipa/install",
                       "askConfirm", "data-preflight-action", "hacktivation locale"):
            self.assertIn(marker, js)

        status, headers, body = request(self.fx.base + "/static/style.css")
        self.assertEqual(status, 200)
        self.assertIn("text/css", headers.get("Content-Type", ""))
        css = body.decode("utf-8")
        for marker in (".stepper", ".timeline", ".dropzone", ".modal", ".badge"):
            self.assertIn(marker, css)

        status, headers, body = request(self.fx.base + "/static/favicon.svg")
        self.assertEqual(status, 200)
        self.assertIn("image/svg+xml", headers.get("Content-Type", ""))
        self.assertIn(b"<svg", body)

        status, headers, body = request(self.fx.base + "/favicon.ico")
        self.assertEqual(status, 200)
        self.assertIn(b"<svg", body)

    def test_unknown_static_paths_are_rejected(self):
        for path in ("/static/unknown.js", "/static/../server.py", "/static/%2e%2e/server.py"):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                request(self.fx.base + path)
            self.assertEqual(ctx.exception.code, 404)
            ctx.exception.close()

    def test_version_endpoint(self):
        status, _headers, body = request(self.fx.base + "/api/version")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["version"], "1.0.0")


class StateAndPreflightEndpointTests(unittest.TestCase):
    def setUp(self):
        self.fx = ServerFixture()

    def tearDown(self):
        self.fx.close()

    def test_state_includes_wizard_jailbreak_progress(self):
        status, _headers, body = request(self.fx.base + "/api/state")
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertEqual(state["version"], "1.0.0")
        self.assertIn("wizard", state)
        self.assertEqual(len(state["wizard"]["steps"]), 6)
        self.assertIn("jailbreak", state)
        self.assertIn("progress", state)
        self.assertIn("preflight", state)
        self.assertNotIn("ecid", state["snapshot"])
        self.assertEqual(state["backend"], "mock")
        self.assertEqual(state["wizard"]["current_step"], "connect")

    def test_preflight_refresh_and_attach_action(self):
        status, _headers, body = request(self.fx.base + "/api/preflight", "POST", {})
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertTrue(state["preflight"]["ok"])
        self.assertEqual(state["wizard"]["steps"][1]["status"], "done")

        status, _headers, body = request(
            self.fx.base + "/api/preflight/fix", "POST", {"action": "attach", "busid": "2-2"}
        )
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertTrue(data["result"]["ok"])
        self.assertIn("state", data)
        attach_calls = [c for c in self.fx.runner.calls if "attach" in c]
        self.assertEqual(len(attach_calls), 1)
        self.assertIn("--auto-attach", attach_calls[0])
        self.assertIn("2-2", attach_calls[0])

    def test_preflight_fix_failure_and_validation(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            request(self.fx.base + "/api/preflight/fix", "POST", {"action": "format_disk"})
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            request(
                self.fx.base + "/api/preflight/fix",
                "POST",
                {"action": "attach", "busid": "2-2; rm -rf /"},
            )
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

        self.fx.runner.fail = True
        status, _headers, body = request(
            self.fx.base + "/api/preflight/fix", "POST", {"action": "attach", "busid": "2-2"}
        )
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertFalse(data["result"]["ok"])
        self.assertIn("Échec", data["result"]["message"])

    def test_scan_then_hacktivate_reaches_activated_and_progress_done(self):
        request(self.fx.base + "/api/preflight/refresh", "POST", {})
        status, _headers, body = request(self.fx.base + "/api/scan", "POST", {})
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertEqual(state["wizard"]["current_step"], "hacktivate")
        self.assertTrue(state["wizard"]["can_hacktivate"])

        status, _headers, body = request(self.fx.base + "/api/hacktivate", "POST", {})
        self.assertEqual(status, 202)
        state = None
        for _ in range(100):
            _, _, body = request(self.fx.base + "/api/state")
            state = json.loads(body)
            if state["snapshot"]["activation_state"] == "Activated" and not state["busy"]:
                break
            time.sleep(0.02)
        self.assertEqual(state["snapshot"]["activation_state"], "Activated")
        self.assertEqual(state["progress"]["percent"], 100)
        self.assertTrue(state["progress"]["done"])
        self.assertEqual([s["state"] for s in state["progress"]["stages"]], ["done"] * 5)
        by_id = {s["id"]: s for s in state["wizard"]["steps"]}
        self.assertEqual(by_id["hacktivate"]["status"], "done")
        self.assertEqual(state["wizard"]["current_step"], "jailbreak")

    def test_jailbreak_refresh_returns_components(self):
        request(self.fx.base + "/api/mock/scenario", "POST", {"scenario": "jailbroken_ipad"})
        status, _headers, body = request(self.fx.base + "/api/jailbreak/refresh", "POST", {})
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertEqual(state["jailbreak"]["phase"], "jailbroken")
        self.assertTrue(state["snapshot"]["jailbroken"])
        installed = {c["id"] for c in state["jailbreak"]["components"] if c["installed"]}
        self.assertIn("cydia", installed)
        self.assertIn("iocaste", installed)
        self.assertIn("openssh", installed)

    def test_diagnostics_are_sanitized(self):
        request(self.fx.base + "/api/preflight/refresh", "POST", {})
        status, _headers, body = request(self.fx.base + "/api/diagnostics")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["version"], "1.0.0")
        self.assertIn("logs", data)
        self.assertIn("preflight", data)
        self.assertIn("wizard", data)
        snapshot_text = json.dumps(data["snapshot"]).lower()
        self.assertNotIn("ecid", snapshot_text)
        self.assertNotIn("udid", snapshot_text)
        self.assertNotIn("serial", snapshot_text)


class IpaEndpointTests(unittest.TestCase):
    def setUp(self):
        self.fx = ServerFixture(allow_write=True, scenario="jailbroken_ipad")
        request(self.fx.base + "/api/scan", "POST", {})

    def tearDown(self):
        self.fx.close()

    def _upload(self, filename, data):
        return request(
            f"{self.fx.base}/api/ipa/upload?filename={urllib.request.quote(filename)}",
            method="POST",
            raw=data,
            headers={"Content-Type": "application/octet-stream"},
        )

    def test_upload_validate_install_cleanup_flow(self):
        status, _headers, body = self._upload("../Plants vs Zombies.ipa", make_ipa_bytes())
        self.assertEqual(status, 200)
        state = json.loads(body)
        ipa = state["ipa"]
        self.assertEqual(ipa["safe_filename"], "Plants_vs_Zombies.ipa")
        self.assertTrue(ipa["validation"]["valid"])
        self.assertEqual(ipa["validation"]["info"]["bundle_id"], "com.example.game")
        self.assertEqual(ipa["device_target"], "/var/mobile/Documents/Plants_vs_Zombies.ipa")
        self.assertTrue(os.path.isfile(os.path.join(self.fx.tmp.name, "Plants_vs_Zombies.ipa")))

        status, _headers, body = request(
            self.fx.base + "/api/ipa/install", "POST", {"install": True, "cleanup": True}
        )
        self.assertEqual(status, 202)
        state = None
        for _ in range(100):
            _, _, body = request(self.fx.base + "/api/state")
            state = json.loads(body)
            if state["last_install"] and not state["busy"]:
                break
            time.sleep(0.02)
        last = state["last_install"]
        self.assertTrue(last["ok"])
        self.assertTrue(last["installed"])
        self.assertTrue(last["cleaned"])
        self.assertEqual(last["device_path"], "/var/mobile/Documents/Plants_vs_Zombies.ipa")
        by_id = {s["id"]: s for s in state["wizard"]["steps"]}
        self.assertEqual(by_id["ipa"]["status"], "done")

        status, _headers, body = request(self.fx.base + "/api/ipa/cleanup", "POST", {})
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertIsNone(state["ipa"])
        self.assertIsNone(state["last_install"])
        self.assertFalse(os.path.exists(os.path.join(self.fx.tmp.name, "Plants_vs_Zombies.ipa")))

    def test_incompatible_ipa_is_reported_and_not_installed(self):
        binary = make_ipa_bytes(bits=64, cputype=0x0100000C, subtype=0)
        status, _headers, body = self._upload("Modern.ipa", binary)
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertFalse(state["ipa"]["validation"]["valid"])
        self.assertEqual(state["ipa"]["validation"]["status"], "incompatible")

        status, _headers, body = request(self.fx.base + "/api/ipa/install", "POST", {})
        self.assertEqual(status, 202)
        state = None
        for _ in range(100):
            _, _, body = request(self.fx.base + "/api/state")
            state = json.loads(body)
            if state["last_install"] and not state["busy"]:
                break
            time.sleep(0.02)
        self.assertFalse(state["last_install"]["ok"])
        self.assertIn("invalide ou incompatible", state["last_install"]["message"])

    def test_upload_invalid_archive_and_empty_body(self):
        status, _headers, body = self._upload("Broken.ipa", b"not a zip")
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertFalse(state["ipa"]["validation"]["valid"])
        self.assertTrue(state["ipa"]["validation"]["errors"])

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._upload("Empty.ipa", b"")
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

    def test_inspect_endpoint_with_local_path(self):
        path = os.path.join(self.fx.tmp.name, "local.ipa")
        with open(path, "wb") as handle:
            handle.write(make_ipa_bytes())
        status, _headers, body = request(self.fx.base + "/api/ipa/inspect", "POST", {"path": path})
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertTrue(state["ipa"]["validation"]["valid"])
        self.assertEqual(state["ipa"]["source"], "path")

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            request(self.fx.base + "/api/ipa/inspect", "POST", {"path": "/nope/missing.ipa"})
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

        txt = os.path.join(self.fx.tmp.name, "notes.txt")
        with open(txt, "w") as handle:
            handle.write("hello")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            request(self.fx.base + "/api/ipa/inspect", "POST", {"path": txt})
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()


class ReadOnlyServerTests(unittest.TestCase):
    def setUp(self):
        self.fx = ServerFixture(allow_write=False, scenario="locked_ipod")

    def tearDown(self):
        self.fx.close()

    def test_read_only_blocks_hacktivate_and_install_but_allows_upload_validation(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            request(self.fx.base + "/api/hacktivate", "POST", {})
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()

        status, _headers, body = request(
            f"{self.fx.base}/api/ipa/upload?filename=Game.ipa",
            method="POST",
            raw=make_ipa_bytes(),
            headers={"Content-Type": "application/octet-stream"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ipa"]["validation"]["valid"])

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            request(self.fx.base + "/api/ipa/install", "POST", {})
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()

    def test_state_wizard_shows_read_only_guard(self):
        _, _, body = request(self.fx.base + "/api/state")
        state = json.loads(body)
        self.assertFalse(state["allow_write"])
        self.assertFalse(state["wizard"]["can_hacktivate"])
        self.assertIn("Lecture seule", state["wizard"]["hacktivate_reason"])


class ShutdownEndpointTests(unittest.TestCase):
    def test_shutdown_endpoint_calls_callback(self):
        backend = MockBackend("locked_ipod", step_delay=0)
        ctl = AppController(backend, allow_write=False)
        called = threading.Event()
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(ctl, shutdown_callback=called.set))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            status, _headers, body = request(f"http://127.0.0.1:{port}/api/shutdown", "POST", {})
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(body)["ok"])
            self.assertTrue(called.wait(1.0))
        finally:
            server.shutdown()
            server.server_close()

    def test_shutdown_without_callback_returns_503(self):
        backend = MockBackend("locked_ipod", step_delay=0)
        ctl = AppController(backend, allow_write=False)
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(ctl))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                request(f"http://127.0.0.1:{port}/api/shutdown", "POST", {})
            self.assertEqual(ctx.exception.code, 503)
            ctx.exception.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
