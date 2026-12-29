"""Static init .rc generator for the Merlin alpha08 trial boot.

The generated rc starts a bounded set of logcat probes and the control
services used to make a time-limited native-crash and recovery decision.
The probes cover crash signatures, selected process crashes, selected
stack-frame libraries, and linker/runtime error messages.

Diagnostic limitations: a probe anomaly, a missed log line, or a service
exiting early can cause false positives or false negatives in both crash
detection and the recovery decision.  Marker files are diagnostic
evidence only and do not prove that boot succeeded.  This harness is for
a one-time test and should be removed after the test.  This module reads
no device state, writes no logs, and performs no external file I/O.
"""

_BASE = "/cache/merlin-alpha08"
_SENTINEL = "MERLIN8_NO_MATCH_53617"
_LOGCAT_TAGS = "libc:F DEBUG:F crash_dump32:E crash_dump64:E AndroidRuntime:E linker:E"

# Each entry is (group name, fixed ERE, timeout seconds, -m count).
_SERVICES = (
    ("pending", _SENTINEL, 245, 1),
    ("ctrl", _SENTINEL, 60, 1),
    ("delay", _SENTINEL, 150, 1),
    ("live", ".", 70, 1),
    ("repeat", "Fatal signal [0-9]+", 80, 2),
    ("abrt", "Fatal signal 6 ", 70, 1),
    ("segv", "Fatal signal 11 ", 70, 1),
    ("bus", "Fatal signal 7 ", 70, 1),
    ("ill", "Fatal signal 4 ", 70, 1),
    ("pid", "pid: .*>>>", 70, 1),
    ("bt", "backtrace:", 70, 1),
    ("abort", "Abort message:", 70, 1),
    ("trap", "Fatal signal (5|8|31|35) ", 70, 1),
    ("proc32", "(Fatal signal|pid:).*app_process32", 70, 1),
    ("proc64", "(Fatal signal|pid:).*app_process64", 70, 1),
    ("zygote", "(Fatal signal|pid:).*[Zz]ygote", 70, 1),
    ("surfaceflinger", "(Fatal signal|pid:).*surfaceflinger", 70, 1),
    ("netd", "(Fatal signal|pid:).*netd", 70, 1),
    ("system_server", "(Fatal signal|pid:).*system_server", 70, 1),
    (
        "hw_vendor",
        "(Fatal signal|pid:).*(hardware|vendor|/system/bin/hw/)",
        70,
        1,
    ),
    ("apex_art", "(Fatal signal|pid:).*(apex|art)", 70, 1),
    ("media_bootanim", "(Fatal signal|pid:).*(media|bootanim)", 70, 1),
    (
        "art_runtime",
        "#[0-9]+ pc .*(libart|libandroid_runtime)",
        70,
        1,
    ),
    (
        "mali_egl_gralloc",
        "#[0-9]+ pc .*(mali|egl|EGL|gles|GLES|gralloc)",
        70,
        1,
    ),
    (
        "system_graphics",
        "#[0-9]+ pc .*(libgui|libui|libhwui|libskia|libsurfaceflinger|librenderengine)[.]so",
        70,
        1,
    ),
    ("linker", "#[0-9]+ pc .*linker", 70, 1),
    ("vendor_qti", "#[0-9]+ pc .*(/vendor/|qti)", 70, 1),
    ("check_failed", "Check failed", 70, 1),
    (
        "linker_errors",
        "(CANNOT (LINK|LOCATE)|[Cc]annot [Ll](ink|ocate)|dlopen.*(fail|error|not found|cannot|unable)|[Ff]ail.*dlopen|[Ee]rror.*dlopen|[Uu]nable.*dlopen)",
        70,
        1,
    ),
)

_BY_NAME = {
    name: (pattern, limit_seconds, count)
    for name, pattern, limit_seconds, count in _SERVICES
}

