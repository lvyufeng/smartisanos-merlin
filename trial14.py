"""One-shot alpha14 engineering trial assembler for this Merlin vendor combo.

Pure text output only; this module performs no device or file operations.
The CIL is returned unchanged from trial13, while the rc keeps all existing
triggers, recovery conditions, and completion cancellation and adds the
alpha14 runtime probe changes plus lmkd/sensors-hal property markers.
"""

import sys

import trial13

_REGEX_EXTRA = (
    "|[Ff]ailed to|[Cc]ould not|[Uu]nable to|[Cc]annot |[Dd]ied|"
    "[Ee]xit(ed|ing)|SIGKILL|[Pp]ermission denied|[Ww]atchdog|"
    "Sensor HAL|Sensors HAL|[Ll]owmemorykiller|[Aa]bort|[Ff]atal|"
    "system_server.*(status|signal)"
)
_TAGS_ADD = (
    "lmkd:E lowmemorykiller:E SensorService:E SensorDevice:E "
    "libprocessgroup:E init:E ZygoteInit:E"
)
_MARKERS = (
    "\n"
    "on property:init.svc.lmkd=running\n"
    "    write /cache/merlin-alpha14/lmkd-running 1\n\n"
    "on property:init.svc.lmkd=restarting\n"
    "    write /cache/merlin-alpha14/lmkd-restarting 1\n\n"
    "on property:init.svc.lmkd=stopped\n"
    "    write /cache/merlin-alpha14/lmkd-stopped 1\n\n"
    "on property:init.svc.vendor.sensors-hal-2-0=running\n"
    "    write /cache/merlin-alpha14/sensors-running 1\n\n"
    "on property:init.svc.vendor.sensors-hal-2-0=restarting\n"
    "    write /cache/merlin-alpha14/sensors-restarting 1\n\n"
    "on property:init.svc.vendor.sensors-hal-2-0=stopped\n"
    "    write /cache/merlin-alpha14/sensors-stopped 1\n"
)


def _patch_rc(text):
    """Patch the shared runtime probe and append the new property markers."""
    lines = []
    for line in text.splitlines():
        if line.startswith("service m10_runtime "):
            line = line.replace(" ActivityManager:E", "", 1)
            head, sep, tail = line.partition('" -f ')
            if sep:
                line = head + _REGEX_EXTRA + sep + tail
            tags = _TAGS_ADD
            if "AndroidRuntime:E" not in line:
                tags += " AndroidRuntime:E"
            line = line + " " + tags
        lines.append(line)
    return "\n".join(lines) + "\n" + _MARKERS


def render(kind):
    """Return cil, rc, or fc text; return '' for unknown or non-string kinds."""
    if not isinstance(kind, str):
        return ""
    if kind not in ("cil", "rc", "fc"):
        return ""
    text = trial13.render(kind)
    text = text.replace("merlin-alpha13", "merlin-alpha14")
    text = text.replace("merlin-h13", "merlin-h14")
    if kind == "rc":
        return _patch_rc(text)
    return text


def main():
    """Write the sys.argv[1] selection to stdout without inspecting files."""
    sys.stdout.write(render(sys.argv[1] if len(sys.argv) > 1 else ""))


if __name__ == "__main__":
    main()
