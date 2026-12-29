"""Offline unit tests for nativeprobe.

The tests use only the Python standard library. They validate the public
lookup helpers, inspect the rendered init .rc text, simulate the ERE patterns
against representative log lines, and check main() output without touching a
device or running any external tool.
"""

import contextlib
import io
import re
import shlex
import unittest
from collections import Counter
from unittest import mock

import nativeprobe


CACHE_DIR = "/cache/merlin-alpha08"
# The five monitor/control services fixed by the requirements.
SERVICES = ("live", "repeat", "ctrl", "pending", "delay")
SERVICE_NAMES = tuple("m8_" + name for name in SERVICES)
# The rc also carries probe groups beyond the five monitor services. Their
# names are discovered from render() rather than hardcoded, so tests do not
# depend on unagreed group names; only their count and required defaults are
# fixed here.
EXPECTED_PROBE_GROUP_COUNT = 24
EXPECTED_SERVICE_COUNT = len(SERVICES) + EXPECTED_PROBE_GROUP_COUNT

EXPECTED = {
    "live": {
        "pattern": ".",
        "limit": 70,
        "count": 1,
    },
    "repeat": {
        "pattern": "Fatal signal [0-9]+",
        "limit": 80,
        "count": 2,
    },
    "ctrl": {
        "pattern": "MERLIN8_NO_MATCH_53617",
        "limit": 60,
        "count": 1,
    },
    "pending": {
        "pattern": "MERLIN8_NO_MATCH_53617",
        "limit": 245,
        "count": 1,
    },
    "delay": {
        "pattern": "MERLIN8_NO_MATCH_53617",
        "limit": 150,
        "count": 1,
    },
}

REQUIRED_FILTERS = (
    "libc:F",
    "DEBUG:F",
    "crash_dump32:E",
    "crash_dump64:E",
    "AndroidRuntime:E",
    "linker:E",
)

BASE_WRITE_MARKERS = ("begin", "armed", "return", "complete", "server")

SHELL_META = set("<>|;&`$\\\n\r")

ARM_PROPS = frozenset(
    {
        ("init.svc.m8_repeat", "stopped"),
        ("init.svc.m8_ctrl", "running"),
        ("init.svc.m8_pending", "running"),
    }
)
RECOVERY_PROPS = frozenset(
    {
        ("init.svc.m8_delay", "stopped"),
        ("init.svc.m8_ctrl", "stopped"),
        ("init.svc.m8_pending", "running"),
    }
)
COMPLETED_PROPS = frozenset({("sys.boot_completed", "1")})
SERVER_PROPS = frozenset({("sys.system_server.start_count", "1")})

FATAL_APP32 = (
    "05-01 10:00:00.000  1000  1001 F libc    : "
    "Fatal signal 11 (SIGSEGV), code 1 (SEGV_MAPERR), fault addr 0x0 "
    "in tid 1001, pid 1000 (app_process32)"
)
FATAL_APP64 = (
    "05-01 10:00:00.000  1000  1002 F libc    : "
    "Fatal signal 6 (SIGABRT), code -1 (SI_QUEUE), fault addr -------- "
    "in tid 1002, pid 1000 (app_process64)"
)
DEBUG_PID_APP32 = (
    "05-01 10:00:00.000  1000  1001 F DEBUG   : "
    "pid: 1000, tid: 1001, name: app_process32  "
    ">>> /system/bin/app_process32 <<<"
)
DEBUG_PID_APP64 = (
    "05-01 10:00:00.000  1000  1002 F DEBUG   : "
    "pid: 1000, tid: 1002, name: app_process64  "
    ">>> /system/bin/app_process64 <<<"
)
UNRELATED_LINE = (
    "05-01 10:00:00.000  1000  1001 I SystemServer: "
    "unrelated startup message"
)

CRASH_SAMPLE_LINES = (
    FATAL_APP32,
    FATAL_APP64,
    DEBUG_PID_APP32,
    DEBUG_PID_APP64,
    UNRELATED_LINE,
)


class _Block:
    def __init__(self, kind, header, line):
        self.kind = kind
        self.header = header
        self.body = []
        self.line = line


