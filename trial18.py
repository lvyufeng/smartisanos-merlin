"""Alpha18 offline LCD adaptation for China Redmi 10X 4G SmartisanOS 8.5.3.

The LCD lacks the R2 under-screen ambient-light region, so this optional region
must stay off. Patch only the bootFinished calls in libsurfaceflinger.so that
mis-dispatch on the China sensor interface. This English explanation preserves
the String16 constructor/destructor, the 0x120590 time conversion, and normal
completion logic after 0x120654; the uninitialized optional under-screen region
remains disabled. Pure functions only: no file writes, command execution, or
vendor files.
"""

import hashlib
import sys

import trial17

_SIZE = 2332688
_SHA256 = "3374c97fb40592f0c3f4b542c19fddeaad7f670aec55c532842671fe912d85f3"
_WORDS = ((0x1204E8, 0x910083E8, 0x1400002A),
          (0x120598, 0xF9400008, 0x1400002F))
_PLAN = "system/lib64/libsurfaceflinger.so\n"


def _elf_ok(data):
    """Return whether data has a 64-bit little-endian AArch64 ELF header."""
    return (data[:4] == b"\x7fELF" and data[4] == 2 and data[5] == 1
            and data[0x12:0x14] == b"\xb7\x00")


def adapt(data):
    """Validate and patch the two words, returning new bytes."""
    if type(data) is not bytes or len(data) != _SIZE:
        raise ValueError("expected exact-size bytes")
    if hashlib.sha256(data).hexdigest() != _SHA256:
        raise ValueError("unexpected SHA256")
    if not _elf_ok(data):
        raise ValueError("not a 64-bit little-endian AArch64 ELF")
    for offset, old, _new in _WORDS:
        if int.from_bytes(data[offset:offset + 4], "little") != old:
            raise ValueError("unexpected instruction word")
    out = bytearray(data)
    for offset, _old, new in _WORDS:
        out[offset:offset + 4] = new.to_bytes(4, "little")
    return bytes(out)


def accepts(data):
    """Return True if adapt accepts data, else False for ValueError."""
    try:
        adapt(data)
    except ValueError:
        return False
    return True


def render(kind):
    """Return alpha18 rc, fc, or cil text, plan path, or ''."""
    if not isinstance(kind, str):
        return ""
    if kind == "plan":
        return _PLAN
    if kind not in ("rc", "fc", "cil"):
        return ""
    text = trial17.render(kind)
    return text.replace("merlin-alpha17", "merlin-alpha18").replace(
        "merlin-h17", "merlin-h18"
    )


_EVENTS = (
    ("ui", "com.android.systemui"),
    ("home", "com.smartisanos.launcher"),
)
_EVENT_SPECS = (
    ("anr", "am_anr", 3),
    ("crash", "am_crash", 3),
    ("start", "am_proc_start", 4),
    ("died", "am_proc_died", 3),
)


def _event_regex(process, field):
    """Match process exactly at the given comma-separated event field."""
    name = process.replace(".", "[.]")
    return "^" + "[^,]*," * (field - 1) + name + ","


def events(kind):
    """Return Android init rc to append for 'rc', otherwise ''."""
    if not isinstance(kind, str) or kind != "rc":
        return ""
    lines = []
    for short, process in _EVENTS:
        for label, tag, field in _EVENT_SPECS:
            name = "m19_%s_%s" % (short, label)
            regex = _event_regex(process, field)
            lines.append(
                'service %s /system/bin/logcat -b events -m 1 -e "%s" '
                "-s %s:I" % (name, regex, tag)
            )
            lines.append("    class late_start")
            lines.append("    user logd")
            lines.append("    group log")
            lines.append("    disabled")
            lines.append("    oneshot")
            lines.append("    timeout_period 150")
    lines.append("")
    lines.append("on boot")
    for short, _process in _EVENTS:
        for label, _tag, _field in _EVENT_SPECS:
            lines.append("    start m19_%s_%s" % (short, label))
    for short, _process in _EVENTS:
        for label, _tag, _field in _EVENT_SPECS:
            name = "m19_%s_%s" % (short, label)
            lines.append("")
            lines.append(
                "# timeout_period also writes this marker; "
                "compare timestamps when reading it."
            )
            lines.append("on property:init.svc.%s=stopped" % name)
            lines.append("    write /cache/merlin-alpha19/end-%s 1" % name)
    return "\n".join(lines) + "\n"


def event_count(kind):
    """Return the number of services defined by events(kind)."""
    return sum(1 for line in events(kind).splitlines()
               if line.startswith("service "))


_REASON_SERVICES = (
    ("service", "executing service"),
    ("core", "executing service com[.]android[.]systemui/"
             "(com[.]android[.]systemui)?[.]SystemUIService"),
    ("broadcast", "Broadcast of"),
    ("input", "Input dispatching timed out"),
    ("provider", "(ContentProvider|provider)"),
    ("foreground", "Context[.]startForegroundService"),
    ("bind", "[Tt]imeout"),
    ("any", ".*"),
)
_REASON_PREFIX = "^[^,]*,[^,]*,com[.]android[.]systemui,[^,]*,"
_REASON_DIR = "/cache/merlin-alpha20"


def reasons(kind):
    """Return Android init rc to append for 'rc', otherwise ''."""
    if not isinstance(kind, str) or kind != "rc":
        return ""
    lines = []
    for short, pattern in _REASON_SERVICES:
        name = "m20_" + short
        regex = _REASON_PREFIX + pattern
        lines.append(
            'service %s /system/bin/logcat -b events -m 1 -e "%s" '
            "-s am_anr:I" % (name, regex)
        )
        lines.append("    class late_start")
        lines.append("    user logd")
        lines.append("    group log")
        lines.append("    disabled")
        lines.append("    oneshot")
        lines.append("    timeout_period 150")
    lines.append("")
    lines.append("on boot")
    for short, _pattern in _REASON_SERVICES:
        lines.append("    start m20_%s" % short)
    for short, _pattern in _REASON_SERVICES:
        name = "m20_" + short
        lines.append("")
        lines.append(
            "# timeout_period also writes this marker; "
            "compare timestamps when reading it."
        )
        lines.append("on property:init.svc.%s=stopped" % name)
        lines.append("    write %s/end-%s 1" % (_REASON_DIR, name))
    return "\n".join(lines) + "\n"


def reason_count(kind):
    """Return the number of services defined by reasons(kind)."""
    return sum(1 for line in reasons(kind).splitlines()
               if line.startswith("service "))


def main():
    """Write render(selection); exit 1 when the output is empty."""
    text = render(sys.argv[1] if len(sys.argv) > 1 else "")
    if not text:
        sys.exit(1)
    sys.stdout.write(text)


if __name__ == "__main__":
    main()
