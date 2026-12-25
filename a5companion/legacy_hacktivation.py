"""Adapted hacktiv8 itunesstored flow for iOS 7.0-10.3.4 (MIT).

Original project: hacktiv8 (formerly A5_Bypass_OSS), Copyright (c) 2026 overcast302.
See THIRD_PARTY_hacktiv8_LICENSE.txt.

Only the normal-mode itunesstored/MobileGestalt path is included here.
The original SFTP path for older jailbroken iOS 4-8.4.1 is intentionally not included.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import plistlib
import re
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any

DEFAULT_ATTEMPTS = 5
DATA_DIR = Path(__file__).resolve().parent / "data" / "itunesstored"

GESTALT_CACHE_LEGACY = "/private/var/mobile/Library/Caches/com.apple.MobileGestalt.plist"
GESTALT_CACHE_CONTAINER = (
    "/private/var/containers/Shared/SystemGroup/"
    "systemgroup.com.apple.mobilegestaltcache/Library/Caches/"
    "com.apple.MobileGestalt.plist"
)


def parse_version(version: Any) -> tuple[int, ...]:
    """Parse a dotted iOS version string into an integer tuple.

    Tolerant of missing/non-string values and suffixes such as ``9.3.5 (13G36)``.
    Unparseable input yields ``(0,)`` so callers treat it as unsupported.
    """
    if version is None:
        return (0,)
    if isinstance(version, (tuple, list)):
        try:
            parts = tuple(int(part) for part in version)
        except (TypeError, ValueError):
            return (0,)
        return parts or (0,)
    if isinstance(version, (bytes, bytearray)):
        version = bytes(version).decode("ascii", errors="ignore")
    text = str(version).strip()
    if not text:
        return (0,)
    parts: list[int] = []
    for raw in text.split("."):
        match = re.match(r"\s*(\d+)", raw)
        if not match:
            break
        parts.append(int(match.group(1)))
    return tuple(parts) if parts else (0,)


def as_bool(value: Any) -> bool:
    """Coerce MobileGestalt/plist boolean-ish values safely."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value).decode("utf-8", errors="ignore")
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"1", "true", "yes", "on"}:
            return True
        if text in {"0", "false", "no", "off", ""}:
            return False
        return bool(text)
    return bool(value)


def resource_data(name: str) -> bytes:
    return (DATA_DIR / name).read_bytes()


def payload_resource_name(version: Any) -> str:
    parsed = version if isinstance(version, tuple) else parse_version(version)
    return "payload.sql" if parsed >= (8,) else "payload_ios7.sql"


def gestalt_cache_path(version: Any) -> str:
    parsed = version if isinstance(version, tuple) else parse_version(version)
    return GESTALT_CACHE_CONTAINER if parsed >= (10, 3) else GESTALT_CACHE_LEGACY


def build_db_from_sql(sql: bytes, source: str, destination: str) -> bytes:
    sql_text = (
        sql.decode("utf-8")
        .replace("SOURCE_PATH", source)
        .replace("DEST_PATH", destination)
    )
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            tmp_path = tmp.name
        con = sqlite3.connect(tmp_path)
        try:
            con.executescript(sql_text)
            con.commit()
        finally:
            con.close()
        with open(tmp_path, "rb") as f:
            return f.read()
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except FileNotFoundError:
                pass


def patch_gestalt(data: bytes) -> bytes:
    cache = plistlib.loads(data)
    if not isinstance(cache, dict):
        raise ValueError("MobileGestalt cache is not a plist dictionary")
    extra = cache.get("CacheExtra")
    if not isinstance(extra, dict):
        extra = {}
        cache["CacheExtra"] = extra
    extra["a6vjPkzcRjrsXmniFsm0dg"] = True
    return plistlib.dumps(cache, fmt=plistlib.FMT_BINARY)


def build_template(build: str | None) -> bytes | None:
    if build is None:
        return None
    build_key = str(build).strip()
    entry = json.loads(resource_data("templates.json")).get(build_key)
    if entry is None:
        return None
    return patch_gestalt(plistlib.dumps({
        "CacheVersion": build_key,
        "CacheUUID": entry[0],
        "CacheData": bytes(9 * int(entry[1])),
        "CacheExtra": {},
    }))


async def _close_lockdown(lockdown) -> None:
    if lockdown is None:
        return
    try:
        result = lockdown.close()
        if inspect.isawaitable(result):
            await result
    except Exception:
        pass


