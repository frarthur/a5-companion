import asyncio
import io
import os
import plistlib
import struct
import tempfile
import unittest
import zipfile

from a5companion import ipa


def thin_macho(cputype=12, subtype=9, bits=32, endian="<"):
    if bits == 32:
        magic = b"\xce\xfa\xed\xfe" if endian == "<" else b"\xfe\xed\xfa\xce"
    else:
        magic = b"\xcf\xfa\xed\xfe" if endian == "<" else b"\xfe\xed\xfa\xcf"
    return magic + struct.pack(endian + "II", cputype, subtype) + b"\x00" * 64


def fat_macho(archs):
    header = b"\xca\xfe\xba\xbe" + struct.pack(">I", len(archs))
    entries = b""
    offset = 0x1000
    for cputype, subtype in archs:
        entries += struct.pack(">IIIII", cputype, subtype, offset, 0x1000, 12)
        offset += 0x1000
    return header + entries + b"\x00" * 128


def make_ipa(
    binary=None,
    *,
    info_overrides=None,
    app_name="TestApp",
    exe_name="TestApp",
    include_info=True,
    include_exe=True,
):
    info = {
        "CFBundleIdentifier": "com.example.testapp",
        "CFBundleName": "Test App",
        "CFBundleDisplayName": "Test App",
        "CFBundleShortVersionString": "1.2.3",
        "CFBundleVersion": "42",
        "MinimumOSVersion": "8.0",
        "CFBundleExecutable": exe_name,
        "CFBundleSupportedPlatforms": ["iPhoneOS"],
        "UIDeviceFamily": [1, 2],
    }
    if info_overrides:
        info.update(info_overrides)
    if binary is None:
        binary = thin_macho()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        if include_info:
            zf.writestr(
                f"Payload/{app_name}.app/Info.plist",
                plistlib.dumps(info, fmt=plistlib.FMT_BINARY),
            )
        if include_exe:
            zf.writestr(f"Payload/{app_name}.app/{exe_name}", binary)
    return buf.getvalue()


class MachOParsingTests(unittest.TestCase):
    def test_thin_32_armv7_little_endian(self):
        parsed = ipa.parse_macho_archs(thin_macho())
        self.assertEqual(parsed["format"], "thin")
        self.assertEqual(len(parsed["archs"]), 1)
        arch = parsed["archs"][0]
        self.assertEqual(arch["arch"], "armv7")
        self.assertEqual(arch["bits"], 32)
        self.assertTrue(arch["is_arm32"])
        self.assertFalse(arch["is_arm64"])

    def test_thin_32_big_endian(self):
        parsed = ipa.parse_macho_archs(thin_macho(endian=">"))
        self.assertEqual(parsed["archs"][0]["arch"], "armv7")

    def test_thin_64_arm64(self):
        parsed = ipa.parse_macho_archs(thin_macho(cputype=0x0100000C, subtype=0, bits=64))
        arch = parsed["archs"][0]
        self.assertEqual(arch["arch"], "arm64")
        self.assertEqual(arch["bits"], 64)
        self.assertTrue(arch["is_arm64"])
        self.assertFalse(arch["is_arm32"])

    def test_fat_universal_contains_both_slices(self):
        parsed = ipa.parse_macho_archs(
            fat_macho([(12, 9), (0x0100000C, 0)])
        )
        self.assertEqual(parsed["format"], "fat")
        self.assertEqual([a["arch"] for a in parsed["archs"]], ["armv7", "arm64"])
        self.assertEqual([a["bits"] for a in parsed["archs"]], [32, 64])

    def test_unknown_or_short_header(self):
        self.assertEqual(ipa.parse_macho_archs(b"")["archs"], [])
        self.assertEqual(ipa.parse_macho_archs(b"\x00" * 4)["format"], "unknown")


