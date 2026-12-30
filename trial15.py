"""Alpha15 adaptation plan and rc output for the Merlin vendor combo.

Pure text only: no command execution and no firmware I/O. Depends on trial14
and pairs with a read-only China MIUI R V12.5.7.0.RJOCNXM copy. Core comes
from that system; each VNDK copy comes from the matching lib or lib64 at the
root of apex_payload.img in its com.android.vndk.current.apex, listed under
the flat system/apex/com.android.vndk.current namespace. Never cross lib and
lib64, compare all eight for architecture and tags, and never commit the
original factory files. Diagnostics only: the inherited rc arms automatic
reboot recovery.
"""

import sys

import trial14

_SONAME = "android.hardware.sensors@{}.so"
_CORE = "system/{}/{}"
_VNDK = "system/apex/com.android.vndk.current/{}/{}"
_ORDER = (("lib", "2.0"), ("lib", "2.1"), ("lib64", "2.0"), ("lib64", "2.1"))
_RENAMES = {"merlin-alpha14": "merlin-alpha15", "merlin-h14": "merlin-h15"}


def sensor_paths(abi, version):
    """Return the ordered [core, flat VNDK] pair; [] when not supported."""
    if not isinstance(abi, str) or not isinstance(version, str):
        return []
    if (abi, version) not in _ORDER:
        return []
    name = _SONAME.format(version)
    return [_CORE.format(abi, name), _VNDK.format(abi, name)]


def _plan():
    """Return the eight plan paths, one per line, with a trailing newline."""
    return "".join(p + "\n" for pair in _ORDER for p in sensor_paths(*pair))


def render(kind):
    """Return cil, rc, fc or plan text; '' for unknown or non-string kinds."""
    if not isinstance(kind, str):
        return ""
    if kind == "plan":
        return _plan()
    if kind not in ("cil", "rc", "fc"):
        return ""
    text = trial14.render(kind)
    if kind != "cil":
        for old, new in _RENAMES.items():
            text = text.replace(old, new)
    return text


def main():
    """Write the sys.argv[1] selection to standard output."""
    sys.stdout.write(render(sys.argv[1] if len(sys.argv) > 1 else ""))


if __name__ == "__main__":
    main()
