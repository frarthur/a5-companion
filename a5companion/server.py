"""Local web UI + JSON API server using only the Python standard library."""

from __future__ import annotations

import json
import mimetypes
import os
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, urlparse

from a5companion import __version__
from a5companion.controller import AppController
from a5companion.ipa import MAX_IPA_BYTES
from a5companion.preflight import FIX_ACTIONS

STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_FILES = {
    "app.js": "text/javascript; charset=utf-8",
    "style.css": "text/css; charset=utf-8",
    "favicon.svg": "image/svg+xml",
}
MAX_JSON_BODY = 2 * 1024 * 1024


def make_handler(
    controller: AppController,
    shutdown_callback: Optional[Callable[[], None]] = None,
):
    class Handler(BaseHTTPRequestHandler):
        server_version = f"A5Companion/{__version__}"

        def log_message(self, fmt, *args):  # noqa: N802
            return

        # ------------------------------------------------------------------
        # Response helpers
        # ------------------------------------------------------------------
        def _json(self, payload: Any, status: HTTPStatus = HTTPStatus.OK):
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
            if path.suffix == ".js":
                ctype = "text/javascript; charset=utf-8"
            elif path.suffix == ".css":
                ctype = "text/css; charset=utf-8"
            elif path.suffix == ".svg":
                ctype = "image/svg+xml"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length <= 0:
                return {}
            if length > MAX_JSON_BODY:
                raise ValueError("Corps JSON trop volumineux.")
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8") or "{}")
            except Exception:
                return {}
            return data if isinstance(data, dict) else {}

        # ------------------------------------------------------------------
        # GET
        # ------------------------------------------------------------------
        def do_GET(self):  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            if path in ("/", "/index.html"):
                self._file(STATIC_DIR / "index.html")
            elif path.startswith("/static/"):
                name = path[len("/static/"):]
                if name not in STATIC_FILES or "/" in name or "\\" in name:
                    self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
                    return
                self._file(STATIC_DIR / name)
            elif path == "/favicon.ico":
                self._file(STATIC_DIR / "favicon.svg")
            elif path == "/api/state":
                self._json(controller.public_state())
            elif path == "/api/preflight":
                controller.refresh_preflight()
                self._json(controller.public_state())
            elif path == "/api/diagnostics":
                self._json(controller.diagnostics())
            elif path == "/api/version":
                self._json({"version": __version__})
            else:
                self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

        # ------------------------------------------------------------------
        # POST
        # ------------------------------------------------------------------
        def do_POST(self):  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            # Streaming upload endpoint: raw IPA bytes (not JSON).
            if path == "/api/ipa/upload":
                self._handle_ipa_upload(parsed.query)
                return

            try:
                data = self._read_json()
            except ValueError as exc:
                self._json({"error": str(exc)}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
                return

            if path == "/api/scan":
                try:
                    state = _run(controller.scan())
                    self._json(state)
                except Exception as exc:  # noqa: BLE001
                    self._json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/jailbreak/refresh":
                try:
                    state = _run(controller.scan())
                    self._json(state)
                except Exception as exc:  # noqa: BLE001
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
                        _run(controller.hacktivate())
                    except Exception as exc:  # noqa: BLE001
                        controller.log(f"Erreur hacktivation : {exc}", "error")

                threading.Thread(target=worker, daemon=True).start()
                self._json({"started": True, **controller.public_state()}, HTTPStatus.ACCEPTED)
                return

            if path in ("/api/preflight/refresh", "/api/preflight"):
                controller.refresh_preflight()
                self._json(controller.public_state())
                return

            if path == "/api/preflight/fix":
                action = str(data.get("action") or "")
                if action not in FIX_ACTIONS:
                    self._json(
                        {"error": f"Action de correction non autorisée : {action or '(vide)'}"},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                try:
                    result = controller.run_fix(action, busid=data.get("busid"))
                    self._json(result)
                except ValueError as exc:
                    self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                except Exception as exc:  # noqa: BLE001
                    self._json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/ipa/inspect":
                try:
                    controller.set_ipa_path(str(data.get("path") or ""))
                    self._json(controller.public_state())
                except ValueError as exc:
                    self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/ipa/cleanup":
                self._json(controller.cleanup_ipa())
                return

            if path == "/api/ipa/install":
                if not controller.allow_write:
                    self._json(
                        {"error": "Read-only mode: restart with --allow-write to enable IPA transfer."},
                        HTTPStatus.FORBIDDEN,
                    )
                    return
                if controller.public_state().get("busy"):
                    self._json({"error": "An operation is already running."}, HTTPStatus.CONFLICT)
                    return
                install = bool(data.get("install", True))
                cleanup = bool(data.get("cleanup", True))

                def install_worker():
                    try:
                        _run(controller.install_ipa(install=install, cleanup=cleanup))
                    except Exception as exc:  # noqa: BLE001
                        controller.log(f"Erreur installation IPA : {exc}", "error")

                threading.Thread(target=install_worker, daemon=True).start()
                self._json({"started": True, **controller.public_state()}, HTTPStatus.ACCEPTED)
                return

            if path == "/api/mock/scenario":
                try:
                    controller.set_mock_scenario(str(data.get("scenario", "")))
                    _run(controller.scan())
                    self._json(controller.public_state())
                except Exception as exc:  # noqa: BLE001
                    self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/shutdown":
                if shutdown_callback is None:
                    self._json({"error": "Arrêt non pris en charge par ce serveur."}, HTTPStatus.SERVICE_UNAVAILABLE)
                    return
                self._json({"ok": True, "stopping": True})
                try:
                    shutdown_callback()
                except Exception:  # noqa: BLE001
                    pass
                return

            self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

        def _handle_ipa_upload(self, query: str):
            params = parse_qs(query)
            filename = (params.get("filename") or ["app.ipa"])[0]
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length <= 0:
                self._json({"error": "Fichier IPA vide ou taille manquante."}, HTTPStatus.BAD_REQUEST)
                return
            if length > MAX_IPA_BYTES:
                self._json({"error": "Fichier IPA trop volumineux (limite 1 Gio)."}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
                return
            try:
                controller.upload_ipa_stream(filename, self.rfile, length)
                self._json(controller.public_state())
            except ValueError as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            except Exception as exc:  # noqa: BLE001
                self._json({"error": f"Échec du téléversement : {exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)

    return Handler


def _run(coro):
    """Run a coroutine from a worker thread (each HTTP request has its own loop)."""
    import asyncio

    return asyncio.run(coro)


class CompanionHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _write_pid_file(host: str, port: int) -> Optional[Path]:
    pid_path = os.environ.get("A5_PID_FILE")
    if not pid_path:
        return None
    path = Path(pid_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"pid": os.getpid(), "host": host, "port": port}),
            encoding="utf-8",
        )
        return path
    except OSError:
        return None


def run_server(controller: AppController, host: str = "127.0.0.1", port: int = 8765) -> None:
    server_ref: dict = {}

    def _shutdown() -> None:
        srv = server_ref.get("server")
        if srv is not None:
            threading.Thread(target=srv.shutdown, daemon=True).start()

    try:
        server = CompanionHTTPServer((host, port), make_handler(controller, _shutdown))
    except OSError as exc:
        raise SystemExit(
            f"Impossible d'écouter sur http://{host}:{port} ({exc}). "
            "Le port est peut-être déjà utilisé : choisissez --port 8766."
        ) from exc
    server_ref["server"] = server
    pid_file = _write_pid_file(host, int(port))
    print(f"A5 Companion {__version__} — interface : http://{host}:{port}", flush=True)
    print("Ctrl+C pour arrêter.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nArrêt.", flush=True)
    finally:
        server.server_close()
        if pid_file is not None:
            try:
                pid_file.unlink()
            except OSError:
                pass
