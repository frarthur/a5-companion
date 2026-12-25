# A5 Companion

Local research workflow companion for Apple A5 `S5L8942` devices:
- iPod touch 5 (`iPod5,1`)
- iPad mini 1 (`iPad2,5` / `iPad2,6` / `iPad2,7`)

## What it does

- Detects the device state through libimobiledevice/pymobiledevice3 (normal mode via usbmux).
- Centralises a guarded workflow:
  1. Device detection (`0x8942`, iOS 9.3.5/9.3.6)
  2. Local hacktivation (adapted from MIT-licensed `hacktiv8`)
  3. Manual jailbreak guidance (Carbon/Phoenix/EverPwnage etc. after home screen)
  4. Optional advanced/Pico handoff state
- Provides a local browser UI (no GUI toolkit dependency) and a mock backend for development without hardware.

## Important limits

- Local hacktivation does **not** remove the Apple/iCloud Activation Lock server-side and does not detach the Apple ID.
- Checkm8 on A5 cannot be performed from WSL/Windows; the app only detects `PWND:[checkm8]` for an external Pico/RP2040 handoff.
- Device writes are disabled by default. `--allow-write` is required for local hacktivation.
- No activation record, no server call, no credential collection.

## Quick start (mock backend, no device)

```bash
cd C:/dev/apple-research/a5-companion
python -m a5companion --backend mock --scenario locked_ipod --allow-write
# open http://127.0.0.1:8765
```

Other mock scenarios: `locked_ipad`, `activated_ipod`, `jailbroken_ipad`, `pwned_dfu_ipod`, `unsupported_a12`, `none`.

## Real device (WSL/Windows + usbipd)

```bash
python -m pip install -r requirements.txt
# make sure the device is in normal mode and visible through usbmuxd inside WSL
python -m a5companion --backend pymobiledevice3 --allow-write
```

Read-only mode (default, no `--allow-write`) only probes the device and displays the workflow.

## Tests

```bash
PYTHONPATH=. python -m unittest discover -s tests -v
```

## Credits / licences

- Local hacktivation logic and MobileGestalt payload templates adapted from `hacktiv8` (MIT, Copyright (c) 2026 overcast302). See `THIRD_PARTY_hacktiv8_LICENSE.txt`.
- Device communication via `pymobiledevice3`.
- A5 checkm8 hardware path research references `checkm8-a5`, `picom8` and `Legacy-iOS-Kit`.
