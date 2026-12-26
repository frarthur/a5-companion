"""One-click desktop launcher for A5 Companion.

Runs inside WSL (or any POSIX host), starts the local server as a single
instance, waits for ``/api/state``, then opens a dedicated browser *app
window* on Windows through WSL interop (Edge/Chrome ``--app=``) or falls back
to the default browser.  All external effects (process spawning, browser
lookup) are injectable for offline tests.

Usage (WSL)::

    .venv/bin/python -m a5companion.launch            # start + app window
    .venv/bin/python -m a5companion.launch --stop     # stop the server
    .venv/bin/python -m a5companion.launch --status   # JSON status
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
DEFAULT_BACKEND = "auto"
APP_WINDOW_SIZE = "1200,860"

WINDOWS_BROWSER_CANDIDATES = (
    "/mnt/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "/mnt/c/Program Files/Microsoft/Edge/Application/msedge.exe",
    "/mnt/c/Program Files/Google/Chrome/Application/chrome.exe",
    "/mnt/c/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "/mnt/c/Program Files/BraveSoftware/Brave-Browser/Application/brave.exe",
)


def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def state_dir() -> Path:
    override = os.environ.get("A5_STATE_DIR")
    path = Path(override) if override else Path.home() / ".cache" / "a5companion"
    return path


def ensure_state_dir() -> Path:
    directory = state_dir()
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def server_url(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> str:
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}:{port}"


def pid_file_path(port: int = DEFAULT_PORT) -> Path:
    return state_dir() / f"server-{port}.pid"


def log_file_path(port: int = DEFAULT_PORT) -> Path:
    return state_dir() / f"server-{port}.log"


def profile_dir_path() -> Path:
    return state_dir() / "browser-profile"


def probe_server(url: str, timeout: float = 1.0) -> Optional[Dict[str, Any]]:
    """Return parsed ``/api/state`` if an A5 Companion server answers."""
    try:
        request = urllib.request.Request(f"{url.rstrip('/')}/api/state", headers={"Cache-Control": "no-store"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                return None
            data = json.loads(response.read().decode("utf-8"))
            return data if isinstance(data, dict) and "snapshot" in data else None
    except (urllib.error.URLError, OSError, ValueError, TimeoutError):
        return None


def wait_for_server(
    url: str,
    timeout: float = 30.0,
    interval: float = 0.25,
    *,
    probe: Callable[[str], Optional[Dict[str, Any]]] = probe_server,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> Optional[Dict[str, Any]]:
    deadline = clock() + float(timeout)
    while True:
        state = probe(url)
        if state is not None:
            return state
        if clock() >= deadline:
            return None
        sleep(interval)


def port_in_use(host: str, port: int, timeout: float = 0.4) -> bool:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((host, int(port))) == 0


def choose_browser(
    candidates: Optional[Sequence[str]] = None,
    *,
    exists: Callable[[str], bool] = lambda path: os.path.isfile(path),
    env: Optional[Mapping[str, str]] = None,
) -> Optional[str]:
    """Pick an installed Chromium browser that supports ``--app=`` windows."""
    env = os.environ if env is None else env
    override = env.get("A5_BROWSER")
    if override and exists(override):
        return override
    for candidate in candidates or WINDOWS_BROWSER_CANDIDATES:
        if exists(candidate):
            return candidate
    return None


def app_window_argv(browser: str, url: str, profile_dir: str | os.PathLike[str]) -> List[str]:
    return [
        browser,
        f"--app={url}",
        f"--window-size={APP_WINDOW_SIZE}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
    ]


def default_browser_argv(
    url: str,
    *,
    which: Callable[[str], Optional[str]] = shutil.which,
) -> List[str]:
    if which("powershell.exe"):
        return [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            f"Start-Process '{url}'",
        ]
    if which("wslview"):
        return ["wslview", url]
    return ["xdg-open", url]


def open_app_window(
    url: str,
    *,
    runner: Optional[Callable[..., Any]] = None,
    exists: Callable[[str], bool] = lambda path: os.path.isfile(path),
    which: Callable[[str], Optional[str]] = shutil.which,
    env: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Open the dedicated app window (or default browser) and return the method."""
    runner = runner or (lambda argv, **kwargs: subprocess.Popen(argv, **kwargs))
    browser = choose_browser(exists=exists, env=env)
    profile = str(profile_dir_path())
    if browser:
        argv = app_window_argv(browser, url, profile)
        method = "app-window"
    else:
        argv = default_browser_argv(url, which=which)
        method = "default-browser"
    try:
        runner(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return {"ok": True, "method": method, "argv": argv}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "method": method, "argv": argv, "error": str(exc)}


