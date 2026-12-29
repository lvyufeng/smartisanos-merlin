"""Fixed text snippets for a one-shot Android 11 boot diagnostic."""

import sys

_RC = """# One-shot Android 11 boot diagnostic (at most 4 early libc-fatal headers).
# Companion: matching CIL types/allows and fc line; keep SELinux enforcing.
# Security: cache-only; no privilege widening, extra changes, changes to
# existing-domain file access, or user-data access.
on boot
    mkdir /cache/merlin-h09 0710 root logd
    write /cache/merlin-h09/signal BEGIN
    restorecon /cache/merlin-h09/signal
    chmod 0600 /cache/merlin-h09/signal
    chown logd logd /cache/merlin-h09/signal
    start m9_header

service m9_header /system/bin/logcat -v raw -b crash -b main -b system -m 4 -e "^Fatal signal [0-9]+ [(]SIG[A-Z0-9]+[)], code [-0-9]+ .* in tid [0-9]+ [(][ A-Za-z0-9_.:/@+-]{1,16}[)], pid [0-9]+ [(][ A-Za-z0-9_.:/@+-]{1,16}[)](?!.)" -f /cache/merlin-h09/signal -s libc:F
    class late_start
    user logd
    group logd log cache
    seclabel u:r:merlin_header:s0
    disabled
    oneshot
    timeout_period 18

on property:sys.boot_completed=1
    stop m9_header
"""

_CIL = """; Companion: compile these types/allows with Android 11 policy, install fc,
; and load rc. Security: keep SELinux enforcing; no other allows, privilege
; widening, extra changes, existing-domain file-access changes, or user data.
(type merlin_header)
(typeattributeset domain (merlin_header))
(typeattributeset coredomain (merlin_header))
(type merlin_header_file)
(typeattributeset file_type (merlin_header_file))
(allow init merlin_header (process (transition siginh rlimitinh)))
(allow merlin_header logcat_exec (file (read getattr map execute open entrypoint)))
(allow merlin_header logdr_socket (sock_file (write)))
(allow merlin_header logd (unix_stream_socket (connectto)))
(allow merlin_header cache_file (dir (search)))
(allow merlin_header merlin_header_file (file (getattr read write open append)))
"""

_FC = "/cache/merlin-h09/signal -- u:object_r:merlin_header_file:s0\n"


def render(kind):
    """Return rc, cil, or fc text; return '' for unknown or non-string kinds."""
    if not isinstance(kind, str):
        return ""
    return {"rc": _RC, "cil": _CIL, "fc": _FC}.get(kind, "")


def main():
    """Write the sys.argv[1] selection to stdout without inspecting files."""
    sys.stdout.write(render(sys.argv[1] if len(sys.argv) > 1 else ""))


if __name__ == "__main__":
    main()
