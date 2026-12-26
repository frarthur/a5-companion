import asyncio
import contextlib
import os
import sys
import tempfile
import types
import unittest
from unittest.mock import AsyncMock, patch

from a5companion.backends.pymobiledevice import COMPONENT_KEYS, PymobiledeviceBackend

DPKG = """Package: com.staturnz.iocaste
Status: install ok installed
Version: 1.0

Package: ai.akemi.appsyncunified
Status: install ok installed
Version: 90.0

Package: openssh
Status: install ok installed
Version: 6.7p1-13

Package: com.tigisoftware.filza
Status: install ok installed
Version: 3.9.0
"""


class FakeLockdown:
    def __init__(self, values=None):
        self.values = dict(values or {})
        self.closed = False

    async def get_value(self, domain=None, key=None):
        if key is not None:
            return self.values.get(key)
        return dict(self.values)

    async def close(self):
        self.closed = True


class FakeSocket:
    def __init__(self, banner=b"SSH-2.0-OpenSSH_6.7"):
        self.banner = banner
        self.closed = False

    def settimeout(self, timeout):
        pass

    def recv(self, size):
        return self.banner[:size]

    def close(self):
        self.closed = True


class FakeDevice:
    def __init__(self, banner=b"SSH-2.0-OpenSSH_6.7", fail=False):
        self.banner = banner
        self.fail = fail
        self.sockets = []

    async def connect(self, port):
        if self.fail:
            raise RuntimeError("connection refused")
        sock = FakeSocket(self.banner)
        self.sockets.append(sock)
        return sock


def make_afc_factory(
    *,
    apps=None,
    dpkg="",
    bins=None,
    fail_afc2=False,
    fail_all=False,
    storage=None,
    writes=None,
    chunk_sizes=None,
    fopens=None,
    removed=None,
):
    apps = list(apps or [])
    bins = dict(bins or {})
    storage = storage if storage is not None else {}
    writes = writes if writes is not None else []
    chunk_sizes = chunk_sizes if chunk_sizes is not None else []
    fopens = fopens if fopens is not None else []
    removed = removed if removed is not None else []

    class AfcService:
        def __init__(self, lockdown=None, service_name=None):
            self.service_name = service_name
            self.current = None

        async def __aenter__(self):
            if fail_all or (fail_afc2 and self.service_name == "com.apple.afc2"):
                raise RuntimeError("AFC2 service unavailable")
            return self

        async def __aexit__(self, *exc):
            return False

        async def listdir(self, path):
            if path == "/Applications":
                return list(apps)
            if path in bins:
                return list(bins[path])
            raise FileNotFoundError(path)

        async def get_file_contents(self, path):
            if path == "/var/lib/dpkg/status":
                return dpkg.encode("utf-8")
            raise FileNotFoundError(path)

        async def fopen(self, filename, mode="r"):
            self.current = filename
            fopens.append((filename, mode))
            storage[filename] = bytearray()
            return 1

        async def fwrite(self, handle, data, chunk_size=1):
            writes.append(len(data))
            chunk_sizes.append(chunk_size)
            storage[self.current].extend(data)

        async def fclose(self, handle):
            pass

        async def rm(self, filename, *args, **kwargs):
            removed.append(filename)
            storage.pop(filename, None)
            return [filename]

    return AfcService


