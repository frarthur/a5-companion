"""Guarded workflow state machine for A5 S5L8942 devices."""

from __future__ import annotations

from typing import List

from a5companion.models import ActivationState, DeviceMode, DeviceSnapshot, WorkflowStep


def _is_activated(snapshot: DeviceSnapshot) -> bool:
    return str(snapshot.activation_state).lower() == ActivationState.ACTIVATED.value.lower()


def build_workflow(snapshot: DeviceSnapshot, allow_write: bool = False) -> List[WorkflowStep]:
    connected = bool(snapshot.connected)
    target = snapshot.is_target_model
    normal = snapshot.mode == DeviceMode.NORMAL.value
    supported_ios = snapshot.is_supported_ios
    activated = _is_activated(snapshot)

    steps: List[WorkflowStep] = []

    # 1. Detection
    if not connected:
        steps.append(WorkflowStep(
            id="detect",
            title="Device detection",
            status="blocked",
            detail="No device visible. Connect the device via USB and expose it through usbmuxd/usbipd.",
        ))
    elif not target:
        steps.append(WorkflowStep(
            id="detect",
            title="Device detection",
            status="unsupported",
            detail=f"Detected {snapshot.product_type or 'unknown model'} (CPID 0x{snapshot.cpid:04X}); this workflow targets A5 S5L8942 only.",
        ))
    else:
        ios_note = "" if supported_ios else " (iOS outside tested 9.3.5/9.3.6 range)"
        steps.append(WorkflowStep(
            id="detect",
            title="Device detection",
            status="done",
            detail=f"Detected {snapshot.product_type or 'A5 device'} on iOS {snapshot.product_version or '?'}{ios_note}.",
        ))

    # 2. Local hacktivation
    if not connected or not target:
        steps.append(WorkflowStep(
            id="hacktivation",
            title="Local hacktivation (Hello screen)",
            status="blocked",
            detail="Waiting for a connected A5 S5L8942 device.",
        ))
    elif snapshot.mode != DeviceMode.NORMAL.value:
        steps.append(WorkflowStep(
            id="hacktivation",
            title="Local hacktivation (Hello screen)",
            status="blocked",
            detail="Device must boot iOS and expose lockdownd/AFC in normal mode (not DFU/Recovery).",
        ))
    elif not supported_ios:
        steps.append(WorkflowStep(
            id="hacktivation",
            title="Local hacktivation (Hello screen)",
            status="unsupported",
            detail=f"iOS {snapshot.product_version} is outside the tested iOS 9.3.5/9.3.6 range for this module.",
        ))
    elif activated:
        steps.append(WorkflowStep(
            id="hacktivation",
            title="Local hacktivation (Hello screen)",
            status="done",
            detail="Device reports ActivationState=Activated locally.",
        ))
    elif allow_write:
        steps.append(WorkflowStep(
            id="hacktivation",
            title="Local hacktivation (Hello screen)",
            status="available",
            detail="Runs the adapted hacktiv8 itunesstored/MobileGestalt flow. Requires Wi-Fi and reboots the device.",
            action="hacktivate",
            action_enabled=True,
        ))
    else:
        steps.append(WorkflowStep(
            id="hacktivation",
            title="Local hacktivation (Hello screen)",
            status="blocked",
            detail="Read-only mode. Restart the application with --allow-write to enable local hacktivation.",
        ))

    # 3. Jailbreak
    if not activated:
        steps.append(WorkflowStep(
            id="jailbreak",
            title="Jailbreak assistant",
            status="blocked",
            detail="Reach a usable home screen first (local hacktivation), then choose a userland jailbreak.",
        ))
    elif snapshot.jailbroken:
        steps.append(WorkflowStep(
            id="jailbreak",
            title="Jailbreak assistant",
            status="done",
            detail="Jailbroken state detected (Cydia/SSH or equivalent).",
        ))
    else:
        steps.append(WorkflowStep(
            id="jailbreak",
            title="Jailbreak assistant",
            status="manual",
            detail="Manual step: on iOS 9.3.5 use Safari (Carbon) or sideload Phoenix/EverPwnage/iocaste. Not automated.",
        ))

    # 4. Advanced / post-jailbreak
    if snapshot.jailbroken:
        steps.append(WorkflowStep(
            id="advanced",
            title="Advanced / post-jailbreak",
            status="available",
            detail="SSH/Cydia available. Optional kDFU via kloader requires a jailbroken device; it is not checkm8 and has no PWND marker.",
        ))
    else:
        steps.append(WorkflowStep(
            id="advanced",
            title="Advanced / post-jailbreak",
            status="blocked",
            detail="Available after jailbreak (SSH/Cydia, optional kDFU).",
        ))

    # 5. External Pico / checkm8 handoff
    if snapshot.mode == DeviceMode.DFU.value and snapshot.pwned:
        steps.append(WorkflowStep(
            id="pico",
            title="External Pico / checkm8 handoff",
            status="available",
            detail="Pwned DFU detected (PWND marker). Host-side checkm8 is not used; hand off to Legacy-iOS-Kit/a5-bridge.",
        ))
    else:
        steps.append(WorkflowStep(
            id="pico",
            title="External Pico / checkm8 handoff",
            status="optional",
            detail="Requires Raspberry Pi Pico 1 (RP2040) + 8942.uf2. Not performed by this host application.",
        ))

    return steps


def public_notes() -> List[str]:
    return [
        "Local hacktivation does not remove the Apple/iCloud Activation Lock server-side.",
        "The Apple ID / Find My association remains on Apple's servers; true removal requires Apple/owner credentials.",
        "Checkm8 A5 is not executable from WSL/Windows; use an external Pico/RP2040 handoff if pwned DFU is required.",
    ]
