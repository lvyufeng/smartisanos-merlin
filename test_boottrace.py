"""Standard-library tests for the static boot trace init RC generator."""

import unittest

import boottrace

DIR = "/cache/merlin-alpha05"
MKDIR = f"    mkdir {DIR} 0700 root root"
EVENTS = (
    "post-fs", "late-fs", "post-fs-data", "zygote-start", "early-boot", "boot",
)
SERVICES = (
    "apexd", "logd", "vold", "servicemanager", "hwservicemanager",
    "vendor.hwcomposer-2-1", "vendor.gralloc-4-0", "vendor.light-default",
    "surfaceflinger", "bootanim", "zygote", "zygote_secondary",
    "system_suspend", "adbd", "netd",
)
STATES = ("running", "restarting", "stopped")
PROPERTIES = (
    "property:apexd.status=activated",
    "property:apexd.status=ready",
    "property:sys.boot_completed=1",
    "property:dev.bootcomplete=1",
    "property:service.bootanim.exit=1",
)
TRIGGERS = (
    list(EVENTS)
    + [f"property:init.svc.{svc}={state}" for svc in SERVICES for state in STATES]
    + list(PROPERTIES)
)
FIXED_LINE = (
    r"^    (mkdir " + DIR + r" 0700 root root|"
    r"write " + DIR + r"/[A-Za-z0-9._-]+ 1)$"
)


def filename(trigger):
    raw = trigger[len("property:"):] if trigger.startswith("property:") else trigger
    return raw.replace("=", ".")


def write_line(trigger):
    return f"    write {DIR}/{filename(trigger)} 1"


class BoottraceTest(unittest.TestCase):
    def test_post_fs_creates_dir_before_write(self):
        out = boottrace.action("post-fs")
        self.assertEqual(
            out.splitlines(),
            ["on post-fs", MKDIR, write_line("post-fs")],
        )
        self.assertEqual(boottrace.render().count(MKDIR), 1)

    def test_each_whitelisted_action_has_one_fixed_write(self):
        for trigger in TRIGGERS:
            with self.subTest(trigger=trigger):
                out = boottrace.action(trigger)
                lines = out.splitlines()
                self.assertEqual(lines[0], f"on {trigger}")
                expected = [write_line(trigger)]
                if trigger == "post-fs":
                    expected.insert(0, MKDIR)
                self.assertEqual(lines[1:], expected)
                self.assertTrue(out.endswith("\n"))

    def test_render_has_only_unique_whitelist_blocks(self):
        rc = boottrace.render()
        self.assertEqual(rc, boottrace.render())

        on_lines = [line[3:] for line in rc.splitlines() if line.startswith("on ")]
        self.assertEqual(len(on_lines), 56)
        self.assertEqual(sorted(on_lines), sorted(TRIGGERS))

        for line in rc.splitlines():
            if line and not line.startswith("on "):
                self.assertRegex(line, FIXED_LINE)

        writes = [line for line in rc.splitlines() if line.startswith("    write ")]
        self.assertEqual(len(writes), 56)
        paths = [line[len("    write "):-2] for line in writes]
        expected_paths = [f"{DIR}/{filename(t)}" for t in TRIGGERS]
        self.assertEqual(sorted(paths), sorted(expected_paths))
        self.assertEqual(len(set(paths)), 56)

        for trigger in TRIGGERS:
            with self.subTest(trigger=trigger):
                self.assertEqual(rc.count(boottrace.action(trigger)), 1)

    def test_key_graphics_and_boot_triggers_are_complete(self):
        rc = boottrace.render()
        graphics = (
            "vendor.hwcomposer-2-1", "vendor.gralloc-4-0",
            "vendor.light-default", "surfaceflinger", "bootanim",
        )
        for service in graphics:
            for state in STATES:
                trigger = f"property:init.svc.{service}={state}"
                self.assertIn(f"on {trigger}\n", rc)
                self.assertIn(write_line(trigger) + "\n", rc)
        for trigger, name in (
            ("property:apexd.status=activated", "apexd.status.activated"),
            ("property:apexd.status=ready", "apexd.status.ready"),
            ("property:sys.boot_completed=1", "sys.boot_completed.1"),
            ("property:dev.bootcomplete=1", "dev.bootcomplete.1"),
            ("property:service.bootanim.exit=1", "service.bootanim.exit.1"),
        ):
            self.assertIn(f"on {trigger}\n", rc)
            self.assertIn(f"    write {DIR}/{name} 1\n", rc)
        for event in EVENTS:
            self.assertIn(f"on {event}\n", rc)

    def test_rejects_unknown_properties_and_injection(self):
        bad = [
            "", "post-fs2", "POST-FS", " boot", "boot ",
            "post-fs\n", "property:sys.boot_completed=1\n",
            "property:ro.foo=1",
            "property:init.svc.unknown=running",
            "property:init.svc.apexd=unknown",
            "property:init.svc.apexd=running ",
            "property:apexd.status=bogus",
            "property:sys.boot_completed=0",
            "boot\n",
            "boot\r\n",
            "boot\nwrite /data/local/tmp/x 1",
            "property:init.svc.apexd=running\nwrite /data/x 1",
            "property:init.svc.apexd=running\rmkdir /data/x 0700 root root",
            "on boot",
            None, 1, b"boot", ["boot"],
        ]
        for trigger in bad:
            with self.subTest(trigger=trigger):
                self.assertEqual(boottrace.action(trigger), "")


if __name__ == "__main__":
    unittest.main()
