import io
import os
import tempfile
import unittest

import a5companion.controller as controller_mod
from a5companion.backends.mock import MockBackend
from a5companion.controller import AppController
from ipa_test_helpers import make_ipa_bytes


class ControllerIpaTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.backend = MockBackend("jailbroken_ipad", step_delay=0)
        self.ctl = AppController(self.backend, allow_write=True, ipa_workdir=self.tmp.name)
        await self.ctl.scan()

    async def asyncTearDown(self):
        self.tmp.cleanup()

    async def test_read_only_refuses_install(self):
        self.ctl.allow_write = False
        self.ctl.upload_ipa_bytes("Game.ipa", make_ipa_bytes())
        with self.assertRaises(PermissionError):
            await self.ctl.install_ipa()

    async def test_install_requires_loaded_valid_ipa(self):
        with self.assertRaises(RuntimeError) as ctx:
            await self.ctl.install_ipa()
        self.assertIn("Aucun fichier IPA", str(ctx.exception))

        self.ctl.upload_ipa_bytes(
            "Modern.ipa", make_ipa_bytes(bits=64, cputype=0x0100000C, subtype=0)
        )
        state = await self.ctl.install_ipa()
        self.assertFalse(state["last_install"]["ok"])
        self.assertIn("invalide ou incompatible", state["last_install"]["message"])

    async def test_install_requires_activation(self):
        ctl = AppController(
            MockBackend("locked_ipod", step_delay=0),
            allow_write=True,
            ipa_workdir=self.tmp.name,
        )
        await ctl.scan()
        ctl.upload_ipa_bytes("Game.ipa", make_ipa_bytes())
        with self.assertRaises(RuntimeError) as ctx:
            await ctl.install_ipa()
        self.assertIn("activé localement", str(ctx.exception))

    async def test_mock_install_without_ssh_keeps_file_and_reports_command(self):
        ctl = AppController(
            MockBackend("partial_jailbreak_ipad", step_delay=0),
            allow_write=True,
            ipa_workdir=self.tmp.name,
        )
        await ctl.scan()
        ctl.upload_ipa_bytes("Game.ipa", make_ipa_bytes())
        state = await ctl.install_ipa(install=True, cleanup=True)
        last = state["last_install"]
        self.assertTrue(last["ok"])
        self.assertFalse(last["installed"])
        self.assertFalse(last["ssh_used"])
        self.assertFalse(last["cleaned"])
        self.assertEqual(last["device_path"], "/var/mobile/Documents/Game.ipa")
        self.assertIn("ipainstaller", last["message"])

    async def test_upload_stream_incomplete_raises_and_leaves_no_partial_file(self):
        with self.assertRaises(ValueError):
            self.ctl.upload_ipa_stream("Game.ipa", io.BytesIO(b"short"), 100)
        self.assertIsNone(self.ctl._ipa)
        leftovers = [n for n in os.listdir(self.tmp.name) if n.startswith("Game")]
        self.assertEqual(leftovers, [])

    async def test_set_ipa_path_validation(self):
        with self.assertRaises(ValueError):
            self.ctl.set_ipa_path(os.path.join(self.tmp.name, "missing.ipa"))
        txt = os.path.join(self.tmp.name, "file.txt")
        with open(txt, "w", encoding="utf-8") as handle:
            handle.write("x")
        with self.assertRaises(ValueError) as ctx:
            self.ctl.set_ipa_path(txt)
        self.assertIn(".ipa", str(ctx.exception))

    async def test_set_mock_scenario_resets_last_install(self):
        self.ctl.upload_ipa_bytes("Game.ipa", make_ipa_bytes())
        state = await self.ctl.install_ipa()
        self.assertIsNotNone(state["last_install"])
        self.ctl.set_mock_scenario("activated_ipod")
        state = self.ctl.public_state()
        self.assertIsNone(state["last_install"])
        self.assertEqual(state["snapshot"]["product_type"], "iPod5,1")

    async def test_upload_too_large_rejected(self):
        original = controller_mod.MAX_IPA_BYTES
        try:
            controller_mod.MAX_IPA_BYTES = 5
            with self.assertRaises(ValueError):
                self.ctl.upload_ipa_bytes("Big.ipa", b"x" * 10)
            with self.assertRaises(ValueError):
                self.ctl.upload_ipa_stream("Big.ipa", io.BytesIO(b"x" * 10), 10)
        finally:
            controller_mod.MAX_IPA_BYTES = original


if __name__ == "__main__":
    unittest.main()