class ValidateIpaTests(unittest.TestCase):
    def test_valid_32bit_ipa(self):
        report = ipa.validate_ipa_bytes(make_ipa(), "TestApp.ipa")
        self.assertTrue(report["valid"])
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["warnings"], [])
        self.assertEqual(report["info"]["bundle_id"], "com.example.testapp")
        self.assertEqual(report["info"]["name"], "Test App")
        self.assertEqual(report["info"]["version"], "1.2.3")
        self.assertEqual(report["info"]["build"], "42")
        self.assertEqual(report["info"]["minimum_os"], "8.0")
        self.assertEqual(report["info"]["device_family"], ["iPhone/iPod", "iPad"])
        self.assertTrue(report["binary"]["has_32bit_arm"])
        self.assertFalse(report["binary"]["has_64bit_arm"])
        self.assertTrue(report["binary"]["compatible_ios9_32bit"])
        self.assertEqual(report["binary"]["format"], "thin")

    def test_64bit_only_is_incompatible(self):
        report = ipa.validate_ipa_bytes(
            make_ipa(thin_macho(cputype=0x0100000C, subtype=0, bits=64)),
            "Modern.ipa",
        )
        self.assertFalse(report["valid"])
        self.assertEqual(report["status"], "incompatible")
        self.assertTrue(any("64-bit" in err for err in report["errors"]))
        self.assertFalse(report["binary"]["compatible_ios9_32bit"])

    def test_universal_32_and_64_is_valid_with_warning(self):
        binary = fat_macho([(12, 9), (0x0100000C, 0)])
        report = ipa.validate_ipa_bytes(make_ipa(binary), "Universal.ipa")
        self.assertTrue(report["valid"])
        self.assertEqual(report["status"], "warning")
        self.assertTrue(any("32-bit + 64-bit" in w for w in report["warnings"]))
        self.assertTrue(report["binary"]["has_32bit_arm"])
        self.assertTrue(report["binary"]["has_64bit_arm"])

    def test_minimum_os_above_936_is_incompatible(self):
        report = ipa.validate_ipa_bytes(
            make_ipa(info_overrides={"MinimumOSVersion": "10.0"}), "New.ipa"
        )
        self.assertFalse(report["valid"])
        self.assertTrue(any("MinimumOSVersion 10.0" in err for err in report["errors"]))

    def test_minimum_os_936_is_accepted(self):
        report = ipa.validate_ipa_bytes(
            make_ipa(info_overrides={"MinimumOSVersion": "9.3.6"}), "Edge.ipa"
        )
        self.assertTrue(report["valid"])

    def test_missing_minimum_os_warns_but_valid(self):
        data = make_ipa(info_overrides={"MinimumOSVersion": ""})
        report = ipa.validate_ipa_bytes(data, "NoMin.ipa")
        self.assertTrue(report["valid"])
        self.assertEqual(report["status"], "warning")
        self.assertTrue(any("MinimumOSVersion" in w for w in report["warnings"]))

    def test_armv6_only_warns(self):
        report = ipa.validate_ipa_bytes(
            make_ipa(thin_macho(cputype=12, subtype=6)), "Old.ipa"
        )
        self.assertTrue(report["valid"])
        self.assertTrue(any("armv6" in w for w in report["warnings"]))

    def test_non_arm_binary_is_incompatible(self):
        binary = thin_macho(cputype=0x01000007, subtype=3, bits=64)  # x86_64
        report = ipa.validate_ipa_bytes(make_ipa(binary), "Simulator.ipa")
        self.assertFalse(report["valid"])
        self.assertTrue(any("32-bit ARM" in err for err in report["errors"]))

    def test_missing_info_plist(self):
        report = ipa.validate_ipa_bytes(make_ipa(include_info=False), "Broken.ipa")
        self.assertFalse(report["valid"])
        self.assertTrue(any("Info.plist" in err for err in report["errors"]))

    def test_missing_executable(self):
        report = ipa.validate_ipa_bytes(make_ipa(include_exe=False), "NoExe.ipa")
        self.assertFalse(report["valid"])
        self.assertTrue(any("Exécutable introuvable" in err for err in report["errors"]))

    def test_invalid_zip_bytes(self):
        report = ipa.validate_ipa_bytes(b"not a zip", "Bad.ipa")
        self.assertFalse(report["valid"])
        self.assertTrue(report["errors"])

    def test_missing_bundle_id_warns(self):
        report = ipa.validate_ipa_bytes(
            make_ipa(info_overrides={"CFBundleIdentifier": ""}), "NoId.ipa"
        )
        self.assertTrue(report["valid"])
        self.assertTrue(any("CFBundleIdentifier" in w for w in report["warnings"]))

    def test_non_iphoneos_platform_is_error(self):
        report = ipa.validate_ipa_bytes(
            make_ipa(info_overrides={"CFBundleSupportedPlatforms": ["AppleTVOS"]}),
            "TV.ipa",
        )
        self.assertFalse(report["valid"])
        self.assertTrue(any("iPhoneOS" in err for err in report["errors"]))

    def test_validate_ipa_file_and_extension_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "Test.zip")
            with open(path, "wb") as handle:
                handle.write(make_ipa())
            report = ipa.validate_ipa_file(path)
            self.assertTrue(report["valid"])
            self.assertTrue(any(".ipa" in w for w in report["warnings"]))
            missing = ipa.validate_ipa_file(os.path.join(tmp, "missing.ipa"))
            self.assertFalse(missing["valid"])
            self.assertTrue(missing["errors"])


