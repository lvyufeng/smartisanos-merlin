"""Hermetic unittest tests for signalprobe.render (synthetic text only)."""
import re
import shlex
import unittest
import signalprobe

SAMPLE = ("Fatal signal 6 (SIGABRT), code -1 (SI_QUEUE) in tid 412 "
          "(main), pid 412 (app_process64)")
ALLOWS = {
    "(allow init merlin_header (process (transition siginh rlimitinh)))",
    "(allow merlin_header logcat_exec (file (read getattr map execute open entrypoint)))",
    "(allow merlin_header logdr_socket (sock_file (write)))",
    "(allow merlin_header logd (unix_stream_socket (connectto)))",
    "(allow merlin_header cache_file (dir (search)))",
    "(allow merlin_header merlin_header_file (file (getattr read write open append)))",
}


class RenderTest(unittest.TestCase):
    def setUp(self):
        self.rc = signalprobe.render("rc")
        self.lines = [line.strip() for line in self.rc.splitlines()]
        self.tokens = shlex.split(next(
            line for line in self.lines if line.startswith("service ")))

    def option(self, flag):
        return [self.tokens[i + 1] for i, tok in enumerate(self.tokens)
                if tok == flag]

    def test_service_and_event_options(self):
        self.assertEqual(self.tokens[1:3], ["m9_header", "/system/bin/logcat"])
        self.assertEqual(self.option("-s"), ["libc:F"])
        self.assertEqual(self.option("-m"), ["4"])
        self.assertEqual(self.option("-f"), ["/cache/merlin-h09/signal"])
        self.assertEqual(len(self.option("-e")), 1)
        pattern = self.option("-e")[0]
        for line in (SAMPLE, SAMPLE.replace("(main)", "(" + "a" * 16 + ")")):
            self.assertIsNotNone(re.fullmatch(pattern, line), line)
        for line in (
            "prefix " + SAMPLE,
            SAMPLE + " suffix",
            SAMPLE.replace("(main)", "(" + "x" * 17 + ")"),
            SAMPLE.replace("(app_process64)", "(" + "x" * 17 + ")"),
            "Fatal signal 6 (SIGABRT), code -1 (SI_QUEUE) in tid 412",
            SAMPLE.replace("pid 412", "pid x"),
            SAMPLE.replace("(main)", "()"),
        ):
            self.assertIsNone(re.fullmatch(pattern, line), line)

    def test_rc_lifecycle_and_fc(self):
        self.assertEqual([l for l in self.lines if l.startswith("timeout_period ")], ["timeout_period 18"])
        self.assertEqual([l.split()[1:] for l in self.lines if l.startswith("group ")], [["logd", "log", "cache"]])
        start = self.lines.index("on property:sys.boot_completed=1")
        self.assertEqual(self.lines[start + 1:], ["stop m9_header"])
        self.assertEqual([l for l in self.lines if l.startswith("chmod ")], ["chmod 0600 /cache/merlin-h09/signal"])
        self.assertEqual(signalprobe.render("fc"),
                         "/cache/merlin-h09/signal -- u:object_r:merlin_header_file:s0\n")

    def test_cil_allowlist_and_no_permissive(self):
        cil = signalprobe.render("cil")
        allows = {l.strip() for l in cil.splitlines() if l.strip().startswith("(allow ")}
        self.assertEqual(allows, ALLOWS)
        self.assertEqual(len(re.findall(r"\(allow\b", cil)), 6)
        self.assertNotIn("permissive", cil.lower())

    def test_invalid_kind_returns_empty(self):
        for kind in ("", "rc ", "RC", "unknown", None, 0, b"rc"):
            with self.subTest(kind=kind):
                self.assertEqual(signalprobe.render(kind), "")


if __name__ == "__main__":
    unittest.main()
