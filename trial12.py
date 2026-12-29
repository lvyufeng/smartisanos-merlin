"""One-shot alpha12 trial rc assembler built on trial11.

Pure text output only; this module performs no device or file operations.
"""

import sys

import trial11

_REGEX = (
    "Fatal signal|"
    "pid: [0-9]+, .*>>> /(vendor|system|apex)/|"
    "signal [0-9]+ [(]SIG|"
    "#[0-9]+ pc [0-9a-f]+ +/(system|vendor|odm|apex)/|"
    "Abort message|"
    "FATAL EXCEPTION IN SYSTEM PROCESS|"
    "Caused by: |"
    "java[.](lang|util|io)[.][A-Za-z]+(Error|Exception)|"
    "Boot failed|"
    "System zygote died|"
    "SystemServer.*(fail|died)|"
    "Failed to start|"
    "Failure starting|"
    "Failed to scan|"
    "privapp-permissions|"
    "RescueParty|"
    "WATCHDOG KILLING|"
    "CANNOT LINK|"
    "cannot locate symbol|"
    "dlopen failed"
)
_SERVICE = (
    "service m10_runtime /system/bin/logcat -v brief -b crash -b main "
    "-b system -m 128 -e \"" + _REGEX + "\" "
    "-f /cache/merlin-h12/signal -s libc:F DEBUG:F "
    "AndroidRuntime:E SystemServer:E SystemServiceManager:E "
    "PackageManager:E Zygote:E zygote64:F zygote:F Watchdog:E "
    "RescueParty:E ActivityManager:E MediaProfiles:E linker:E"
)
_MARKERS = (
    "\n"
    "on property:sys.system_server.start_count=2\n"
    "    write /cache/merlin-alpha12/server-2 1\n\n"
    "on property:sys.system_server.start_count=3\n"
    "    write /cache/merlin-alpha12/server-3 1\n\n"
    "on property:sys.system_server.start_count=4\n"
    "    write /cache/merlin-alpha12/server-4 1\n\n"
    "on property:service.bootanim.exit=1\n"
    "    write /cache/merlin-alpha12/anim-exit 1\n\n"
    "on property:dev.bootcomplete=1\n"
    "    write /cache/merlin-alpha12/dev-complete 1\n"
)


def _patch_runtime(text):
    """Replace only the m10_runtime command and timeout, keeping its limits."""
    lines = []
    in_runtime = False
    for line in text.splitlines():
        if line.startswith("service m10_runtime "):
            lines.append(_SERVICE)
            in_runtime = True
        elif in_runtime and line.startswith("    timeout_period "):
            lines.append("    timeout_period 90")
            in_runtime = False
        else:
            lines.append(line)
    return "\n".join(lines) + "\n"


def render(kind):
    """Return trial rc or fc text; return '' for unknown or non-string kinds."""
    if not isinstance(kind, str):
        return ""
    if kind == "fc":
        return trial11.render("fc").replace("merlin-h11", "merlin-h12")
    if kind != "rc":
        return ""
    text = trial11.render("rc")
    text = text.replace("merlin-alpha11", "merlin-alpha12")
    text = text.replace("merlin-h11", "merlin-h12")
    text = text.replace("at most 24 matched", "at most 128 matched")
    text = text.replace("12-second timeout", "90-second timeout")
    return _patch_runtime(text) + _MARKERS


def main():
    """Write the sys.argv[1] selection to stdout without inspecting files."""
    sys.stdout.write(render(sys.argv[1] if len(sys.argv) > 1 else ""))


if __name__ == "__main__":
    main()
