"""Data models for device snapshots and workflow steps."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List


class DeviceMode(str, Enum):
    NORMAL = "normal"
    RECOVERY = "recovery"
    DFU = "dfu"
    UNKNOWN = "unknown"


class ActivationState(str, Enum):
    ACTIVATED = "Activated"
    UNACTIVATED = "Unactivated"
    UNKNOWN = "Unknown"


TARGET_CPID = 0x8942
TARGET_MODELS = {"iPod5,1", "iPad2,4", "iPad2,5", "iPad2,6", "iPad2,7"}
TARGET_IOS = {"9.3.5", "9.3.6"}


@dataclass
class DeviceSnapshot:
    connected: bool = False
    mode: str = DeviceMode.UNKNOWN.value
    product_type: str = ""
    product_version: str = ""
    build_version: str = ""
    cpid: int = 0
    ecid: int = 0
    activation_state: str = ActivationState.UNKNOWN.value
    jailbroken: bool = False
    pwned: bool = False
    backend: str = ""
    note: str = ""
    # Safe booleans for jailbreak assistant detection (cydia, ssh, afc2,
    # iocaste, appsync, openssh, filza, ipainstaller, sileo).  No identifiers.
    components: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_target_model(self) -> bool:
        return self.cpid == TARGET_CPID or self.product_type in TARGET_MODELS

    @property
    def is_supported_ios(self) -> bool:
        return self.product_version in TARGET_IOS

    def to_public_dict(self) -> Dict[str, Any]:
        """Return a UI-safe view without full UDID/serial/ECID."""
        data = asdict(self)
        data.pop("ecid", None)
        return data

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class WorkflowStep:
    id: str
    title: str
    status: str  # done | available | manual | blocked | unsupported | optional
    detail: str
    action: str = ""
    action_enabled: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class LogEntry:
    timestamp: str
    level: str
    message: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
