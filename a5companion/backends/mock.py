"""Deterministic mock backend for UI development and tests."""

from __future__ import annotations

import asyncio
import os
from typing import Any, Dict

from a5companion.models import ActivationState, DeviceMode, DeviceSnapshot


SCENARIOS: Dict[str, DeviceSnapshot] = {
    "locked_ipod": DeviceSnapshot(
        connected=True,
        mode=DeviceMode.NORMAL.value,
        product_type="iPod5,1",
        product_version="9.3.5",
        build_version="13G36",
        cpid=0x8942,
        activation_state=ActivationState.UNACTIVATED.value,
        note="Mock iPod touch 5 on Activation Lock screen",
    ),
    "locked_ipad": DeviceSnapshot(
        connected=True,
        mode=DeviceMode.NORMAL.value,
        product_type="iPad2,5",
        product_version="9.3.5",
        build_version="13G36",
        cpid=0x8942,
        activation_state=ActivationState.UNACTIVATED.value,
        note="Mock iPad mini 1 Wi-Fi on Activation Lock screen",
    ),
    "activated_ipod": DeviceSnapshot(
        connected=True,
        mode=DeviceMode.NORMAL.value,
        product_type="iPod5,1",
        product_version="9.3.5",
        build_version="13G36",
        cpid=0x8942,
        activation_state=ActivationState.ACTIVATED.value,
        note="Mock iPod touch 5 after local hacktivation",
    ),
    "jailbroken_ipad": DeviceSnapshot(
        connected=True,
        mode=DeviceMode.NORMAL.value,
        product_type="iPad2,5",
        product_version="9.3.5",
        build_version="13G36",
        cpid=0x8942,
        activation_state=ActivationState.ACTIVATED.value,
        jailbroken=True,
        note="Mock iPad mini 1 with SSH/Cydia",
        components={
            "cydia": True,
            "sileo": False,
            "ssh": True,
            "afc2": True,
            "iocaste": True,
            "appsync": True,
            "openssh": True,
            "filza": True,
            "ipainstaller": True,
        },
    ),
    "partial_jailbreak_ipad": DeviceSnapshot(
        connected=True,
        mode=DeviceMode.NORMAL.value,
        product_type="iPad2,5",
        product_version="9.3.5",
        build_version="13G36",
        cpid=0x8942,
        activation_state=ActivationState.ACTIVATED.value,
        jailbroken=False,
        note="Mock iPad after hacktivation: Cydia present but SSH/AFC2 inactive",
        components={
            "cydia": True,
            "sileo": False,
            "ssh": False,
            "afc2": False,
            "iocaste": False,
            "appsync": False,
            "openssh": False,
            "filza": False,
            "ipainstaller": False,
        },
    ),
    "pwned_dfu_ipod": DeviceSnapshot(
        connected=True,
        mode=DeviceMode.DFU.value,
        product_type="iPod5,1",
        product_version="9.3.5",
        build_version="13G36",
        cpid=0x8942,
        pwned=True,
        note="Mock externally pwned DFU handoff",
    ),
    "unsupported_a12": DeviceSnapshot(
        connected=True,
        mode=DeviceMode.NORMAL.value,
        product_type="iPhone11,8",
        product_version="17.4",
        build_version="21E219",
        cpid=0x8020,
        activation_state=ActivationState.UNACTIVATED.value,
        note="Mock unsupported A12 device",
    ),
    "none": DeviceSnapshot(connected=False, note="No mock device connected"),
}


