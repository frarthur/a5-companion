import unittest

from a5companion import jailbreak as jb
from a5companion.backends.mock import SCENARIOS
from a5companion.models import DeviceSnapshot

DPKG_SAMPLE = """Package: com.staturnz.iocaste
Name: iocaste untether
Status: install ok installed
Version: 1.0
Architecture: iphoneos-arm
Description: multi line
 description continued

Package: ai.akemi.appsyncunified
Status: install ok installed
Version: 90.0

Package: openssh
Status: install ok installed
Version: 6.7p1-13

Package: com.tigisoftware.filza
Status: install ok installed
Version: 3.9.0

Package: removed.example
Status: deinstall ok config-files
Version: 1.0
"""


def snap(scenario):
    return DeviceSnapshot(**SCENARIOS[scenario].to_dict())


class DpkgParsingTests(unittest.TestCase):
    def test_parse_dpkg_status_preserves_continuation(self):
        parsed = jb.parse_dpkg_status(DPKG_SAMPLE)
        self.assertIn("com.staturnz.iocaste", parsed)
        self.assertEqual(parsed["com.staturnz.iocaste"]["Version"], "1.0")
        self.assertIn("multi line", parsed["com.staturnz.iocaste"]["Description"])
        self.assertIn("description continued", parsed["com.staturnz.iocaste"]["Description"])

    def test_installed_package_names_excludes_removed(self):
        names = jb.installed_package_names(DPKG_SAMPLE)
        self.assertIn("com.staturnz.iocaste", names)
        self.assertIn("ai.akemi.appsyncunified", names)
        self.assertIn("openssh", names)
        self.assertIn("com.tigisoftware.filza", names)
        self.assertNotIn("removed.example", names)

    def test_package_presence_mapping(self):
        names = jb.installed_package_names(DPKG_SAMPLE)
        presence = jb.package_presence(names)
        self.assertTrue(presence["iocaste"])
        self.assertTrue(presence["appsync"])
        self.assertTrue(presence["openssh"])
        self.assertTrue(presence["filza"])
        empty = jb.package_presence(["other.pkg"])
        self.assertFalse(any(empty.values()))

    def test_empty_dpkg_text(self):
        self.assertEqual(jb.parse_dpkg_status(""), {})
        self.assertEqual(jb.installed_package_names(""), [])
        presence = jb.package_presence([])
        self.assertEqual(set(presence), {"iocaste", "appsync", "openssh", "filza"})


class JailbreakStateTests(unittest.TestCase):
    def test_locked_device_blocks_guidance(self):
        state = jb.build_jailbreak_state(snap("locked_ipod"))
        self.assertEqual(state["phase"], "locked")
        self.assertFalse(state["jailbroken"])
        self.assertTrue(all(c["installed"] is None for c in state["components"]))
        self.assertEqual(state["steps"][0]["status"], "blocked")
        self.assertEqual(state["steps"][0]["url"], jb.CARBON_URL)

    def test_activated_device_offers_carbon_guidance(self):
        state = jb.build_jailbreak_state(snap("activated_ipod"))
        self.assertEqual(state["phase"], "ready")
        self.assertEqual(state["steps"][0]["status"], "available")
        self.assertEqual(state["steps"][0]["url"], "http://carbon.sep.lol")
        self.assertFalse(state["jailbroken"])
        cydia = next(c for c in state["components"] if c["id"] == "cydia")
        self.assertFalse(cydia["installed"])

    def test_partial_jailbreak_detects_cydia_only(self):
        state = jb.build_jailbreak_state(snap("partial_jailbreak_ipad"))
        self.assertEqual(state["phase"], "ready")
        by_id = {c["id"]: c for c in state["components"]}
        self.assertTrue(by_id["cydia"]["installed"])
        self.assertEqual(by_id["cydia"]["state"], "installed")
        self.assertFalse(by_id["ssh"]["installed"])
        self.assertFalse(by_id["afc2"]["installed"])
        self.assertFalse(by_id["iocaste"]["installed"])
        # Carbon still needs to be run again when Cydia is stale/inactive.
        self.assertEqual(state["steps"][0]["status"], "available")

    def test_jailbroken_device_marks_components_and_steps(self):
        state = jb.build_jailbreak_state(snap("jailbroken_ipad"))
        self.assertEqual(state["phase"], "jailbroken")
        self.assertTrue(state["jailbroken"])
        by_id = {c["id"]: c for c in state["components"]}
        for cid in ("cydia", "ssh", "afc2", "iocaste", "appsync", "openssh", "filza", "ipainstaller"):
            self.assertTrue(by_id[cid]["installed"], cid)
        self.assertFalse(by_id["sileo"]["installed"])
        self.assertEqual(state["steps"][0]["status"], "done")
        self.assertEqual(state["steps"][1]["status"], "done")
        self.assertEqual(state["steps"][2]["status"], "done")

    def test_unsupported_disconnected_and_dfu_phases(self):
        self.assertEqual(jb.build_jailbreak_state(snap("none"))["phase"], "disconnected")
        self.assertEqual(jb.build_jailbreak_state(snap("unsupported_a12"))["phase"], "unsupported")
        self.assertEqual(jb.build_jailbreak_state(snap("pwned_dfu_ipod"))["phase"], "wrong_mode")

    def test_commands_and_notes_are_copy_pasteable(self):
        state = jb.build_jailbreak_state(snap("activated_ipod"))
        commands = {c["id"]: c["command"] for c in state["commands"]}
        self.assertIn("usbmux forward 2222 22", commands["ssh_forward"])
        self.assertIn("ssh -p 2222 root@127.0.0.1", commands["ssh"])
        self.assertIn("ipainstaller", commands["ipainstaller"])
        step_tools = next(s for s in state["steps"] if s["id"] == "tools")
        notes = " ".join(c["note"] for c in step_tools["commands"])
        self.assertIn("alpine", notes)
        self.assertEqual(state["steps"][2]["url"], "https://lukezgd.github.io/repo")
        self.assertTrue(any("Carbon" in note for note in state["notes"]))
        self.assertEqual(jb.IOCOSTE_PACKAGE, "com.staturnz.iocaste")


if __name__ == "__main__":
    unittest.main()
