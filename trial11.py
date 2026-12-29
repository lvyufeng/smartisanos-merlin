"""One-shot engineering trial boot rc assembler for alpha11.

WARNING: the generated rc arms automatic recovery reboots; use only for a
one-time engineering trial and remove it after the test. Pure text output
only; this module performs no device or file operations.
"""

import sys

import nativeprobe
import runtimeprobe

_HEADER = (
    "# WARNING: automatic recovery reboots are armed; one-time engineering\n"
    "# trial only. Remove this rc and its cache markers after the test.\n\n"
)
_DEADLINE = (
    "# Independent boot-not-completed timeout recovery.\n"
    "on property:init.svc.m11_deadline=stopped && "
    "property:init.svc.m8_pending=running && "
    "property:init.svc.m8_ctrl=stopped\n"
    "    write /cache/merlin-alpha11/timeout 1\n"
    "    setprop sys.powerctl reboot,recovery\n\n"
)


def _native_rc():
    chunks = nativeprobe.render().rstrip("\n").split("\n\n")
    out = []
    for chunk in chunks:
        if chunk.startswith("service m8_pending "):
            chunk = chunk.replace("timeout_period 245", "timeout_period 540", 1)
        if chunk.startswith("service m8_ctrl "):
            out.append(chunk)
            out.append(
                chunk.replace(
                    "service m8_ctrl ", "service m11_deadline ", 1
                ).replace("timeout_period 60", "timeout_period 420", 1)
            )
            continue
        if chunk.startswith("on boot\n"):
            chunk = chunk.replace(
                "    start m8_ctrl",
                "    start m8_ctrl\n    start m11_deadline",
                1,
            )
        out.append(chunk)
    return "\n\n".join(out) + "\n"


def render(kind):
    """Return merged rc or fc text; return '' for unknown or non-string kinds."""
    if not isinstance(kind, str):
        return ""
    if kind == "fc":
        return runtimeprobe.render("fc").replace("merlin-h10", "merlin-h11")
    if kind != "rc":
        return ""
    text = _HEADER + _native_rc() + "\n" + runtimeprobe.render("rc")
    text = text.replace("merlin-alpha08", "merlin-alpha11").replace(
        "merlin-h10", "merlin-h11"
    )
    text = text.replace(
        '[Pp]reload.*fail"',
        '[Pp]reload.*fail|CHECK[(]|FATAL EXCEPTION IN SYSTEM PROCESS"',
    ).replace(
        "libprocessgroup:E",
        "libprocessgroup:E MediaProfiles:E SystemServer:E",
    )
    marker = "on property:sys.boot_completed=1"
    return text.replace(marker, _DEADLINE + marker, 1)


def main():
    sys.stdout.write(render(sys.argv[1] if len(sys.argv) > 1 else ""))


if __name__ == "__main__":
    main()
