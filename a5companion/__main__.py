"""CLI entry point for A5 Companion."""

from __future__ import annotations

import argparse

from a5companion import __version__
from a5companion.backends.mock import SCENARIOS, MockBackend
from a5companion.backends.pymobiledevice import PymobiledeviceBackend
from a5companion.controller import AppController
from a5companion.server import run_server


def build_backend(name: str, scenario: str):
    if name == "mock":
        return MockBackend(scenario=scenario)
    if name in ("pymobiledevice3", "real"):
        return PymobiledeviceBackend()
    if name == "auto":
        if PymobiledeviceBackend.is_available():
            return PymobiledeviceBackend()
        print("[warn] pymobiledevice3 not installed; falling back to mock backend.")
        return MockBackend(scenario=scenario)
    raise ValueError(f"Unknown backend: {name}")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="a5-companion",
        description=(
            "Local research workflow companion for Apple A5 S5L8942 devices "
            "(iPod touch 5, iPad mini 1 Wi-Fi) on iOS 9.3.5/9.3.6."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--backend",
        choices=["auto", "mock", "pymobiledevice3", "real"],
        default="auto",
        help="Device backend (real is an alias of pymobiledevice3)",
    )
    parser.add_argument(
        "--scenario",
        choices=sorted(SCENARIOS),
        default="locked_ipod",
        help="Mock scenario when using the mock backend",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--allow-write",
        action="store_true",
        help="Enable device-modifying actions (local hacktivation, IPA transfer)",
    )
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    backend = build_backend(args.backend, args.scenario)
    controller = AppController(backend, allow_write=args.allow_write)
    controller.log(
        f"A5 Companion {__version__} — backend={getattr(backend, 'name', '?')} "
        f"allow_write={args.allow_write}",
        "info",
    )
    if args.backend == "mock" or getattr(backend, "name", "") == "mock":
        controller.log(f"Scénario mock : {args.scenario}")
    if not args.allow_write:
        controller.log(
            "Mode lecture seule : aucune écriture appareil (ajoutez --allow-write pour activer).",
            "warn",
        )
    run_server(controller, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