class FilenameAndChunkTests(unittest.TestCase):
    def test_sanitize_filename(self):
        self.assertEqual(ipa.sanitize_ipa_filename("Plants vs Zombies.ipa"), "Plants_vs_Zombies.ipa")
        self.assertEqual(ipa.sanitize_ipa_filename("../../etc/passwd.ipa"), "passwd.ipa")
        self.assertEqual(ipa.sanitize_ipa_filename("C:\\temp\\My App.IPA"), "My_App.ipa")
        self.assertEqual(ipa.sanitize_ipa_filename("game"), "game.ipa")
        self.assertEqual(ipa.sanitize_ipa_filename(""), "app.ipa")
        self.assertEqual(ipa.sanitize_ipa_filename(".."), "app.ipa")
        self.assertTrue(ipa.sanitize_ipa_filename("a" * 200 + ".ipa").endswith(".ipa"))
        self.assertLessEqual(len(ipa.sanitize_ipa_filename("a" * 200 + ".ipa")), 84)

    def test_device_paths(self):
        self.assertEqual(ipa.device_documents_path("App.ipa"), "/var/mobile/Documents/App.ipa")
        self.assertEqual(ipa.media_downloads_path("App.ipa"), "/Downloads/App.ipa")

    def test_format_size(self):
        self.assertEqual(ipa.format_size(0), "0 o")
        self.assertEqual(ipa.format_size(1024), "1.0 Kio")
        self.assertEqual(ipa.format_size(10 * 1024 * 1024), "10.0 Mio")

    def test_afc_write_file_chunked_uses_bounded_chunks(self):
        writes = []

        class FakeAfc:
            def __init__(self):
                self.opened = []
                self.closed = []

            async def fopen(self, filename, mode="r"):
                self.opened.append((filename, mode))
                return 77

            async def fwrite(self, handle, data, chunk_size=1):
                writes.append((handle, len(data), chunk_size))
                self.assert_chunk = len(data) <= 32768

            async def fclose(self, handle):
                self.closed.append(handle)

        afc = FakeAfc()
        payload = bytes(range(256)) * 480  # 122880 bytes, same as hacktivation payload
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            tmp.write(payload)
            path = tmp.name
        try:
            written = asyncio.run(ipa.afc_write_file_chunked(afc, "/var/mobile/Documents/App.ipa", path))
        finally:
            os.unlink(path)
        self.assertEqual(written, len(payload))
        self.assertEqual(afc.opened, [("/var/mobile/Documents/App.ipa", "w")])
        self.assertEqual(afc.closed, [77])
        self.assertEqual(len(writes), 4)
        self.assertEqual([w[1] for w in writes], [32768, 32768, 32768, 24576])
        self.assertTrue(all(w[2] == 32768 for w in writes))
        self.assertTrue(all(w[0] == 77 for w in writes))

    def test_afc_write_bytes_chunked(self):
        writes = []

        class FakeAfc:
            async def fopen(self, filename, mode="r"):
                return 1

            async def fwrite(self, handle, data, chunk_size=1):
                writes.append((len(data), chunk_size))

            async def fclose(self, handle):
                pass

        written = asyncio.run(ipa.afc_write_bytes_chunked(FakeAfc(), "/x", b"abcdefghij", chunk_size=4))
        self.assertEqual(written, 10)
        self.assertEqual(writes, [(4, 4), (4, 4), (2, 4)])


if __name__ == "__main__":
    unittest.main()
