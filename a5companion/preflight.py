"""Preflight diagnostics for the Windows/WSL USB transport.

Everything here is read-only by default.  Optional fix actions are limited to
an explicit allowlist (restart usbipd, stop Apple Mobile Device service, bind or
attach an Apple device) and validated before execution.

The module is importable and testable on any platform: external commands go
through an injectable ``CommandRunner`` and filesystem probes accept explicit
paths.  In the real deployment (WSL 2 on Windows) the runner invokes Windows
binaries through WSL interop (``usbipd.exe``, ``powershell.exe``).
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Protocol, Sequence

DEFAULT_SOCKET_PATH = "/var/run/usbmuxd"
APPLE_VID = "05ac"

# VID:PID hints seen in normal / DFU / recovery mode on A5 devices.
APPLE_USB_HINTS: Dict[str, Dict[str, str]] = {
    "05ac:12aa": {"kind": "ipod", "mode": "normal", "label": "iPod (mode normal)"},
    "05ac:12ab": {"kind": "ipad", "mode": "normal", "label": "iPad (mode normal)"},
    "05ac:12a8": {"kind": "iphone", "mode": "normal", "label": "iPhone (mode normal)"},
    "05ac:1227": {"kind": "dfu", "mode": "dfu", "label": "Apple DFU"},
    "05ac:1281": {"kind": "recovery", "mode": "recovery", "label": "Apple Recovery"},
}

USBIPD_WINDOWS_CANDIDATES = (
    r"C:\Program Files\usbipd-win\usbipd.exe",
    r"C:\Program Files (x86)\usbipd-win\usbipd.exe",
)
WSL_USBIPD_CANDIDATES = (
    "/mnt/c/Program Files/usbipd-win/usbipd.exe",
    "/mnt/c/Program Files (x86)/usbipd-win/usbipd.exe",
)

AMDS_SERVICE_NAMES = (
    "Apple Mobile Device",
    "AppleMobileDeviceService",
    "Apple Mobile Device Service",
)
USBIPD_SERVICE_NAME = "usbipd"

_BUSID_RE = re.compile(r"^\d+-\d+(?:\.\d+)*$")
_VIDPID_RE = re.compile(r"^[0-9a-fA-F]{4}:[0-9a-fA-F]{4}$")
_STATE_RE = re.compile(
    r"(?P<state>Not shared|Shared(?: \(forced\))?|Attached)\s*$", re.IGNORECASE
)
_SERVICE_STATUS = {
    1: "Stopped",
    2: "StartPending",
    3: "StopPending",
    4: "Running",
    5: "ContinuePending",
    6: "PausePending",
    7: "Paused",
}

FIX_ACTIONS = ("restart_usbipd", "stop_amds", "bind", "attach")


# ---------------------------------------------------------------------------
# Command runner
# ---------------------------------------------------------------------------


@dataclass
class CommandResult:
    argv: List[str]
    returncode: int
    stdout: str = ""
    stderr: str = ""
    available: bool = True
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.available and self.returncode == 0


class CommandRunner(Protocol):
    def run(self, argv: Sequence[str], timeout: Optional[float] = None) -> CommandResult: ...


class SubprocessRunner:
    """Run commands with subprocess; missing binaries are reported, not raised."""

    def __init__(self, timeout: float = 12.0):
        self.timeout = float(timeout)

    def run(self, argv: Sequence[str], timeout: Optional[float] = None) -> CommandResult:
        args = [str(a) for a in argv]
        try:
            proc = subprocess.run(
                args,
                capture_output=True,
                timeout=timeout or self.timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            return CommandResult(args, 127, available=False, error=str(exc))
        except (OSError, subprocess.SubprocessError) as exc:
            return CommandResult(args, 126, available=False, error=str(exc))
        stdout = proc.stdout.decode("utf-8", errors="replace")
        stderr = proc.stderr.decode("utf-8", errors="replace")
        return CommandResult(args, proc.returncode, stdout, stderr)


# ---------------------------------------------------------------------------
# Parsers (pure functions)
# ---------------------------------------------------------------------------


@dataclass
class UsbipdDevice:
    busid: str
    vid_pid: str
    description: str
    state: str
    is_apple: bool
    hint: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "busid": self.busid,
            "vid_pid": self.vid_pid,
            "description": self.description,
            "state": self.state,
            "is_apple": self.is_apple,
            "hint": dict(self.hint),
        }


def apple_usb_hint(vid_pid: str) -> Dict[str, str]:
    key = vid_pid.strip().lower()
    if key in APPLE_USB_HINTS:
        return dict(APPLE_USB_HINTS[key])
    if key.startswith(f"{APPLE_VID}:"):
        return {"kind": "apple", "mode": "unknown", "label": f"Apple ({vid_pid})"}
    return {}


def parse_usbipd_list(output: str) -> List[UsbipdDevice]:
    """Parse ``usbipd list`` output (v4/v5 Connected + Persisted sections)."""
    devices: List[UsbipdDevice] = []
    in_persisted = False
    for raw in (output or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        lower = line.lower()
        if lower.startswith("persisted"):
            in_persisted = True
            continue
        if lower.startswith("connected"):
            in_persisted = False
            continue
        if lower.startswith("guid"):
            in_persisted = True
            continue
        if in_persisted:
            continue
        if lower.startswith("busid") or "vid:pid" in lower:
            continue
        row = line.split(None, 2)
        if len(row) < 3:
            continue
        busid, vid_pid, rest = row[0], row[1], row[2]
        if not _BUSID_RE.match(busid) or not _VIDPID_RE.match(vid_pid):
            continue
        match = _STATE_RE.search(rest)
        if match:
            state = match.group("state").strip()
            description = rest[: match.start()].strip()
        else:
            state = "Unknown"
            description = rest.strip()
        vid_pid = vid_pid.lower()
        is_apple = vid_pid.startswith(f"{APPLE_VID}:")
        devices.append(
            UsbipdDevice(
                busid=busid,
                vid_pid=vid_pid,
                description=description,
                state=state,
                is_apple=is_apple,
                hint=apple_usb_hint(vid_pid),
            )
        )
    return devices


def parse_lsusb(output: str) -> List[Dict[str, str]]:
    """Parse the relevant fields of ``lsusb`` output."""
    devices: List[Dict[str, str]] = []
    pattern = re.compile(
        r"Bus\s+\d+\s+Device\s+\d+:\s+ID\s+([0-9a-fA-F]{4}):([0-9a-fA-F]{4})\s*(.*)$"
    )
    for raw in (output or "").splitlines():
        match = pattern.search(raw.strip())
        if not match:
            continue
        vid, pid, name = match.group(1), match.group(2), match.group(3).strip()
        vid_pid = f"{vid}:{pid}".lower()
        devices.append(
            {
                "vid_pid": vid_pid,
                "name": name,
                "is_apple": vid.lower() == APPLE_VID,
                "hint": apple_usb_hint(vid_pid),
            }
        )
    return devices


def parse_windows_services(output: str) -> List[Dict[str, str]]:
    """Parse PowerShell ``Get-Service ... | ConvertTo-Json`` output."""
    text = (output or "").strip()
    if not text:
        return []
    start = text.find("[")
    obj_start = text.find("{")
    if start == -1 and obj_start == -1:
        return []
    if start != -1 and (obj_start == -1 or start <= obj_start):
        text = text[start:]
    else:
        text = text[obj_start:]
    try:
        data = json.loads(text)
    except ValueError:
        return []
    if isinstance(data, Mapping):
        data = [data]
    if not isinstance(data, list):
        return []
    services: List[Dict[str, str]] = []
    for item in data:
        if not isinstance(item, Mapping):
            continue
        name = str(item.get("Name") or "").strip()
        if not name:
            continue
        raw_status = item.get("Status")
        if isinstance(raw_status, int):
            status = _SERVICE_STATUS.get(raw_status, str(raw_status))
        else:
            status = str(raw_status or "Unknown").strip() or "Unknown"
        services.append({"name": name, "status": status})
    return services


def detect_wsl(env: Optional[Mapping[str, str]] = None) -> bool:
    env = os.environ if env is None else env
    if env.get("WSL_DISTRO_NAME") or env.get("WSL_INTEROP") or env.get("WSLENV"):
        return True
    if os.name == "nt":
        return False
    try:
        with open("/proc/version", "r", encoding="utf-8", errors="ignore") as handle:
            return "microsoft" in handle.read().lower()
    except OSError:
        return False


def _ps_json_services_command() -> List[str]:
    script = (
        "Get-Service | Where-Object { $_.Name -eq 'Apple Mobile Device' "
        "-or $_.Name -eq 'usbipd' -or $_.Name -like 'Apple*Mobile*' } "
        "| Select-Object Name,Status | ConvertTo-Json -Compress"
    )
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]


def _find_usbipd(runner: CommandRunner, env: Mapping[str, str]) -> Optional[str]:
    explicit = env.get("A5_USBIPD") or ""
    if explicit:
        return explicit
    for candidate in ("usbipd.exe", "usbipd"):
        found = shutil.which(candidate)
        if found:
            return found
    if os.name == "nt":
        for path in USBIPD_WINDOWS_CANDIDATES:
            if os.path.exists(path):
                return path
    for path in WSL_USBIPD_CANDIDATES:
        if os.path.exists(path):
            return path
    return "usbipd.exe" if os.name == "nt" else "usbipd"


def _has_pymobiledevice3() -> bool:
    return importlib.util.find_spec("pymobiledevice3") is not None


def _check(
    check_id: str,
    title: str,
    status: str,
    detail: str,
    *,
    fix: Optional[List[str]] = None,
    action: Optional[str] = None,
    busid: Optional[str] = None,
    elevated: bool = False,
) -> Dict[str, Any]:
    return {
        "id": check_id,
        "title": title,
        "status": status,
        "detail": detail,
        "fix": list(fix or []),
        "action": action,
        "busid": busid,
        "elevated": bool(elevated),
    }


def _socket_exists(path: str) -> bool:
    try:
        return stat.S_ISSOCK(os.stat(path).st_mode)
    except OSError:
        return os.path.exists(path)


def _sysfs_apple_devices() -> List[Dict[str, str]]:
    """Fallback USB enumeration through sysfs when lsusb is unavailable."""
    base = "/sys/bus/usb/devices"
    found: List[Dict[str, str]] = []
    try:
        entries = sorted(os.listdir(base))
    except OSError:
        return found
    for entry in entries:
        device_dir = os.path.join(base, entry)
        try:
            with open(os.path.join(device_dir, "idVendor")) as vf:
                vid = vf.read().strip().lower()
            with open(os.path.join(device_dir, "idProduct")) as pf:
                pid = pf.read().strip().lower()
            try:
                with open(os.path.join(device_dir, "product")) as pf:
                    name = pf.read().strip()
            except OSError:
                name = ""
        except OSError:
            continue
        if not vid or not pid:
            continue
        vid_pid = f"{vid}:{pid}"
        found.append(
            {
                "vid_pid": vid_pid,
                "name": name,
                "is_apple": vid == APPLE_VID,
                "hint": apple_usb_hint(vid_pid),
            }
        )
    return found


def _pick_apple_device(devices: Iterable[UsbipdDevice]) -> Optional[UsbipdDevice]:
    apples = [d for d in devices if d.is_apple]
    if not apples:
        return None
    for device in apples:
        if device.state.lower() == "attached" and device.hint.get("mode", "normal") == "normal":
            return device
    for device in apples:
        if device.state.lower() == "attached":
            return device
    return apples[0]


def _attach_argv(usbipd: str, busid: str, distro: Optional[str] = None) -> List[str]:
    argv = [usbipd, "attach", "--wsl", "--busid", busid, "--auto-attach"]
    if distro:
        argv[3:3] = ["--distribution", distro]
    return argv


# ---------------------------------------------------------------------------
# Read-only preflight report
# ---------------------------------------------------------------------------


def run_preflight(
    runner: Optional[CommandRunner] = None,
    *,
    env: Optional[Mapping[str, str]] = None,
    socket_path: Optional[str] = None,
    wsl: Optional[bool] = None,
    backend_name: str = "",
    has_pymobiledevice3: Optional[bool] = None,
    usbipd_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Run all read-only preflight checks and return a JSON-serialisable report."""
    runner = runner or SubprocessRunner()
    env = dict(os.environ if env is None else env)
    is_wsl = detect_wsl(env) if wsl is None else bool(wsl)
    distro = env.get("WSL_DISTRO_NAME") or ""

    socket_path = (
        socket_path
        or env.get("USBMUXD_SOCKET_ADDRESS")
        or DEFAULT_SOCKET_PATH
    )
    # USBMUXD_SOCKET_ADDRESS may be "host:port" for remote helpers; only treat
    # path-like values as Unix sockets.
    socket_probe = socket_path if socket_path.startswith("/") else DEFAULT_SOCKET_PATH

    checks: List[Dict[str, Any]] = []
    usbipd_devices: List[UsbipdDevice] = []
    apple_device: Optional[UsbipdDevice] = None

    # 1. Windows services (usbipd + Apple Mobile Device conflict).
    service_output = ""
    services: List[Dict[str, str]] = []
    services_available = True
    if is_wsl or os.name == "nt":
        result = runner.run(_ps_json_services_command())
        if result.available:
            service_output = result.stdout or ""
            services = parse_windows_services(service_output)
            if not services and result.stderr.strip():
                services_available = False
        else:
            services_available = False
    else:
        services_available = False

    usbipd_service = next(
        (s for s in services if s["name"].lower() == USBIPD_SERVICE_NAME), None
    )
    if usbipd_service:
        if usbipd_service["status"].lower() == "running":
            checks.append(_check(
                "usbipd_service",
                "Service Windows usbipd",
                "ok",
                "Le service usbipd est démarré.",
            ))
        else:
            checks.append(_check(
                "usbipd_service",
                "Service Windows usbipd",
                "fail",
                f"Le service usbipd est à l'état {usbipd_service['status']}.",
                fix=["Redémarrer le service usbipd (droits administrateur) :",
                     "powershell -Command \"Start-Process powershell -Verb RunAs -ArgumentList '-Command','Restart-Service usbipd'\""],
                action="restart_usbipd",
                elevated=True,
            ))
    else:
        detail = (
            "Service usbipd introuvable ou interop Windows indisponible. "
            "Vérifiez que usbipd-win est installé côté Windows."
            if not services_available and (is_wsl or os.name == "nt")
            else "Service usbipd non détecté (usbipd-win installé ?)."
        )
        checks.append(_check(
            "usbipd_service",
            "Service Windows usbipd",
            "warn" if is_wsl or os.name == "nt" else "unknown",
            detail,
            fix=["Installer usbipd-win puis ouvrir un terminal administrateur :",
                 "Restart-Service usbipd"],
            action="restart_usbipd",
            elevated=True,
        ))

    amds = next(
        (s for s in services if s["name"].lower() in {n.lower() for n in AMDS_SERVICE_NAMES}),
        None,
    )
    if amds:
        if amds["status"].lower() == "running":
            checks.append(_check(
                "amds_conflict",
                "Conflit Apple Mobile Device Service",
                "warn",
                "Le service « Apple Mobile Device » est démarré : il peut gêner usbipd/lockdownd. "
                "L'arrêter pendant l'opération (iTunes/Finder/Explorateur peuvent le relancer).",
                fix=["Arrêter le service (droits administrateur) :",
                     "Stop-Service -Name 'Apple Mobile Device' -Force"],
                action="stop_amds",
                elevated=True,
            ))
        else:
            checks.append(_check(
                "amds_conflict",
                "Conflit Apple Mobile Device Service",
                "ok",
                f"Service Apple Mobile Device à l'état {amds['status']} (pas de conflit).",
            ))
    elif services_available or not (is_wsl or os.name == "nt"):
        checks.append(_check(
            "amds_conflict",
            "Conflit Apple Mobile Device Service",
            "ok",
            "Service Apple Mobile Device absent ou arrêté (pas de conflit).",
        ))
    else:
        checks.append(_check(
            "amds_conflict",
            "Conflit Apple Mobile Device Service",
            "unknown",
            "Impossible d'interroger les services Windows depuis cet environnement.",
        ))

    # 2. usbipd device list.
    usbipd = usbipd_path or _find_usbipd(runner, env)
    list_result = runner.run([usbipd, "list"])
    if not list_result.available:
        checks.append(_check(
            "usbipd_device",
            "Appareil Apple visible dans usbipd",
            "warn" if not is_wsl else "fail",
            f"Impossible d'exécuter « {usbipd} list » : {list_result.error or list_result.stderr or 'commande introuvable'}.",
            fix=["Vérifier l'installation de usbipd-win et le chemin A5_USBIPD si besoin."],
        ))
    elif list_result.returncode != 0:
        checks.append(_check(
            "usbipd_device",
            "Appareil Apple visible dans usbipd",
            "fail",
            "usbipd list a échoué : " + (list_result.stderr or list_result.stdout).strip()[:240],
            fix=["Relancer : usbipd list (terminal administrateur si nécessaire)"],
        ))
    else:
        usbipd_devices = parse_usbipd_list(list_result.stdout)
        apple_device = _pick_apple_device(usbipd_devices)
        if apple_device is None:
            checks.append(_check(
                "usbipd_device",
                "Appareil Apple visible dans usbipd",
                "fail",
                "Aucun appareil Apple (VID 05ac) détecté. Vérifiez le câble, le port USB et que l'appareil est allumé.",
                fix=["Débrancher/rebrancher le câble puis relancer : usbipd list"],
            ))
        else:
            busid = apple_device.busid
            state = apple_device.state.lower()
            hint = apple_device.hint.get("label") or apple_device.description
            if state == "attached":
                checks.append(_check(
                    "usbipd_device",
                    "Appareil Apple visible dans usbipd",
                    "ok",
                    f"{hint} attaché à WSL (busid {busid}, {apple_device.vid_pid}).",
                ))
            elif state.startswith("shared"):
                forced = "(forced)" in state
                detail = (
                    f"{hint} (busid {busid}) est « {apple_device.state} » : état bloqué. "
                    "Redémarrer usbipd puis rattacher l'appareil."
                    if forced
                    else f"{hint} (busid {busid}) est partagé mais pas encore attaché à WSL."
                )
                fixes = []
                action = "attach"
                elevated = False
                if forced:
                    fixes += ["Redémarrer le service usbipd (droits administrateur) :",
                              "Restart-Service usbipd"]
                    action = "restart_usbipd"
                    elevated = True
                fixes += ["Rattacher l'appareil (auto-attach pour survivre aux redémarrages) :",
                          f"usbipd attach --wsl --busid {busid} --auto-attach"]
                checks.append(_check(
                    "usbipd_device",
                    "Appareil Apple visible dans usbipd",
                    "fail",
                    detail,
                    fix=fixes,
                    action=action,
                    busid=busid,
                    elevated=elevated,
                ))
            else:
                checks.append(_check(
                    "usbipd_device",
                    "Appareil Apple visible dans usbipd",
                    "fail",
                    f"{hint} (busid {busid}, {apple_device.vid_pid}) n'est pas partagé avec WSL.",
                    fix=[
                        "Partager l'appareil une fois (terminal administrateur) :",
                        f"usbipd bind --busid {busid}",
                        "Puis rattacher à WSL avec auto-attach :",
                        f"usbipd attach --wsl --busid {busid} --auto-attach",
                    ],
                    action="bind",
                    busid=busid,
                    elevated=True,
                ))

    # 3. usbmuxd socket inside WSL.
    if _socket_exists(socket_probe):
        extra = ""
        if socket_path != DEFAULT_SOCKET_PATH and socket_path:
            extra = f" (USBMUXD_SOCKET_ADDRESS={socket_path})"
        checks.append(_check(
            "usbmuxd_socket",
            "Socket usbmuxd dans WSL",
            "ok",
            f"Socket Unix présent : {socket_probe}{extra}.",
        ))
    else:
        checks.append(_check(
            "usbmuxd_socket",
            "Socket usbmuxd dans WSL",
            "fail" if is_wsl else "unknown",
            f"Socket introuvable : {socket_probe}. usbmuxd n'est pas démarré dans WSL.",
            fix=[
                "Démarrer usbmuxd dans WSL :",
                "sudo service usbmuxd restart",
                "# ou : sudo usbmuxd -f",
                "export USBMUXD_SOCKET_ADDRESS=/var/run/usbmuxd",
            ],
        ))

    # 4. WSL USB visibility (lsusb or sysfs).
    usb_devices: List[Dict[str, str]] = []
    lsusb_source = ""
    if wsl is not False:
        lsusb = shutil.which("lsusb")
        if lsusb:
            lsb = runner.run([lsusb])
            if lsb.available and lsb.returncode == 0:
                usb_devices = parse_lsusb(lsb.stdout)
                lsusb_source = "lsusb"
        if not usb_devices and not is_wsl:
            usb_devices = _sysfs_apple_devices()
            lsusb_source = "sysfs"
        elif not usb_devices and is_wsl and lsusb is None:
            usb_devices = _sysfs_apple_devices()
            lsusb_source = "sysfs"

        apple_usb = [d for d in usb_devices if d.get("is_apple")]
        normal = [d for d in apple_usb if d.get("hint", {}).get("mode") == "normal"]
        if normal:
            labels = ", ".join(
                f"{d['vid_pid']} ({d.get('hint', {}).get('label', d.get('name', ''))})"
                for d in normal
            )
            checks.append(_check(
                "wsl_usb_visible",
                "Appareil visible dans WSL",
                "ok",
                f"Appareil Apple en mode normal visible ({labels}).",
            ))
        elif apple_usb:
            labels = ", ".join(d["vid_pid"] for d in apple_usb)
            checks.append(_check(
                "wsl_usb_visible",
                "Appareil visible dans WSL",
                "fail",
                f"Appareil Apple détecté en mode DFU/Récupération ({labels}). "
                "Démarrez iOS en mode normal (écran Hello ou accueil).",
                fix=["Redémarrer l'appareil en mode normal puis relancer le pré-vol."],
            ))
        else:
            attach_hint = (
                f"usbipd attach --wsl --busid {apple_device.busid} --auto-attach"
                if apple_device is not None
                else "usbipd attach --wsl --busid <BUSID> --auto-attach"
            )
            checks.append(_check(
                "wsl_usb_visible",
                "Appareil visible dans WSL",
                "fail" if is_wsl else "unknown",
                "Aucun appareil Apple (VID 05ac) visible dans WSL."
                + (f" Source : {lsusb_source}." if lsusb_source else ""),
                fix=[
                    "Vérifier que l'appareil est attaché à WSL :",
                    attach_hint,
                    "Puis contrôler : lsusb  (attendu : 05ac:12aa ou 05ac:12ab)",
                ],
                action="attach" if apple_device is not None else None,
                busid=apple_device.busid if apple_device is not None else None,
            ))
    else:
        checks.append(_check(
            "wsl_usb_visible",
            "Appareil visible dans WSL",
            "unknown",
            "Environnement WSL non détecté : vérification USB WSL ignorée.",
        ))

    # 5. Python backend availability.
    if has_pymobiledevice3 is None:
        has_pymobiledevice3 = _has_pymobiledevice3()
    if backend_name == "mock":
        checks.append(_check(
            "python_backend",
            "Backend réel pymobiledevice3",
            "info",
            "Mode démo (mock) actif : aucune écriture réelle. "
            + ("pymobiledevice3 est installé pour le mode réel." if has_pymobiledevice3
               else "pymobiledevice3 n'est pas installé dans cet environnement."),
        ))
    elif has_pymobiledevice3:
        checks.append(_check(
            "python_backend",
            "Backend réel pymobiledevice3",
            "ok",
            "Module pymobiledevice3 disponible dans cet interpréteur.",
        ))
    else:
        checks.append(_check(
            "python_backend",
            "Backend réel pymobiledevice3",
            "fail",
            "Module pymobiledevice3 absent de cet interpréteur Python.",
            fix=[
                "Installer la dépendance dans WSL (non automatique) :",
                "python3 -m pip install -r requirements.txt",
            ],
        ))

    failures = sum(1 for c in checks if c["status"] == "fail")
    warnings = sum(1 for c in checks if c["status"] == "warn")
    return {
        "ok": failures == 0,
        "has_warnings": warnings > 0,
        "failures": failures,
        "warnings": warnings,
        "checks": checks,
        "devices": [d.to_dict() for d in usbipd_devices],
        "apple_device": apple_device.to_dict() if apple_device is not None else None,
        "environment": {
            "wsl": is_wsl,
            "distro": distro,
            "socket_path": socket_probe,
            "backend": backend_name or "unknown",
            "usbipd_path": usbipd,
        },
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


# ---------------------------------------------------------------------------
# Allowlisted fix actions
# ---------------------------------------------------------------------------


def _validate_busid(busid: Optional[str]) -> str:
    if not busid or not _BUSID_RE.match(str(busid).strip()):
        raise ValueError("Identifiant de bus USB invalide (attendu : X-Y ou X-Y.Z).")
    return str(busid).strip()


def build_fix_command(
    action: str,
    *,
    busid: Optional[str] = None,
    distro: Optional[str] = None,
    usbipd_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Return the validated command plan for an allowlisted fix action."""
    usbipd = usbipd_path or "usbipd.exe"
    if action not in FIX_ACTIONS:
        raise ValueError(f"Action de correction non autorisée : {action}")
    if action == "restart_usbipd":
        return {
            "action": action,
            "elevated": True,
            "windows": True,
            "ps_command": "Restart-Service -Name usbipd -Force",
            "display": "Restart-Service -Name usbipd -Force (UAC)",
            "busid": None,
        }
    if action == "stop_amds":
        return {
            "action": action,
            "elevated": True,
            "windows": True,
            "ps_command": "Stop-Service -Name 'Apple Mobile Device' -Force -ErrorAction SilentlyContinue",
            "display": "Stop-Service -Name 'Apple Mobile Device' -Force (UAC)",
            "busid": None,
        }
    busid = _validate_busid(busid)
    if action == "bind":
        return {
            "action": action,
            "elevated": True,
            "windows": True,
            "exe": usbipd,
            "args": ["bind", "--busid", busid],
            "display": f"usbipd bind --busid {busid} (UAC)",
            "busid": busid,
        }
    argv = _attach_argv(usbipd, busid, distro)
    return {
        "action": action,
        "elevated": False,
        "windows": False,
        "argv": argv,
        "display": " ".join(argv),
        "busid": busid,
    }


def execute_fix(
    action: str,
    runner: Optional[CommandRunner] = None,
    *,
    busid: Optional[str] = None,
    distro: Optional[str] = None,
    usbipd_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute an allowlisted preflight fix through the command runner."""
    runner = runner or SubprocessRunner()
    plan = build_fix_command(
        action, busid=busid, distro=distro, usbipd_path=usbipd_path
    )
    if plan["elevated"]:
        if "ps_command" in plan:
            inner_args = f"'-NoProfile','-Command','{plan['ps_command']}'"
        else:
            exe = plan["exe"].replace("'", "''")
            args = ",".join(f"'{arg}'" for arg in plan["args"])
            inner_args = f"'{exe}',{args}"
        ps = (
            "Start-Process -FilePath 'powershell.exe' -Verb RunAs -Wait "
            f"-ArgumentList {inner_args}"
        )
        argv = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps]
    else:
        argv = list(plan["argv"])
    result = runner.run(argv, timeout=90.0)
    ok = result.available and result.returncode == 0
    message = plan["display"]
    if not ok:
        detail = (result.stderr or result.stdout or result.error or "").strip()
        message = f"Échec de « {plan['display']} »" + (f" : {detail[:300]}" if detail else "")
    elif plan["elevated"]:
        message = f"Action demandée (fenêtre UAC) : {plan['display']}"
    return {
        "ok": ok,
        "action": action,
        "busid": plan.get("busid"),
        "message": message,
        "display": plan["display"],
        "returncode": result.returncode,
        "stdout": result.stdout[-2000:],
        "stderr": result.stderr[-2000:],
    }
