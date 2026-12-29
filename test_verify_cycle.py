import contextlib
import io
import json
import unittest
from types import SimpleNamespace
from unittest import mock

import bootcheck
import verify_cycle

USB = "usb:2-3"
MODEL = "Redmi 10X 4G"
TWRP = {"transport": "adb", "device": "merlin", "bootmode": "recovery", "twrp": "3.7.0"}
DESKTOP = {"transport": "adb", "device": "merlin", "completed": "1", "version": "8.5.3", "systemui": "running", "home": "com.smartisanos.launcher", "resumed": "com.smartisanos.launcher"}
FASTBOOT = {"transport": "fastboot", "device": "merlin"}
UNAUTHORIZED = {"transport": "unauthorized"}
RAW = "kernel panic - not syncing: secret raw log line"
PSTORE_PATH = "/sys/fs/pstore/console-ramoops-0"
FALLBACK_PATH = "/sys/fs/pstore/console-ramoops"
DMESG_PATH = "/sys/fs/pstore/dmesg-ramoops-0"

def result(rc=0, out="", err=""): return SimpleNamespace(returncode=rc, stdout=out, stderr=err)

class FakeTime:
    def __init__(self):
        self.now, self.sleeps = 0.0, []
    def monotonic(self):
        return self.now
    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