# Convenient aliases for individual feature names, including the probes
# combined in the vendor_qti and linker_errors groups.
_ALIASES = {
    "hardware": "hw_vendor",
    "hardware_vendor": "hw_vendor",
    "hardware_services": "hw_vendor",
    "hw": "hw_vendor",
    "vendor_service": "hw_vendor",
    "vendor_services": "hw_vendor",
    "apex": "apex_art",
    "media": "media_bootanim",
    "bootanim": "media_bootanim",
    "android_runtime": "art_runtime",
    "mali": "mali_egl_gralloc",
    "egl": "mali_egl_gralloc",
    "gralloc": "mali_egl_gralloc",
    "system_gfx": "system_graphics",
    "sys_graphics": "system_graphics",
    "gfx": "system_graphics",
    "vendor": "vendor_qti",
    "qti": "vendor_qti",
    "vendor_lib": "vendor_qti",
    "check": "check_failed",
    "cannot_link": "linker_errors",
    "cannot_locate": "linker_errors",
    "cannot_link_locate": "linker_errors",
    "link_locate": "linker_errors",
    "dlopen": "linker_errors",
    "dlopen_error": "linker_errors",
    "dlopen_errors": "linker_errors",
    "linker_error": "linker_errors",
}


def _resolve(name):
    """Resolve a public key or alias to a canonical service group name."""
    if not isinstance(name, str):
        return None
    key = name[3:] if name.startswith("m8_") else name
    if key in _BY_NAME:
        return key
    return _ALIASES.get(key)


def pattern(name):
    """Return the fixed ERE string for *name*, or '' if unknown/invalid."""
    key = _resolve(name)
    if key is None:
        return ""
    return _BY_NAME[key][0]


def limit(name):
    """Return the service timeout in seconds, or 0 if unknown/invalid."""
    key = _resolve(name)
    if key is None:
        return 0
    return _BY_NAME[key][1]


def count(name):
    """Return the logcat -m count, or 0 if unknown/invalid."""
    key = _resolve(name)
    if key is None:
        return 0
    return _BY_NAME[key][2]


def _service_lines(name, probe_pattern, limit_seconds, probe_count):
    """Build the init service block for one probe group."""
    return [
        (
            "service m8_{} /system/bin/logcat -b crash -b main -b system "
            '-m {} -e "{}" -s {}'
        ).format(name, probe_count, probe_pattern, _LOGCAT_TAGS),
        "    class late_start",
        "    user logd",
        "    group log",
        "    disabled",
        "    oneshot",
        "    timeout_period {}".format(limit_seconds),
    ]


def render():
    """Return the complete static init .rc document as a string."""
    lines = []

    for name, probe_pattern, limit_seconds, probe_count in _SERVICES:
        lines.extend(
            _service_lines(name, probe_pattern, limit_seconds, probe_count)
        )
        lines.append("")

    lines.append("on boot")
    lines.append("    mkdir {} 0700 root root".format(_BASE))
    lines.append("    write {}/begin 1".format(_BASE))
    for name, _probe_pattern, _limit_seconds, _probe_count in _SERVICES:
        if name == "delay":
            continue
        lines.append("    start m8_{}".format(name))

    for name, _probe_pattern, _limit_seconds, _probe_count in _SERVICES:
        lines.append("")
        lines.append("on property:init.svc.m8_{}=stopped".format(name))
        lines.append("    write {}/end-{} 1".format(_BASE, name))

    lines.append("")
    lines.append(
        "on property:init.svc.m8_repeat=stopped && "
        "property:init.svc.m8_ctrl=running && "
        "property:init.svc.m8_pending=running"
    )
    lines.append("    write {}/armed 1".format(_BASE))
    lines.append("    start m8_delay")

    lines.append("")
    lines.append(
        "on property:init.svc.m8_delay=stopped && "
        "property:init.svc.m8_ctrl=stopped && "
        "property:init.svc.m8_pending=running"
    )
    lines.append("    write {}/return 1".format(_BASE))
    lines.append("    setprop sys.powerctl reboot,recovery")

    lines.append("")
    lines.append("on property:sys.boot_completed=1")
    lines.append("    stop m8_pending")
    lines.append("    write {}/complete 1".format(_BASE))

    lines.append("")
    lines.append("on property:sys.system_server.start_count=1")
    lines.append("    write {}/server 1".format(_BASE))

    return "\n".join(lines) + "\n"


def main():
    """Write exactly render() to standard output."""
    print(render(), end="")


if __name__ == "__main__":
    main()
