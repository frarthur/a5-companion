"""Application controller: backend orchestration, audit log, workflow state."""

from __future__ import annotations

import os
import threading
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO, Callable, Dict, Optional

from a5companion import __version__
from a5companion.backends.mock import SCENARIOS
from a5companion.ipa import (
    MAX_IPA_BYTES,
    device_documents_path,
    sanitize_ipa_filename,
    validate_ipa_file,
)
from a5companion.jailbreak import build_jailbreak_state
from a5companion.models import ActivationState, DeviceMode, DeviceSnapshot, LogEntry
from a5companion.preflight import CommandRunner, execute_fix, run_preflight
from a5companion.state_machine import build_workflow
from a5companion.wizard import build_wizard, hacktivation_progress, public_notes


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class AppController:
    def __init__(
        self,
        backend,
        allow_write: bool = False,
        max_logs: int = 200,
        *,
        preflight_runner: Optional[CommandRunner] = None,
        preflight_fn: Optional[Callable[..., Dict[str, Any]]] = None,
        ipa_workdir: Optional[str | os.PathLike[str]] = None,
    ):
        self.backend = backend
        self.allow_write = bool(allow_write)
        self._lock = threading.RLock()
        self._logs: deque[LogEntry] = deque(maxlen=max_logs)
        self._snapshot = DeviceSnapshot(backend=getattr(backend, "name", "unknown"))
        self._steps = build_workflow(self._snapshot, self.allow_write)
        self._busy = False
        self._last_error = ""
        self._preflight: Optional[Dict[str, Any]] = None
        self._last_fix: Optional[Dict[str, Any]] = None
        self._preflight_runner = preflight_runner
        self._preflight_fn = preflight_fn or run_preflight
        self._ipa: Optional[Dict[str, Any]] = None
        self._ipa_local_path = ""
        self._last_install: Optional[Dict[str, Any]] = None
        default_ipa_dir = os.environ.get("A5_IPA_DIR") or (
            Path.home() / ".cache" / "a5companion" / "ipa"
        )
        self._ipa_workdir = Path(ipa_workdir) if ipa_workdir else Path(default_ipa_dir)

    # ------------------------------------------------------------------
    # Logging
    # ------------------------------------------------------------------
    def log(self, message: str, level: str = "info") -> None:
        entry = LogEntry(
            timestamp=datetime.now(timezone.utc).strftime("%H:%M:%S"),
            level=level,
            message=message,
        )
        with self._lock:
            self._logs.append(entry)

    def _refresh_steps(self) -> None:
        self._steps = build_workflow(self._snapshot, self.allow_write)

    # ------------------------------------------------------------------
    # Public state
    # ------------------------------------------------------------------
    def public_state(self) -> Dict[str, Any]:
        with self._lock:
            logs = [entry.to_dict() for entry in list(self._logs)[-80:]]
            all_logs = [entry.to_dict() for entry in list(self._logs)]
            state: Dict[str, Any] = {
                "version": __version__,
                "snapshot": self._snapshot.to_public_dict(),
                "steps": [step.to_dict() for step in self._steps],
                "notes": public_notes(),
                "allow_write": self.allow_write,
                "busy": self._busy,
                "last_error": self._last_error,
                "backend": getattr(self.backend, "name", "unknown"),
                "logs": logs,
                "mock_scenarios": sorted(SCENARIOS) if hasattr(self.backend, "set_scenario") else [],
                "preflight": self._preflight,
                "last_fix": self._last_fix,
                "ipa": self._ipa,
                "last_install": self._last_install,
                "jailbreak": build_jailbreak_state(self._snapshot),
                "progress": hacktivation_progress(all_logs, self._snapshot),
            }
            state["wizard"] = build_wizard(state)
            return state

    # ------------------------------------------------------------------
    # Preflight
    # ------------------------------------------------------------------
    def refresh_preflight(self) -> Dict[str, Any]:
        try:
            report = self._preflight_fn(
                runner=self._preflight_runner,
                backend_name=getattr(self.backend, "name", ""),
            )
        except Exception as exc:  # noqa: BLE001 - report failure to UI
            report = {
                "ok": False,
                "has_warnings": True,
                "failures": 1,
                "warnings": 0,
                "checks": [{
                    "id": "preflight_error",
                    "title": "Pré-vol",
                    "status": "fail",
                    "detail": f"Erreur pendant le pré-vol : {exc}",
                    "fix": [],
                    "action": None,
                    "busid": None,
                    "elevated": False,
                }],
                "devices": [],
                "apple_device": None,
                "environment": {
                    "wsl": False,
                    "distro": "",
                    "socket_path": "",
                    "backend": getattr(self.backend, "name", ""),
                    "usbipd_path": "",
                },
                "generated_at": _now_iso(),
            }
        with self._lock:
            self._preflight = report
        status = "prêt" if report.get("ok") else f"{report.get('failures', 0)} échec(s)"
        self.log(
            f"Pré-vol terminé : {status}, {report.get('warnings', 0)} avertissement(s).",
            "info" if report.get("ok") else "warn",
        )
        return report

    def run_fix(self, action: str, busid: Optional[str] = None) -> Dict[str, Any]:
        env = (self._preflight or {}).get("environment") or {}
        usbipd_path = env.get("usbipd_path") or None
        distro = env.get("distro") or None
        self.log(f"Action de correction demandée : {action}" + (f" (busid {busid})" if busid else ""))
        result = execute_fix(
            action,
            runner=self._preflight_runner,
            busid=busid,
            distro=distro,
            usbipd_path=usbipd_path,
        )
        with self._lock:
            self._last_fix = {**result, "timestamp": _now_iso()}
        self.log(
            result.get("message") or f"Action {action} terminée",
            "info" if result.get("ok") else "error",
        )
        report = self.refresh_preflight()
        return {"result": result, "preflight": report, "state": self.public_state()}

    # ------------------------------------------------------------------
    # Device actions
    # ------------------------------------------------------------------
    async def scan(self) -> Dict[str, Any]:
        self.log("Scan de l'état de l'appareil...")
        try:
            snapshot = await self.backend.probe()
        except Exception as exc:
            with self._lock:
                self._last_error = str(exc)
                self._snapshot = DeviceSnapshot(
                    connected=False,
                    backend=getattr(self.backend, "name", "unknown"),
                    note=str(exc),
                )
                self._refresh_steps()
            self.log(f"Échec du scan : {exc}", "error")
            return self.public_state()

        with self._lock:
            self._snapshot = snapshot
            self._last_error = ""
            self._refresh_steps()
        if snapshot.connected:
            self.log(
                f"Appareil : {snapshot.product_type} iOS {snapshot.product_version} "
                f"(CPID 0x{snapshot.cpid:04X}, état={snapshot.activation_state})"
            )
        else:
            self.log(snapshot.note or "Aucun appareil détecté", "warn")
        return self.public_state()

    async def hacktivate(self) -> Dict[str, Any]:
        if not self.allow_write:
            raise PermissionError("Device writes are disabled (start with --allow-write)")
        with self._lock:
            if self._busy:
                raise RuntimeError("Another operation is already running")
            snap = self._snapshot
            if not snap.connected:
                raise RuntimeError("No device connected")
            if not snap.is_target_model:
                raise RuntimeError("Local hacktivation currently targets A5 S5L8942 only")
            if snap.mode != DeviceMode.NORMAL.value:
                raise RuntimeError("Device must be in normal mode (booted iOS)")
            if not snap.is_supported_ios:
                raise RuntimeError("iOS outside the tested range (9.3.5 / 9.3.6)")
            if snap.activation_state == ActivationState.ACTIVATED.value:
                self.log("L'appareil est déjà activé localement ; aucune action nécessaire.")
                return self.public_state()
            self._busy = True
            self._last_error = ""

        self.log("Hacktivation locale demandée.")
        try:
            snapshot = await self.backend.hacktivate(lambda msg: self.log(msg, "action"))
            with self._lock:
                self._snapshot = snapshot
                self._refresh_steps()
            self.log("Commande d'hacktivation locale terminée.")
        except Exception as exc:
            with self._lock:
                self._last_error = str(exc)
            self.log(f"Échec de l'hacktivation : {exc}", "error")
        finally:
            with self._lock:
                self._busy = False
        return self.public_state()

    # ------------------------------------------------------------------
    # IPA handling
    # ------------------------------------------------------------------
    def _register_ipa(
        self,
        local_path: Path,
        original_filename: str | None,
        source: str,
    ) -> Dict[str, Any]:
        safe_name = sanitize_ipa_filename(original_filename or local_path.name)
        validation = validate_ipa_file(local_path)
        validation["filename"] = safe_name
        size_bytes = local_path.stat().st_size if local_path.is_file() else 0
        public = {
            "filename": original_filename or local_path.name,
            "safe_filename": safe_name,
            "size_bytes": size_bytes,
            "validation": validation,
            "device_target": device_documents_path(safe_name),
            "fallback_target": f"/var/mobile/Media/Downloads/{safe_name}",
            "source": source,
            "created_at": _now_iso(),
        }
        with self._lock:
            self._ipa = public
            self._ipa_local_path = str(local_path)
            self._last_install = None
        status = validation.get("status")
        self.log(
            f"IPA analysé : {safe_name} — statut {status}"
            + (f" ({validation['errors'][0]})" if validation.get("errors") else ""),
            "info" if validation.get("valid") else "warn",
        )
        return public

    def _workdir_file(self, safe_name: str) -> Path:
        self._ipa_workdir.mkdir(parents=True, exist_ok=True)
        path = (self._ipa_workdir / safe_name).resolve()
        if path.parent != self._ipa_workdir.resolve():
            raise ValueError("Chemin IPA invalide")
        return path

    def upload_ipa_bytes(self, filename: str, data: bytes) -> Dict[str, Any]:
        if len(data) > MAX_IPA_BYTES:
            raise ValueError("Fichier IPA trop volumineux (limite 1 Gio).")
        safe_name = sanitize_ipa_filename(filename)
        target = self._workdir_file(safe_name)
        target.write_bytes(data)
        return self._register_ipa(target, filename or safe_name, "upload")

    def upload_ipa_stream(self, filename: str, stream: BinaryIO, length: int) -> Dict[str, Any]:
        if length > MAX_IPA_BYTES:
            raise ValueError("Fichier IPA trop volumineux (limite 1 Gio).")
        safe_name = sanitize_ipa_filename(filename)
        target = self._workdir_file(safe_name)
        tmp = target.with_suffix(target.suffix + ".part")
        remaining = int(length)
        try:
            with open(tmp, "wb") as out:
                while remaining > 0:
                    chunk = stream.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    out.write(chunk)
                    remaining -= len(chunk)
            if remaining > 0:
                raise ValueError("Téléversement IPA incomplet.")
            tmp.replace(target)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        return self._register_ipa(target, filename or safe_name, "upload")

    def set_ipa_path(self, path: str) -> Dict[str, Any]:
        file_path = Path(str(path)).expanduser()
        if not file_path.is_file():
            raise ValueError(f"Fichier IPA introuvable : {path}")
        if file_path.stat().st_size > MAX_IPA_BYTES:
            raise ValueError("Fichier IPA trop volumineux (limite 1 Gio).")
        if file_path.suffix.lower() != ".ipa":
            raise ValueError("Le fichier sélectionné n'a pas l'extension .ipa")
        return self._register_ipa(file_path.resolve(), file_path.name, "path")

    def cleanup_ipa(self) -> Dict[str, Any]:
        with self._lock:
            local = self._ipa_local_path
            ipa = self._ipa
            self._ipa = None
            self._ipa_local_path = ""
            self._last_install = None
        removed = False
        if local:
            try:
                local_path = Path(local).resolve()
                workdir = self._ipa_workdir.resolve()
                if local_path.parent == workdir and local_path.is_file():
                    local_path.unlink()
                    removed = True
            except OSError:
                removed = False
        if ipa:
            self.log(
                f"Nettoyage IPA local : {ipa.get('safe_filename')} "
                + ("supprimé." if removed else "retiré de la session."),
            )
        return self.public_state()

    async def install_ipa(self, install: bool = True, cleanup: bool = True) -> Dict[str, Any]:
        if not self.allow_write:
            raise PermissionError("Device writes are disabled (start with --allow-write)")
        with self._lock:
            if self._busy:
                raise RuntimeError("Another operation is already running")
            snap = self._snapshot
            if not snap.connected:
                raise RuntimeError("Aucun appareil connecté.")
            if not snap.is_target_model:
                raise RuntimeError("Ce workflow cible uniquement les appareils A5 S5L8942.")
            if snap.mode != DeviceMode.NORMAL.value:
                raise RuntimeError("L'appareil doit être en mode normal (iOS démarré).")
            if snap.activation_state != ActivationState.ACTIVATED.value:
                raise RuntimeError("L'appareil doit d'abord être activé localement (hacktivation).")
            ipa = self._ipa
            local_path = self._ipa_local_path
            if not ipa or not local_path or not os.path.isfile(local_path):
                raise RuntimeError("Aucun fichier IPA chargé : déposez un IPA avant de l'installer.")
            self._busy = True
            self._last_error = ""

        safe_name = ipa["safe_filename"]
        self.log(
            f"Installation IPA demandée : {safe_name} (installation={install}, nettoyage={cleanup})."
        )
        try:
            validation = ipa.get("validation") or {}
            if not validation.get("valid"):
                errors = "; ".join(validation.get("errors") or ["IPA incompatible"])
                raise RuntimeError(f"IPA invalide ou incompatible : {errors}")
            if not hasattr(self.backend, "install_ipa"):
                raise RuntimeError("Le backend actif ne prend pas en charge l'installation d'IPA.")
            result = await self.backend.install_ipa(
                local_path,
                safe_name,
                lambda msg: self.log(msg, "action"),
                install=bool(install),
                cleanup=bool(cleanup),
            )
            result = dict(result)
            result.setdefault("timestamp", _now_iso())
            with self._lock:
                self._last_install = result
            self.log("Opération IPA terminée.")
        except Exception as exc:
            with self._lock:
                self._last_error = str(exc)
                self._last_install = {
                    "ok": False,
                    "filename": safe_name,
                    "message": str(exc),
                    "timestamp": _now_iso(),
                }
            self.log(f"Échec de l'installation IPA : {exc}", "error")
        finally:
            with self._lock:
                self._busy = False
        return self.public_state()

    # ------------------------------------------------------------------
    # Mock controls / diagnostics
    # ------------------------------------------------------------------
    def set_mock_scenario(self, scenario: str) -> None:
        if not hasattr(self.backend, "set_scenario"):
            raise RuntimeError("Active backend is not the mock backend")
        self.backend.set_scenario(scenario)
        with self._lock:
            self._snapshot = DeviceSnapshot(**self.backend._snapshot.to_dict())
            self._snapshot.backend = getattr(self.backend, "name", "mock")
            self._last_error = ""
            self._last_install = None
            self._refresh_steps()
        self.log(f"Scénario mock défini sur « {scenario} ».")

    def diagnostics(self) -> Dict[str, Any]:
        state = self.public_state()
        return {
            "generated_at": _now_iso(),
            "version": __version__,
            "backend": state["backend"],
            "allow_write": state["allow_write"],
            "busy": state["busy"],
            "last_error": state["last_error"],
            "snapshot": state["snapshot"],
            "preflight": state["preflight"],
            "wizard": {
                "current_step": state["wizard"].get("current_step"),
                "steps": state["wizard"].get("steps"),
                "validation_checks": state["wizard"].get("validation_checks"),
            },
            "jailbreak": state["jailbreak"],
            "progress": state["progress"],
            "ipa": state["ipa"],
            "last_install": state["last_install"],
            "logs": state["logs"],
            "notes": state["notes"],
        }
