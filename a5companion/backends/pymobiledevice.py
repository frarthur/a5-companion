"""Real device backend using pymobiledevice3 (normal mode / usbmux)."""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
from typing import Any, Mapping

from a5companion.models import ActivationState, DeviceMode, DeviceSnapshot

CPID_BY_MODEL = {
    "iPod5,1": 0x8942,
    "iPad2,4": 0x8942,
    "iPad2,5": 0x8942,
    "iPad2,6": 0x8942,
    "iPad2,7": 0x8942,
}

JAILBREAK_APP_NAMES = frozenset({
    "cydia.app",
    "sileo.app",
    "installer.app",
    "zebra.app",
})
SSH_PORT = 22


def _as_int(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else 0
    if isinstance(value, (bytes, bytearray, memoryview)):
        try:
            value = bytes(value).decode("utf-8").strip()
        except (UnicodeDecodeError, ValueError):
            return 0
    text = str(value).strip()
    if not text:
        return 0
    try:
        return int(text, 0)
    except ValueError:
        try:
            return int(text, 16)
        except ValueError:
            return 0


def resolve_cpid(values: Mapping[str, Any] | None) -> int:
    """Resolve the SoC CPID from lockdown values, with a model fallback."""
    if not isinstance(values, Mapping):
        return 0
    cpid = _as_int(values.get("ChipID"))
    if cpid:
        return cpid
    product = values.get("ProductType")
    if isinstance(product, (bytes, bytearray)):
        product = bytes(product).decode("utf-8", errors="ignore")
    if isinstance(product, str):
        product = product.strip()
        return CPID_BY_MODEL.get(product, 0)
    return 0


def normalize_activation_state(value: Any) -> str:
    """Map raw lockdownd ActivationState values to the public enum strings."""
    if isinstance(value, ActivationState):
        return value.value
    if value is None:
        return ActivationState.UNKNOWN.value
    if hasattr(value, "value") and isinstance(value.value, str):
        value = value.value
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value).decode("utf-8", errors="ignore")
    if not isinstance(value, str):
        return ActivationState.UNKNOWN.value
    text = value.strip().casefold()
    if text == ActivationState.ACTIVATED.value.casefold():
        return ActivationState.ACTIVATED.value
    if text == ActivationState.UNACTIVATED.value.casefold():
        return ActivationState.UNACTIVATED.value
    return ActivationState.UNKNOWN.value


def _chip_id_from_lockdown(lockdown) -> int:
    try:
        value = getattr(lockdown, "chip_id", None)
    except Exception:
        return 0
    return _as_int(value)


def _ecid_from_lockdown(values: Mapping[str, Any], lockdown) -> int:
    candidates = [values.get("UniqueChipID")]
    try:
        candidates.append(getattr(lockdown, "unique_chip_id", None))
    except Exception:
        pass
    try:
        candidates.append(getattr(lockdown, "ecid", None))
    except Exception:
        pass
    for candidate in candidates:
        ecid = _as_int(candidate)
        if ecid:
            return ecid
    return 0


async def _close_lockdown(lockdown) -> None:
    if lockdown is None:
        return
    try:
        result = lockdown.close()
        if inspect.isawaitable(result):
            await result
    except Exception:
        pass


