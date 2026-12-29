"""Fixed text snippets for a one-shot Android 11 runtime-error probe."""

import sys

import signalprobe

_REGEX = (
    "Fatal signal|Abort message|[Cc]heck failed|[Aa]borting|FORTIFY|"
    "JNI DETECTED|Scudo ERROR|Cannot|Could not|Unable|Failed to|"
    "cannot locate|CANNOT LINK|dlopen|Exception|NoClassDefFoundError|"
    "UnsatisfiedLinkError|not found|[.]cc:[0-9]+|[.]cpp:[0-9]+|"
    "[Ff]atal error|[Rr]untime abort|[Rr]untime failed|[Pp]reload.*fail"
)

_COMMENTS = (
    "# One-shot Android 11 boot runtime-error diagnostic (at most 24 matched",
    "# lines; 12-second timeout; brief format; crash/main/system buffers).",
    "# Regex is limited to listed Android boot error patterns and selected tags.",
    "# Companion: reuses existing merlin_header domain and merlin_header_file fc.",
    "# Security: cache-only; no CIL changes, privilege widening, extra changes,",
    "# existing-domain file access changes, or user-data access.",
)

_SERVICE = (
    "service m10_runtime /system/bin/logcat -v brief -b crash -b main -b system"
    " -m 24 -e \"" + _REGEX + "\" -f /cache/merlin-h10/signal"
    " -s main:E main32:E main64:E AndroidRuntime:E Zygote:E ZygoteInit:E"
    " zygote:E zygote32:E zygote64:E art:E app_process:E app_process32:E"
    " app_process64:E libc:F linker:E libart:E libandroid_runtime:E"
    " libprocessgroup:E"
)


def _build_rc():
    lines = []
    comments_done = False
    for line in signalprobe.render("rc").splitlines():
        if line.startswith("#"):
            if not comments_done:
                lines.extend(_COMMENTS)
                comments_done = True
        elif line.startswith("service "):
            lines.append(_SERVICE)
        elif line.startswith("    timeout_period "):
            lines.append("    timeout_period 12")
        else:
            lines.append(
                line.replace("merlin-h09", "merlin-h10").replace(
                    "m9_header", "m10_runtime"
                )
            )
    return "\n".join(lines) + "\n"


_RC = _build_rc()
_FC = signalprobe.render("fc").replace("h09", "h10")


def render(kind):
    """Return runtime rc or fc text; return '' for unknown or non-string kinds."""
    if not isinstance(kind, str):
        return ""
    return {"rc": _RC, "fc": _FC}.get(kind, "")


def main():
    """Write the sys.argv[1] selection to stdout without inspecting files."""
    sys.stdout.write(render(sys.argv[1] if len(sys.argv) > 1 else ""))


if __name__ == "__main__":
    main()
