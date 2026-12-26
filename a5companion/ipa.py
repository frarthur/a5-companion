"""IPA inspection, compatibility validation and chunked AFC upload helpers.

An IPA is a ZIP archive containing ``Payload/<Name>.app``.  To run on an A5
device under iOS 9.3.5/9.3.6 the executable must contain a 32-bit ARM slice
(armv7/armv7s/armv6) and advertise a minimum iOS version <= 9.3.6.  All checks
are purely local and offline (stdlib ``zipfile``/``plistlib``/struct parsing).
"""

from __future__ import annotations

import io
import os
import plistlib
import re
import struct
import zipfile
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Tuple

CPU_TYPE_ARM = 12
CPU_TYPE_ARM64 = 0x0100000C
CPU_TYPE_ARM64_32 = 0x0200000C
CPU_TYPE_X86 = 7
CPU_TYPE_X86_64 = 0x01000007

ARM_SUBTYPES = {
    5: "armv4t",
    6: "armv6",
    7: "armv5tej",
    8: "armv7",
    9: "armv7",
    10: "armv7f",
    11: "armv7s",
    12: "armv7k",
    13: "armv8",
    14: "armv6m",
}

DEVICE_FAMILIES = {
    1: "iPhone/iPod",
    2: "iPad",
    3: "Apple TV",
    4: "Watch",
    7: "HomePod",
}

MAX_IPA_BYTES = 1024 * 1024 * 1024  # 1 GiB safety limit for uploads
DEFAULT_CHUNK_SIZE = 32768
DEVICE_DOCUMENTS_DIR = "/var/mobile/Documents"
MEDIA_DOWNLOADS_DIR = "/Downloads"

_FILENAME_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


class IpaValidationError(ValueError):
    """Raised when an IPA cannot be inspected at all."""


def _arch_label(cputype: int, cpusubtype: int, bits: int) -> str:
    subtype = cpusubtype & 0x00FFFFFF
    if cputype == CPU_TYPE_ARM:
        return ARM_SUBTYPES.get(subtype, f"arm(subtype {subtype})")
    if cputype == CPU_TYPE_ARM64:
        return "arm64"
    if cputype == CPU_TYPE_ARM64_32:
        return "arm64_32"
    if cputype == CPU_TYPE_X86:
        return "i386"
    if cputype == CPU_TYPE_X86_64:
        return "x86_64"
    return f"cpu-{cputype:#x}"


