"""Shared IPA byte builder for tests (not collected by pytest)."""

import io
import plistlib
import struct
import zipfile


def make_ipa_bytes(
    *,
    bits=32,
    cputype=12,
    subtype=9,
    minimum_os="8.0",
    bundle_id="com.example.game",
):
    if bits == 32:
        binary = b"\xce\xfa\xed\xfe" + struct.pack("<II", cputype, subtype) + b"\x00" * 64
    else:
        binary = b"\xcf\xfa\xed\xfe" + struct.pack("<II", cputype, subtype) + b"\x00" * 64
    info = {
        "CFBundleIdentifier": bundle_id,
        "CFBundleName": "Test Game",
        "CFBundleShortVersionString": "1.9.13",
        "CFBundleVersion": "4129",
        "MinimumOSVersion": minimum_os,
        "CFBundleExecutable": "Game",
        "CFBundleSupportedPlatforms": ["iPhoneOS"],
        "UIDeviceFamily": [1, 2],
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("Payload/Game.app/Info.plist", plistlib.dumps(info, fmt=plistlib.FMT_BINARY))
        zf.writestr("Payload/Game.app/Game", binary)
    return buf.getvalue()