class VerifyCycleTest(unittest.TestCase):
    def run_cycle(self, probes, args=(), model=MODEL, product="merlin",
                  pstore=None, reboot_rc=0):
        clock, calls, probed, pending = FakeTime(), [], [], list(probes)

        def fake_probe(usb, deadline):
            probed.append(usb)
            self.assertTrue(pending, "unexpected probe")
            return pending.pop(0)

        def fake_run(argv, deadline):
            calls.append(argv)
            rest = argv[3:]
            if rest == ["shell", "getprop", "ro.product.model"]:
                return result(0, model + "\n")
            if rest[:2] == ["shell", "cat"]:
                if pstore and rest[2] in pstore:
                    value = pstore[rest[2]]
                    if value is None:
                        return result(1)
                    return result(0, value)
                return result(0, "")
            if rest == ["reboot"]:
                return result(reboot_rc)
            if rest == ["reboot", "recovery"]:
                return result(0)
            if rest == ["getvar", "product"]:
                return result(0, "", "product: %s\n" % product)
            self.fail("unexpected command %r" % (argv,))

        out = io.StringIO()
        with mock.patch.object(verify_cycle, "time", clock), \
                mock.patch.object(verify_cycle, "_run", side_effect=fake_run), \
                mock.patch.object(bootcheck, "_probe", side_effect=fake_probe), \
                contextlib.redirect_stdout(out):
            rc = verify_cycle.main(["--usb", USB, *args])
        for argv in calls:
            self.assertIn(argv[0], ("adb", "fastboot"))
            self.assertEqual(argv[1:3], ["-s", USB])
            if argv[3:5] == ["shell", "cat"]:
                self.assertIn(argv[5], (PSTORE_PATH, FALLBACK_PATH, DMESG_PATH))
        self.assertEqual(probed, [USB] * len(probed))
        return rc, calls, out.getvalue(), clock, pending

    def test_read_only_summary(self):
        rc, calls, out, clock, _ = self.run_cycle(
            [TWRP], pstore={PSTORE_PATH: RAW + "\n"})
        self.assertEqual(rc, 0)
        payload = json.loads(out)
        self.assertEqual(payload["status"], "collected")
        self.assertEqual(payload["counts"]["panic"], 1)
        for raw in ("kernel panic", "secret raw log"):
            self.assertNotIn(raw, out)
        self.assertEqual(clock.sleeps, [])
        self.assertEqual(len(calls), 3)
        self.assertFalse(any("reboot" in c for c in calls))

    def test_empty_pstore_exits_1(self):
        rc, calls, out, _, _ = self.run_cycle([TWRP], pstore={})
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out), {"status": "no-records"})
        self.assertFalse(any("reboot" in c for c in calls))

    def test_initial_model_rejected(self):
        rc, calls, out, _, _ = self.run_cycle([TWRP], model="Redmi Note 9")
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out), {"status": "rejected"})
        self.assertEqual(len(calls), 1)
        self.assertIn("getprop", calls[0])

    def test_start_system_three_desktop_success(self):
        rc, calls, out, clock, pending = self.run_cycle(
            [TWRP, DESKTOP, DESKTOP, DESKTOP], ["--start-system"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out), {"status": "success"})
        self.assertEqual(pending, [])
        self.assertEqual(clock.sleeps, [3.0, 3.0])
        self.assertEqual(sum(c[3:] == ["reboot"] for c in calls), 1)
        self.assertFalse(any(c[0] == "fastboot" for c in calls))

    def test_fastboot_fallback_once_then_twrp_still_fails(self):
        rc, calls, out, clock, pending = self.run_cycle(
            [TWRP, FASTBOOT, FASTBOOT, TWRP],
            ["--start-system", "--recover"], pstore={PSTORE_PATH: RAW})
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["status"], "collected")
        self.assertNotIn("secret raw log", out)
        self.assertEqual(pending, [])
        self.assertEqual(clock.sleeps, [3.0, 3.0])
        self.assertEqual(sum(c[3:] == ["reboot", "recovery"] for c in calls), 1)
        self.assertEqual(sum(c[3:] == ["getvar", "product"] for c in calls), 1)

    def test_getvar_mismatch_rejects_fallback(self):
        rc, calls, out, clock, _ = self.run_cycle(
            [TWRP, FASTBOOT], ["--start-system", "--recover"], product="other")
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out), {"status": "stopped"})
        self.assertFalse(any(c[3:] == ["reboot", "recovery"] for c in calls))
        self.assertEqual(sum(c[3:] == ["getvar", "product"] for c in calls), 1)
        self.assertEqual(clock.sleeps, [])

    def test_fastboot_without_recover_stops(self):
        rc, calls, out, clock, pending = self.run_cycle(
            [TWRP, FASTBOOT], ["--start-system"])
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out), {"status": "stopped"})
        self.assertEqual(pending, [])
        self.assertFalse(any(c[0] == "fastboot" for c in calls))
        self.assertEqual(clock.sleeps, [])

    def test_unauthorized_stops_immediately(self):
        rc, calls, out, clock, pending = self.run_cycle(
            [TWRP, UNAUTHORIZED, DESKTOP], ["--start-system"])
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out), {"status": "stopped"})
        self.assertEqual(pending, [DESKTOP])
        self.assertFalse(any(c[0] == "fastboot" for c in calls))
        self.assertEqual(clock.sleeps, [])

    def test_console_fallback_when_primary_missing(self):
        rc, calls, out, clock, _ = self.run_cycle(
            [TWRP],
            pstore={FALLBACK_PATH: RAW + "\n",
                    DMESG_PATH: "avc: denied { read }\n"})
        self.assertEqual(rc, 0)
        payload = json.loads(out)
        self.assertEqual(payload["status"], "collected")
        self.assertEqual(payload["counts"]["panic"], 1)
        self.assertEqual(payload["counts"]["selinux-denial"], 1)
        cat_paths = [c[5] for c in calls if c[3:5] == ["shell", "cat"]]
        self.assertEqual(cat_paths, [PSTORE_PATH, FALLBACK_PATH, DMESG_PATH])
        self.assertNotIn("secret raw log", out)
        self.assertEqual(clock.sleeps, [])

    def test_console_fallback_when_primary_empty(self):
        for empty in ("", " \n\r\n"):
            rc, calls, out, _, _ = self.run_cycle(
                [TWRP],
                pstore={PSTORE_PATH: empty, FALLBACK_PATH: RAW})
            self.assertEqual(rc, 0)
            payload = json.loads(out)
            self.assertEqual(payload["status"], "collected")
            self.assertEqual(payload["counts"]["panic"], 1)
            cat_paths = [c[5] for c in calls if c[3:5] == ["shell", "cat"]]
            self.assertEqual(cat_paths, [PSTORE_PATH, FALLBACK_PATH, DMESG_PATH])

    def test_console_fallback_when_primary_read_fails(self):
        rc, calls, out, _, _ = self.run_cycle(
            [TWRP], pstore={PSTORE_PATH: None, FALLBACK_PATH: RAW})
        self.assertEqual(rc, 0)
        payload = json.loads(out)
        self.assertEqual(payload["status"], "collected")
        self.assertEqual(payload["counts"]["panic"], 1)
        cat_paths = [c[5] for c in calls if c[3:5] == ["shell", "cat"]]
        self.assertEqual(cat_paths, [PSTORE_PATH, FALLBACK_PATH, DMESG_PATH])

    def test_console_fallback_empty_exits_1(self):
        rc, calls, out, _, _ = self.run_cycle(
            [TWRP], pstore={PSTORE_PATH: None, FALLBACK_PATH: ""})
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out), {"status": "no-records"})
        cat_paths = [c[5] for c in calls if c[3:5] == ["shell", "cat"]]
        self.assertEqual(cat_paths, [PSTORE_PATH, FALLBACK_PATH, DMESG_PATH])
        self.assertFalse(any("reboot" in c for c in calls))

    def test_console_fallback_not_read_when_primary_present(self):
        rc, calls, out, _, _ = self.run_cycle(
            [TWRP],
            pstore={PSTORE_PATH: RAW + "\n",
                    FALLBACK_PATH: RAW + "\n",
                    DMESG_PATH: "kernel panic - not syncing\n"})
        self.assertEqual(rc, 0)
        payload = json.loads(out)
        self.assertEqual(payload["status"], "collected")
        self.assertEqual(payload["counts"]["panic"], 2)
        cat_paths = [c[5] for c in calls if c[3:5] == ["shell", "cat"]]
        self.assertEqual(cat_paths, [PSTORE_PATH, DMESG_PATH])
        self.assertNotIn(FALLBACK_PATH, cat_paths)

    def test_primary_and_fallback_same_data_counted_once(self):
        rc, calls, out, _, _ = self.run_cycle(
            [TWRP],
            pstore={PSTORE_PATH: RAW + "\n", FALLBACK_PATH: RAW + "\n"})
        self.assertEqual(rc, 0)
        payload = json.loads(out)
        self.assertEqual(payload["status"], "collected")
        self.assertEqual(payload["counts"]["panic"], 1)
        cat_paths = [c[5] for c in calls if c[3:5] == ["shell", "cat"]]
        self.assertEqual(cat_paths, [PSTORE_PATH, DMESG_PATH])

if __name__ == "__main__":
    unittest.main()