@contextlib.contextmanager
def fake_modules(*, lockdown_factory=None, diagnostics_cls=None, afc_cls=None, select_device=None):
    pkg = types.ModuleType("pymobiledevice3")
    pkg.__path__ = []
    modules = {"pymobiledevice3": pkg}
    if lockdown_factory is not None:
        mod = types.ModuleType("pymobiledevice3.lockdown")
        mod.create_using_usbmux = lockdown_factory
        pkg.lockdown = mod
        modules["pymobiledevice3.lockdown"] = mod
    services = types.ModuleType("pymobiledevice3.services")
    services.__path__ = []
    pkg.services = services
    modules["pymobiledevice3.services"] = services
    if diagnostics_cls is not None:
        diag = types.ModuleType("pymobiledevice3.services.diagnostics")
        diag.DiagnosticsService = diagnostics_cls
        services.diagnostics = diag
        modules["pymobiledevice3.services.diagnostics"] = diag
    if afc_cls is not None:
        afc = types.ModuleType("pymobiledevice3.services.afc")
        afc.AfcService = afc_cls
        services.afc = afc
        modules["pymobiledevice3.services.afc"] = afc
    if select_device is not None:
        usbmux = types.ModuleType("pymobiledevice3.usbmux")
        usbmux.select_device = select_device
        pkg.usbmux = usbmux
        modules["pymobiledevice3.usbmux"] = usbmux
    with patch.dict(sys.modules, modules):
        yield


class ComponentDetectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_parse_component_dump(self):
        output = "__APPS__\nCydia.app\nSileo.app\n__DPKG__\nPackage: openssh\nStatus: install ok installed\n__BIN__\n/usr/bin/ipainstaller\n/usr/sbin/sshd\n__END__\n"
        sections = PymobiledeviceBackend._parse_component_dump(output)
        self.assertIn("Cydia.app", sections["APPS"])
        self.assertIn("Package: openssh", sections["DPKG"])
        self.assertIn("/usr/bin/ipainstaller", sections["BIN"])

    async def test_collect_components_via_afc2_and_ssh(self):
        afc = make_afc_factory(
            apps=["Cydia.app", "Filza.app"],
            dpkg=DPKG,
            bins={"/usr/bin": ["ipainstaller", "ls"], "/usr/sbin": ["sshd"]},
        )

        async def select_device(udid=None):
            return FakeDevice()

        backend = PymobiledeviceBackend(timeout=1.0)
        with fake_modules(afc_cls=afc, select_device=select_device):
            components = await backend._collect_components(FakeLockdown({"ActivationState": "Activated"}))
        self.assertEqual(set(components), set(COMPONENT_KEYS))
        for key in ("cydia", "ssh", "afc2", "iocaste", "appsync", "openssh", "filza", "ipainstaller"):
            self.assertTrue(components[key], key)
        self.assertFalse(components["sileo"])

    async def test_collect_components_without_ssh_or_afc2(self):
        afc = make_afc_factory(fail_all=True)

        async def select_device(udid=None):
            return FakeDevice(fail=True)

        backend = PymobiledeviceBackend(timeout=1.0)
        with fake_modules(afc_cls=afc, select_device=select_device):
            components = await backend._collect_components(FakeLockdown())
        self.assertEqual(set(components), set(COMPONENT_KEYS))
        self.assertFalse(any(components.values()))

    async def test_collect_components_sileo_only(self):
        afc = make_afc_factory(apps=["Sileo.app"], dpkg="", bins={})

        async def select_device(udid=None):
            return FakeDevice(fail=True)

        backend = PymobiledeviceBackend(timeout=1.0)
        with fake_modules(afc_cls=afc, select_device=select_device):
            components = await backend._collect_components(FakeLockdown())
        self.assertTrue(components["sileo"])
        self.assertTrue(components["afc2"])
        self.assertFalse(components["cydia"])
        self.assertFalse(components["ssh"])

    async def test_probe_collects_components_when_jailbroken(self):
        lockdown = FakeLockdown({
            "ProductType": "iPad2,5",
            "ProductVersion": "9.3.5",
            "BuildVersion": "13G36",
            "ActivationState": "Activated",
        })

        async def factory():
            return lockdown

        backend = PymobiledeviceBackend(timeout=1.0)
        with fake_modules(lockdown_factory=factory), patch.object(
            backend, "_detect_jailbroken", AsyncMock(return_value=True)
        ), patch.object(
            backend, "_collect_components", AsyncMock(return_value={"cydia": True, "ssh": True})
        ) as collect:
            snapshot = await backend.probe()
        collect.assert_awaited_once_with(lockdown)
        self.assertTrue(snapshot.jailbroken)
        self.assertEqual(snapshot.components, {"cydia": True, "ssh": True})
        self.assertTrue(lockdown.closed)
        self.assertNotIn("ecid", snapshot.to_public_dict())

    async def test_probe_skips_components_when_not_jailbroken(self):
        lockdown = FakeLockdown({
            "ProductType": "iPad2,5",
            "ProductVersion": "9.3.5",
            "ActivationState": "Activated",
        })

        async def factory():
            return lockdown

        backend = PymobiledeviceBackend(timeout=1.0)
        with fake_modules(lockdown_factory=factory), patch.object(
            backend, "_detect_jailbroken", AsyncMock(return_value=False)
        ), patch.object(backend, "_collect_components", AsyncMock()) as collect:
            snapshot = await backend.probe()
        collect.assert_not_awaited()
        self.assertFalse(snapshot.jailbroken)
        self.assertEqual(snapshot.components, {})


class IpaInstallBackendTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ipa_path = os.path.join(self.tmp.name, "App.ipa")
        with open(self.ipa_path, "wb") as handle:
            handle.write(b"A" * 70000)

    async def asyncTearDown(self):
        self.tmp.cleanup()

    def _factory(self, lockdown):
        async def factory():
            return lockdown
        return factory

    async def test_install_ipa_via_afc2_and_ipainstaller(self):
        lockdown = FakeLockdown({"ActivationState": "Activated"})
        storage, writes, chunk_sizes, fopens, removed = {}, [], [], [], []
        afc = make_afc_factory(
            storage=storage, writes=writes, chunk_sizes=chunk_sizes, fopens=fopens, removed=removed
        )
        logs = []
        backend = PymobiledeviceBackend(timeout=1.0, wait_activation=False)
        with fake_modules(lockdown_factory=self._factory(lockdown), afc_cls=afc), patch.object(
            backend, "_detect_jailbroken_ssh", AsyncMock(return_value=True)
        ), patch.object(
            backend,
            "_ssh_exec",
            AsyncMock(side_effect=[(0, "/usr/bin/ipainstaller\n", ""), (0, "Installed TestApp", "")]),
        ) as ssh_exec:
            result = await backend.install_ipa(
                self.ipa_path, "App.ipa", logs.append, install=True, cleanup=True
            )
        self.assertTrue(result["ok"])
        self.assertTrue(result["used_afc2"])
        self.assertEqual(result["device_path"], "/var/mobile/Documents/App.ipa")
        self.assertEqual(result["bytes"], 70000)
        self.assertTrue(result["installed"])
        self.assertTrue(result["ssh_used"])
        self.assertTrue(result["cleaned"])
        self.assertIn("ipainstaller", result["command"])
        self.assertIn("/var/mobile/Documents/App.ipa", result["command"])
        self.assertEqual(ssh_exec.await_count, 2)
        self.assertEqual(bytes(storage.get("/var/mobile/Documents/App.ipa", b"")), b"")
        self.assertIn("/var/mobile/Documents/App.ipa", removed)
        # 70000 bytes in 32768-byte chunks -> 3 writes, bounded.
        self.assertEqual(writes, [32768, 32768, 4464])
        self.assertTrue(all(size <= 32768 for size in chunk_sizes))
        self.assertEqual(fopens[0], ("/var/mobile/Documents/App.ipa", "w"))
        self.assertTrue(lockdown.closed)
        self.assertTrue(any("Transfert IPA" in line for line in logs))

    async def test_install_ipa_falls_back_to_media_afc_without_ssh(self):
        lockdown = FakeLockdown({"ActivationState": "Activated"})
        storage, removed = {}, []
        afc = make_afc_factory(fail_afc2=True, storage=storage, removed=removed)
        logs = []
        backend = PymobiledeviceBackend(timeout=1.0, wait_activation=False)
        with fake_modules(lockdown_factory=self._factory(lockdown), afc_cls=afc), patch.object(
            backend, "_detect_jailbroken_ssh", AsyncMock(return_value=False)
        ):
            result = await backend.install_ipa(
                self.ipa_path, "App.ipa", logs.append, install=True, cleanup=True
            )
        self.assertTrue(result["ok"])
        self.assertFalse(result["used_afc2"])
        self.assertEqual(result["device_path"], "/Downloads/App.ipa")
        self.assertFalse(result["installed"])
        self.assertFalse(result["ssh_used"])
        self.assertFalse(result["cleaned"])
        self.assertIn("/var/mobile/Media/Downloads/App.ipa", result["command"])
        self.assertIn("ipainstaller", result["message"])
        self.assertEqual(len(storage["/Downloads/App.ipa"]), 70000)
        self.assertEqual(removed, [])
        self.assertTrue(any("AFC2 indisponible" in line for line in logs))
        self.assertTrue(lockdown.closed)

    async def test_install_ipa_requires_activation(self):
        lockdown = FakeLockdown({"ActivationState": "Unactivated"})
        backend = PymobiledeviceBackend(timeout=1.0, wait_activation=False)
        with fake_modules(lockdown_factory=self._factory(lockdown)):
            with self.assertRaises(RuntimeError) as ctx:
                await backend.install_ipa(self.ipa_path, "App.ipa", lambda _: None)
        self.assertIn("activé localement", str(ctx.exception))
        self.assertTrue(lockdown.closed)

    async def test_install_ipa_without_ipainstaller_binary_keeps_file(self):
        lockdown = FakeLockdown({"ActivationState": "Activated"})
        storage = {}
        afc = make_afc_factory(storage=storage)
        logs = []
        backend = PymobiledeviceBackend(timeout=1.0, wait_activation=False)
        with fake_modules(lockdown_factory=self._factory(lockdown), afc_cls=afc), patch.object(
            backend, "_detect_jailbroken_ssh", AsyncMock(return_value=True)
        ), patch.object(backend, "_ssh_exec", AsyncMock(return_value=(1, "", "not found"))):
            result = await backend.install_ipa(
                self.ipa_path, "App.ipa", logs.append, install=True, cleanup=True
            )
        self.assertTrue(result["ok"])
        self.assertTrue(result["used_afc2"])
        self.assertFalse(result["installed"])
        self.assertFalse(result["ssh_used"])
        self.assertIn("ipainstaller absent", result["message"])
        self.assertEqual(len(storage["/var/mobile/Documents/App.ipa"]), 70000)
        self.assertTrue(any("ipainstaller introuvable" in line for line in logs))

    async def test_install_ipa_ipainstaller_failure_reports_code(self):
        lockdown = FakeLockdown({"ActivationState": "Activated"})
        storage = {}
        afc = make_afc_factory(storage=storage)
        logs = []
        backend = PymobiledeviceBackend(timeout=1.0, wait_activation=False)
        with fake_modules(lockdown_factory=self._factory(lockdown), afc_cls=afc), patch.object(
            backend, "_detect_jailbroken_ssh", AsyncMock(return_value=True)
        ), patch.object(
            backend,
            "_ssh_exec",
            AsyncMock(side_effect=[(0, "/usr/bin/ipainstaller\n", ""), (1, "", "install failed")]),
        ):
            result = await backend.install_ipa(
                self.ipa_path, "App.ipa", logs.append, install=True, cleanup=True
            )
        self.assertTrue(result["ok"])
        self.assertFalse(result["installed"])
        self.assertTrue(result["ssh_used"])
        self.assertIn("échoué (code 1)", result["message"])
        self.assertEqual(len(storage["/var/mobile/Documents/App.ipa"]), 70000)

    async def test_install_ipa_missing_file(self):
        backend = PymobiledeviceBackend(timeout=1.0, wait_activation=False)
        with self.assertRaises(RuntimeError) as ctx:
            await backend.install_ipa(
                os.path.join(self.tmp.name, "missing.ipa"), "missing.ipa", lambda _: None
            )
        self.assertIn("introuvable", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
