"""Real device backend using pymobiledevice3 (normal mode / usbmux)."""

from __future__ import annotations

import asyncio
import importlib.util
from typing import Any

from a5companion.models import ActivationState, DeviceMode, DeviceSnapshot

CPID_BY_MODEL = {
    "iPod5,1": 0x8942,
    "iPad2,4": 0x8942,
    "iPad2,5": 0x8942,
    "iPad2,6": 0x8942,
    "iPad2,7": 0x8942,
}


def _as_int(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, int):
        return value
    try:
        return int(str(value), 0)
    except ValueError:
        try:
            return int(str(value), 16)
        except ValueError:
            return 0


class PymobiledeviceBackend:
    name = "pymobiledevice3"
    supports_write = True

    @staticmethod
    def is_available() -> bool:
        return importlib.util.find_spec("pymobiledevice3") is not None

    async def _detect_jailbroken(self, lockdown) -> bool:
        try:
            from pymobiledevice3.services.afc import AfcService

            async with AfcService(lockdown=lockdown) as afc:
                entries = await afc.listdir("/")
                if "Applications" not in entries:
                    return False
                apps = await afc.listdir("/Applications")
                return any(name.lower() in {"cydia.app", "sileo.app"} for name in apps)
        except Exception:
            return False

    async def probe(self) -> DeviceSnapshot:
        try:
            from pymobiledevice3.lockdown import create_using_usbmux
        except ImportError as exc:
            raise RuntimeError(
                "pymobiledevice3 is not installed. Install with: pip install -r requirements.txt"
            ) from exc

        try:
            lockdown = await create_using_usbmux()
        except Exception as exc:
            return DeviceSnapshot(
                connected=False,
                backend=self.name,
                note=f"No normal-mode device visible via usbmux: {exc}",
            )

        try:
            values = await lockdown.get_value()
            product = values.get("ProductType", "")
            version = values.get("ProductVersion", "")
            build = values.get("BuildVersion", "")
            state = values.get("ActivationState", ActivationState.UNKNOWN.value)
            cpid = _as_int(values.get("ChipID")) or CPID_BY_MODEL.get(product, 0)
            ecid = _as_int(values.get("UniqueChipID"))
            jailbroken = await self._detect_jailbroken(lockdown)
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
        finally:
            try:
                await lockdown.close()
            except Exception:
                pass

    async def hacktivate(self, log) -> DeviceSnapshot:
        try:
            from pymobiledevice3.lockdown import create_using_usbmux
            from a5companion.legacy_hacktivation import (
                ItunesstoredHacktivation,
                parse_version,
            )
        except ImportError as exc:
            raise RuntimeError(
                "pymobiledevice3 is not installed. Install with: pip install -r requirements.txt"
            ) from exc

        lockdown = await create_using_usbmux()
        try:
            values = await lockdown.get_value()
            if values.get("ActivationState") == ActivationState.ACTIVATED.value:
                log("Device already reports Activated; nothing to do.")
                return await self.probe()

            version = parse_version(values.get("ProductVersion", "0"))
            if not ((7,) <= version <= (10, 3, 4)):
                raise RuntimeError(f"Unsupported iOS version for local hacktivation: {version}")

            log("Starting local hacktivation (itunesstored/MobileGestalt cache)...")
            service = ItunesstoredHacktivation(log=log)
            await service.run(lockdown)
        finally:
            try:
                await lockdown.close()
            except Exception:
                pass

        await asyncio.sleep(1)
        return await self.probe()
