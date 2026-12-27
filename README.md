<p align="right"><a href="README.fr.md"><kbd>&nbsp;🇫🇷&nbsp;Français</kbd></a></p>

# A5 Companion

Local desktop assistant for Apple A5 (S5L8942) devices on iOS 9.3.5/9.3.6: iPod touch 5 and iPad mini 1. It walks through connecting the device, local hacktivation, jailbreak checks and IPA installation, with no network calls or accounts. The interface is in French.

## Features

- Six-step wizard: connection, preflight, scan, hacktivation, jailbreak, IPA
- Local hacktivation through `itunesstored` and `MobileGestalt`
- Jailbreak assistant: detects Cydia, SSH, AFC2, Filza, `ipainstaller`
- Local IPA validation (32-bit ARM, `MinimumOSVersion` ≤ 9.3.6)
- IPA transfer over AFC2 or AFC media, optional `ipainstaller` run over SSH
- Mock backend with scenarios for offline demos and tests

## Requirements

- Windows with WSL 2 (Ubuntu) and Python 3.10+
- [`usbipd-win`](https://github.com/dorssel/usbipd-win) to share the USB device with WSL
- Apple A5 device on iOS 9.3.5/9.3.6, Wi-Fi enabled, connected by USB
- `pymobiledevice3==11.55.0` and `paramiko` in the WSL virtual environment

## Installation

In WSL, from the cloned repository:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

## Usage

On Windows, double-click `A5-Companion.bat` (or run `powershell -ExecutionPolicy Bypass -File .\scripts\launch_windows.ps1`). It starts the local server in WSL on `http://127.0.0.1:8765`, opens it in an app window and enables write mode, with explicit confirmation before each device write. `A5-Companion-Stop.bat` stops the server.

```powershell
.\A5-Companion.bat --backend mock    # offline demo, no device
.\A5-Companion.bat --read-only       # scan, preflight and validation only
```

Headless server, read-only by default; add `--allow-write` for device-modifying actions:

```bash
.venv/bin/python -m a5companion --backend pymobiledevice3 --allow-write
# then open http://127.0.0.1:8765
```

## Configuration

| Variable | Role |
| --- | --- |
| `A5_BACKEND` | Backend for `scripts/run_wsl.sh`: `mock`, `pymobiledevice3` or `auto` |
| `A5_ALLOW_WRITE` | Set to `1` to allow device writes with `scripts/run_wsl.sh` |
| `A5_SSH_PASSWORD` | Root password for SSH on the device (default `alpine`) |
| `A5_SCENARIO` / `A5_PORT` | Mock scenario and server port for `scripts/run_wsl.sh` |

The server listens on `127.0.0.1` without authentication or TLS. Local hacktivation does not remove the Apple/iCloud activation lock, and the jailbreak itself is done on the device, for example with Carbon in Safari.

## License

MIT
