import contextlib
import plistlib
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from a5companion import legacy_hacktivation as lh
from a5companion.backends import pymobiledevice as pmb
from a5companion.backends.pymobiledevice import PymobiledeviceBackend
from a5companion.models import ActivationState, DeviceSnapshot


class FakeLockdown:
    def __init__(self, values=None, get_value_error=None, **attrs):
        self.values = dict(values or {})
        self.get_value_error = get_value_error
        self.closed = False
        for key, value in attrs.items():
            setattr(self, key, value)

    async def get_value(self, domain=None, key=None):
        if self.get_value_error is not None:
            raise self.get_value_error
        if key is not None:
            return self.values.get(key)
        return dict(self.values)

    async def close(self):
        self.closed = True


@contextlib.contextmanager
def fake_pymobiledevice3(lockdown_factory=None, diagnostics_cls=None, afc_cls=None):
    """Install a minimal fake pymobiledevice3 module tree for unit tests."""
    pkg = types.ModuleType("pymobiledevice3")
    pkg.__path__ = []
    modules = {"pymobiledevice3": pkg}

    if lockdown_factory is not None:
        lockdown_mod = types.ModuleType("pymobiledevice3.lockdown")
        lockdown_mod.create_using_usbmux = lockdown_factory
        pkg.lockdown = lockdown_mod
        modules["pymobiledevice3.lockdown"] = lockdown_mod

    services = types.ModuleType("pymobiledevice3.services")
    services.__path__ = []
    pkg.services = services
    modules["pymobiledevice3.services"] = services

    if diagnostics_cls is not None:
        diag_mod = types.ModuleType("pymobiledevice3.services.diagnostics")
        diag_mod.DiagnosticsService = diagnostics_cls
        services.diagnostics = diag_mod
        modules["pymobiledevice3.services.diagnostics"] = diag_mod

    if afc_cls is not None:
        afc_mod = types.ModuleType("pymobiledevice3.services.afc")
        afc_mod.AfcService = afc_cls
        services.afc = afc_mod
        modules["pymobiledevice3.services.afc"] = afc_mod

    with patch.dict(sys.modules, modules):
        yield


class BackendPureTests(unittest.TestCase):
    def test_as_int(self):
        self.assertEqual(pmb._as_int(None), 0)
        self.assertEqual(pmb._as_int(0x8942), 0x8942)
        self.assertEqual(pmb._as_int(True), 1)
        self.assertEqual(pmb._as_int(12.0), 12)
        self.assertEqual(pmb._as_int(12.5), 0)
        self.assertEqual(pmb._as_int("0x8942"), 0x8942)
        self.assertEqual(pmb._as_int("35138"), 35138)
        self.assertEqual(pmb._as_int("deadbeef"), 0xDEADBEEF)
        self.assertEqual(pmb._as_int(b"0x10"), 16)
        self.assertEqual(pmb._as_int(""), 0)
        self.assertEqual(pmb._as_int("not-a-number"), 0)

    def test_resolve_cpid_prefers_lockdown_value(self):
        values = {"ChipID": 0x8942, "ProductType": "iPad2,1"}
        self.assertEqual(pmb.resolve_cpid(values), 0x8942)
        self.assertEqual(pmb.resolve_cpid({"ChipID": "0x8942"}), 0x8942)

    def test_resolve_cpid_model_fallback(self):
        for model in ("iPod5,1", "iPad2,4", "iPad2,5", "iPad2,6", "iPad2,7"):
            self.assertEqual(pmb.resolve_cpid({"ProductType": model}), 0x8942)
            self.assertEqual(
                pmb.resolve_cpid({"ChipID": 0, "ProductType": model}), 0x8942
            )
            self.assertEqual(
                pmb.resolve_cpid({"ChipID": "invalid", "ProductType": model}), 0x8942
            )
        self.assertEqual(pmb.resolve_cpid({"ProductType": " iPad2,5 "}), 0x8942)
        self.assertEqual(pmb.resolve_cpid({"ProductType": "iPad2,1"}), 0)
        self.assertEqual(pmb.resolve_cpid({}), 0)
        self.assertEqual(pmb.resolve_cpid(None), 0)

    def test_normalize_activation_state(self):
        self.assertEqual(
            pmb.normalize_activation_state("Activated"),
            ActivationState.ACTIVATED.value,
        )
        self.assertEqual(
            pmb.normalize_activation_state("  activated \n"),
            ActivationState.ACTIVATED.value,
        )
        self.assertEqual(
            pmb.normalize_activation_state(b"Unactivated"),
            ActivationState.UNACTIVATED.value,
        )
        self.assertEqual(
            pmb.normalize_activation_state(ActivationState.UNACTIVATED),
            ActivationState.UNACTIVATED.value,
        )
        self.assertEqual(
            pmb.normalize_activation_state(None),
            ActivationState.UNKNOWN.value,
        )
        self.assertEqual(
            pmb.normalize_activation_state("SomethingElse"),
            ActivationState.UNKNOWN.value,
        )

    def test_is_available(self):
        with patch("importlib.util.find_spec", return_value=None):
            self.assertFalse(PymobiledeviceBackend.is_available())
        with patch("importlib.util.find_spec", return_value=object()):
            self.assertTrue(PymobiledeviceBackend.is_available())


class BackendAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_probe_reads_values_fallback_cpid_and_closes(self):
        lockdown = FakeLockdown({
            "ProductType": "iPod5,1",
            "ProductVersion": "9.3.5",
            "BuildVersion": "13G36",
            "ActivationState": "Unactivated",
            "UniqueChipID": 123456,
        })

        async def factory():
            return lockdown

        backend = PymobiledeviceBackend(timeout=1.0)
        with fake_pymobiledevice3(factory), patch.object(
            backend, "_detect_jailbroken", AsyncMock(return_value=False)
        ):
            snapshot = await backend.probe()

        self.assertTrue(snapshot.connected)
        self.assertEqual(snapshot.product_type, "iPod5,1")
        self.assertEqual(snapshot.product_version, "9.3.5")
        self.assertEqual(snapshot.build_version, "13G36")
        self.assertEqual(snapshot.cpid, 0x8942)
        self.assertEqual(snapshot.ecid, 123456)
        self.assertEqual(snapshot.activation_state, "Unactivated")
        self.assertFalse(snapshot.jailbroken)
        self.assertTrue(lockdown.closed)

    async def test_probe_uses_lockdown_chip_id_and_ecid_fallbacks(self):
        lockdown = FakeLockdown(
            {"ProductType": "Unknown1,1", "ProductVersion": "9.3.5"},
            chip_id=0xBEEF,
            unique_chip_id=654321,
        )

        async def factory():
            return lockdown

        backend = PymobiledeviceBackend(timeout=1.0)
        with fake_pymobiledevice3(factory), patch.object(
            backend, "_detect_jailbroken", AsyncMock(return_value=False)
        ):
            snapshot = await backend.probe()
        self.assertEqual(snapshot.cpid, 0xBEEF)
        self.assertEqual(snapshot.ecid, 654321)
        self.assertTrue(lockdown.closed)

    async def test_probe_no_device(self):
        async def factory():
            raise RuntimeError("usbmux unavailable")

        backend = PymobiledeviceBackend(timeout=1.0)
        with fake_pymobiledevice3(factory):
            snapshot = await backend.probe()
        self.assertFalse(snapshot.connected)
        self.assertIn("usbmux unavailable", snapshot.note)

    async def test_probe_timeout(self):
        async def slow_factory():
            import asyncio
            await asyncio.sleep(1)

        backend = PymobiledeviceBackend(timeout=0.02)
        with fake_pymobiledevice3(slow_factory):
            snapshot = await backend.probe()
        self.assertFalse(snapshot.connected)
        self.assertIn("Timed out", snapshot.note)

    async def test_probe_closes_lockdown_on_read_error(self):
        lockdown = FakeLockdown(get_value_error=RuntimeError("lockdownd failed"))

        async def factory():
            return lockdown

        backend = PymobiledeviceBackend(timeout=1.0)
        with fake_pymobiledevice3(factory):
            snapshot = await backend.probe()
        self.assertFalse(snapshot.connected)
        self.assertIn("lockdownd failed", snapshot.note)
        self.assertTrue(lockdown.closed)

    async def test_hacktivate_already_activated_closes_and_probes(self):
        lockdown = FakeLockdown({"ActivationState": "Activated"})

        async def factory():
            return lockdown

        sentinel = DeviceSnapshot(connected=True, activation_state="Activated")
        logs = []
        backend = PymobiledeviceBackend(timeout=1.0, wait_activation=False)
        with fake_pymobiledevice3(factory), patch.object(
            backend, "probe", AsyncMock(return_value=sentinel)
        ), patch.object(lh, "ItunesstoredHacktivation") as service_cls:
            result = await backend.hacktivate(logs.append)

        self.assertIs(result, sentinel)
        self.assertTrue(lockdown.closed)
        self.assertFalse(service_cls.called)
        self.assertTrue(any("Activated" in line for line in logs))

    async def test_hacktivate_rejects_unsupported_version_and_closes(self):
        lockdown = FakeLockdown({
            "ActivationState": "Unactivated",
            "ProductVersion": "6.1.3",
        })

        async def factory():
            return lockdown

        backend = PymobiledeviceBackend(timeout=1.0, wait_activation=False)
        with fake_pymobiledevice3(factory):
            with self.assertRaises(RuntimeError) as ctx:
                await backend.hacktivate(lambda _: None)
        self.assertIn("Unsupported iOS version", str(ctx.exception))
        self.assertTrue(lockdown.closed)

    async def test_hacktivate_runs_service_and_waits_for_activation(self):
        lockdown = FakeLockdown({
            "ActivationState": "Unactivated",
            "ProductVersion": "9.3.5",
            "BuildVersion": "13G36",
            "ProductType": "iPod5,1",
        })

        async def factory():
            return lockdown

        service = types.SimpleNamespace(run=AsyncMock())
        sentinel = DeviceSnapshot(connected=True, activation_state="Activated")
        backend = PymobiledeviceBackend(
            timeout=1.0, activation_timeout=5.0, wait_activation=True
        )
        with fake_pymobiledevice3(factory), patch.object(
            lh, "ItunesstoredHacktivation", return_value=service
        ) as service_cls, patch.object(
            lh, "wait_for_activation", AsyncMock()
        ) as wait_activation, patch.object(
            backend, "probe", AsyncMock(return_value=sentinel)
        ):
            result = await backend.hacktivate(lambda _: None)

        self.assertIs(result, sentinel)
        service_cls.assert_called_once()
        service.run.assert_awaited_once_with(lockdown)
        wait_activation.assert_awaited_once()
        self.assertTrue(lockdown.closed)

    async def test_hacktivate_timeout_reading_values(self):
        lockdown = FakeLockdown(get_value_error=TimeoutError("slow"))

        async def factory():
            return lockdown

        backend = PymobiledeviceBackend(timeout=1.0, wait_activation=False)
        with fake_pymobiledevice3(factory):
            with self.assertRaises(RuntimeError):
                await backend.hacktivate(lambda _: None)
        self.assertTrue(lockdown.closed)


