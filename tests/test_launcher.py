import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from a5companion import launch as launcher


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class BrowserHelperTests(unittest.TestCase):
    def test_choose_browser_prefers_first_existing_candidate(self):
        candidates = ["/fake/edge.exe", "/fake/chrome.exe"]
        chosen = launcher.choose_browser(
            candidates, exists=lambda path: path == "/fake/chrome.exe", env={}
        )
        self.assertEqual(chosen, "/fake/chrome.exe")
        self.assertIsNone(
            launcher.choose_browser(candidates, exists=lambda path: False, env={})
        )

    def test_choose_browser_env_override(self):
        chosen = launcher.choose_browser(
            ["/fake/edge.exe"],
            exists=lambda path: path == "/custom/browser.exe",
            env={"A5_BROWSER": "/custom/browser.exe"},
        )
        self.assertEqual(chosen, "/custom/browser.exe")
        fallback = launcher.choose_browser(
            ["/fake/edge.exe"],
            exists=lambda path: path == "/fake/edge.exe",
            env={"A5_BROWSER": "/custom/missing.exe"},
        )
        self.assertEqual(fallback, "/fake/edge.exe")

    def test_app_window_argv(self):
        argv = launcher.app_window_argv("/fake/msedge.exe", "http://127.0.0.1:8765", "/tmp/profile")
        self.assertEqual(argv[0], "/fake/msedge.exe")
        self.assertIn("--app=http://127.0.0.1:8765", argv)
        self.assertTrue(any(a.startswith("--window-size=") for a in argv))
        self.assertIn("--user-data-dir=/tmp/profile", argv)
        self.assertIn("--no-first-run", argv)

    def test_default_browser_argv(self):
        argv = launcher.default_browser_argv(
            "http://127.0.0.1:8765", which=lambda name: "C:/powershell.exe" if name == "powershell.exe" else None
        )
        self.assertEqual(argv[0], "powershell.exe")
        self.assertIn("Start-Process 'http://127.0.0.1:8765'", argv[-1])
        fallback = launcher.default_browser_argv("http://127.0.0.1:8765", which=lambda _: None)
        self.assertEqual(fallback, ["xdg-open", "http://127.0.0.1:8765"])

    def test_open_app_window_with_fake_runner(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append((argv, kwargs))
            return object()

        result = launcher.open_app_window(
            "http://127.0.0.1:8765",
            runner=runner,
            exists=lambda path: path == launcher.WINDOWS_BROWSER_CANDIDATES[0],
            which=lambda _: None,
            env={},
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["method"], "app-window")
        self.assertEqual(len(calls), 1)
        argv, kwargs = calls[0]
        self.assertEqual(argv[0], launcher.WINDOWS_BROWSER_CANDIDATES[0])
        self.assertIn("--app=http://127.0.0.1:8765", argv)
        self.assertTrue(kwargs.get("start_new_session"))

    def test_open_app_window_default_browser_fallback(self):
        calls = []
        result = launcher.open_app_window(
            "http://127.0.0.1:8765",
            runner=lambda argv, **kwargs: calls.append(argv),
            exists=lambda path: False,
            which=lambda name: None,
            env={},
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["method"], "default-browser")
        self.assertEqual(calls[0], ["xdg-open", "http://127.0.0.1:8765"])

    def test_open_app_window_runner_failure(self):
        def runner(argv, **kwargs):
            raise OSError("no display")

        result = launcher.open_app_window(
            "http://127.0.0.1:8765", runner=runner, exists=lambda _: False, which=lambda _: None, env={}
        )
        self.assertFalse(result["ok"])
        self.assertIn("no display", result["error"])

    def test_wait_for_server_polls_until_ready(self):
        sequence = [None, None, {"snapshot": {}}]
        calls = []
        ticks = iter([0.0, 0.0, 0.5, 0.5, 1.0])

        def fake_probe(url):
            calls.append(url)
            return sequence.pop(0) if sequence else {"snapshot": {}}

        state = launcher.wait_for_server(
            "http://127.0.0.1:8765",
            timeout=5,
            interval=0.25,
            probe=fake_probe,
            clock=lambda: next(ticks),
            sleep=lambda _: None,
        )
        self.assertEqual(state, {"snapshot": {}})
        self.assertEqual(len(calls), 3)

    def test_wait_for_server_timeout(self):
        now = {"t": 0.0}

        def clock():
            return now["t"]

        def sleep(delta):
            now["t"] += delta

        state = launcher.wait_for_server(
            "http://127.0.0.1:9999",
            timeout=1.0,
            interval=0.5,
            probe=lambda url: None,
            clock=clock,
            sleep=sleep,
        )
        self.assertIsNone(state)

    def test_probe_server_reads_api_state(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def do_GET(self):  # noqa: N802
                if self.path == "/api/state":
                    body = json.dumps({"snapshot": {"connected": False}, "backend": "mock"}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            state = launcher.probe_server(f"http://127.0.0.1:{port}", timeout=2)
            self.assertEqual(state["backend"], "mock")
            self.assertIsNone(launcher.probe_server(f"http://127.0.0.1:{free_port()}", timeout=0.3))
        finally:
            server.shutdown()
            server.server_close()

    def test_port_in_use(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        port = sock.getsockname()[1]
        try:
            self.assertTrue(launcher.port_in_use("127.0.0.1", port))
        finally:
            sock.close()
        self.assertFalse(launcher.port_in_use("127.0.0.1", free_port()))


class CommandBuilderTests(unittest.TestCase):
    def test_build_server_argv(self):
        argv = launcher.build_server_argv("/venv/python", "auto", "127.0.0.1", 8765, True)
        self.assertEqual(
            argv,
            ["/venv/python", "-m", "a5companion", "--backend", "auto", "--host", "127.0.0.1",
             "--port", "8765", "--allow-write"],
        )
        ro = launcher.build_server_argv("/venv/python", "mock", "127.0.0.1", 8766, False)
        self.assertNotIn("--allow-write", ro)
        self.assertIn("8766", ro)

    def test_build_server_env_sets_pythonpath_socket_and_pidfile(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"A5_STATE_DIR": tmp, "PYTHONPATH": "/existing"}, clear=False):
                os.environ.pop("USBMUXD_SOCKET_ADDRESS", None)
                env = launcher.build_server_env(Path("/repo"), 8765, {"PYTHONPATH": "/existing", "PATH": "/bin"})
                self.assertTrue(env["PYTHONPATH"].startswith("/repo"))
                self.assertIn("/existing", env["PYTHONPATH"])
                self.assertEqual(env["USBMUXD_SOCKET_ADDRESS"], "/var/run/usbmuxd")
                self.assertEqual(env["A5_PID_FILE"], str(Path(tmp) / "server-8765.pid"))

    def test_build_server_env_preserves_explicit_socket(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"A5_STATE_DIR": tmp}, clear=False):
                env = launcher.build_server_env(Path("/repo"), 8765, {"USBMUXD_SOCKET_ADDRESS": "/custom/sock"})
                self.assertEqual(env["USBMUXD_SOCKET_ADDRESS"], "/custom/sock")

    def test_default_python_prefers_venv(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(launcher.default_python(root), sys.executable)
            venv_bin = root / ".venv" / "bin"
            venv_bin.mkdir(parents=True)
            python = venv_bin / "python"
            python.write_text("#!/bin/sh\n")
            python.chmod(0o755)
            self.assertEqual(launcher.default_python(root), str(python))

    def test_parse_args_defaults_and_flags(self):
        args = launcher.parse_args([])
        self.assertEqual(args.host, "127.0.0.1")
        self.assertEqual(args.port, 8765)
        self.assertEqual(args.backend, "auto")
        self.assertFalse(args.read_only)
        self.assertFalse(args.no_window)
        self.assertFalse(args.stop)
        args = launcher.parse_args(["--port", "9000", "--backend", "mock", "--read-only", "--no-window"])
        self.assertEqual(args.port, 9000)
        self.assertEqual(args.backend, "mock")
        self.assertTrue(args.read_only)
        self.assertTrue(args.no_window)
        with self.assertRaises(SystemExit):
            launcher.parse_args(["--backend", "invalid"])

    def test_server_url_formats_ipv6(self):
        self.assertEqual(launcher.server_url("127.0.0.1", 8765), "http://127.0.0.1:8765")
        self.assertEqual(launcher.server_url("::1", 8765), "http://[::1]:8765")

    def test_single_instance_probe_and_pidfile(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"A5_STATE_DIR": tmp}, clear=False):
                self.assertIsNone(launcher.read_pid_file(8765))
                port = free_port()
                pid_path = launcher.pid_file_path(port)
                pid_path.write_text(json.dumps({"pid": 1234, "port": port}), encoding="utf-8")
                self.assertEqual(launcher.read_pid_file(port)["pid"], 1234)
                self.assertIn(tmp, str(launcher.log_file_path(port)))


class LauncherIntegrationTests(unittest.TestCase):
    """Starts a real mock-backed server subprocess on a free port (offline)."""

    def test_start_status_stop_lifecycle_with_mock_backend(self):
        port = free_port()
        with tempfile.TemporaryDirectory() as tmp:
            env_patch = {"A5_STATE_DIR": tmp}
            with patch.dict(os.environ, env_patch, clear=False):
                url = launcher.server_url("127.0.0.1", port)
                self.assertIsNone(launcher.probe_server(url, timeout=0.3))
                info = None
                try:
                    info = launcher.start_server(
                        launcher.project_root(),
                        host="127.0.0.1",
                        port=port,
                        backend="mock",
                        allow_write=False,
                        python_bin=sys.executable,
                        timeout=25.0,
                    )
                    self.assertTrue(info["started"])
                    state = launcher.probe_server(url, timeout=2.0)
                    self.assertIsNotNone(state)
                    self.assertEqual(state["backend"], "mock")
                    self.assertFalse(state["allow_write"])
                    self.assertIn("wizard", state)
                    pid_info = launcher.read_pid_file(port)
                    self.assertIsNotNone(pid_info)
                    self.assertEqual(pid_info["port"], port)
                    # A second launch attempt must be detected as already running.
                    main_rc = launcher.main(["--port", str(port), "--no-window", "--backend", "mock"])
                    self.assertEqual(main_rc, 0)
                    result = launcher.stop_server(port, timeout=8.0)
                    self.assertTrue(result["ok"])
                    info = None
                    self.assertIsNone(launcher.probe_server(url, timeout=0.5))
                    self.assertIsNone(launcher.read_pid_file(port))
                    stop_again = launcher.stop_server(port, timeout=1.0)
                    self.assertTrue(stop_again["ok"])
                    self.assertFalse(stop_again["stopped"])
                finally:
                    if info is not None:
                        launcher.stop_server(port, timeout=4.0)

    def test_main_status_returns_nonzero_when_not_running(self):
        port = free_port()
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"A5_STATE_DIR": tmp}, clear=False):
                self.assertEqual(launcher.main(["--status", "--port", str(port)]), 1)


if __name__ == "__main__":
    unittest.main()
