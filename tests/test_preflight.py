import json
import os
import socket
import tempfile
import unittest

from a5companion import preflight as pf

USBIPD_SAMPLE = """Connected:
BUSID  VID:PID    DEVICE                                                        STATE
2-2    05ac:12ab  Apple Mobile Device USB Driver                                Attached
2-4    8087:0032  Intel(R) Wireless Bluetooth(R)                                Not shared
1-1    05ac:12aa  iPod touch 5                                                  Not shared

Persisted:
GUID                                  DEVICE
1092fd77-a851-4f26-ac27-e9280f97f1cb  Apple Recovery (iBoot) USB Composite Device
"""

LSUSB_SAMPLE = """Bus 001 Device 001: ID 1d6b:0002 Linux Foundation 2.0 root hub
Bus 001 Device 056: ID 05ac:12ab Apple, Inc. iPad
Bus 002 Device 001: ID 1d6b:0003 Linux Foundation 3.0 root hub
"""

SERVICES_RUNNING_USBIPD_STOPPED_AMDS = (
    '[{"Name":"Apple Mobile Device","Status":1},{"Name":"usbipd","Status":4}]'
)


def make_unix_socket(directory):
    path = os.path.join(directory, "usbmuxd.sock")
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.bind(path)
    sock.close()
    return path


class FakeRunner:
    def __init__(self, handlers=None, default=None):
        self.handlers = list(handlers or [])
        self.default = default
        self.calls = []

    def run(self, argv, timeout=None):
        argv = [str(a) for a in argv]
        self.calls.append((argv, timeout))
        joined = " ".join(argv)
        for matcher, result in self.handlers:
            matched = matcher(argv) if callable(matcher) else (matcher in joined)
            if matched:
                if callable(result):
                    return result(argv)
                return result
        if self.default is not None:
            return self.default(argv) if callable(self.default) else self.default
        return pf.CommandResult(argv, 127, available=False, error="command not found")


def ok(argv, stdout=""):
    return pf.CommandResult(list(argv), 0, stdout, "")


def match_substr(text):
    return lambda argv: text in " ".join(argv)


class ParserTests(unittest.TestCase):
    def test_parse_usbipd_list_handles_sections_and_states(self):
        devices = pf.parse_usbipd_list(USBIPD_SAMPLE)
        self.assertEqual([d.busid for d in devices], ["2-2", "2-4", "1-1"])
        ipad, bt, ipod = devices
        self.assertEqual(ipad.vid_pid, "05ac:12ab")
        self.assertEqual(ipad.state, "Attached")
        self.assertTrue(ipad.is_apple)
        self.assertEqual(ipad.hint["kind"], "ipad")
        self.assertEqual(ipad.hint["mode"], "normal")
        self.assertIn("Apple Mobile Device", ipad.description)
        self.assertFalse(bt.is_apple)
        self.assertEqual(bt.state, "Not shared")
        self.assertEqual(ipod.vid_pid, "05ac:12aa")
        self.assertEqual(ipod.hint["kind"], "ipod")
        self.assertEqual(ipod.state, "Not shared")

    def test_parse_usbipd_shared_forced_and_persisted_ignored(self):
        text = """Connected:
BUSID  VID:PID    DEVICE                               STATE
3-1    05ac:12aa  iPod touch 5                         Shared (forced)
3-2    05ac:12ab  Apple Mobile Device USB Driver        Shared
Persisted:
GUID   DEVICE
11111111-2222-3333-4444-555555555555  Apple Mobile Device USB Device
"""
        devices = pf.parse_usbipd_list(text)
        self.assertEqual(len(devices), 2)
        self.assertEqual(devices[0].state, "Shared (forced)")
        self.assertEqual(devices[1].state, "Shared")
        self.assertTrue(all(d.is_apple for d in devices))

    def test_parse_usbipd_empty_or_garbage(self):
        self.assertEqual(pf.parse_usbipd_list(""), [])
        self.assertEqual(pf.parse_usbipd_list("nothing here\n2-2 05ac:12ab"), [])

    def test_apple_usb_hints(self):
        self.assertEqual(pf.apple_usb_hint("05AC:12AA")["mode"], "normal")
        self.assertEqual(pf.apple_usb_hint("05ac:12ab")["kind"], "ipad")
        self.assertEqual(pf.apple_usb_hint("05ac:1227")["mode"], "dfu")
        self.assertEqual(pf.apple_usb_hint("05ac:1281")["mode"], "recovery")
        self.assertEqual(pf.apple_usb_hint("05ac:9999")["kind"], "apple")
        self.assertEqual(pf.apple_usb_hint("1234:5678"), {})

    def test_parse_lsusb(self):
        devices = pf.parse_lsusb(LSUSB_SAMPLE)
        self.assertEqual(len(devices), 3)
        apple = [d for d in devices if d["is_apple"]]
        self.assertEqual(len(apple), 1)
        self.assertEqual(apple[0]["vid_pid"], "05ac:12ab")
        self.assertEqual(apple[0]["hint"]["mode"], "normal")
        self.assertEqual(pf.parse_lsusb(""), [])

    def test_parse_windows_services(self):
        services = pf.parse_windows_services(SERVICES_RUNNING_USBIPD_STOPPED_AMDS)
        self.assertEqual(
            services,
            [
                {"name": "Apple Mobile Device", "status": "Stopped"},
                {"name": "usbipd", "status": "Running"},
            ],
        )
        single = pf.parse_windows_services('{"Name":"usbipd","Status":"Running"}')
        self.assertEqual(single, [{"name": "usbipd", "status": "Running"}])
        self.assertEqual(pf.parse_windows_services(""), [])
        self.assertEqual(pf.parse_windows_services("not json"), [])

    def test_detect_wsl_from_env(self):
        self.assertTrue(pf.detect_wsl({"WSL_DISTRO_NAME": "Ubuntu"}))
        self.assertTrue(pf.detect_wsl({"WSL_INTEROP": "/run/WSL/1"}))
        self.assertEqual(pf.detect_wsl.__name__, "detect_wsl")


class PreflightReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.socket_path = make_unix_socket(self.tmp.name)
        self.handlers = [
            (match_substr("Get-Service"), lambda argv: ok(argv, SERVICES_RUNNING_USBIPD_STOPPED_AMDS)),
            (lambda argv: argv[0].endswith("usbipd.exe") and "list" in argv,
             lambda argv: ok(argv, USBIPD_SAMPLE)),
            (match_substr("lsusb"), lambda argv: ok(argv, LSUSB_SAMPLE)),
        ]

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, handlers=None, **kwargs):
        runner = FakeRunner(handlers if handlers is not None else self.handlers)
        params = dict(
            env={"WSL_DISTRO_NAME": "Ubuntu"},
            socket_path=self.socket_path,
            wsl=True,
            backend_name="pymobiledevice3",
            has_pymobiledevice3=True,
            usbipd_path="/mnt/c/Program Files/usbipd-win/usbipd.exe",
        )
        params.update(kwargs)
        return pf.run_preflight(runner, **params), runner

    def _check(self, report, check_id):
        return next(c for c in report["checks"] if c["id"] == check_id)

    def test_healthy_environment(self):
        report, runner = self._run()
        self.assertTrue(report["ok"])
        self.assertEqual(report["failures"], 0)
        self.assertEqual(report["warnings"], 0)
        self.assertEqual(report["apple_device"]["busid"], "2-2")
        self.assertEqual(report["apple_device"]["vid_pid"], "05ac:12ab")
        self.assertEqual(report["environment"]["distro"], "Ubuntu")
        self.assertEqual(len(report["devices"]), 3)
        for cid in ("usbipd_service", "amds_conflict", "usbipd_device", "usbmuxd_socket", "wsl_usb_visible", "python_backend"):
            self.assertEqual(self._check(report, cid)["status"], "ok", cid)
        self.assertIn("generated_at", report)
        # Every command went through the injected runner only.
        self.assertTrue(all(call[0] for call in runner.calls))

    def test_shared_device_needs_attach(self):
        usbipd_shared = USBIPD_SAMPLE.replace("Attached", "Shared", 1)
        handlers = [
            (match_substr("Get-Service"), lambda argv: ok(argv, SERVICES_RUNNING_USBIPD_STOPPED_AMDS)),
            (lambda argv: argv[0].endswith("usbipd.exe") and "list" in argv,
             lambda argv: ok(argv, usbipd_shared)),
            (match_substr("lsusb"), lambda argv: ok(argv, "Bus 001 Device 001: ID 1d6b:0002 root hub\n")),
        ]
        report, _ = self._run(handlers)
        self.assertFalse(report["ok"])
        device = self._check(report, "usbipd_device")
        self.assertEqual(device["status"], "fail")
        self.assertEqual(device["action"], "attach")
        self.assertEqual(device["busid"], "2-2")
        self.assertFalse(device["elevated"])
        self.assertTrue(any("--auto-attach" in line for line in device["fix"]))
        self.assertEqual(self._check(report, "wsl_usb_visible")["status"], "fail")
        self.assertEqual(self._check(report, "wsl_usb_visible")["action"], "attach")

    def test_shared_forced_requires_restart_then_attach(self):
        usbipd_forced = USBIPD_SAMPLE.replace("Attached", "Shared (forced)", 1)
        handlers = [
            (match_substr("Get-Service"), lambda argv: ok(argv, SERVICES_RUNNING_USBIPD_STOPPED_AMDS)),
            (lambda argv: argv[0].endswith("usbipd.exe") and "list" in argv,
             lambda argv: ok(argv, usbipd_forced)),
            (match_substr("lsusb"), lambda argv: ok(argv, "")),
        ]
        report, _ = self._run(handlers)
        device = self._check(report, "usbipd_device")
        self.assertEqual(device["status"], "fail")
        self.assertEqual(device["action"], "restart_usbipd")
        self.assertTrue(device["elevated"])
        self.assertTrue(any("Restart-Service usbipd" in line for line in device["fix"]))
        self.assertTrue(any("--auto-attach" in line for line in device["fix"]))

    def test_not_shared_requires_bind(self):
        usbipd_unshared = """Connected:
BUSID  VID:PID    DEVICE                               STATE
2-2    05ac:12ab  Apple Mobile Device USB Driver        Not shared
"""
        handlers = [
            (match_substr("Get-Service"), lambda argv: ok(argv, SERVICES_RUNNING_USBIPD_STOPPED_AMDS)),
            (lambda argv: argv[0].endswith("usbipd.exe") and "list" in argv,
             lambda argv: ok(argv, usbipd_unshared)),
            (match_substr("lsusb"), lambda argv: ok(argv, "")),
        ]
        report, _ = self._run(handlers)
        device = self._check(report, "usbipd_device")
        self.assertEqual(device["action"], "bind")
        self.assertTrue(device["elevated"])
        self.assertEqual(device["busid"], "2-2")
        self.assertTrue(any("usbipd bind --busid 2-2" in line for line in device["fix"]))

    def test_no_apple_device_in_usbipd(self):
        no_apple = """Connected:
BUSID  VID:PID    DEVICE                    STATE
2-4    8087:0032  Intel(R) Wireless        Not shared
"""
        handlers = [
            (match_substr("Get-Service"), lambda argv: ok(argv, SERVICES_RUNNING_USBIPD_STOPPED_AMDS)),
            (lambda argv: argv[0].endswith("usbipd.exe") and "list" in argv,
             lambda argv: ok(argv, no_apple)),
            (match_substr("lsusb"), lambda argv: ok(argv, "")),
        ]
        report, _ = self._run(handlers)
        device = self._check(report, "usbipd_device")
        self.assertEqual(device["status"], "fail")
        self.assertIsNone(device["action"])
        self.assertIsNone(report["apple_device"])

    def test_apple_mobile_device_running_is_warning_with_action(self):
        services = '[{"Name":"Apple Mobile Device","Status":4},{"Name":"usbipd","Status":4}]'
        handlers = [
            (match_substr("Get-Service"), lambda argv: ok(argv, services)),
            (lambda argv: argv[0].endswith("usbipd.exe") and "list" in argv,
             lambda argv: ok(argv, USBIPD_SAMPLE)),
            (match_substr("lsusb"), lambda argv: ok(argv, LSUSB_SAMPLE)),
        ]
        report, _ = self._run(handlers)
        self.assertTrue(report["ok"])
        self.assertEqual(report["warnings"], 1)
        amds = self._check(report, "amds_conflict")
        self.assertEqual(amds["status"], "warn")
        self.assertEqual(amds["action"], "stop_amds")
        self.assertTrue(amds["elevated"])

    def test_usbipd_service_stopped_is_failure(self):
        services = '[{"Name":"Apple Mobile Device","Status":1},{"Name":"usbipd","Status":1}]'
        handlers = [
            (match_substr("Get-Service"), lambda argv: ok(argv, services)),
            (lambda argv: argv[0].endswith("usbipd.exe") and "list" in argv,
             lambda argv: ok(argv, USBIPD_SAMPLE)),
            (match_substr("lsusb"), lambda argv: ok(argv, LSUSB_SAMPLE)),
        ]
        report, _ = self._run(handlers)
        svc = self._check(report, "usbipd_service")
        self.assertEqual(svc["status"], "fail")
        self.assertEqual(svc["action"], "restart_usbipd")
        self.assertFalse(report["ok"])

    def test_missing_usbmuxd_socket(self):
        report, _ = self._run(socket_path=os.path.join(self.tmp.name, "missing.sock"))
        sock = self._check(report, "usbmuxd_socket")
        self.assertEqual(sock["status"], "fail")
        self.assertTrue(any("usbmuxd" in line for line in sock["fix"]))
        self.assertFalse(report["ok"])

    def test_wsl_only_dfu_device_is_rejected(self):
        lsusb_dfu = "Bus 001 Device 002: ID 05ac:1227 Apple, Inc. Apple Mobile Device (DFU Mode)\n"
        handlers = [
            (match_substr("Get-Service"), lambda argv: ok(argv, SERVICES_RUNNING_USBIPD_STOPPED_AMDS)),
            (lambda argv: argv[0].endswith("usbipd.exe") and "list" in argv,
             lambda argv: ok(argv, USBIPD_SAMPLE)),
            (match_substr("lsusb"), lambda argv: ok(argv, lsusb_dfu)),
        ]
        report, _ = self._run(handlers)
        visible = self._check(report, "wsl_usb_visible")
        self.assertEqual(visible["status"], "fail")
        self.assertIn("DFU", visible["detail"])

    def test_missing_pymobiledevice3_and_mock_info(self):
        report, _ = self._run(has_pymobiledevice3=False)
        backend = self._check(report, "python_backend")
        self.assertEqual(backend["status"], "fail")
        self.assertTrue(any("pip install" in line for line in backend["fix"]))
        mock_report, _ = self._run(backend_name="mock", has_pymobiledevice3=True)
        mock_backend = self._check(mock_report, "python_backend")
        self.assertEqual(mock_backend["status"], "info")
        self.assertIn("mock", mock_backend["detail"])

    def test_commands_unavailable_do_not_crash(self):
        report, _ = self._run(handlers=[])
        self.assertFalse(report["ok"])
        statuses = {c["id"]: c["status"] for c in report["checks"]}
        self.assertEqual(statuses["usbipd_device"], "fail")
        self.assertEqual(statuses["wsl_usb_visible"], "fail")
        self.assertIn(statuses["usbipd_service"], ("warn", "unknown"))
        self.assertIn(statuses["amds_conflict"], ("unknown", "ok"))

    def test_environment_injection_for_non_wsl(self):
        runner = FakeRunner([])
        report = pf.run_preflight(
            runner,
            env={},
            wsl=False,
            socket_path=self.socket_path,
            backend_name="pymobiledevice3",
            has_pymobiledevice3=True,
        )
        self.assertFalse(report["environment"]["wsl"])
        self.assertEqual(self._check(report, "wsl_usb_visible")["status"], "unknown")


