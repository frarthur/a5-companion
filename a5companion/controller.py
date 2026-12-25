"""Application controller: backend orchestration, audit log, workflow state."""

from __future__ import annotations

import threading
from collections import deque
from datetime import datetime, timezone
from typing import Any, Dict, List

from a5companion.backends.mock import SCENARIOS
from a5companion.models import ActivationState, DeviceMode, DeviceSnapshot, LogEntry
from a5companion.state_machine import build_workflow, public_notes


class AppController:
    def __init__(self, backend, allow_write: bool = False, max_logs: int = 200):
        self.backend = backend
        self.allow_write = bool(allow_write)
        self._lock = threading.RLock()
        self._logs: deque[LogEntry] = deque(maxlen=max_logs)
        self._snapshot = DeviceSnapshot(backend=getattr(backend, "name", "unknown"))
        self._steps = build_workflow(self._snapshot, self.allow_write)
        self._busy = False
        self._last_error = ""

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
            return {
                "snapshot": self._snapshot.to_public_dict(),
                "steps": [step.to_dict() for step in self._steps],
                "notes": public_notes(),
                "allow_write": self.allow_write,
                "busy": self._busy,
                "last_error": self._last_error,
                "backend": getattr(self.backend, "name", "unknown"),
                "logs": [entry.to_dict() for entry in list(self._logs)[-80:]],
                "mock_scenarios": sorted(SCENARIOS) if hasattr(self.backend, "set_scenario") else [],
            }

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    async def scan(self) -> Dict[str, Any]:
        self.log("Scanning device state...")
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
            self.log(f"Scan failed: {exc}", "error")
            return self.public_state()

        with self._lock:
            self._snapshot = snapshot
            self._last_error = ""
            self._refresh_steps()
        if snapshot.connected:
            self.log(
                f"Device: {snapshot.product_type} iOS {snapshot.product_version} "
                f"(CPID 0x{snapshot.cpid:04X}, state={snapshot.activation_state})"
            )
        else:
            self.log(snapshot.note or "No device detected", "warn")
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
            if snap.activation_state == ActivationState.ACTIVATED.value:
                self.log("Device already activated locally; nothing to do.")
                return self.public_state()
            self._busy = True
            self._last_error = ""

        self.log("Local hacktivation requested.")
        try:
            snapshot = await self.backend.hacktivate(lambda msg: self.log(msg, "action"))
            with self._lock:
                self._snapshot = snapshot
                self._refresh_steps()
            self.log("Local hacktivation command finished.")
        except Exception as exc:
            with self._lock:
                self._last_error = str(exc)
            self.log(f"Hacktivation failed: {exc}", "error")
        finally:
            with self._lock:
                self._busy = False
        return self.public_state()

    def set_mock_scenario(self, scenario: str) -> None:
        if not hasattr(self.backend, "set_scenario"):
            raise RuntimeError("Active backend is not the mock backend")
        self.backend.set_scenario(scenario)
        with self._lock:
            self._snapshot = DeviceSnapshot(**self.backend._snapshot.to_dict())
            self._snapshot.backend = getattr(self.backend, "name", "mock")
            self._refresh_steps()
        self.log(f"Mock scenario set to '{scenario}'.")