def _tokenize(line, lineno):
    try:
        tokens = shlex.split(line, comments=False, posix=True)
    except ValueError as exc:
        raise AssertionError(
            "line {}: invalid quoting in {!r}: {}".format(lineno, line, exc)
        )
    if not tokens:
        raise AssertionError("line {}: empty token list".format(lineno))
    return tokens


def parse_rc(rc):
    """Parse the generated rc into service and on blocks without enforcing order."""
    if not isinstance(rc, str):
        raise AssertionError(
            "render() must return str, got {}".format(type(rc).__name__)
        )
    if not rc.strip():
        raise AssertionError("render() returned empty text")
    blocks = []
    current = None
    for lineno, raw in enumerate(rc.splitlines(), 1):
        if "\x00" in raw:
            raise AssertionError("line {}: NUL byte in rc".format(lineno))
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.endswith("\\"):
            raise AssertionError(
                "line {}: line continuation is not allowed".format(lineno)
            )
        tokens = _tokenize(stripped, lineno)
        if tokens[0] == "service":
            current = _Block("service", tokens[1:], lineno)
            blocks.append(current)
        elif tokens[0] == "on":
            current = _Block("on", tokens[1:], lineno)
            blocks.append(current)
        else:
            if current is None:
                raise AssertionError(
                    "line {}: top-level text outside a service/on block: {!r}".format(
                        lineno, stripped
                    )
                )
            current.body.append((tokens, lineno))
    return blocks


def split_trigger_conditions(tokens):
    """Return (event_triggers, property_conditions) for an on header."""
    if not tokens:
        raise AssertionError("empty on trigger")
    conditions = []
    need_condition = True
    for token in tokens:
        if need_condition:
            if token in ("&&", "||"):
                raise AssertionError(
                    "misplaced trigger operator {!r} in {!r}".format(token, tokens)
                )
            conditions.append(token)
            need_condition = False
        else:
            if token != "&&":
                raise AssertionError(
                    "trigger conditions must be joined by '&&': {!r}".format(tokens)
                )
            need_condition = True
    if need_condition:
        raise AssertionError("trailing '&&' in trigger: {!r}".format(tokens))

    events = []
    properties = []
    for condition in conditions:
        if condition.startswith("property:"):
            body = condition[len("property:"):]
            name, sep, value = body.partition("=")
            if not sep or not name or not value:
                raise AssertionError(
                    "malformed property trigger {!r}".format(condition)
                )
            properties.append((name, value))
        else:
            events.append(condition)
    if len(properties) != len(set(properties)):
        raise AssertionError("duplicate property trigger in {!r}".format(tokens))
    if len(events) != len(set(events)):
        raise AssertionError("duplicate event trigger in {!r}".format(tokens))
    return tuple(events), frozenset(properties)


def _on_blocks_with(blocks, events, properties):
    matches = []
    for block in blocks:
        if block.kind != "on":
            continue
        found_events, found_properties = split_trigger_conditions(block.header)
        if found_events == tuple(events) and found_properties == properties:
            matches.append(block)
    return matches


def _actions(block):
    return [tokens for tokens, _ in block.body]


def _write(marker):
    return ["write", CACHE_DIR + "/" + marker, "1"]


def _stopped_props(short):
    return frozenset({("init.svc.m8_" + short, "stopped")})


class TestInterface(unittest.TestCase):
    """pattern/limit/count contract, including invalid inputs."""

    def test_known_pattern_values(self):
        for name, expected in EXPECTED.items():
            with self.subTest(name=name):
                value = nativeprobe.pattern(name)
                self.assertIs(type(value), str)
                self.assertEqual(value, expected["pattern"])

    def test_known_limit_values(self):
        for name, expected in EXPECTED.items():
            with self.subTest(name=name):
                value = nativeprobe.limit(name)
                self.assertIs(type(value), int)
                self.assertEqual(value, expected["limit"])

    def test_known_count_values(self):
        for name, expected in EXPECTED.items():
            with self.subTest(name=name):
                value = nativeprobe.count(name)
                self.assertIs(type(value), int)
                self.assertEqual(value, expected["count"])

    def test_unknown_and_non_string_inputs_return_invalid_defaults(self):
        invalid_names = (
            "",
            "unknown",
            "not-a-service",
            "m8_unknown",
            None,
            0,
            1.5,
            True,
            b"live",
            ["live"],
            {"name": "live"},
        )
        for bad in invalid_names:
            with self.subTest(value=repr(bad)):
                pattern = nativeprobe.pattern(bad)
                self.assertIs(type(pattern), str)
                self.assertEqual(pattern, "")

                limit = nativeprobe.limit(bad)
                self.assertIs(type(limit), int)
                self.assertEqual(limit, 0)

                count = nativeprobe.count(bad)
                self.assertIs(type(count), int)
                self.assertEqual(count, 0)


