"""Remove known over-broad allow rules from Android 11 CIL policy."""

import sys

_PLAT_ALLOWS = frozenset((
    "(allow shell kernel (system (syslog_read)))",
    "(allow mount_binds vold (process (transition)))",
))

_SYSTEM_EXT_ALLOWS = frozenset((
    "(allow rescue zoneinfo_data_file (dir (rmdir)))",
    "(allow rescue stats_data_file (dir (rmdir)))",
    "(allow rescue iorapd_data_file (dir (rmdir)))",
    "(allow rescue vendor_data_file (dir (rmdir)))",
    "(allow rescue property_data_file (dir (rmdir)))",
    "(allow rescue system_data_file (file (read getattr unlink open)))",
    "(allow sysoptservice debugfs (file (read open)))",
    "(allow sysoptservice serialno_prop (file (read getattr map open)))",
    "(allow sysoptservice base_typeattr_800 (service_manager (find)))",
))

_CONFLICTS = {
    "plat": _PLAT_ALLOWS,
    "system_ext": _SYSTEM_EXT_ALLOWS,
}


def trim(text: str, layer: str) -> str:
    """Delete exact conflicting allow lines for the given policy layer."""
    try:
        conflicts = _CONFLICTS[layer]
    except KeyError:
        raise ValueError("unsupported layer: %r" % (layer,)) from None

    parts = text.split("\n")
    last = len(parts) - 1
    kept = []
    for index, line in enumerate(parts):
        if line.strip() in conflicts:
            continue
        kept.append(line + "\n" if index != last else line)
    return "".join(kept)


def _main(argv):
    if len(argv) != 2:
        raise SystemExit("usage: ciltrim.py LAYER")
    text = sys.stdin.buffer.read().decode("utf-8", "surrogateescape")
    sys.stdout.buffer.write(
        trim(text, argv[1]).encode("utf-8", "surrogateescape")
    )


if __name__ == "__main__":
    _main(sys.argv)
