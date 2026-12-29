#!/usr/bin/env python3
"""Tests for bootcheck.py using a fake clock and fake subprocess.run."""

import io
import json
import subprocess
import unittest
from unittest import mock

import bootcheck


USB = "usb:3-1.2"
MERLIN = "merlin"
RAW_ADB = "raw-adb-stderr-must-not-leak"
RAW_FASTBOOT = "raw-fastboot-output-must-not-leak"
RAW_MARKERS = (
    RAW_ADB,
    RAW_FASTBOOT,
    "raw-",
    "error:",
    "FAILED",
    "getprop",
    "ro.product",
    "sys.boot_completed",
    "ro.twrp",
    "mResumedActivity",
    "ActivityRecord",
    "product:",
    "Finished.",
    "priority=",
    "com.smartisanos.launcher",
    "merlin",
    "beryllium",
    "3.7.0_12-0",
)
ALLOWED_STATES = {
    "offline",
    "unauthorized",
    "fastboot",
    "wrong-device",
    "twrp",
    "recovery",
    "booting",
    "desktop",
}


def _proc(returncode=0, stdout="", stderr=""):
    """Build a CompletedProcess without running a real command."""
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


def _adb_ok(stdout=""):
    return _proc(0, stdout, RAW_ADB + "\n")


def _merlin_adb_response(
    shell_args,
    *,
    vendor_device=MERLIN,
    fallback_device=MERLIN,
    bootmode="",
    twrp="",
    twrp_boot="0",
    completed="1",
    version="8.5.3-test",
):
    """Return fake adb shell output for a merlin device in the given state."""
    key = tuple(shell_args)

    def line(value):
        return value + "\n" if value else ""

    if key == ("getprop", "ro.product.vendor.device"):
        return _adb_ok(line(vendor_device))
    if key == ("getprop", "ro.product.device"):
        return _adb_ok(line(fallback_device))
    if key == ("getprop", "ro.bootmode"):
        return _adb_ok(line(bootmode))
    if key == ("getprop", "ro.twrp.version"):
        return _adb_ok(line(twrp))
    if key == ("getprop", "ro.twrp.boot"):
        return _adb_ok(line(twrp_boot))
    if key == ("getprop", "sys.boot_completed"):
        return _adb_ok(line(completed))
    if key == ("getprop", "ro.smartisan.version"):
        return _adb_ok(line(version))
    if key == ("pidof", "com.android.systemui"):
        return _adb_ok("4242\n")
    if key == (
        "cmd",
        "package",
        "resolve-activity",
        "--brief",
        "-a",
        "android.intent.action.MAIN",
        "-c",
        "android.intent.category.HOME",
    ):
        return _adb_ok(
            "priority=0 preferredOrder=0 match=0x108000 "
            "specificIndex=-1 isDefault=true\n"
            "com.smartisanos.launcher/.Launcher\n"
        )
    if key == ("dumpsys activity activities | grep -m 1 mResumedActivity",):
        return _adb_ok(
            "  mResumedActivity: ActivityRecord{abc u0 "
            "com.smartisanos.launcher/.Launcher t1}\n"
        )
    raise AssertionError("unexpected adb shell command: %r" % (shell_args,))


class FakeTime:
    """Deterministic replacement for bootcheck.time; sleep only advances time."""

    def __init__(self, start=1000.0):
        self._now = float(start)
        self.sleeps = []

    def monotonic(self):
        return self._now

    def sleep(self, seconds):
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
            raise AssertionError("invalid sleep duration: %r" % (seconds,))
        if seconds <= 0:
            raise AssertionError("non-positive sleep duration: %r" % (seconds,))
        self.sleeps.append(seconds)
        self._now += seconds


