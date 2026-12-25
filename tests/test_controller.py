import asyncio
import unittest

from a5companion.backends.mock import MockBackend
from a5companion.controller import AppController


class ControllerTests(unittest.IsolatedAsyncioTestCase):
    async def test_scan_and_hacktivation_mock(self):
        backend = MockBackend("locked_ipod", step_delay=0)
        ctl = AppController(backend, allow_write=True)
        state = await ctl.scan()
        self.assertTrue(state["snapshot"]["connected"])
        self.assertEqual(state["snapshot"]["cpid"], 0x8942)
        self.assertEqual(
            next(s for s in state["steps"] if s["id"] == "hacktivation")["status"],
            "available",
        )
        state = await ctl.hacktivate()
        self.assertFalse(state["busy"])
        self.assertEqual(state["snapshot"]["activation_state"], "Activated")
        self.assertEqual(
            next(s for s in state["steps"] if s["id"] == "jailbreak")["status"],
            "manual",
        )

    async def test_read_only_blocks_hacktivation(self):
        backend = MockBackend("locked_ipod", step_delay=0)
        ctl = AppController(backend, allow_write=False)
        await ctl.scan()
        with self.assertRaises(PermissionError):
            await ctl.hacktivate()

    async def test_unsupported_device_refuses_hacktivation(self):
        backend = MockBackend("unsupported_a12", step_delay=0)
        ctl = AppController(backend, allow_write=True)
        await ctl.scan()
        with self.assertRaises(RuntimeError):
            await ctl.hacktivate()

    async def test_pwned_dfu_detected(self):
        backend = MockBackend("pwned_dfu_ipod", step_delay=0)
        ctl = AppController(backend, allow_write=True)
        state = await ctl.scan()
        self.assertTrue(state["snapshot"]["pwned"])
        self.assertEqual(
            next(s for s in state["steps"] if s["id"] == "pico")["status"],
            "available",
        )


if __name__ == "__main__":
    unittest.main()