class FixActionTests(unittest.TestCase):
    def test_build_fix_command_allowlist(self):
        with self.assertRaises(ValueError):
            pf.build_fix_command("rm_rf")
        with self.assertRaises(ValueError):
            pf.build_fix_command("attach", busid="2-2; rm -rf /")
        with self.assertRaises(ValueError):
            pf.build_fix_command("bind", busid=None)

        restart = pf.build_fix_command("restart_usbipd")
        self.assertTrue(restart["elevated"])
        self.assertIn("restart-service", restart["ps_command"].lower())
        stop = pf.build_fix_command("stop_amds")
        self.assertTrue(stop["elevated"])
        self.assertIn("Apple Mobile Device", stop["ps_command"])
        bind = pf.build_fix_command("bind", busid="2-2", usbipd_path="usbipd.exe")
        self.assertTrue(bind["elevated"])
        self.assertEqual(bind["args"], ["bind", "--busid", "2-2"])
        attach = pf.build_fix_command("attach", busid="2-2", distro="Ubuntu", usbipd_path="usbipd.exe")
        self.assertFalse(attach["elevated"])
        self.assertEqual(
            attach["argv"],
            ["usbipd.exe", "attach", "--wsl", "--distribution", "Ubuntu", "--busid", "2-2", "--auto-attach"],
        )

    def test_execute_fix_attach_runs_usbipd_directly(self):
        runner = FakeRunner([
            (match_substr("attach"), lambda argv: ok(argv, "attached")),
        ])
        result = pf.execute_fix(
            "attach", runner, busid="2-2", distro="Ubuntu", usbipd_path="usbipd.exe"
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["returncode"], 0)
        argv = runner.calls[0][0]
        self.assertEqual(argv[:3], ["usbipd.exe", "attach", "--wsl"])
        self.assertIn("--auto-attach", argv)
        self.assertIn("2-2", argv)

    def test_execute_fix_elevated_uses_uac_prompt(self):
        runner = FakeRunner([
            (match_substr("Start-Process"), lambda argv: ok(argv, "")),
        ])
        result = pf.execute_fix("restart_usbipd", runner)
        self.assertTrue(result["ok"])
        argv = runner.calls[0][0]
        joined = " ".join(argv)
        self.assertIn("Start-Process", joined)
        self.assertIn("-Verb RunAs", joined)
        self.assertIn("Restart-Service", joined)
        self.assertIn("usbipd", joined)

    def test_execute_fix_failure_reports_message(self):
        runner = FakeRunner([
            (match_substr("attach"), lambda argv: pf.CommandResult(argv, 1, "", "device busy")),
        ])
        result = pf.execute_fix("attach", runner, busid="2-2", usbipd_path="usbipd.exe")
        self.assertFalse(result["ok"])
        self.assertIn("Échec", result["message"])
        self.assertIn("device busy", result["message"])


if __name__ == "__main__":
    unittest.main()
