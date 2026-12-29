"""Static Android 11 diagnostic RC generator for the m7 logcat probes.

Generating and printing the RC performs no command execution, property
access, log access, or filesystem I/O. The generated services rely on
init's default stdout discard and on logcat's own -e matching with the
fixed -s tag filters; no log output is redirected to persistent storage.

A marker records only the time at which init observed a service stop.
A timeout (80 seconds), a service startup failure, and a normal logcat
exit all end the service and produce the same stop marker, so a marker
cannot prove that a log expression matched. ctrl and live are reference
groups. No active-state marker is written while a service is up.
"""

import sys


_PATTERNS = {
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

_KINDS = (
    "ctrl",
    "live",
    "fatal",
    "zyg",
    "server",
    "sf",
    "net",
    "anim",
    "link",
    "art",
    "java",
    "perm",
    "disp",
    "pm",
    "res",
    "qcom",
    "native",
)

_START_COUNTS = (1, 2, 3, 4)

_LOGCAT_ARGUMENTS = " -b crash -b system -b main -m 1 -e "

_TAG_FILTERS = " -s AndroidRuntime:E DEBUG:F libc:F Zygote:I SystemServer:I SurfaceFlinger:I linker:E art:E PackageManager:E BootAnimation:E netd:E hwservicemanager:E"

_MARKER_DIR = "/cache/merlin-alpha07"


def pattern(kind):
    """Return the fixed expression for *kind*; unknown or non-string -> ''."""
    if not isinstance(kind, str):
        return ""
    return _PATTERNS.get(kind, "")


def _service_block(kind):
    expression = _PATTERNS[kind]
    service = (
        "service m7_"
        + kind
        + " /system/bin/logcat"
        + _LOGCAT_ARGUMENTS
        + '"'
        + expression
        + '"'
        + _TAG_FILTERS
    )
    return "\n".join(
        (
            service,
            "    class late_start",
            "    user logd",
            "    group log",
            "    disabled",
            "    oneshot",
            "    timeout_period 80",
        )
    )


def render():
    """Return the complete static RC text deterministically.

    Stop markers are written on init service-stop notifications. A timeout
    or startup failure also stops a service, so these markers record only
    exit time and cannot assert a match. ctrl and live are controls.
    """
    blocks = []

    for kind in _KINDS:
        blocks.append(_service_block(kind))

    boot_lines = [
        "on boot",
        "    mkdir " + _MARKER_DIR + " 0700 root root",
        "    write " + _MARKER_DIR + "/begin 1",
    ]
    for kind in _KINDS:
        boot_lines.append("    start m7_" + kind)
    blocks.append("\n".join(boot_lines))

    for kind in _KINDS:
        blocks.append(
            "on property:init.svc.m7_" + kind + "=stopped\n"
            "    write " + _MARKER_DIR + "/end-" + kind + " 1"
        )

    for count in _START_COUNTS:
        blocks.append(
            "on property:sys.system_server.start_count=" + str(count) + "\n"
            "    write " + _MARKER_DIR + "/server-" + str(count) + " 1"
        )

    blocks.append(
        "on property:sys.boot_completed=1\n"
        "    write " + _MARKER_DIR + "/complete 1"
    )

    return "\n\n".join(blocks) + "\n"


def main():
    """Write the RC text to stdout only; no command-line arguments are used."""
    sys.stdout.write(render())


if __name__ == "__main__":
    main()
