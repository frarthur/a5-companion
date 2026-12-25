"""Minimal local web UI server using only the Python standard library."""

from __future__ import annotations

import asyncio
import json
import mimetypes
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from a5companion.controller import AppController

STATIC_DIR = Path(__file__).resolve().parent / "static"


def make_handler(controller: AppController):
    class Handler(BaseHTTPRequestHandler):
        server_version = "A5Companion/0.1"

        def log_message(self, fmt, *args):  # noqa: N802
            return

        def _json(self, payload, status=HTTPStatus.OK):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _file(self, path: Path):
            if not path.is_file():
                self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
                return
            body = path.read_bytes()
            ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                self._file(STATIC_DIR / "index.html")
            elif path == "/static/app.js":
                self._file(STATIC_DIR / "app.js")
            elif path == "/static/style.css":
                self._file(STATIC_DIR / "style.css")
            elif path == "/api/state":
                self._json(controller.public_state())
            else:
                self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

        def do_POST(self):  # noqa: N802
            path = urlparse(self.path).path
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                data = json.loads(raw.decode("utf-8") or "{}")
            except Exception:
                data = {}

            if path == "/api/scan":
                try:
                    state = asyncio.run(controller.scan())
                    self._json(state)
                except Exception as exc:
                    self._json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/hacktivate":
                if not controller.allow_write:
                    self._json(
                        {"error": "Read-only mode: restart with --allow-write to enable device writes."},
                        HTTPStatus.FORBIDDEN,
                    )
                    return
                if controller.public_state().get("busy"):
                    self._json({"error": "An operation is already running."}, HTTPStatus.CONFLICT)
                    return
                def worker():
                    try:
                        asyncio.run(controller.hacktivate())
                    except Exception as exc:
                        controller.log(f"Hacktivation error: {exc}", "error")
                threading.Thread(target=worker, daemon=True).start()
                self._json({"started": True, **controller.public_state()}, HTTPStatus.ACCEPTED)
                return

            if path == "/api/mock/scenario":
                try:
                    controller.set_mock_scenario(str(data.get("scenario", "")))
                    asyncio.run(controller.scan())
                    self._json(controller.public_state())
                except Exception as exc:
                    self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    return Handler


def run_server(controller: AppController, host: str = "127.0.0.1", port: int = 8765) -> None:
    server = ThreadingHTTPServer((host, port), make_handler(controller))
    print(f"A5 Companion UI: http://{host}:{port}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        server.server_close()
