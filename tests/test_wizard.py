import unittest

from a5companion import wizard
from a5companion.backends.mock import SCENARIOS
from a5companion.models import DeviceSnapshot


def snapshot(scenario, **overrides):
    data = SCENARIOS[scenario].to_dict()
    data.update(overrides)
    return DeviceSnapshot(**data)


def base_state(scenario="locked_ipod", **overrides):
    snap = snapshot(scenario)
    state = {
        "snapshot": snap.to_public_dict(),
        "allow_write": True,
        "busy": False,
        "backend": "mock",
        "preflight": None,
        "last_error": "",
        "logs": [],
        "ipa": None,
        "last_install": None,
        "jailbreak": {},
        "progress": {},
    }
    state.update(overrides)
    return state


class ProgressTests(unittest.TestCase):
    def test_no_logs_not_started(self):
        progress = wizard.hacktivation_progress([], None)
        self.assertFalse(progress["started"])
        self.assertFalse(progress["done"])
        self.assertEqual(progress["percent"], 0)
        self.assertEqual([s["state"] for s in progress["stages"]], ["pending"] * 5)

    def test_activated_without_logs_is_done(self):
        snap = snapshot("activated_ipod")
        progress = wizard.hacktivation_progress([], snap)
        self.assertEqual(progress["percent"], 100)
        self.assertTrue(progress["done"])
        self.assertEqual([s["state"] for s in progress["stages"]], ["done"] * 5)

    def test_mock_log_sequence_reaches_completion(self):
        messages = [
            "Hacktivation locale demandée.",
            "Checking activation state via lockdownd...",
            "Building MobileGestalt cache payload...",
            "Pushing payload via AFC...",
            "Writing Downloads/downloads.28.sqlitedb via chunked AFC... (mock)",
            "Wrote Downloads/downloads.28.sqlitedb (mock)",
            "Writing Downloads/patched.plist via AFC... (mock)",
            "Wrote Downloads/patched.plist (mock)",
            "Rebooting device...",
            "Waiting for device to reconnect...",
            "ShouldHactivate=true (mock)",
            "Waiting for activation... (mock)",
            "Local hacktivation completed (mock).",
            "ActivationState=Activated (mock).",
        ]
        logs = [{"level": "info", "message": m} for m in messages]
        progress = wizard.hacktivation_progress(logs, snapshot("locked_ipod", activation_state="Unactivated"))
        self.assertTrue(progress["started"])
        self.assertTrue(progress["done"])
        self.assertEqual(progress["percent"], 100)
        self.assertFalse(progress["failed"])
        self.assertEqual([s["state"] for s in progress["stages"]], ["done"] * 5)

    def test_progress_is_monotonic_over_milestones(self):
        first_three = [
            {"level": "info", "message": "Hacktivation locale demandée."},
            {"level": "action", "message": "Starting local hacktivation (itunesstored/MobileGestalt cache)..."},
            {"level": "action", "message": "Using built-in MobileGestalt template for build 13G36"},
            {"level": "action", "message": "Writing payload files to Downloads and rebooting device..."},
            {"level": "action", "message": "Writing Downloads/downloads.28.sqlitedb via chunked AFC..."},
            {"level": "action", "message": "Wrote Downloads/downloads.28.sqlitedb"},
            {"level": "action", "message": "Writing Downloads/patched.plist via AFC..."},
            {"level": "action", "message": "Wrote Downloads/patched.plist"},
            {"level": "action", "message": "Device reconnected; checking ShouldHactivate..."},
        ]
        progress = wizard.hacktivation_progress(first_three, snapshot("locked_ipod"))
        states = [s["state"] for s in progress["stages"]]
        self.assertEqual(states[0], "done")
        self.assertEqual(states[1], "done")
        self.assertEqual(states[2], "active")
        self.assertEqual(states[3], "pending")
        self.assertEqual(progress["percent"], 40)

        with_hactivate = first_three + [
            {"level": "action", "message": "ShouldHactivate=true; rebooting device..."}
        ]
        progress = wizard.hacktivation_progress(with_hactivate, snapshot("locked_ipod"))
        states = [s["state"] for s in progress["stages"]]
        self.assertEqual(states[:3], ["done", "done", "done"])
        self.assertEqual(states[3], "active")
        self.assertEqual(progress["percent"], 60)

        waiting = with_hactivate + [
            {"level": "info", "message": "Waiting for activation..."}
        ]
        progress = wizard.hacktivation_progress(waiting, snapshot("locked_ipod"))
        states = [s["state"] for s in progress["stages"]]
        self.assertEqual(states[3], "done")
        self.assertEqual(states[4], "active")
        self.assertEqual(progress["percent"], 80)

        done = wizard.hacktivation_progress(waiting, snapshot("locked_ipod", activation_state="Activated"))
        self.assertEqual(done["percent"], 100)
        self.assertTrue(done["done"])

    def test_failure_marks_error_stage(self):
        logs = [
            {"level": "info", "message": "Hacktivation locale demandée."},
            {"level": "action", "message": "Using built-in MobileGestalt template for build 13G36"},
            {"level": "action", "message": "Writing payload files to Downloads and rebooting device..."},
            {"level": "error", "message": "Échec de l'hacktivation : TimeoutError: Device did not reconnect in time"},
        ]
        progress = wizard.hacktivation_progress(logs, snapshot("locked_ipod"))
        self.assertTrue(progress["started"])
        self.assertTrue(progress["failed"])
        self.assertFalse(progress["done"])
        states = [s["state"] for s in progress["stages"]]
        self.assertIn("error", states)
        self.assertEqual(states[0], "done")
        self.assertEqual(states[1], "error")

    def test_progress_uses_latest_attempt_only(self):
        old = [
            {"level": "info", "message": "Hacktivation locale demandée."},
            {"level": "action", "message": "Using built-in MobileGestalt template for build 13G36"},
            {"level": "action", "message": "Writing payload files to Downloads and rebooting device..."},
            {"level": "action", "message": "Device reconnected; checking ShouldHactivate..."},
            {"level": "action", "message": "ShouldHactivate=true; rebooting device..."},
            {"level": "info", "message": "Waiting for activation..."},
            {"level": "action", "message": "ActivationState=Activated"},
        ]
        new = [
            {"level": "info", "message": "Hacktivation locale demandée."},
        ]
        progress = wizard.hacktivation_progress(old + new, snapshot("locked_ipod"))
        self.assertTrue(progress["started"])
        self.assertFalse(progress["done"])
        self.assertEqual(progress["percent"], 0)
        self.assertEqual(progress["stages"][0]["state"], "active")


