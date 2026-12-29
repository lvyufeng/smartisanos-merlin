"""Contract tests for the static Android 11 diagnostic RC generator.

These tests inspect generated text only; they never execute its contents.
"""

import builtins
import io
import os
import subprocess
import unittest
from unittest import mock

import crashtrace

MAPPING = {
    "ctrl": "MERLIN7_NO_MATCH_92841",
    "live": ".",
    "fatal": "Fatal signal|FATAL EXCEPTION|Abort message|Fatal error",
    "zyg": "[Zz]ygote(32|64)? <<<|Fatal signal.*zygote|[Zz]ygote.*(aborted|fatal)|preload.*failed",
    "server": "FATAL EXCEPTION IN SYSTEM PROCESS|system_server <<<|Failure starting|Failed to start service|Fatal signal.*system_server",
    "sf": "surfaceflinger <<<|Fatal signal.*surfaceflinger|SurfaceFlinger.*(abort|fatal)|failed to initialize.*(GL|EGL)",
    "net": "netd <<<|Fatal signal.*netd|CANNOT LINK EXECUTABLE.*netd",
    "anim": "bootanimation <<<|Fatal signal.*bootanimation|CANNOT LINK EXECUTABLE.*bootanimation",
    "link": "CANNOT LINK EXECUTABLE|dlopen failed|UnsatisfiedLinkError|cannot locate symbol|library .* not found",
    "art": "Failed to create.*runtime|Could not create.*VM|JNI DETECTED ERROR|Could not reserve|Failed to open.*(oat|dex|boot[.]art)|Failed to load boot image",
    "java": "NoClassDefFoundError|ClassNotFoundException|NoSuchMethodError|NoSuchFieldError|VerifyError|ExceptionInInitializerError",
    "perm": "SecurityException|Permission Denial|avc: denied",
    "disp": "[Ee][Gg][Ll].*(failed|error|BAD)|[Ff]ailed.*(gralloc|EGL|display|composer)|[Hh]ardware [Cc]omposer.*(died|unavailable)",
    "pm": "Failed to scan|Failed to parse.*[.]apk|No signature|privapp-permissions|Permission.*not in privapp|[Pp]ackage [Mm]anager.*failed",
    "res": "Resources.NotFoundException|InflateException|Failed to add asset path|Failed to load resource",
    "qcom": "(failed|Unable|not found|NoClassDefFoundError|missing|Could not find).*(qti|qcom|qualcomm|QPerformance)|[Qq]com.*(missing|not found)",
    "native": "Fatal signal|Abort message|backtrace:|assertion .* failed",
}
BASE = "/cache/merlin-alpha07"
SERVICE_OPTIONS = [
    "    class late_start",
    "    user logd",
    "    group log",
    "    disabled",
    "    oneshot",
    "    timeout_period 80",
]


def _parse(rc):
    """Return (header, body-lines) pairs, ignoring blank lines and comments."""
    blocks = []
    for line in rc.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[0] in " \t":
            if not blocks:
                raise AssertionError(f"orphan indented line: {line!r}")
            blocks[-1][1].append(line)
        else:
            blocks.append((line, []))
    return blocks