class FakeRunner:
    """Fake subprocess.run that rejects any command not tied to the given port."""

    def __init__(self, testcase, usb, responder):
        self.testcase = testcase
        self.usb = usb
        self.responder = responder
        self.calls = []

    def __call__(self, argv, **kwargs):
        tc = self.testcase
        tc.assertIsInstance(argv, list)
        tc.assertGreaterEqual(len(argv), 5)
        tc.assertIn(argv[0], ("adb", "fastboot"))
        tc.assertEqual(argv[1], "-s")
        tc.assertEqual(argv[2], self.usb)
        tc.assertEqual(argv.count("-s"), 1)
        for token in argv[3:]:
            tc.assertIsInstance(token, str)
            tc.assertFalse(
                token.startswith("usb:"),
                "command references another port: %r" % (argv,),
            )
        if argv[0] == "adb":
            tc.assertEqual(argv[3], "shell")
        else:
            tc.assertEqual(argv[3:], ["getvar", "product"])

        tc.assertIs(kwargs.get("capture_output"), True)
        tc.assertIs(kwargs.get("text"), True)
        tc.assertEqual(kwargs.get("encoding"), "utf-8")
        tc.assertEqual(kwargs.get("errors"), "replace")
        tc.assertNotIn("shell", kwargs)

        timeout = kwargs.get("timeout")
        tc.assertIsInstance(timeout, (int, float))
        tc.assertNotIsInstance(timeout, bool)
        tc.assertGreater(timeout, 0)
        tc.assertLessEqual(timeout, 5.0)
        if argv[0] == "fastboot":
            tc.assertLessEqual(timeout, 2.0)

        self.calls.append((tuple(argv), timeout))
        return self.responder(list(argv), self)

    def shell_commands(self):
        return [argv[4:] for argv, _timeout in self.calls if argv[0] == "adb"]

    def fastboot_commands(self):
        return [argv for argv, _timeout in self.calls if argv[0] == "fastboot"]