class MockBackend:
    name = "mock"
    supports_write = True

    def __init__(self, scenario: str = "locked_ipod", step_delay: float = 0.01):
        if scenario not in SCENARIOS:
            raise ValueError(f"Unknown mock scenario: {scenario}")
        self.scenario = scenario
        self.step_delay = step_delay
        self._snapshot = DeviceSnapshot(**SCENARIOS[scenario].to_dict())

    def set_scenario(self, scenario: str) -> None:
        if scenario not in SCENARIOS:
            raise ValueError(f"Unknown mock scenario: {scenario}")
        self.scenario = scenario
        self._snapshot = DeviceSnapshot(**SCENARIOS[scenario].to_dict())

    async def probe(self) -> DeviceSnapshot:
        await asyncio.sleep(self.step_delay)
        return DeviceSnapshot(**self._snapshot.to_dict())

    async def hacktivate(self, log) -> DeviceSnapshot:
        if not self._snapshot.connected:
            raise RuntimeError("No device connected")
        if self._snapshot.activation_state == ActivationState.ACTIVATED.value:
            log("Device is already activated (local state).")
            return DeviceSnapshot(**self._snapshot.to_dict())
        if not self._snapshot.is_target_model:
            raise RuntimeError("Local hacktivation mock only supports A5 0x8942 targets")

        for message in [
            "Checking activation state via lockdownd...",
            "Building MobileGestalt cache payload...",
            "Pushing payload via AFC...",
            "Writing Downloads/downloads.28.sqlitedb via chunked AFC... (mock)",
            "Wrote Downloads/downloads.28.sqlitedb (mock)",
            "Writing Downloads/patched.plist via AFC... (mock)",
            "Wrote Downloads/patched.plist (mock)",
            "Rebooting device...",
            "Waiting for device to reconnect...",
            "ShouldHactivate=true (mock)",
            "Waiting for activation... (mock)",
            "Local hacktivation completed (mock).",
            "ActivationState=Activated (mock).",
        ]:
            log(message)
            await asyncio.sleep(self.step_delay)

        self._snapshot.activation_state = ActivationState.ACTIVATED.value
        self._snapshot.note = "Mock local hacktivation completed (reboot simulated)"
        if self.scenario == "activated_ipod":
            pass
        return DeviceSnapshot(**self._snapshot.to_dict())

    async def install_ipa(
        self,
        local_path: str,
        safe_filename: str,
        log,
        install: bool = True,
        cleanup: bool = True,
    ) -> Dict[str, Any]:
        """Simulate IPA transfer to /var/mobile/Documents and optional install."""
        if not self._snapshot.connected:
            raise RuntimeError("No device connected")
        if self._snapshot.activation_state != ActivationState.ACTIVATED.value:
            raise RuntimeError("Device must be activated locally before installing an IPA")
        if not self._snapshot.is_target_model:
            raise RuntimeError("Mock IPA install only supports A5 0x8942 targets")
        device_path = f"/var/mobile/Documents/{safe_filename}"
        size_bytes = os.path.getsize(local_path) if local_path and os.path.exists(local_path) else 0

        log(f"Transfert de {safe_filename} vers {device_path} (mock AFC2)...")
        await asyncio.sleep(self.step_delay)
        log(f"Wrote {device_path} ({size_bytes} octets, blocs de 32 Kio simulés)")
        installed = False
        ssh_used = False
        cleaned = False
        steps = ["transfer"]
        comps = self._snapshot.components or {}
        if install:
            if comps.get("ssh") and comps.get("ipainstaller"):
                log(f"Installation de {safe_filename} via ipainstaller (mock SSH)...")
                await asyncio.sleep(self.step_delay)
                installed = True
                ssh_used = True
                steps.append("install")
                log("ipainstaller terminé (mock).")
            else:
                log(
                    "ipainstaller ou SSH indisponible (mock) : fichier conservé sur l'appareil, "
                    f"installation manuelle : ipainstaller {device_path}"
                )
            if cleanup and installed:
                log(f"Nettoyage de {device_path} (mock).")
                cleaned = True
                steps.append("cleanup")
        message = (
            f"IPA installé via ipainstaller (simulation mock) : {device_path}"
            if installed
            else f"IPA transféré dans {device_path} (simulation mock). "
                 "Installation manuelle via Filza ou ipainstaller."
        )
        return {
            "ok": True,
            "filename": safe_filename,
            "device_path": device_path,
            "bytes": size_bytes,
            "installed": installed,
            "ssh_used": ssh_used,
            "cleaned": cleaned,
            "steps": steps,
            "message": message,
        }