class CrashtraceTests(unittest.TestCase):
    def setUp(self):
        self.rc = crashtrace.render()
        self.blocks = _parse(self.rc)

    def _body(self, header):
        bodies = [body for head, body in self.blocks if head == header]
        self.assertEqual(len(bodies), 1, f"expected one {header!r} block")
        return bodies[0]

    def _actions(self):
        return [
            line.strip()
            for head, body in self.blocks
            if head.startswith("on ")
            for line in body
        ]

    def test_pattern_lookup_known_and_empty_for_unknown_or_non_string(self):
        for kind, expr in MAPPING.items():
            self.assertEqual(crashtrace.pattern(kind), expr)
        for bad in (
            "bogus", "", "CTRL", "ctrl ", None, 0, 7, b"ctrl", ["ctrl"], object(),
        ):
            self.assertEqual(crashtrace.pattern(bad), "")

    def test_exact_services_in_table_order(self):
        self.assertIsInstance(self.rc, str)
        services = [(h, b) for h, b in self.blocks if h.startswith("service ")]
        self.assertEqual(
            [h.split()[1] for h, _ in services],
            [f"m7_{kind}" for kind in MAPPING],
        )
        for (header, body), (kind, expr) in zip(services, MAPPING.items()):
            self.assertEqual(
                header,
                f"service m7_{kind} /system/bin/logcat "
                "-b crash -b system -b main -m 1 "
                f'-e "{expr}" -s AndroidRuntime:E DEBUG:F libc:F '
                "Zygote:I SystemServer:I SurfaceFlinger:I linker:E art:E "
                "PackageManager:E BootAnimation:E netd:E hwservicemanager:E",
            )
            self.assertEqual(body, SERVICE_OPTIONS)

    def test_structure_and_trigger_set(self):
        headers = [head for head, _ in self.blocks]
        self.assertTrue(headers)
        self.assertTrue(all(h.startswith(("service ", "on ")) for h in headers))
        service_positions = [i for i, h in enumerate(headers) if h.startswith("service ")]
        on_positions = [i for i, h in enumerate(headers) if h.startswith("on ")]
        self.assertLess(max(service_positions), min(on_positions))

        on_headers = [h for h in headers if h.startswith("on ")]
        self.assertEqual(on_headers[0], "on boot")
        expected = (
            {"on boot"}
            | {f"on property:init.svc.m7_{kind}=stopped" for kind in MAPPING}
            | {f"on property:sys.system_server.start_count={n}" for n in range(1, 5)}
            | {"on property:sys.boot_completed=1"}
        )
        self.assertCountEqual(on_headers, expected)

    def test_boot_actions_in_exact_order(self):
        self.assertEqual(
            self._body("on boot"),
            [
                f"    mkdir {BASE} 0700 root root",
                f"    write {BASE}/begin 1",
                *(f"    start m7_{kind}" for kind in MAPPING),
            ],
        )

    def test_each_stopped_property_writes_its_end_marker(self):
        for kind in MAPPING:
            self.assertEqual(
                self._body(f"on property:init.svc.m7_{kind}=stopped"),
                [f"    write {BASE}/end-{kind} 1"],
            )

    def test_server_and_boot_completion_markers(self):
        for n in range(1, 5):
            self.assertEqual(
                self._body(f"on property:sys.system_server.start_count={n}"),
                [f"    write {BASE}/server-{n} 1"],
            )
        self.assertEqual(
            self._body("on property:sys.boot_completed=1"),
            [f"    write {BASE}/complete 1"],
        )

    def test_writes_are_fixed_allowlisted_one_markers_without_running(self):
        actions = self._actions()
        writes = [action for action in actions if action.startswith("write ")]
        expected = [
            f"write {BASE}/begin 1",
            *(f"write {BASE}/end-{kind} 1" for kind in MAPPING),
            *(f"write {BASE}/server-{n} 1" for n in range(1, 5)),
            f"write {BASE}/complete 1",
        ]
        self.assertCountEqual(writes, expected)
        self.assertEqual(len(writes), len(expected))
        self.assertTrue(all(w.endswith(" 1") for w in writes))
        self.assertTrue(
            {action.split()[0] for action in actions} <= {"mkdir", "write", "start"}
        )
        self.assertNotIn("running", "\n".join(actions).lower())

    def test_no_shell_log_output_or_extra_permissions(self):
        text = "\n".join(
            line for line in self.rc.splitlines() if not line.lstrip().startswith("#")
        )
        lower = text.lower()
        for token in (
            "/system/bin/sh", "shell", "sh -c", "exec ", "stdio_to_kmsg",
            "console", "capabilities", "seclabel", "writepid", "socket",
            "reboot", "restart", "setenforce", "setprop", "getprop", "settings",
            "/dev/kmsg", "/proc/", "/sys/", "logcat -f",
        ):
            self.assertNotIn(token, lower)
        for token in (">", "&&", "||", ";", "$(", "`", "${"):
            self.assertNotIn(token, text)

    def test_docstrings_or_comments_state_limits_and_reference_groups(self):
        notes = [crashtrace.__doc__ or "", crashtrace.render.__doc__ or ""]
        notes += [
            line for line in self.rc.splitlines() if line.lstrip().startswith("#")
        ]
        text = " ".join("\n".join(notes).lower().split())
        self.assertRegex(text, r"timeout|超时")
        self.assertRegex(
            text,
            r"(?:start(?:up)?|launch(?:ing)?)\s*fail\w*|fail\w*\s+to\s+start|启动失败",
        )
        self.assertRegex(
            text,
            r"(?:timeout|超时).{0,160}(?:exit|terminat|end|stop|退出|结束)"
            r"|(?:exit|terminat|end|stop|退出|结束).{0,160}(?:timeout|超时)",
        )
        self.assertRegex(text, r"marker|标记")
        self.assertRegex(
            text,
            r"(?:marker|标记).{0,160}(?:stop(?:ped)?|stop time|exit|停止|退出)",
        )
        self.assertRegex(
            text,
            r"(?:not|cannot|can't|does not|do not|不能|无法).{0,160}"
            r"(?:hit|match|assert|prove|proof|guarantee|establish|confirm|"
            r"evidence|命中|断言)",
        )
        self.assertRegex(text, r"\bctrl\b")
        self.assertRegex(text, r"\blive\b")
        self.assertRegex(text, r"reference|control|baseline|参照")

    def test_render_is_deterministic_and_side_effect_free(self):
        no_side_effect = AssertionError("render touched files or ran a command")
        with mock.patch.object(
            builtins, "open", side_effect=no_side_effect
        ), mock.patch.object(
            io, "open", side_effect=no_side_effect
        ), mock.patch.object(
            os, "open", side_effect=no_side_effect
        ), mock.patch.object(
            os, "system", side_effect=no_side_effect
        ), mock.patch.object(
            os, "popen", side_effect=no_side_effect
        ), mock.patch.object(
            subprocess, "run", side_effect=no_side_effect
        ), mock.patch.object(
            subprocess, "Popen", side_effect=no_side_effect
        ):
            first = crashtrace.render()
            second = crashtrace.render()
        self.assertEqual(first, self.rc)
        self.assertEqual(second, self.rc)


if __name__ == "__main__":
    unittest.main()