async def restart(lockdown, timeout: float = 30.0) -> None:
    from pymobiledevice3.exceptions import ConnectionTerminatedError
    from pymobiledevice3.services.diagnostics import DiagnosticsService

    try:
        async with DiagnosticsService(lockdown=lockdown) as diagnostics:
            await asyncio.wait_for(diagnostics.restart(), timeout=timeout)
    except ConnectionTerminatedError:
        pass


async def wait_for_device(
    timeout: float = 360,
    poll_interval: float = 2.0,
    attempt_timeout: float = 15.0,
):
    from pymobiledevice3.lockdown import create_using_usbmux
    from pymobiledevice3.services.diagnostics import DiagnosticsService

    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        lockdown = None
        try:
            remaining = max(0.01, deadline - time.monotonic())
            effective_timeout = min(attempt_timeout, remaining)

            async def _probe():
                nonlocal lockdown
                lockdown = await create_using_usbmux()
                async with DiagnosticsService(lockdown=lockdown) as diagnostics:
                    await diagnostics.mobilegestalt(keys=["ProductType"])

            await asyncio.wait_for(_probe(), timeout=effective_timeout)
            return lockdown
        except Exception as exc:
            last_error = exc
            await _close_lockdown(lockdown)
            lockdown = None
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            await asyncio.sleep(min(poll_interval, remaining))

    detail = f": {last_error}" if last_error else ""
    raise TimeoutError(f"Device did not reconnect in time ({timeout}s){detail}")


def _is_activated_state(value: Any) -> bool:
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value).decode("utf-8", errors="ignore")
    return isinstance(value, str) and value.strip().lower() == "activated"


async def wait_for_activation(
    log=print,
    timeout: float = 180,
    poll_interval: float = 5.0,
    reconnect_timeout: float = 360,
) -> None:
    lockdown = await wait_for_device(timeout=reconnect_timeout)
    log("Waiting for activation...")
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            await asyncio.sleep(poll_interval)
            try:
                state = await asyncio.wait_for(
                    lockdown.get_value(key="ActivationState"), timeout=15.0
                )
            except Exception:
                await _close_lockdown(lockdown)
                try:
                    lockdown = await wait_for_device(timeout=30)
                except TimeoutError as exc:
                    raise RuntimeError(
                        "Device did not reconnect while waiting for activation"
                    ) from exc
                continue
            if _is_activated_state(state):
                return
        raise RuntimeError("Device did not activate after reboot, please try again")
    finally:
        await _close_lockdown(lockdown)


async def afc_write_chunked(afc, filename: str, data: bytes, chunk_size: int = 32768) -> None:
    """Write a file through AFC in bounded chunks.

    pymobiledevice3 11.55's set_file_contents() can submit a whole file as one
    AFC WRITE packet because MAXIMUM_WRITE_SIZE is 1 GiB.  Over usbipd/WSL on
    legacy iOS 9 devices this can stall for large files (the 122880-byte
    downloads.28.sqlitedb).  Splitting into 32 KiB writes is compatible with
    older AFC implementations.
    """
    handle = await afc.fopen(filename, "w")
    try:
        await afc.fwrite(handle, data, chunk_size=chunk_size)
    finally:
        await afc.fclose(handle)


