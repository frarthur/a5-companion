#!/usr/bin/env python3
"""Read-only device probe using the A5 Companion backend."""

import asyncio
import sys

from a5companion.backends.pymobiledevice import PymobiledeviceBackend


def main() -> int:
    snapshot = asyncio.run(PymobiledeviceBackend().probe())
    print(snapshot.to_dict())
    return 0 if snapshot.connected else 1


if __name__ == "__main__":
    sys.exit(main())
