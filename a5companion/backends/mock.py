"""Deterministic mock backend for UI development and tests."""

from __future__ import annotations

import asyncio
from typing import Dict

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
            "Pushing payload via AFC Downloads...",
            "Rebooting device...",
            "Waiting for device to reconnect...",
            "ShouldHactivate=true (mock)",
        ]:
            log(message)
            await asyncio.sleep(self.step_delay)

        self._snapshot.activation_state = ActivationState.ACTIVATED.value
        self._snapshot.note = "Mock local hacktivation completed (reboot simulated)"
        log("Local hacktivation completed (mock).")
        return DeviceSnapshot(**self._snapshot.to_dict())