class GuardTests(unittest.TestCase):
    def test_read_only_blocks(self):
        state = base_state("locked_ipod", allow_write=False)
        guard = wizard.hacktivation_guard(state)
        self.assertFalse(guard["ok"])
        self.assertIn("Lecture seule", guard["reason"])

    def test_ready_state_allows(self):
        guard = wizard.hacktivation_guard(base_state("locked_ipod"))
        self.assertTrue(guard["ok"])

    def test_guard_reasons(self):
        self.assertIn("Aucun appareil", wizard.hacktivation_guard(base_state("none"))["reason"])
        self.assertIn("non pris en charge", wizard.hacktivation_guard(base_state("unsupported_a12"))["reason"])
        self.assertIn("mode normal", wizard.hacktivation_guard(base_state("pwned_dfu_ipod"))["reason"])
        self.assertIn("déjà activé", wizard.hacktivation_guard(base_state("activated_ipod"))["reason"])
        self.assertIn("en cours", wizard.hacktivation_guard(base_state("locked_ipod", busy=True))["reason"])
        wrong_ios = base_state("locked_ipod")
        wrong_ios["snapshot"]["product_version"] = "10.3.4"
        self.assertIn("hors plage", wizard.hacktivation_guard(wrong_ios)["reason"])

    def test_validation_checks(self):
        checks = {c["id"]: c for c in wizard.build_validation_checks(base_state("locked_ipod"))}
        self.assertTrue(checks["connected"]["ok"])
        self.assertTrue(checks["cpid"]["ok"])
        self.assertTrue(checks["ios"]["ok"])
        self.assertTrue(checks["mode"]["ok"])
        self.assertFalse(checks["activation"]["ok"])
        self.assertTrue(checks["mode_ecriture"]["ok"])
        a12 = {c["id"]: c for c in wizard.build_validation_checks(base_state("unsupported_a12"))}
        self.assertFalse(a12["cpid"]["ok"])
        self.assertFalse(a12["ios"]["ok"])