def parse_macho_archs(header: bytes) -> Dict[str, Any]:
    """Parse Mach-O / fat headers and return the embedded architecture slices."""
    result: Dict[str, Any] = {"format": "unknown", "archs": []}
    if len(header) < 8:
        return result

    def add(cputype: int, cpusubtype: int, bits: int) -> None:
        result["archs"].append(
            {
                "cputype": cputype,
                "cpusubtype": cpusubtype & 0x00FFFFFF,
                "bits": bits,
                "arch": _arch_label(cputype, cpusubtype, bits),
                "is_arm32": cputype == CPU_TYPE_ARM and bits == 32,
                "is_arm64": cputype in (CPU_TYPE_ARM64, CPU_TYPE_ARM64_32),
            }
        )

    magic_bytes = header[:4]
    # Thin binaries: magic encodes endianness and 32/64-bit header.
    thin = {
        b"\xce\xfa\xed\xfe": ("<", 32),
        b"\xfe\xed\xfa\xce": (">", 32),
        b"\xcf\xfa\xed\xfe": ("<", 64),
        b"\xfe\xed\xfa\xcf": (">", 64),
    }
    if magic_bytes in thin:
        endian, bits = thin[magic_bytes]
        cputype, cpusubtype = struct.unpack(endian + "II", header[4:12])
        result["format"] = "thin"
        add(cputype, cpusubtype, bits)
        return result

    # Universal (fat) binaries: big-endian fat header (or little-endian variant).
    if magic_bytes in (b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"):
        endian = ">" if magic_bytes == b"\xca\xfe\xba\xbe" else "<"
        nfat = struct.unpack(endian + "I", header[4:8])[0]
        if 0 < nfat <= 32 and len(header) >= 8 + nfat * 20:
            result["format"] = "fat"
            for index in range(nfat):
                offset = 8 + index * 20
                cputype, cpusubtype = struct.unpack(
                    endian + "II", header[offset:offset + 8]
                )
                add(cputype, cpusubtype, 64 if cputype in (CPU_TYPE_ARM64, CPU_TYPE_ARM64_32) else 32)
            return result
        return result

    if magic_bytes in (b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca"):
        endian = ">" if magic_bytes == b"\xca\xfe\xba\xbf" else "<"
        nfat = struct.unpack(endian + "I", header[4:8])[0]
        if 0 < nfat <= 32 and len(header) >= 8 + nfat * 32:
            result["format"] = "fat64"
            for index in range(nfat):
                offset = 8 + index * 32
                cputype, cpusubtype = struct.unpack(
                    endian + "II", header[offset:offset + 8]
                )
                # 64-bit arch entries can still describe 32-bit ARM slices
                # (bits are determined by the slice's own Mach-O header).
                bits = 64 if cputype in (CPU_TYPE_ARM64, CPU_TYPE_ARM64_32) else 32
                add(cputype, cpusubtype, bits)
            return result
    return result


def _parse_version_tuple(value: Any) -> Optional[Tuple[int, ...]]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    parts: List[int] = []
    for raw in text.split("."):
        match = re.match(r"\s*(\d+)", raw)
        if not match:
            break
        parts.append(int(match.group(1)))
    return tuple(parts) if parts else None


def _version_gt(version: Tuple[int, ...], limit: Tuple[int, ...]) -> bool:
    width = max(len(version), len(limit))
    left = version + (0,) * (width - len(version))
    right = limit + (0,) * (width - len(limit))
    return left > right


def _inspect_zip(zf: zipfile.ZipFile, size_bytes: int, filename: str = "") -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    info_dict: Dict[str, Any] = {}
    binary: Dict[str, Any] = {
        "format": "unknown",
        "archs": [],
        "has_32bit_arm": False,
        "has_64bit_arm": False,
        "compatible_ios9_32bit": False,
    }

    names = zf.namelist()
    info_paths = [
        name
        for name in names
        if re.match(r"^Payload/[^/]+\.app/Info\.plist$", name)
        and not name.startswith("__MACOSX/")
    ]
    if not info_paths:
        errors.append("Info.plist introuvable (archive IPA invalide : attendu Payload/<App>.app/Info.plist).")
        return {
            "valid": False,
            "status": "incompatible",
            "errors": errors,
            "warnings": warnings,
            "info": info_dict,
            "binary": binary,
            "size_bytes": size_bytes,
            "filename": filename,
        }
    if len(info_paths) > 1:
        warnings.append(f"Plusieurs applications trouvées dans l'archive ({len(info_paths)}) ; la première est analysée.")

    info_path = info_paths[0]
    app_dir = info_path.rsplit("/", 1)[0]
    raw_info = b""
    try:
        with zf.open(info_path) as handle:
            raw_info = handle.read(4 * 1024 * 1024)
        plist = plistlib.loads(raw_info)
        if not isinstance(plist, dict):
            raise ValueError("Info.plist n'est pas un dictionnaire")
    except Exception as exc:  # noqa: BLE001 - report any parse failure to UI
        errors.append(f"Impossible de lire Info.plist : {exc}")
        return {
            "valid": False,
            "status": "incompatible",
            "errors": errors,
            "warnings": warnings,
            "info": info_dict,
            "binary": binary,
            "size_bytes": size_bytes,
            "filename": filename,
        }

    app_name = app_dir.rsplit("/", 1)[-1].removesuffix(".app")
    bundle_id = str(plist.get("CFBundleIdentifier") or "").strip()
    display_name = str(
        plist.get("CFBundleDisplayName") or plist.get("CFBundleName") or app_name
    ).strip()
    short_version = str(plist.get("CFBundleShortVersionString") or "").strip()
    build_version = str(plist.get("CFBundleVersion") or "").strip()
    minimum_os = str(plist.get("MinimumOSVersion") or "").strip()
    executable_name = str(plist.get("CFBundleExecutable") or "").strip() or app_name
    families_raw = plist.get("UIDeviceFamily") or []
    families: List[str] = []
    if isinstance(families_raw, (list, tuple)):
        for item in families_raw:
            try:
                families.append(DEVICE_FAMILIES.get(int(item), str(item)))
            except (TypeError, ValueError):
                families.append(str(item))
    platforms = plist.get("CFBundleSupportedPlatforms") or []
    if isinstance(platforms, str):
        platforms = [platforms]
    info_dict = {
        "name": display_name,
        "app_name": app_name,
        "bundle_id": bundle_id,
        "version": short_version,
        "build": build_version,
        "minimum_os": minimum_os,
        "executable": executable_name,
        "device_family": families,
        "supported_platforms": [str(p) for p in platforms],
    }

    if not bundle_id:
        warnings.append("CFBundleIdentifier absent de l'Info.plist.")
    if platforms and "iPhoneOS" not in [str(p) for p in platforms]:
        errors.append(
            "L'application ne déclare pas la plateforme iPhoneOS "
            f"({', '.join(str(p) for p in platforms)})."
        )

    if minimum_os:
        min_tuple = _parse_version_tuple(minimum_os)
        if min_tuple and _version_gt(min_tuple, (9, 3, 6)):
            errors.append(
                f"MinimumOSVersion {minimum_os} est supérieur à iOS 9.3.6 : incompatible avec l'appareil."
            )
    else:
        warnings.append("MinimumOSVersion absent : compatibilité iOS 9 supposée mais non déclarée.")

    executable_path = f"{app_dir}/{executable_name}"
    if executable_path not in names:
        # Try a case-insensitive match before failing.
        lower_map = {n.lower(): n for n in names}
        executable_path = lower_map.get(executable_path.lower(), "")
    if not executable_path:
        errors.append(f"Exécutable introuvable dans l'archive ({app_dir}/{executable_name}).")
    else:
        try:
            with zf.open(executable_path) as handle:
                header = handle.read(65536)
            macho = parse_macho_archs(header)
            archs = macho["archs"]
            binary["format"] = macho["format"]
            binary["archs"] = [
                {
                    "arch": a["arch"],
                    "bits": a["bits"],
                    "cputype": a["cputype"],
                    "cpusubtype": a["cpusubtype"],
                }
                for a in archs
            ]
            binary["has_32bit_arm"] = any(a["is_arm32"] for a in archs)
            binary["has_64bit_arm"] = any(a["is_arm64"] for a in archs)
            binary["compatible_ios9_32bit"] = bool(binary["has_32bit_arm"])
            if not archs:
                errors.append(
                    "En-tête Mach-O non reconnu : impossible de vérifier la présence d'une tranche 32-bit ARM."
                )
            elif not binary["has_32bit_arm"]:
                if binary["has_64bit_arm"]:
                    errors.append(
                        "Binaire 64-bit uniquement (arm64) : incompatible avec iOS 9.3.5/9.3.6 sur A5 32-bit."
                    )
                else:
                    labels = ", ".join(sorted({a["arch"] for a in archs}))
                    errors.append(
                        f"Aucune tranche 32-bit ARM (architectures : {labels}) : incompatible avec A5 iOS 9."
                    )
            elif all(not a["is_arm32"] or a["arch"] in ("armv6", "armv6m", "armv5tej", "armv4t") for a in archs if a["is_arm32"]):
                warnings.append(
                    "Seules des tranches ARM anciennes (armv6/armv5) sont présentes : "
                    "l'exécution sur iOS 9.3.5 n'est pas garantie."
                )
            if binary["has_64bit_arm"] and binary["has_32bit_arm"]:
                warnings.append("Binaire universel 32-bit + 64-bit : la tranche 32-bit sera utilisée sur A5.")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Impossible de lire l'exécutable : {exc}")

    if size_bytes > 512 * 1024 * 1024:
        warnings.append("IPA volumineux (> 512 Mio) : le transfert AFC peut être long.")

    status = "incompatible" if errors else ("warning" if warnings else "ok")
    return {
        "valid": len(errors) == 0,
        "status": status,
        "errors": errors,
        "warnings": warnings,
        "info": info_dict,
        "binary": binary,
        "size_bytes": size_bytes,
        "filename": filename,
    }


def validate_ipa_bytes(data: bytes, filename: str = "") -> Dict[str, Any]:
    """Validate IPA bytes and return a serialisable report."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001
        return {
            "valid": False,
            "status": "incompatible",
            "errors": [f"Archive IPA invalide (ZIP illisible) : {exc}"],
            "warnings": [],
            "info": {},
            "binary": {"format": "unknown", "archs": [], "has_32bit_arm": False,
                       "has_64bit_arm": False, "compatible_ios9_32bit": False},
            "size_bytes": len(data),
            "filename": filename,
        }
    with zf:
        return _inspect_zip(zf, len(data), filename)


def validate_ipa_file(path: str | os.PathLike[str]) -> Dict[str, Any]:
    """Validate an IPA file on disk (reads the archive directly, no full load)."""
    file_path = Path(path)
    filename = file_path.name
    if not file_path.is_file():
        return {
            "valid": False,
            "status": "incompatible",
            "errors": [f"Fichier introuvable : {file_path}"],
            "warnings": [],
            "info": {},
            "binary": {"format": "unknown", "archs": [], "has_32bit_arm": False,
                       "has_64bit_arm": False, "compatible_ios9_32bit": False},
            "size_bytes": 0,
            "filename": filename,
        }
    size_bytes = file_path.stat().st_size
    try:
        zf = zipfile.ZipFile(file_path)
    except Exception as exc:  # noqa: BLE001
        return {
            "valid": False,
            "status": "incompatible",
            "errors": [f"Archive IPA invalide (ZIP illisible) : {exc}"],
            "warnings": [],
            "info": {},
            "binary": {"format": "unknown", "archs": [], "has_32bit_arm": False,
                       "has_64bit_arm": False, "compatible_ios9_32bit": False},
            "size_bytes": size_bytes,
            "filename": filename,
        }
    with zf:
        report = _inspect_zip(zf, size_bytes, filename)
    if not filename.lower().endswith(".ipa"):
        report["warnings"].append("L'extension du fichier n'est pas .ipa.")
        if report["status"] == "ok":
            report["status"] = "warning"
    return report


def sanitize_ipa_filename(name: str) -> str:
    """Return a simple safe ``.ipa`` basename (no path traversal)."""
    raw = str(name or "").replace("\\", "/").split("/")[-1].strip()
    raw = _FILENAME_UNSAFE.sub("_", raw).strip("._")
    if not raw:
        raw = "app.ipa"
    if raw.lower().endswith(".ipa"):
        stem = raw[:-4]
    else:
        stem = raw
    stem = _FILENAME_UNSAFE.sub("_", stem).strip("._") or "app"
    stem = stem[:80]
    return f"{stem}.ipa"


def device_documents_path(safe_filename: str) -> str:
    return f"{DEVICE_DOCUMENTS_DIR}/{sanitize_ipa_filename(safe_filename)}"


def media_downloads_path(safe_filename: str) -> str:
    return f"{MEDIA_DOWNLOADS_DIR}/{sanitize_ipa_filename(safe_filename)}"


async def afc_write_file_chunked(
    afc,
    remote_path: str,
    local_path: str | os.PathLike[str],
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> int:
    """Stream a local file to an AFC path in bounded chunks.

    Legacy iOS 9 AFC implementations can stall on very large single WRITE
    packets (see docs/HISTORY-A5.md); 32 KiB chunks avoid that.
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    written = 0
    handle = await afc.fopen(remote_path, "w")
    try:
        with open(local_path, "rb") as local:
            while True:
                chunk = local.read(chunk_size)
                if not chunk:
                    break
                await afc.fwrite(handle, chunk, chunk_size=chunk_size)
                written += len(chunk)
    finally:
        await afc.fclose(handle)
    return written


async def afc_write_bytes_chunked(
    afc,
    remote_path: str,
    data: bytes,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> int:
    """Write in-memory bytes to an AFC path in bounded chunks."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    written = 0
    handle = await afc.fopen(remote_path, "w")
    try:
        view = memoryview(data)
        for offset in range(0, len(view), chunk_size):
            chunk = bytes(view[offset:offset + chunk_size])
            await afc.fwrite(handle, chunk, chunk_size=chunk_size)
            written += len(chunk)
    finally:
        await afc.fclose(handle)
    return written


def format_size(num_bytes: int) -> str:
    value = float(num_bytes or 0)
    for unit in ("o", "Kio", "Mio", "Gio"):
        if value < 1024 or unit == "Gio":
            return f"{value:.0f} {unit}" if unit == "o" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} Gio"