def default_python(root: Optional[Path] = None) -> str:
    root = root or project_root()
    venv_python = root / ".venv" / "bin" / "python"
    if venv_python.exists() and os.access(venv_python, os.X_OK):
        return str(venv_python)
    return sys.executable


def build_server_argv(
    python_bin: str,
    backend: str,
    host: str,
    port: int,
    allow_write: bool,
) -> List[str]:
    argv = [
        python_bin,
        "-m",
        "a5companion",
        "--backend",
        backend,
        "--host",
        host,
        "--port",
        str(port),
    ]
    if allow_write:
        argv.append("--allow-write")
    return argv


def build_server_env(
    root: Path,
    port: int,
    base_env: Optional[Mapping[str, str]] = None,
) -> Dict[str, str]:
    env = dict(os.environ if base_env is None else base_env)
    root_text = str(root)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = root_text if not existing else f"{root_text}{os.pathsep}{existing}"
    # WSL usbmuxd uses the local Unix socket; avoid pymobiledevice3 remote helper default.
    env.setdefault("USBMUXD_SOCKET_ADDRESS", "/var/run/usbmuxd")
    env["A5_PID_FILE"] = str(pid_file_path(port))
    return env


def read_pid_file(port: int) -> Optional[Dict[str, Any]]:
    path = pid_file_path(port)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def _read_log_tail(path: Path, limit: int = 30) -> str:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-limit:])
    except OSError:
        return ""