class TestPatternSemantics(unittest.TestCase):
    """Simulate logcat -e matching with Python's regex engine."""

    def test_repeat_matches_fatal_signal_app_process32_and_64(self):
        repeat = nativeprobe.pattern("repeat")
        self.assertIsNotNone(re.search(repeat, FATAL_APP32))
        self.assertIsNotNone(re.search(repeat, FATAL_APP64))
        for signal in (4, 6, 7, 11):
            with self.subTest(signal=signal):
                line = (
                    "05-01 10:00:00.000  1000  1001 F libc    : "
                    "Fatal signal {} (SIG), code 1".format(signal)
                )
                self.assertIsNotNone(re.search(repeat, line))

    def test_repeat_ignores_debug_pid_unrelated_and_non_signal_lines(self):
        repeat = nativeprobe.pattern("repeat")
        negative_lines = (
            DEBUG_PID_APP32,
            DEBUG_PID_APP64,
            UNRELATED_LINE,
            "05-01 10:00:00.000  1000  1001 F libc    : "
            "Fatal signal (SIGSEGV), code 1",
            "05-01 10:00:00.000  1000  1001 F libc    : "
            "Fatal signal SIGSEGV",
            "05-01 10:00:00.000  1000  1001 F libc    : "
            "fatal signal 11 (SIGSEGV), code 1",
            "05-01 10:00:00.000  1000  1001 F libc    : "
            "signal 11 (SIGSEGV), code 1",
        )
        for line in negative_lines:
            with self.subTest(line=line):
                self.assertIsNone(re.search(repeat, line))

    def test_live_matches_fatal_debug_pid_and_unrelated_lines(self):
        live = nativeprobe.pattern("live")
        for line in CRASH_SAMPLE_LINES:
            with self.subTest(line=line):
                self.assertIsNotNone(re.search(live, line))

    def test_control_marker_patterns_match_no_crash_log_samples(self):
        for name in ("ctrl", "pending", "delay"):
            pattern = nativeprobe.pattern(name)
            for line in CRASH_SAMPLE_LINES:
                with self.subTest(name=name, line=line):
                    self.assertIsNone(re.search(pattern, line))