class WizardTests(unittest.TestCase):
    def test_locked_write_mode_current_step_is_hacktivate(self):
        wiz = wizard.build_wizard(base_state("locked_ipod"))
        by_id = {s["id"]: s for s in wiz["steps"]}
        self.assertEqual(len(wiz["steps"]), 6)
        self.assertEqual([s["id"] for s in wiz["steps"]], list(wizard.WIZARD_STEP_IDS))
        self.assertEqual(by_id["connect"]["status"], "done")
        self.assertEqual(by_id["preflight"]["status"], "warning")  # mock + no report
        self.assertEqual(by_id["scan"]["status"], "done")
        self.assertEqual(by_id["hacktivate"]["status"], "todo")
        self.assertEqual(by_id["jailbreak"]["status"], "blocked")
        self.assertEqual(by_id["ipa"]["status"], "blocked")
        self.assertEqual(wiz["current_step"], "hacktivate")
        self.assertTrue(wiz["can_hacktivate"])
        self.assertTrue(wiz["is_mock"])
        self.assertFalse(wiz["ready_for_ipa"])

    def test_read_only_locked_shows_blocked_hacktivation(self):
        wiz = wizard.build_wizard(base_state("locked_ipod", allow_write=False))
        by_id = {s["id"]: s for s in wiz["steps"]}
        self.assertEqual(by_id["hacktivate"]["status"], "blocked")
        self.assertFalse(wiz["can_hacktivate"])
        self.assertIn("Lecture seule", wiz["hacktivate_reason"])

    def test_activated_mock_current_step_is_jailbreak(self):
        wiz = wizard.build_wizard(base_state("activated_ipod"))
        by_id = {s["id"]: s for s in wiz["steps"]}
        self.assertEqual(by_id["hacktivate"]["status"], "done")
        self.assertEqual(by_id["jailbreak"]["status"], "todo")
        self.assertEqual(by_id["ipa"]["status"], "todo")
        self.assertEqual(wiz["current_step"], "jailbreak")
        self.assertTrue(wiz["ready_for_ipa"])

    def test_jailbroken_mock_current_step_is_ipa(self):
        wiz = wizard.build_wizard(base_state("jailbroken_ipad"))
        by_id = {s["id"]: s for s in wiz["steps"]}
        self.assertEqual(by_id["jailbreak"]["status"], "done")
        self.assertIn("Cydia", by_id["jailbreak"]["summary"])
        self.assertEqual(wiz["current_step"], "ipa")

    def test_unsupported_and_missing_devices(self):
        wiz_a12 = wizard.build_wizard(base_state("unsupported_a12"))
        by_id = {s["id"]: s for s in wiz_a12["steps"]}
        self.assertEqual(by_id["connect"]["status"], "unsupported")
        self.assertEqual(by_id["scan"]["status"], "unsupported")
        self.assertEqual(wiz_a12["current_step"], "connect")
        wiz_none = wizard.build_wizard(base_state("none"))
        by_id = {s["id"]: s for s in wiz_none["steps"]}
        self.assertEqual(by_id["connect"]["status"], "blocked")
        self.assertEqual(by_id["hacktivate"]["status"], "blocked")

    def test_dfu_device_blocked(self):
        wiz = wizard.build_wizard(base_state("pwned_dfu_ipod"))
        by_id = {s["id"]: s for s in wiz["steps"]}
        self.assertEqual(by_id["connect"]["status"], "blocked")
        self.assertEqual(by_id["hacktivate"]["status"], "blocked")

    def test_real_backend_preflight_gates_current_step(self):
        failed = {
            "ok": False,
            "has_warnings": False,
            "failures": 2,
            "warnings": 0,
            "checks": [],
        }
        state = base_state("locked_ipod", backend="pymobiledevice3", preflight=failed)
        wiz = wizard.build_wizard(state)
        by_id = {s["id"]: s for s in wiz["steps"]}
        self.assertEqual(by_id["preflight"]["status"], "blocked")
        self.assertFalse(wiz["is_mock"])
        self.assertEqual(wiz["current_step"], "preflight")
        self.assertFalse(wiz["ready_for_ipa"])

        ok_report = {"ok": True, "has_warnings": False, "failures": 0, "warnings": 0}
        state["preflight"] = ok_report
        wiz = wizard.build_wizard(state)
        self.assertEqual({s["id"]: s for s in wiz["steps"]}["preflight"]["status"], "done")
        self.assertEqual(wiz["current_step"], "hacktivate")

        warn_report = {"ok": True, "has_warnings": True, "failures": 0, "warnings": 1}
        state["preflight"] = warn_report
        wiz = wizard.build_wizard(state)
        self.assertEqual({s["id"]: s for s in wiz["steps"]}["preflight"]["status"], "warning")
        self.assertEqual(wiz["current_step"], "hacktivate")

        no_report = base_state("locked_ipod", backend="pymobiledevice3", preflight=None)
        wiz = wizard.build_wizard(no_report)
        self.assertEqual({s["id"]: s for s in wiz["steps"]}["preflight"]["status"], "todo")
        self.assertEqual(wiz["current_step"], "preflight")

    def test_mock_ignores_failed_preflight_for_demo_flow(self):
        failed = {"ok": False, "has_warnings": False, "failures": 2, "warnings": 0}
        wiz = wizard.build_wizard(base_state("locked_ipod", backend="mock", preflight=failed))
        by_id = {s["id"]: s for s in wiz["steps"]}
        self.assertEqual(by_id["preflight"]["status"], "warning")
        self.assertEqual(wiz["current_step"], "hacktivate")

    def test_ipa_validation_and_install_state(self):
        valid_ipa = {
            "safe_filename": "App.ipa",
            "validation": {"valid": True, "status": "ok"},
        }
        wiz = wizard.build_wizard(base_state("jailbroken_ipad", ipa=valid_ipa))
        self.assertEqual({s["id"]: s for s in wiz["steps"]}["ipa"]["status"], "todo")
        installed = {"ok": True, "message": "IPA installé via ipainstaller : /var/mobile/Documents/App.ipa"}
        wiz = wizard.build_wizard(base_state("jailbroken_ipad", ipa=valid_ipa, last_install=installed))
        self.assertEqual({s["id"]: s for s in wiz["steps"]}["ipa"]["status"], "done")

    def test_busy_hacktivation_is_active(self):
        state = base_state("locked_ipod", busy=True)
        wiz = wizard.build_wizard(state)
        by_id = {s["id"]: s for s in wiz["steps"]}
        self.assertEqual(by_id["hacktivate"]["status"], "active")

    def test_public_notes(self):
        notes = " ".join(wizard.public_notes())
        self.assertIn("iCloud", notes)
        self.assertIn("checkm8", notes)
        self.assertIn("--allow-write", notes)


if __name__ == "__main__":
    unittest.main()