class LegacyHelperTests(unittest.TestCase):
    def test_parse_version(self):
        self.assertEqual(lh.parse_version("9.3.5"), (9, 3, 5))
        self.assertEqual(lh.parse_version("10.3.4"), (10, 3, 4))
        self.assertEqual(lh.parse_version(" 9.3.6 "), (9, 3, 6))
        self.assertEqual(lh.parse_version("9.3.5 (13G36)"), (9, 3, 5))
        self.assertEqual(lh.parse_version((9, 3, 5)), (9, 3, 5))
        self.assertEqual(lh.parse_version(None), (0,))
        self.assertEqual(lh.parse_version(""), (0,))
        self.assertEqual(lh.parse_version("garbage"), (0,))

    def test_as_bool(self):
        for value in (True, 1, 1.0, "1", "true", "TRUE", "yes", "on", b"true"):
            self.assertTrue(lh.as_bool(value), value)
        for value in (False, 0, 0.0, "0", "false", "no", "off", "", None):
            self.assertFalse(lh.as_bool(value), value)

    def test_payload_and_cache_path_selection(self):
        self.assertEqual(lh.payload_resource_name((7, 1, 2)), "payload_ios7.sql")
        self.assertEqual(lh.payload_resource_name("7.1.2"), "payload_ios7.sql")
        self.assertEqual(lh.payload_resource_name((8, 4, 1)), "payload.sql")
        self.assertEqual(lh.payload_resource_name("10.3.4"), "payload.sql")
        self.assertEqual(
            lh.gestalt_cache_path((9, 3, 5)),
            "/private/var/mobile/Library/Caches/com.apple.MobileGestalt.plist",
        )
        self.assertIn(
            "/private/var/containers/Shared/SystemGroup/",
            lh.gestalt_cache_path((10, 3, 4)),
        )
        self.assertTrue(
            lh.gestalt_cache_path("10.3").endswith(
                "systemgroup.com.apple.mobilegestaltcache/Library/Caches/"
                "com.apple.MobileGestalt.plist"
            )
        )

    def test_templates_for_13g36_and_13g37(self):
        templates = __import__("json").loads(lh.resource_data("templates.json"))
        for build in ("13G36", "13G37"):
            data = lh.build_template(build)
            self.assertIsNotNone(data)
            self.assertTrue(data.startswith(b"bplist00"))
            plist = plistlib.loads(data)
            self.assertEqual(plist["CacheVersion"], build)
            self.assertEqual(plist["CacheUUID"], templates[build][0])
            expected_size = 9 * templates[build][1]
            self.assertEqual(len(plist["CacheData"]), expected_size)
            self.assertEqual(plist["CacheData"], bytes(expected_size))
            self.assertTrue(plist["CacheExtra"]["a6vjPkzcRjrsXmniFsm0dg"])
        self.assertIsNotNone(lh.build_template(" 13G36 "))
        self.assertIsNone(lh.build_template("UNKNOWN"))
        self.assertIsNone(lh.build_template(None))

    def test_templates_13g36_and_13g37_share_uuid(self):
        first = plistlib.loads(lh.build_template("13G36"))
        second = plistlib.loads(lh.build_template("13G37"))
        self.assertEqual(first["CacheUUID"], second["CacheUUID"])
        self.assertEqual(first["CacheVersion"], "13G36")
        self.assertEqual(second["CacheVersion"], "13G37")

    def test_patch_gestalt_preserves_existing_entries(self):
        original = plistlib.dumps({
            "CacheExtra": {"OtherKey": "value"},
            "CacheVersion": "13G36",
        })
        patched = plistlib.loads(lh.patch_gestalt(original))
        self.assertEqual(patched["CacheVersion"], "13G36")
        self.assertEqual(patched["CacheExtra"]["OtherKey"], "value")
        self.assertTrue(patched["CacheExtra"]["a6vjPkzcRjrsXmniFsm0dg"])

    def test_patch_gestalt_creates_missing_cache_extra(self):
        original = plistlib.dumps({"CacheVersion": "13G36"})
        patched = plistlib.loads(lh.patch_gestalt(original))
        self.assertTrue(patched["CacheExtra"]["a6vjPkzcRjrsXmniFsm0dg"])

    def test_patch_gestalt_rejects_non_dictionary(self):
        with self.assertRaises(ValueError):
            lh.patch_gestalt(plistlib.dumps(["not", "a", "dict"]))

    def _query_asset(self, sql_name, source, destination):
        sql = lh.resource_data(sql_name)
        db = lh.build_db_from_sql(sql, source, destination)
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "payload.sqlitedb"
            db_path.write_bytes(db)
            con = sqlite3.connect(db_path)
            try:
                row = con.execute(
                    "SELECT url, local_path, destination_url FROM asset "
                    "WHERE pid = 1234567893"
                ).fetchone()
            finally:
                con.close()
        return row

    def test_build_db_from_sql_ios8_plus_replaces_paths(self):
        row = self._query_asset(
            "payload.sql",
            "/private/var/mobile/Media/Downloads/patched.plist",
            "/private/var/mobile/Library/Caches/com.apple.MobileGestalt.plist",
        )
        self.assertEqual(
            row,
            (
                "/private/var/mobile/Media/Downloads/patched.plist",
                "/private/var/mobile/Library/Caches/com.apple.MobileGestalt.plist",
                "file:///private/var/mobile/Media/Downloads/patched.plist",
            ),
        )

    def test_build_db_from_sql_ios7_replaces_paths(self):
        row = self._query_asset(
            "payload_ios7.sql",
            "/private/var/mobile/Library/Caches/com.apple.MobileGestalt.plist",
            "/private/var/mobile/Media/Downloads/pulled.plist",
        )
        self.assertEqual(
            row,
            (
                None,
                "/private/var/mobile/Library/Caches/com.apple.MobileGestalt.plist",
                "file:///private/var/mobile/Media/Downloads/pulled.plist",
            ),
        )


class LegacyAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_wait_for_device_retries_and_closes_failed_client(self):
        first = FakeLockdown()
        second = FakeLockdown()
        clients = iter([first, second])
        state = {"fail_first": True}

        async def factory():
            return next(clients)

        class Diagnostics:
            def __init__(self, lockdown=None):
                self.lockdown = lockdown

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def mobilegestalt(self, keys=None):
                if state["fail_first"]:
                    state["fail_first"] = False
                    raise RuntimeError("device still rebooting")
                return {"ProductType": "iPod5,1"}

        with fake_pymobiledevice3(factory, Diagnostics):
            lockdown = await lh.wait_for_device(
                timeout=1.0, poll_interval=0.01, attempt_timeout=0.5
            )
        self.assertIs(lockdown, second)
        self.assertTrue(first.closed)
        self.assertFalse(second.closed)

    async def test_wait_for_device_timeout(self):
        async def factory():
            raise RuntimeError("no device")

        with fake_pymobiledevice3(factory, diagnostics_cls=object):
            with self.assertRaises(TimeoutError) as ctx:
                await lh.wait_for_device(
                    timeout=0.05, poll_interval=0.01, attempt_timeout=0.1
                )
        self.assertIn("did not reconnect", str(ctx.exception))

    async def test_should_hactivate_coerces_values(self):
        class Diagnostics:
            response = True

            def __init__(self, lockdown=None):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def mobilegestalt(self, keys=None):
                assert keys == ["ShouldHactivate"]
                return {"ShouldHactivate": Diagnostics.response}

        svc = lh.ItunesstoredHacktivation(log=lambda _: None)
        with fake_pymobiledevice3(diagnostics_cls=Diagnostics):
            Diagnostics.response = 1
            self.assertTrue(await svc.should_hactivate(FakeLockdown()))
            Diagnostics.response = "false"
            self.assertFalse(await svc.should_hactivate(FakeLockdown()))
            Diagnostics.response = None
            self.assertFalse(await svc.should_hactivate(FakeLockdown()))

    async def test_wait_for_activation_returns_when_activated_and_closes(self):
        states = iter(["Unactivated", "Activated"])
        lockdown = FakeLockdown()

        async def get_value(domain=None, key=None):
            self.assertEqual(key, "ActivationState")
            return next(states)

        lockdown.get_value = get_value

        with patch.object(
            lh, "wait_for_device", AsyncMock(return_value=lockdown)
        ):
            await lh.wait_for_activation(
                log=lambda _: None, timeout=1.0, poll_interval=0.001
            )
        self.assertTrue(lockdown.closed)

    async def test_wait_for_activation_reconnects_on_error(self):
        first = FakeLockdown()
        second = FakeLockdown()

        async def failing_get_value(domain=None, key=None):
            raise RuntimeError("connection lost")

        async def activated_get_value(domain=None, key=None):
            return "Activated"

        first.get_value = failing_get_value
        second.get_value = activated_get_value
        wait_mock = AsyncMock(side_effect=[first, second])
        with patch.object(lh, "wait_for_device", wait_mock):
            await lh.wait_for_activation(
                log=lambda _: None,
                timeout=1.0,
                poll_interval=0.001,
                reconnect_timeout=1.0,
            )
        self.assertTrue(first.closed)
        self.assertTrue(second.closed)
        self.assertEqual(wait_mock.await_count, 2)

    async def test_wait_for_activation_timeout(self):
        lockdown = FakeLockdown()
        lockdown.get_value = AsyncMock(return_value="Unactivated")
        with patch.object(
            lh, "wait_for_device", AsyncMock(return_value=lockdown)
        ):
            with self.assertRaises(RuntimeError) as ctx:
                await lh.wait_for_activation(
                    log=lambda _: None, timeout=0.005, poll_interval=0.001
                )
        self.assertIn("did not activate", str(ctx.exception))
        self.assertTrue(lockdown.closed)


if __name__ == "__main__":
    unittest.main()