class TestRenderedRc(unittest.TestCase):
    """Validate the static init .rc generated by render()."""

    @classmethod
    def setUpClass(cls):
        cls.rc = nativeprobe.render()
        cls.blocks = parse_rc(cls.rc)
        cls.services = [block for block in cls.blocks if block.kind == "service"]
        cls.on_blocks = [block for block in cls.blocks if block.kind == "on"]
        cls.service_names = tuple(
            block.header[0] for block in cls.services if block.header
        )
        cls.service_shorts = tuple(
            name[3:] for name in cls.service_names if name.startswith("m8_")
        )
        cls.probe_shorts = tuple(
            short for short in cls.service_shorts if short not in SERVICES
        )

    def find_on(self, events, properties):
        matches = _on_blocks_with(self.blocks, events, properties)
        self.assertEqual(
            len(matches),
            1,
            "expected one on block for events={!r}, properties={!r}; found {}".format(
                events, sorted(properties), len(matches)
            ),
        )
        return matches[0]

    def _assert_logcat_args(self, args, short, expected):
        buffers = []
        counts = []
        patterns = []
        filters = []
        silent_flags = 0
        index = 0
        while index < len(args):
            arg = args[index]
            if arg == "-b":
                self.assertLess(index + 1, len(args), "missing argument to -b")
                buffers.append(args[index + 1])
                index += 2
            elif arg == "-m":
                self.assertLess(index + 1, len(args), "missing argument to -m")
                counts.append(args[index + 1])
                index += 2
            elif arg == "-e":
                self.assertLess(index + 1, len(args), "missing argument to -e")
                patterns.append(args[index + 1])
                index += 2
            elif arg == "-s":
                silent_flags += 1
                index += 1
            elif arg.startswith("-"):
                self.fail(
                    "unexpected logcat option {!r} for m8_{}".format(arg, short)
                )
            else:
                filters.append(arg)
                index += 1

        self.assertEqual(sorted(buffers), ["crash", "main", "system"])
        self.assertEqual(len(counts), 1, "expected exactly one -m option")
        self.assertRegex(counts[0], r"\A[0-9]+\Z")
        self.assertEqual(int(counts[0]), expected["count"])
        self.assertEqual(len(patterns), 1, "expected exactly one -e option")
        self.assertEqual(patterns[0], expected["pattern"])
        self.assertEqual(silent_flags, 1, "expected exactly one -s flag")
        self.assertEqual(sorted(filters), sorted(REQUIRED_FILTERS))

    def _assert_service_options(self, block, short, expected_limit):
        classes = []
        users = []
        groups = []
        timeouts = []
        flags = {"disabled": 0, "oneshot": 0}

        for tokens, lineno in block.body:
            for token in tokens:
                self.assertFalse(
                    SHELL_META.intersection(token),
                    "line {}: shell metacharacter in service option {!r}".format(
                        lineno, tokens
                    ),
                )
            verb = tokens[0]
            if verb == "class":
                self.assertEqual(
                    len(tokens), 2, "line {}: class expects one value".format(lineno)
                )
                classes.append(tokens[1])
            elif verb == "user":
                self.assertEqual(
                    len(tokens), 2, "line {}: user expects one value".format(lineno)
                )
                users.append(tokens[1])
            elif verb == "group":
                self.assertGreaterEqual(
                    len(tokens),
                    2,
                    "line {}: group expects at least one name".format(lineno),
                )
                groups.extend(tokens[1:])
            elif verb == "disabled":
                self.assertEqual(
                    len(tokens), 1, "line {}: disabled takes no arguments".format(lineno)
                )
                flags["disabled"] += 1
            elif verb == "oneshot":
                self.assertEqual(
                    len(tokens), 1, "line {}: oneshot takes no arguments".format(lineno)
                )
                flags["oneshot"] += 1
            elif verb == "timeout_period":
                self.assertEqual(
                    len(tokens),
                    2,
                    "line {}: timeout_period expects one value".format(lineno),
                )
                self.assertRegex(tokens[1], r"\A[0-9]+\Z")
                timeouts.append(int(tokens[1]))
            else:
                self.fail(
                    "line {}: unexpected service option {!r} for m8_{}".format(
                        lineno, verb, short
                    )
                )

        self.assertEqual(classes, ["late_start"])
        self.assertEqual(users, ["logd"])
        self.assertIn("log", groups)
        self.assertEqual(flags["disabled"], 1)
        self.assertEqual(flags["oneshot"], 1)
        self.assertEqual(timeouts, [expected_limit])

    def test_render_returns_nonempty_text(self):
        self.assertIs(type(self.rc), str)
        self.assertTrue(self.rc.strip())

    def _assert_probe_defaults(self, short):
        pattern = nativeprobe.pattern(short)
        self.assertIs(type(pattern), str)
        self.assertNotEqual(pattern, "")
        self.assertEqual(pattern, nativeprobe.pattern(short))
        limit = nativeprobe.limit(short)
        self.assertIs(type(limit), int)
        self.assertEqual(limit, 70)
        count = nativeprobe.count(short)
        self.assertIs(type(count), int)
        self.assertEqual(count, 1)
        return {"pattern": pattern, "limit": limit, "count": count}

    def test_services_match_exact_command_and_options(self):
        self.assertEqual(len(self.services), EXPECTED_SERVICE_COUNT)
        seen = {}
        for block in self.services:
            self.assertGreaterEqual(
                len(block.header),
                2,
                "line {}: incomplete service header".format(block.line),
            )
            name = block.header[0]
            self.assertTrue(
                name.startswith("m8_") and len(name) > 3,
                "line {}: unexpected service name {!r}".format(block.line, name),
            )
            self.assertNotIn(name, seen)
            seen[name] = block
        self.assertEqual(len(seen), EXPECTED_SERVICE_COUNT)
        for name in SERVICE_NAMES:
            self.assertIn(name, seen)

        for short in sorted(self.service_shorts):
            with self.subTest(service=short):
                block = seen["m8_" + short]
                self.assertEqual(block.header[1], "/system/bin/logcat")
                if short in EXPECTED:
                    spec = EXPECTED[short]
                    self.assertEqual(nativeprobe.pattern(short), spec["pattern"])
                    self.assertEqual(nativeprobe.limit(short), spec["limit"])
                    self.assertEqual(nativeprobe.count(short), spec["count"])
                else:
                    spec = self._assert_probe_defaults(short)
                self._assert_logcat_args(block.header[2:], short, spec)
                self._assert_service_options(block, short, spec["limit"])

    def test_other_probe_groups_default_to_70_seconds_and_one_line(self):
        self.assertEqual(len(self.probe_shorts), EXPECTED_PROBE_GROUP_COUNT)
        self.assertEqual(
            len(set(self.probe_shorts)), EXPECTED_PROBE_GROUP_COUNT
        )
        for short in sorted(self.probe_shorts):
            with self.subTest(service=short):
                self._assert_probe_defaults(short)

    def test_services_and_actions_are_allowlisted_without_side_channels(self):
        self.assertEqual(len(self.services), EXPECTED_SERVICE_COUNT)
        self.assertEqual(len(set(self.service_shorts)), EXPECTED_SERVICE_COUNT)
        self.assertEqual(len(self.service_shorts), len(self.services))
        self.assertEqual(len(self.on_blocks), len(self.service_shorts) + 5)

        expected_triggers = Counter()
        expected_triggers[(("boot",), frozenset())] += 1
        for short in self.service_shorts:
            expected_triggers[((), _stopped_props(short))] += 1
        for props in (ARM_PROPS, RECOVERY_PROPS, COMPLETED_PROPS, SERVER_PROPS):
            expected_triggers[((), props)] += 1

        actual_triggers = Counter(
            split_trigger_conditions(block.header) for block in self.on_blocks
        )
        self.assertEqual(actual_triggers, expected_triggers)

        expected_name_set = frozenset(
            "m8_" + short for short in self.service_shorts
        )
        expected_markers = frozenset(
            BASE_WRITE_MARKERS
            + tuple("end-" + short for short in self.service_shorts)
        )
        expected_starts = Counter(expected_name_set)
        expected_stops = Counter({"m8_pending": 1})

        mkdir_lines = []
        write_markers = []
        start_targets = []
        stop_targets = []
        setprop_count = 0

        for block in self.on_blocks:
            for tokens, lineno in block.body:
                for token in tokens:
                    self.assertFalse(
                        SHELL_META.intersection(token),
                        "line {}: shell metacharacter in action {!r}".format(
                            lineno, tokens
                        ),
                    )
                verb = tokens[0]
                if verb == "mkdir":
                    self.assertEqual(
                        tokens,
                        ["mkdir", CACHE_DIR, "0700", "root", "root"],
                        "line {}".format(lineno),
                    )
                    mkdir_lines.append(lineno)
                elif verb == "write":
                    self.assertEqual(
                        len(tokens),
                        3,
                        "line {}: malformed write {!r}".format(lineno, tokens),
                    )
                    path, value = tokens[1], tokens[2]
                    self.assertEqual(
                        value, "1", "line {}: marker value must be 1".format(lineno)
                    )
                    prefix = CACHE_DIR + "/"
                    self.assertTrue(
                        path.startswith(prefix),
                        "line {}: write outside fixed cache dir: {!r}".format(
                            lineno, path
                        ),
                    )
                    marker = path[len(prefix):]
                    self.assertIn(
                        marker,
                        expected_markers,
                        "line {}: unexpected marker {!r}".format(lineno, marker),
                    )
                    write_markers.append(marker)
                elif verb == "start":
                    self.assertEqual(
                        len(tokens),
                        2,
                        "line {}: malformed start {!r}".format(lineno, tokens),
                    )
                    self.assertIn(tokens[1], expected_name_set)
                    start_targets.append(tokens[1])
                elif verb == "stop":
                    self.assertEqual(
                        len(tokens),
                        2,
                        "line {}: malformed stop {!r}".format(lineno, tokens),
                    )
                    self.assertIn(tokens[1], expected_name_set)
                    stop_targets.append(tokens[1])
                elif verb == "setprop":
                    self.assertEqual(
                        tokens,
                        ["setprop", "sys.powerctl", "reboot,recovery"],
                        "line {}".format(lineno),
                    )
                    setprop_count += 1
                else:
                    self.fail(
                        "line {}: unexpected action {!r}".format(lineno, tokens)
                    )

        self.assertEqual(len(mkdir_lines), 1)
        self.assertEqual(Counter(write_markers), Counter(expected_markers))
        self.assertEqual(Counter(start_targets), expected_starts)
        self.assertEqual(Counter(stop_targets), expected_stops)
        self.assertEqual(setprop_count, 1)

    def test_boot_mkdir_marker_and_start_order(self):
        block = self.find_on(("boot",), frozenset())
        actions = _actions(block)
        self.assertGreaterEqual(len(actions), 2)
        self.assertEqual(
            actions[0], ["mkdir", CACHE_DIR, "0700", "root", "root"]
        )
        self.assertEqual(actions[1], _write("begin"))

        starts = actions[2:]
        self.assertEqual(len(starts), len(self.service_shorts) - 1)
        for action in starts:
            self.assertEqual(len(action), 2)
            self.assertEqual(action[0], "start")
        names = [action[1] for action in starts]
        expected_names = {
            "m8_" + short
            for short in self.service_shorts
            if short != "delay"
        }
        self.assertEqual(set(names), expected_names)
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(names[:2], ["m8_pending", "m8_ctrl"])
        self.assertNotIn("m8_delay", names)

    def test_stopped_handlers_write_end_markers(self):
        for short in sorted(self.service_shorts):
            with self.subTest(service=short):
                block = self.find_on((), _stopped_props(short))
                self.assertEqual(_actions(block), [_write("end-" + short)])

    def test_arm_gate_and_delay_start(self):
        block = self.find_on((), ARM_PROPS)
        self.assertEqual(
            _actions(block),
            [_write("armed"), ["start", "m8_delay"]],
        )

    def test_recovery_gate_and_unique_reboot_path(self):
        block = self.find_on((), RECOVERY_PROPS)
        self.assertEqual(
            _actions(block),
            [
                _write("return"),
                ["setprop", "sys.powerctl", "reboot,recovery"],
            ],
        )

        all_setprops = []
        all_returns = []
        for on_block in self.on_blocks:
            for action in _actions(on_block):
                if action and action[0] == "setprop":
                    all_setprops.append(action)
                if action == _write("return"):
                    all_returns.append(action)
        self.assertEqual(
            all_setprops,
            [["setprop", "sys.powerctl", "reboot,recovery"]],
        )
        self.assertEqual(all_returns, [_write("return")])

    def test_boot_completed_stops_pending_then_writes_complete(self):
        block = self.find_on((), COMPLETED_PROPS)
        self.assertEqual(
            _actions(block),
            [["stop", "m8_pending"], _write("complete")],
        )

    def test_system_server_start_writes_server(self):
        block = self.find_on((), SERVER_PROPS)
        self.assertEqual(_actions(block), [_write("server")])


class TestMain(unittest.TestCase):
    """main() must print render() and nothing else."""

    def test_main_prints_only_render_result(self):
        sentinel = "RC-OUTPUT-SENTINEL-e3a7"
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch.object(nativeprobe, "render", return_value=sentinel) as render_mock:
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                nativeprobe.main()
        self.assertTrue(render_mock.called)
        self.assertIn(stdout.getvalue(), (sentinel, sentinel + "\n"))
        self.assertEqual(stderr.getvalue(), "")

    def test_main_unpatched_matches_render(self):
        rendered = nativeprobe.render()
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            nativeprobe.main()
        self.assertIn(stdout.getvalue(), (rendered, rendered + "\n"))
        self.assertEqual(stderr.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