class BootcheckTests(unittest.TestCase):
    maxDiff = None

    def assert_json_output(self, output, raw_markers=RAW_MARKERS):
        self.assertTrue(output, "expected at least one JSON line")
        self.assertTrue(output.endswith("\n"), "output must end with a newline")
        self.assertNotIn("\r", output)

        lines = output[:-1].split("\n")
        records = []
        for line in lines:
            self.assertNotEqual(line, "")
            self.assertEqual(line, line.strip(), "unexpected whitespace")
            record = json.loads(line)
            self.assertIsInstance(record, dict)
            self.assertEqual(set(record), {"state", "seconds", "final"})
            self.assertIn(record["state"], ALLOWED_STATES)
            self.assertIs(type(record["seconds"]), int)
            self.assertGreaterEqual(record["seconds"], 0)
            self.assertIs(type(record["final"]), bool)
            self.assertEqual(
                line,
                json.dumps(record, separators=(",", ":")),
                "each output line must be compact JSON only",
            )
            records.append(record)

        self.assertIs(records[-1]["final"], True)
        self.assertEqual(sum(1 for record in records if record["final"]), 1)
        for record in records[:-1]:
            self.assertIs(record["final"], False)
        for marker in raw_markers:
            self.assertNotIn(marker, output)
        return records

    def run_bootcheck(
        self, responder, *, usb=USB, timeout=30, goal=None, raw_markers=RAW_MARKERS
    ):
        fake_time = FakeTime()
        runner = FakeRunner(self, usb, responder)
        stdout = io.StringIO()
        argv = ["--usb", usb, "--timeout", str(timeout)]
        if goal is not None:
            argv.extend(["--goal", goal])

        with mock.patch.object(bootcheck, "time", fake_time), mock.patch.object(
            bootcheck.subprocess, "run", side_effect=runner
        ) as run_mock, mock.patch.object(bootcheck.sys, "stdout", stdout):
            rc = bootcheck.main(argv)
            self.assertEqual(run_mock.call_count, len(runner.calls))

        output = stdout.getvalue()
        records = self.assert_json_output(output, raw_markers)
        return rc, records, runner, fake_time, output

    def test_fastboot_success_in_one_round(self):
        def responder(argv, _runner):
            if argv[0] == "adb":
                return _proc(
                    1, "", "error: no devices/emulators found\n" + RAW_ADB + "\n"
                )
            return _proc(
                0,
                RAW_FASTBOOT + "\n",
                "product: merlin\nFinished. Total time: 0.001s\n",
            )

        rc, records, runner, fake_time, _output = self.run_bootcheck(
            responder, usb=USB, timeout=10, goal="fastboot"
        )

        self.assertEqual(rc, 0)
        self.assertEqual(
            records, [{"state": "fastboot", "seconds": 0, "final": True}]
        )
        self.assertEqual(fake_time.sleeps, [])
        self.assertEqual(
            [argv for argv, _timeout in runner.calls],
            [
                ("adb", "-s", USB, "shell", "getprop", "ro.product.vendor.device"),
                ("fastboot", "-s", USB, "getvar", "product"),
            ],
        )

    def test_fastboot_nonzero_exit_is_rejected(self):
        def responder(argv, _runner):
            if argv[0] == "adb":
                return _proc(
                    1, "", "error: no devices/emulators found\n" + RAW_ADB + "\n"
                )
            return _proc(
                1,
                "product: merlin\n" + RAW_FASTBOOT + "\n",
                "FAILED (remote: unknown)\n",
            )

        rc, records, runner, fake_time, _output = self.run_bootcheck(
            responder, usb="usb:2-3", timeout=2, goal="fastboot"
        )

        self.assertEqual(rc, 1)
        self.assertEqual(
            records,
            [
                {"state": "offline", "seconds": 0, "final": False},
                {"state": "offline", "seconds": 2, "final": True},
            ],
        )
        self.assertEqual(fake_time.sleeps, [2.0])
        self.assertEqual(len(runner.calls), 2)
        self.assertEqual(
            runner.shell_commands(),
            [("getprop", "ro.product.vendor.device")],
        )
        self.assertEqual(len(runner.fastboot_commands()), 1)

    def test_adb_nonzero_exit_is_rejected(self):
        def responder(argv, _runner):
            if argv[0] == "adb":
                return _proc(1, "merlin\n", RAW_ADB + "\n")
            return _proc(1, "", "FAILED\n" + RAW_FASTBOOT + "\n")

        rc, records, runner, fake_time, _output = self.run_bootcheck(
            responder, usb=USB, timeout=2
        )

        self.assertEqual(rc, 1)
        self.assertEqual(
            records,
            [
                {"state": "offline", "seconds": 0, "final": False},
                {"state": "offline", "seconds": 2, "final": True},
            ],
        )
        self.assertEqual(fake_time.sleeps, [2.0])
        self.assertEqual(len(runner.calls), 2)
        self.assertEqual(
            runner.shell_commands(),
            [("getprop", "ro.product.vendor.device")],
        )
        self.assertEqual(len(runner.fastboot_commands()), 1)

    def test_wrong_adb_device_stops_quickly(self):
        def responder(argv, _runner):
            if argv[0] == "fastboot":
                raise AssertionError("fastboot must not be called")
            return _merlin_adb_response(argv[4:], vendor_device="beryllium")

        rc, records, runner, fake_time, _output = self.run_bootcheck(
            responder, usb=USB, timeout=30
        )

        self.assertEqual(rc, 1)
        self.assertEqual(
            records, [{"state": "wrong-device", "seconds": 0, "final": True}]
        )
        self.assertEqual(fake_time.sleeps, [])
        self.assertEqual(len(runner.calls), 1)
        self.assertEqual(
            runner.shell_commands(),
            [("getprop", "ro.product.vendor.device")],
        )

    def test_fastboot_wrong_device_stops_quickly(self):
        def responder(argv, _runner):
            if argv[0] == "adb":
                return _proc(
                    1, "", "error: no devices/emulators found\n" + RAW_ADB + "\n"
                )
            return _proc(
                0,
                "",
                "product: beryllium\nFinished. Total time: 0.001s\n"
                + RAW_FASTBOOT
                + "\n",
            )

        rc, records, runner, fake_time, _output = self.run_bootcheck(
            responder, usb="usb:2-3", timeout=30, goal="fastboot"
        )

        self.assertEqual(rc, 1)
        self.assertEqual(
            records, [{"state": "wrong-device", "seconds": 0, "final": True}]
        )
        self.assertEqual(fake_time.sleeps, [])
        self.assertEqual(len(runner.calls), 2)
        self.assertEqual(len(runner.fastboot_commands()), 1)

    def test_empty_fallback_device_property_is_offline(self):
        def responder(argv, _runner):
            if argv[0] == "fastboot":
                return _proc(1, "", "no fastboot device")
            return _merlin_adb_response(
                argv[4:], vendor_device="", fallback_device=""
            )

        rc, records, runner, fake_time, _output = self.run_bootcheck(
            responder, usb=USB, timeout=4
        )

        self.assertEqual(rc, 1)
        self.assertEqual(
            records,
            [
                {"state": "offline", "seconds": 0, "final": False},
                {"state": "offline", "seconds": 4, "final": True},
            ],
        )
        self.assertEqual(fake_time.sleeps, [3.0, 1.0])
        self.assertEqual(
            runner.shell_commands(),
            [
                ("getprop", "ro.product.vendor.device"),
                ("getprop", "ro.product.device"),
                ("getprop", "ro.product.vendor.device"),
                ("getprop", "ro.product.device"),
            ],
        )
        self.assertEqual(len(runner.fastboot_commands()), 2)

    def test_offline_adb_can_transition_to_fastboot(self):
        def responder(argv, _runner):
            if argv[0] == "adb":
                return _proc(1, "", "error: device offline")
            return _proc(0, "", "product: merlin\n")

        rc, records, runner, clock, _ = self.run_bootcheck(responder, goal="fastboot")
        self.assertEqual(rc, 0)
        self.assertEqual(records, [{"state": "fastboot", "seconds": 0, "final": True}])
        self.assertEqual(len(runner.fastboot_commands()), 1)
        self.assertEqual(clock.sleeps, [])

    def test_unauthorized_transport_is_reported(self):
        def responder(argv, _runner):
            if argv[0] == "fastboot":
                raise AssertionError("fastboot must not be called")
            return _proc(
                1,
                "",
                "error: device unauthorized.\n"
                "This adb server's $ADB_VENDOR_KEYS is not set\n"
                + RAW_ADB
                + "\n",
            )

        rc, records, runner, fake_time, _output = self.run_bootcheck(
            responder, usb=USB, timeout=4
        )

        self.assertEqual(rc, 1)
        self.assertEqual(
            records,
            [
                {"state": "unauthorized", "seconds": 0, "final": False},
                {"state": "unauthorized", "seconds": 4, "final": True},
            ],
        )
        self.assertEqual(fake_time.sleeps, [3.0, 1.0])
        self.assertEqual(
            runner.shell_commands(),
            [("getprop", "ro.product.vendor.device")] * 2,
        )
        self.assertEqual(runner.fastboot_commands(), [])

    def test_twrp_detected_in_recovery_mode(self):
        def responder(argv, _runner):
            if argv[0] == "fastboot":
                raise AssertionError("fastboot must not be called")
            return _merlin_adb_response(
                argv[4:],
                bootmode="recovery",
                twrp="3.7.0_12-0",
                completed="1",
            )

        rc, records, runner, fake_time, _output = self.run_bootcheck(
            responder, usb=USB, timeout=10, goal="twrp"
        )

        self.assertEqual(rc, 0)
        self.assertEqual(records, [{"state": "twrp", "seconds": 0, "final": True}])
        self.assertEqual(fake_time.sleeps, [])
        self.assertEqual(
            runner.shell_commands(),
            [
                ("getprop", "ro.product.vendor.device"),
                ("getprop", "ro.bootmode"),
                ("getprop", "ro.twrp.version"),
                ("getprop", "sys.boot_completed"),
                ("getprop", "ro.smartisan.version"),
            ],
        )

    def test_twrp_boot_flag_is_recognized(self):
        def responder(argv, _runner):
            if argv[0] == "fastboot":
                raise AssertionError("fastboot must not be called")
            return _merlin_adb_response(
                argv[4:],
                bootmode="",
                twrp="3.7.0_12-0",
                twrp_boot="1",
                completed="1",
            )

        rc, records, runner, fake_time, _output = self.run_bootcheck(
            responder, usb=USB, timeout=10, goal="twrp"
        )

        self.assertEqual(rc, 0)
        self.assertEqual(records, [{"state": "twrp", "seconds": 0, "final": True}])
        self.assertEqual(fake_time.sleeps, [])
        self.assertEqual(
            runner.shell_commands(),
            [
                ("getprop", "ro.product.vendor.device"),
                ("getprop", "ro.bootmode"),
                ("getprop", "ro.twrp.version"),
                ("getprop", "sys.boot_completed"),
                ("getprop", "ro.smartisan.version"),
                ("getprop", "ro.twrp.boot"),
            ],
        )

    def test_recovery_without_twrp_is_not_twrp(self):
        def responder(argv, _runner):
            if argv[0] == "fastboot":
                raise AssertionError("fastboot must not be called")
            return _merlin_adb_response(
                argv[4:], bootmode="recovery", twrp="", completed="1"
            )

        rc, records, runner, fake_time, _output = self.run_bootcheck(
            responder, usb=USB, timeout=2, goal="twrp"
        )

        self.assertEqual(rc, 1)
        self.assertEqual(
            records,
            [
                {"state": "recovery", "seconds": 0, "final": False},
                {"state": "recovery", "seconds": 2, "final": True},
            ],
        )
        self.assertEqual(fake_time.sleeps, [2.0])
        self.assertEqual(
            runner.shell_commands(),
            [
                ("getprop", "ro.product.vendor.device"),
                ("getprop", "ro.bootmode"),
                ("getprop", "ro.twrp.version"),
                ("getprop", "sys.boot_completed"),
                ("getprop", "ro.smartisan.version"),
            ],
        )

    def test_three_consecutive_launcher_samples_required_for_desktop(self):
        def responder(argv, _runner):
            if argv[0] == "fastboot":
                raise AssertionError("fastboot must not be called")
            return _merlin_adb_response(argv[4:])

        rc, records, runner, fake_time, _output = self.run_bootcheck(
            responder, usb=USB, timeout=30
        )

        self.assertEqual(rc, 0)
        self.assertEqual(
            records,
            [
                {"state": "desktop", "seconds": 0, "final": False},
                {"state": "desktop", "seconds": 6, "final": True},
            ],
        )
        self.assertEqual(fake_time.sleeps, [3.0, 3.0])
        self.assertEqual(len(runner.calls), 24)
        self.assertEqual(
            runner.shell_commands().count(
                ("getprop", "ro.product.vendor.device")
            ),
            3,
        )
        self.assertEqual(
            runner.shell_commands().count(
                ("dumpsys activity activities | grep -m 1 mResumedActivity",)
            ),
            3,
        )

    def test_desktop_streak_resets_when_middle_sample_is_dropped(self):
        progress = {"polls": 0}

        def responder(argv, _runner):
            if argv[0] == "fastboot":
                return _proc(1, "", "FAILED\n" + RAW_FASTBOOT + "\n")
            shell = argv[4:]
            if shell == ["getprop", "ro.product.vendor.device"]:
                progress["polls"] += 1
                if progress["polls"] == 3:
                    raise subprocess.TimeoutExpired(argv, 1.0)
            return _merlin_adb_response(shell)

        rc, records, runner, fake_time, _output = self.run_bootcheck(
            responder, usb=USB, timeout=40
        )

        self.assertEqual(rc, 0)
        self.assertEqual(
            records,
            [
                {"state": "desktop", "seconds": 0, "final": False},
                {"state": "offline", "seconds": 6, "final": False},
                {"state": "desktop", "seconds": 9, "final": False},
                {"state": "desktop", "seconds": 15, "final": True},
            ],
        )
        self.assertEqual(fake_time.sleeps, [3.0] * 5)
        self.assertEqual(progress["polls"], 6)
        self.assertEqual(len(runner.fastboot_commands()), 1)
        self.assertEqual(len(runner.calls), 42)
        self.assertEqual(
            runner.shell_commands().count(
                ("getprop", "ro.product.vendor.device")
            ),
            6,
        )

    def test_total_timeout_stops_at_deadline(self):
        def responder(argv, _runner):
            if argv[0] == "fastboot":
                raise AssertionError("fastboot must not be called")
            return _merlin_adb_response(argv[4:], completed="0")

        rc, records, runner, fake_time, _output = self.run_bootcheck(
            responder, usb=USB, timeout=5
        )

        self.assertEqual(rc, 1)
        self.assertEqual(
            records,
            [
                {"state": "booting", "seconds": 0, "final": False},
                {"state": "booting", "seconds": 5, "final": True},
            ],
        )
        self.assertEqual(fake_time.sleeps, [3.0, 2.0])
        self.assertEqual(len(runner.calls), 10)
        self.assertEqual(
            runner.shell_commands().count(
                ("getprop", "ro.product.vendor.device")
            ),
            2,
        )

    def test_all_commands_use_only_passed_physical_port(self):
        for usb in ("usb:2-3", "usb:3-1.2", "usb:12-4.3"):
            with self.subTest(usb=usb):

                def responder(argv, _runner):
                    if argv[0] == "adb":
                        return _proc(
                            1,
                            "",
                            "error: no devices/emulators found\n"
                            + RAW_ADB
                            + "\n",
                        )
                    return _proc(
                        0,
                        "",
                        "product: merlin\nFinished. Total time: 0.001s\n"
                        + RAW_FASTBOOT
                        + "\n",
                    )

                rc, records, runner, fake_time, _output = self.run_bootcheck(
                    responder, usb=usb, timeout=10, goal="fastboot"
                )

                self.assertEqual(rc, 0)
                self.assertEqual(
                    records,
                    [{"state": "fastboot", "seconds": 0, "final": True}],
                )
                self.assertEqual(fake_time.sleeps, [])
                self.assertEqual(len(runner.calls), 2)
                self.assertEqual(
                    [argv for argv, _timeout in runner.calls],
                    [
                        (
                            "adb",
                            "-s",
                            usb,
                            "shell",
                            "getprop",
                            "ro.product.vendor.device",
                        ),
                        ("fastboot", "-s", usb, "getvar", "product"),
                    ],
                )


if __name__ == "__main__":
    unittest.main()
