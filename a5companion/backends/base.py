"""Abstract backend contract."""

from __future__ import annotations

from typing import Awaitable, Callable, Protocol

from a5companion.models import DeviceSnapshot

LogFn = Callable[[str], None]


class DeviceBackend(Protocol):
    name: str
    supports_write: bool

    async def probe(self) -> DeviceSnapshot:
        ...

    async def hacktivate(self, log: LogFn) -> DeviceSnapshot:
        ...
