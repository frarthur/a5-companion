import unittest

from a5companion.backends.mock import SCENARIOS
from a5companion.models import DeviceSnapshot
from a5companion.state_machine import build_workflow


def step_map(snapshot, allow_write=False):
    return {step.id: step for step in build_workflow(snapshot, allow_write=allow_write)}


class WorkflowTests(unittest.TestCase):
    def test_locked_ipod_read_only_blocks_hacktivation_but_recognizes_device(self):
        snap = DeviceSnapshot(**SCENARIOS["locked_ipod"].to_dict())
        steps = step_map(snap, allow_write=False)
        self.assertEqual(steps["detect"].status, "done")
        self.assertEqual(steps["hacktivation"].status, "blocked")
        self.assertIn("--allow-write", steps["hacktivation"].detail)
        self.assertEqual(steps["jailbreak"].status, "blocked")
        self.assertEqual(steps["pico"].status, "optional")

    def test_locked_ipad_write_mode_exposes_hacktivation_action(self):
        snap = DeviceSnapshot(**SCENARIOS["locked_ipad"].to_dict())
        steps = step_map(snap, allow_write=True)
        self.assertEqual(steps["hacktivation"].status, "available")
        self.assertTrue(steps["hacktivation"].action_enabled)
        self.assertEqual(steps["hacktivation"].action, "hacktivate")

    def test_activated_device_offers_manual_jailbreak(self):
        snap = DeviceSnapshot(**SCENARIOS["activated_ipod"].to_dict())
        steps = step_map(snap, allow_write=True)
        self.assertEqual(steps["hacktivation"].status, "done")
        self.assertEqual(steps["jailbreak"].status, "manual")
        self.assertIn("Carbon", steps["jailbreak"].detail)

    def test_jailbroken_device_offers_advanced(self):
        snap = DeviceSnapshot(**SCENARIOS["jailbroken_ipad"].to_dict())
        steps = step_map(snap, allow_write=True)
        self.assertEqual(steps["jailbreak"].status, "done")
        self.assertEqual(steps["advanced"].status, "available")

    def test_pwned_dfu_offers_external_handoff(self):
        snap = DeviceSnapshot(**SCENARIOS["pwned_dfu_ipod"].to_dict())
        steps = step_map(snap, allow_write=True)
        self.assertEqual(steps["detect"].status, "done")
        self.assertEqual(steps["hacktivation"].status, "blocked")
        self.assertEqual(steps["pico"].status, "available")

    def test_unsupported_a12_is_rejected(self):
        snap = DeviceSnapshot(**SCENARIOS["unsupported_a12"].to_dict())
        steps = step_map(snap, allow_write=True)
        self.assertEqual(steps["detect"].status, "unsupported")
        self.assertEqual(steps["hacktivation"].status, "blocked")

    def test_no_device_is_blocked(self):
        snap = DeviceSnapshot(**SCENARIOS["none"].to_dict())
        steps = step_map(snap, allow_write=True)
        self.assertEqual(steps["detect"].status, "blocked")
        self.assertEqual(steps["hacktivation"].status, "blocked")


if __name__ == "__main__":
    unittest.main()