class PymobiledeviceBackend:
    name = "pymobiledevice3"
    supports_write = True

    def __init__(
        self,
        timeout: float = 15.0,
        activation_timeout: float = 180.0,
        wait_activation: bool = True,
    ):
        self.timeout = float(timeout)
        self.activation_timeout = float(activation_timeout)
        self.wait_activation = bool(wait_activation)

    @staticmethod
    def is_available() -> bool:
        return importlib.util.find_spec("pymobiledevice3") is not None

    async def _detect_jailbroken_ssh(self, lockdown, timeout: float) -> bool:
        sock = None
        try:
            from pymobiledevice3.usbmux import select_device

            udid = getattr(lockdown, "udid", None)
            device = await asyncio.wait_for(select_device(udid=udid), timeout=timeout)
            if device is None:
                return False
            sock = await asyncio.wait_for(device.connect(SSH_PORT), timeout=timeout)
            sock.settimeout(timeout)
            banner = await asyncio.wait_for(
                asyncio.to_thread(sock.recv, 16), timeout=timeout
            )
            return bytes(banner).startswith(b"SSH-")
        except Exception:
            return False
        finally:
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass

    async def _detect_jailbroken_afc(self, lockdown, timeout: float) -> bool:
        try:
            from pymobiledevice3.services.afc import AfcService

            async def _check() -> bool:
                async with AfcService(
                    lockdown=lockdown, service_name="com.apple.afc2"
                ) as afc:
                    entries = await afc.listdir("/Applications")
                    return any(
                        str(name).strip().lower() in JAILBREAK_APP_NAMES
                        for name in entries
                    )

            return bool(await asyncio.wait_for(_check(), timeout=timeout))
        except Exception:
            return False

    async def _detect_jailbroken(self, lockdown) -> bool:
        timeout = max(0.5, min(self.timeout, 5.0))
        if await self._detect_jailbroken_ssh(lockdown, timeout):
            return True
        return await self._detect_jailbroken_afc(lockdown, timeout)

    async def probe(self) -> DeviceSnapshot:
        try:
            from pymobiledevice3.lockdown import create_using_usbmux
        except ImportError as exc:
            raise RuntimeError(
                "pymobiledevice3 is not installed. Install with: pip install -r requirements.txt"
            ) from exc

        try:
            lockdown = await asyncio.wait_for(
                create_using_usbmux(), timeout=self.timeout
            )
        except (asyncio.TimeoutError, TimeoutError):
            return DeviceSnapshot(
                connected=False,
                backend=self.name,
                note="Timed out waiting for a normal-mode device via usbmux",
            )
        except Exception as exc:
            return DeviceSnapshot(
                connected=False,
                backend=self.name,
                note=f"No normal-mode device visible via usbmux: {exc}",
            )

        try:
            try:
                values = await asyncio.wait_for(
                    lockdown.get_value(), timeout=self.timeout
                )
            except (asyncio.TimeoutError, TimeoutError):
                return DeviceSnapshot(
                    connected=False,
                    backend=self.name,
                    note="Timed out reading device values from lockdownd",
                )
            if not isinstance(values, dict):
                values = {}
            product = str(values.get("ProductType") or "").strip()
            version = str(values.get("ProductVersion") or "").strip()
            build = str(values.get("BuildVersion") or "").strip()
            state = normalize_activation_state(values.get("ActivationState"))
            cpid = resolve_cpid(values) or _chip_id_from_lockdown(lockdown)
            ecid = _ecid_from_lockdown(values, lockdown)
            try:
                jailbroken = await asyncio.wait_for(
                    self._detect_jailbroken(lockdown), timeout=self.timeout
                )
            except Exception:
                jailbroken = False
            return DeviceSnapshot(
                connected=True,
                mode=DeviceMode.NORMAL.value,
                product_type=product,
                product_version=version,
                build_version=build,
                cpid=cpid,
                ecid=ecid,
                activation_state=state,
                jailbroken=jailbroken,
                pwned=False,
                backend=self.name,
                note="Normal mode via lockdownd/usbmux",
            )
        except Exception as exc:
            return DeviceSnapshot(
                connected=False,
                backend=self.name,
                note=f"Failed to read device state: {exc}",
            )
        finally:
            await _close_lockdown(lockdown)

    async def hacktivate(self, log) -> DeviceSnapshot:
        try:
            from pymobiledevice3.lockdown import create_using_usbmux
            from a5companion.legacy_hacktivation import (
                ItunesstoredHacktivation,
                parse_version,
                wait_for_activation,
            )
        except ImportError as exc:
            raise RuntimeError(
                "pymobiledevice3 is not installed. Install with: pip install -r requirements.txt"
            ) from exc

        try:
            lockdown = await asyncio.wait_for(
                create_using_usbmux(), timeout=self.timeout
            )
        except (asyncio.TimeoutError, TimeoutError) as exc:
            raise RuntimeError(
                "Timed out opening a lockdownd session via usbmux"
            ) from exc
        except Exception as exc:
            raise RuntimeError(
                f"Failed to open a lockdownd session via usbmux: {exc}"
            ) from exc

        already_activated = False
        try:
            try:
                values = await asyncio.wait_for(
                    lockdown.get_value(), timeout=self.timeout
                )
            except (asyncio.TimeoutError, TimeoutError) as exc:
                raise RuntimeError("Timed out reading lockdown values") from exc
            except Exception as exc:
                raise RuntimeError(f"Failed to read lockdown values: {exc}") from exc
            if not isinstance(values, dict):
                values = {}
            state = normalize_activation_state(values.get("ActivationState"))
            if state == ActivationState.ACTIVATED.value:
                log("Device already reports Activated; nothing to do.")
                already_activated = True
            else:
                raw_version = values.get("ProductVersion")
                version = parse_version(raw_version)
                if not ((7,) <= version <= (10, 3, 4)):
                    raise RuntimeError(
                        f"Unsupported iOS version for local hacktivation: {raw_version!r}"
                    )
                product = str(values.get("ProductType") or "").strip() or "unknown device"
                build = str(values.get("BuildVersion") or "").strip() or "unknown build"
                log(f"Device: {product} iOS {raw_version or '?'} ({build})")
                log("Starting local hacktivation (itunesstored/MobileGestalt cache)...")
                service = ItunesstoredHacktivation(log=log)
                await service.run(lockdown)
        finally:
            await _close_lockdown(lockdown)

        if already_activated:
            return await self.probe()

        if self.wait_activation:
            await wait_for_activation(
                log=log,
                timeout=self.activation_timeout,
                reconnect_timeout=self.activation_timeout,
            )
        return await self.probe()
