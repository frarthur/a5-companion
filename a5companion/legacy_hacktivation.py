"""Adapted hacktiv8 itunesstored flow for iOS 7.0-10.3.4 (MIT).

Original project: hacktiv8 (formerly A5_Bypass_OSS), Copyright (c) 2026 overcast302.
See THIRD_PARTY_hacktiv8_LICENSE.txt.

Only the normal-mode itunesstored/MobileGestalt path is included here.
The original SFTP path for older jailbroken iOS 4-8.4.1 is intentionally not included.
"""

from __future__ import annotations

import asyncio
import json
import os
import plistlib
import sqlite3
import tempfile
import time
from pathlib import Path

DEFAULT_ATTEMPTS = 5
DATA_DIR = Path(__file__).resolve().parent / "data" / "itunesstored"


def parse_version(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in version.split("."))


def resource_data(name: str) -> bytes:
    return (DATA_DIR / name).read_bytes()


def build_db_from_sql(sql: bytes, source: str, destination: str) -> bytes:
    sql_text = sql.decode().replace("SOURCE_PATH", source).replace("DEST_PATH", destination)
    tmp = tempfile.NamedTemporaryFile(delete=False)
    tmp.close()
    try:
        con = sqlite3.connect(tmp.name)
        con.executescript(sql_text)
        con.commit()
        con.close()
        with open(tmp.name, "rb") as f:
            return f.read()
    finally:
        os.unlink(tmp.name)


def patch_gestalt(data: bytes) -> bytes:
    cache = plistlib.loads(data)
    cache["CacheExtra"]["a6vjPkzcRjrsXmniFsm0dg"] = True
    return plistlib.dumps(cache, fmt=plistlib.FMT_BINARY)


def build_template(build: str) -> bytes | None:
    entry = json.loads(resource_data("templates.json")).get(build)
    if entry is None:
        return None
    return patch_gestalt(plistlib.dumps({
        "CacheVersion": build,
        "CacheUUID": entry[0],
        "CacheData": bytes(9 * entry[1]),
        "CacheExtra": {},
    }))


async def restart(lockdown) -> None:
    from pymobiledevice3.exceptions import ConnectionTerminatedError
    from pymobiledevice3.services.diagnostics import DiagnosticsService

    try:
        async with DiagnosticsService(lockdown=lockdown) as diagnostics:
            await diagnostics.restart()
    except ConnectionTerminatedError:
        pass


async def wait_for_device(timeout: int = 360):
    from pymobiledevice3.lockdown import create_using_usbmux
    from pymobiledevice3.services.diagnostics import DiagnosticsService

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            lockdown = await create_using_usbmux()
            async with DiagnosticsService(lockdown=lockdown) as diagnostics:
                await diagnostics.mobilegestalt(keys=["ProductType"])
            return lockdown
        except Exception:
            await asyncio.sleep(2)
    raise TimeoutError("Device did not reconnect in time")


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

    async def push_payload(self, lockdown, payload_db=None, plist=None):
        from pymobiledevice3.services.afc import AfcService

        async with AfcService(lockdown=lockdown) as afc:
            for filename in await afc.listdir("Downloads"):
                await afc.rm("Downloads/" + filename)

            if payload_db is not None:
                await asyncio.sleep(3)
                await afc.set_file_contents("Downloads/downloads.28.sqlitedb", payload_db)
            if plist is not None:
                await afc.set_file_contents("Downloads/patched.plist", plist)
        await restart(lockdown)
        return await wait_for_device()

    async def pull_cache(self, lockdown, pull_db):
        from pymobiledevice3.services.afc import AfcService

        lockdown = await self.push_payload(lockdown, pull_db)
        for _ in range(15):
            try:
                async with AfcService(lockdown=lockdown) as afc:
                    if "pulled.plist" in await afc.listdir("Downloads"):
                        return lockdown, await afc.get_file_contents("/Downloads/pulled.plist")
            except Exception:
                lockdown = await wait_for_device(timeout=30)
            await asyncio.sleep(5)
        return lockdown, None

    async def should_hactivate(self, lockdown) -> bool:
        from pymobiledevice3.services.diagnostics import DiagnosticsService

        async with DiagnosticsService(lockdown=lockdown) as diagnostics:
            gestalt = await diagnostics.mobilegestalt(keys=["ShouldHactivate"])
        return bool(gestalt.get("ShouldHactivate"))

    async def run(self, lockdown) -> None:
        version = parse_version(lockdown.product_version)
        if version >= (10, 3):
            target = (
                "/private/var/containers/Shared/SystemGroup/"
                "systemgroup.com.apple.mobilegestaltcache/Library/Caches/"
                "com.apple.MobileGestalt.plist"
            )
        else:
            target = "/private/var/mobile/Library/Caches/com.apple.MobileGestalt.plist"

        sql = resource_data("payload.sql" if version >= (8,) else "payload_ios7.sql")
        payload_db = build_db_from_sql(
            sql, "/private/var/mobile/Media/Downloads/patched.plist", target
        )
        pull_db = build_db_from_sql(
            sql, target, "/private/var/mobile/Media/Downloads/pulled.plist"
        )

        template = build_template(lockdown.product_build_version) if self.template else None
        plist = template
        for attempt in range(self.attempts):
            if plist is None:
                lockdown, cache = await self.pull_cache(lockdown, pull_db)
                if cache is not None:
                    plist = patch_gestalt(cache)
                    lockdown = await self.push_payload(lockdown)
                    await asyncio.sleep(30)

            if plist is not None:
                lockdown = await self.push_payload(lockdown, payload_db, plist)
                await asyncio.sleep(15)
                for _ in range(12):
                    if await self.should_hactivate(lockdown):
                        self.log("ShouldHactivate=true; rebooting device...")
                        await restart(lockdown)
                        return
                    await asyncio.sleep(5)

            if template is not None:
                template = None
                plist = None

            self.log(f"Retrying activation (attempt {attempt + 2}/{self.attempts})")
            await asyncio.sleep(5)

        raise RuntimeError(
            "Activation failed after multiple attempts. "
            "Make sure the target device is connected to Wi-Fi."
        )