def start_server(
    root: Path,
    *,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    backend: str = DEFAULT_BACKEND,
    allow_write: bool = True,
    python_bin: Optional[str] = None,
    timeout: float = 30.0,
    runner: Optional[Callable[..., Any]] = None,
) -> Dict[str, Any]:
    """Start the server detached, wait until healthy, return its info."""
    root = Path(root)
    python_bin = python_bin or default_python(root)
    ensure_state_dir()
    log_path = log_file_path(port)
    argv = build_server_argv(python_bin, backend, host, port, allow_write)
    env = build_server_env(root, port)
    log_handle = open(log_path, "ab")
    runner = runner or subprocess.Popen
    try:
        proc = runner(
            argv,
            cwd=str(root),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except Exception as exc:  # noqa: BLE001
        log_handle.close()
        raise RuntimeError(f"Impossible de lancer le serveur : {exc}") from exc
    finally:
        try:
            log_handle.close()
        except Exception:
            pass

    url = server_url(host, port)
    state = wait_for_server(url, timeout=timeout)
    if state is None:
        tail = _read_log_tail(log_path)
        try:
            proc.terminate()
        except Exception:
            pass
        raise RuntimeError(
            f"Le serveur n'a pas répondu sur {url} après {timeout:.0f}s."
            + (f"\nDernières lignes du journal ({log_path}) :\n{tail}" if tail else "")
        )
    # Fallback pid file in case the server could not write its own.
    pid_path = pid_file_path(port)
    if not pid_path.exists():
        try:
            pid_path.write_text(
                json.dumps({"pid": proc.pid, "host": host, "port": port, "url": url}),
                encoding="utf-8",
            )
        except OSError:
            pass
    return {
        "started": True,
        "pid": getattr(proc, "pid", None),
        "host": host,
        "port": port,
        "url": url,
        "backend": backend,
        "allow_write": allow_write,
        "log_path": str(log_path),
        "pid_file": str(pid_path),
    }


def _default_post(url: str, timeout: float = 2.0) -> bool:
    try:
        request = urllib.request.Request(
            f"{url.rstrip('/')}/api/shutdown",
            data=b"{}",
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return 200 <= response.status < 300
    except (urllib.error.URLError, OSError, TimeoutError):
        return False


def stop_server(
    port: int = DEFAULT_PORT,
    host: str = DEFAULT_HOST,
    *,
    timeout: float = 6.0,
    post: Callable[[str], bool] = _default_post,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Dict[str, Any]:
    """Stop the running server via /api/shutdown then pid fallback."""
    url = server_url(host, port)
    info = read_pid_file(port)
    pid = info.get("pid") if info else None
    running = probe_server(url, timeout=0.6) is not None
    if not running and not (pid and _pid_alive(int(pid))):
        try:
            pid_file_path(port).unlink()
        except OSError:
            pass
        return {"ok": True, "stopped": False, "message": "Aucun serveur A5 Companion en cours."}

    post(url)
    deadline = clock() + float(timeout)
    while clock() < deadline:
        if probe_server(url, timeout=0.4) is None:
            break
        sleep(0.2)

    still_running = probe_server(url, timeout=0.4) is not None
    if still_running and pid:
        try:
            os.kill(int(pid), signal.SIGTERM)
            sleep(0.5)
            still_running = probe_server(url, timeout=0.4) is not None
            if still_running and _pid_alive(int(pid)):
                os.kill(int(pid), signal.SIGKILL)
                sleep(0.2)
                still_running = probe_server(url, timeout=0.4) is not None
        except OSError:
            pass
    try:
        pid_file_path(port).unlink()
    except OSError:
        pass
    ok = not still_running
    return {
        "ok": ok,
        "stopped": ok,
        "message": "Serveur arrêté." if ok else "Le serveur n'a pas pu être arrêté.",
    }


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="a5-companion-launch",
        description="Lanceur bureau A5 Companion (serveur local + fenêtre application).",
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help="Adresse locale d'écoute (défaut 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Port local (défaut 8765)")
    parser.add_argument(
        "--backend",
        choices=["auto", "mock", "pymobiledevice3", "real"],
        default=DEFAULT_BACKEND,
        help="Backend (auto = pymobiledevice3 si installé, sinon mock)",
    )
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="Démarre en lecture seule (par défaut le lanceur autorise l'écriture, avec confirmation UI)",
    )
    parser.add_argument("--no-window", action="store_true", help="Ne pas ouvrir de fenêtre navigateur")
    parser.add_argument("--stop", action="store_true", help="Arrêter le serveur en cours")
    parser.add_argument("--status", action="store_true", help="Afficher l'état du serveur (JSON)")
    parser.add_argument("--python", default="", help="Interpréteur Python à utiliser pour le serveur")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print("Erreur : le lanceur n'écoute que sur une adresse locale (127.0.0.1).", file=sys.stderr)
        return 2
    port = int(args.port)
    if not (1 <= port <= 65535):
        print("Erreur : port invalide.", file=sys.stderr)
        return 2

    if args.stop:
        result = stop_server(port, args.host)
        print(result["message"])
        return 0 if result["ok"] else 1

    url = server_url(args.host, port)
    state = probe_server(url)
    if args.status:
        info = read_pid_file(port) or {}
        print(json.dumps({
            "running": state is not None,
            "url": url,
            "pid": info.get("pid"),
            "backend": (state or {}).get("backend"),
            "allow_write": (state or {}).get("allow_write"),
        }, ensure_ascii=False, indent=2))
        return 0 if state is not None else 1

    if state is not None:
        print(f"Serveur déjà lancé (instance unique) : {url}")
        if not args.no_window:
            opened = open_app_window(url)
            print(f"Fenêtre : {opened['method']}")
        return 0

    if port_in_use(args.host, port):
        print(
            f"Erreur : le port {port} sur {args.host} est déjà utilisé par un autre programme. "
            f"Utilisez --port {port + 1}.",
            file=sys.stderr,
        )
        return 2

    backend = "pymobiledevice3" if args.backend == "real" else args.backend
    try:
        info = start_server(
            project_root(),
            host=args.host,
            port=port,
            backend=backend,
            allow_write=not args.read_only,
            python_bin=args.python or None,
        )
    except RuntimeError as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1

    print(f"A5 Companion démarré : {info['url']} (backend {backend}, journal {info['log_path']})")
    if not args.no_window:
        opened = open_app_window(info["url"])
        if opened["ok"]:
            print(f"Fenêtre ouverte ({opened['method']}).")
        else:
            print(
                f"Impossible d'ouvrir la fenêtre ({opened.get('error')}) : ouvrez {info['url']} dans votre navigateur.",
                file=sys.stderr,
            )
    print("Pour arrêter le serveur : A5-Companion-Stop.bat ou python -m a5companion.launch --stop")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
