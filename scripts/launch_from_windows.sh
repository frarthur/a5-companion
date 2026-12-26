#!/usr/bin/env bash
# WSL-side bridge used by A5-Companion.bat / launch_windows.ps1.
# Runs the desktop launcher with the project venv when available.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"
cd "$ROOT_DIR"

if [[ -x "$ROOT_DIR/.venv/bin/python" ]]; then
  PYTHON_BIN="$ROOT_DIR/.venv/bin/python"
else
  PYTHON_BIN="python3"
fi

export PYTHONPATH="$ROOT_DIR${PYTHONPATH:+:$PYTHONPATH}"
export USBMUXD_SOCKET_ADDRESS="${USBMUXD_SOCKET_ADDRESS:-/var/run/usbmuxd}"
exec "$PYTHON_BIN" -m a5companion.launch "$@"