class ItunesstoredHacktivation:
    """Local hacktivation for non-jailbroken iOS 7.0-10.3.4 devices."""

    name = "itunesstored"
    min_version = (7,)
    max_version = (10, 3, 4)

    def __init__(self, log=print, attempts: int = DEFAULT_ATTEMPTS, template: bool = True):
        self.log = log
        self.attempts = attempts
        self.template = template

    def supports(self, version: tuple[int, ...]) -> bool:
        return self.min_version <= version <= self.max_version

    async def push_payload(
        self,
        lockdown,
        payload_db=None,
        plist=None,
        wait_timeout: float = 360,
    ):
        from pymobiledevice3.services.afc import AfcService

        async with AfcService(lockdown=lockdown) as afc:
            for filename in await afc.listdir("Downloads"):
                await afc.rm("Downloads/" + filename)

            if payload_db is not None:
                await asyncio.sleep(3)
                self.log("Writing Downloads/downloads.28.sqlitedb via chunked AFC...")
                await afc_write_chunked(afc, "Downloads/downloads.28.sqlitedb", payload_db)
                self.log("Wrote Downloads/downloads.28.sqlitedb")
            if plist is not None:
                self.log("Writing Downloads/patched.plist via AFC...")
                await afc_write_chunked(afc, "Downloads/patched.plist", plist)
                self.log("Wrote Downloads/patched.plist")
        try:
            await restart(lockdown)
        finally:
            await _close_lockdown(lockdown)
        return await wait_for_device(timeout=wait_timeout)

    async def pull_cache(
        self,
        lockdown,
        pull_db,
        poll_interval: float = 5.0,
        wait_timeout: float = 30,
    ):
        from pymobiledevice3.services.afc import AfcService

        lockdown = await self.push_payload(lockdown, pull_db)
        for _ in range(15):
            try:
                async with AfcService(lockdown=lockdown) as afc:
                    if "pulled.plist" in await afc.listdir("Downloads"):
                        return lockdown, await afc.get_file_contents(
                            "/Downloads/pulled.plist"
                        )
            except Exception:
                await _close_lockdown(lockdown)
                lockdown = await wait_for_device(timeout=wait_timeout)
            await asyncio.sleep(poll_interval)
        return lockdown, None

    async def should_hactivate(self, lockdown, timeout: float = 15.0) -> bool:
        from pymobiledevice3.services.diagnostics import DiagnosticsService

        async with DiagnosticsService(lockdown=lockdown) as diagnostics:
            gestalt = await asyncio.wait_for(
                diagnostics.mobilegestalt(keys=["ShouldHactivate"]),
                timeout=timeout,
            )
        if not isinstance(gestalt, dict):
            return False
        return as_bool(gestalt.get("ShouldHactivate"))

    async def run(self, lockdown) -> None:
        raw_version = getattr(lockdown, "product_version", None)
        if raw_version is None:
            all_values = getattr(lockdown, "all_values", None)
            if isinstance(all_values, dict):
                raw_version = all_values.get("ProductVersion")
        version = parse_version(raw_version)
        if not self.supports(version):
            raise RuntimeError(f"Unsupported iOS version for itunesstored flow: {version}")

        target = gestalt_cache_path(version)
        sql = resource_data(payload_resource_name(version))
        payload_db = build_db_from_sql(
            sql, "/private/var/mobile/Media/Downloads/patched.plist", target
        )
        pull_db = build_db_from_sql(
            sql, target, "/private/var/mobile/Media/Downloads/pulled.plist"
        )

        raw_build = getattr(lockdown, "product_build_version", None)
        if raw_build is None:
            all_values = getattr(lockdown, "all_values", None)
            if isinstance(all_values, dict):
                raw_build = all_values.get("BuildVersion")
        build = str(raw_build).strip() if raw_build else None

        template = build_template(build) if self.template else None
        if template is not None:
            self.log(f"Using built-in MobileGestalt template for build {build}")
        elif self.template:
            self.log(
                f"No built-in MobileGestalt template for build {build or 'unknown'}; "
                "will pull the device cache"
            )
        plist = template
        original_lockdown = lockdown
        try:
            for attempt in range(self.attempts):
                if plist is None:
                    self.log("Pulling device MobileGestalt cache...")
                    lockdown, cache = await self.pull_cache(lockdown, pull_db)
                    if cache is not None:
                        try:
                            plist = patch_gestalt(cache)
                        except Exception as exc:
                            self.log(f"Failed to parse pulled MobileGestalt cache: {exc}")
                            plist = None
                        if plist is not None:
                            self.log("Cache pulled; letting device rebuild the cache...")
                            # let device rebuild the cache
                            lockdown = await self.push_payload(lockdown)
                            await asyncio.sleep(30)

                if plist is not None:
                    self.log("Writing payload files to Downloads and rebooting device...")
                    lockdown = await self.push_payload(lockdown, payload_db, plist)
                    self.log("Device reconnected; checking ShouldHactivate...")
                    await asyncio.sleep(15)
                    for _ in range(12):
                        try:
                            hactivated = await self.should_hactivate(lockdown)
                        except Exception as exc:
                            self.log(f"ShouldHactivate check failed: {exc}")
                            hactivated = False
                        if hactivated:
                            self.log("ShouldHactivate=true; rebooting device...")
                            await restart(lockdown)
                            return
                        await asyncio.sleep(5)

                if template is not None:
                    # template was not accepted, use the device's own cache
                    template = None
                    plist = None
                    self.log("Template was not accepted; falling back to device cache.")

                if attempt + 1 < self.attempts:
                    self.log(
                        f"Retrying activation (attempt {attempt + 2}/{self.attempts})"
                    )
                    await asyncio.sleep(5)

            raise RuntimeError(
                "Activation failed after multiple attempts. "
                "Make sure the target device is connected to Wi-Fi."
            )
        finally:
            if lockdown is not original_lockdown:
                await _close_lockdown(lockdown)
