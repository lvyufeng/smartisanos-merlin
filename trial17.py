"""Alpha17 diagnostic text generator for China Redmi 10X 4G (Merlin).

Comments only; no firmware, device, command, or file operations. This
inherits the automatic return-to-TWRP recovery behavior from trial16.
Originals must be taken read-only from system of the same China
V12.5.7.0.RJOCNXM build, matching the alpha14 libsensorservice and
alpha15 HAL interface. Alpha16 crashed when BnSensorServer captured a
call: the 64-bit ISensorServer vtable is 224 bytes, while the China
build's is 232 bytes. Diagnostics only; do not claim acceptance passed.
"""

import sys

import trial16


_PLAN = "system/lib/libsensor.so\nsystem/lib64/libsensor.so\n"


def render(kind):
    """Return alpha17 rc, fc, or cil text, plan paths, or ''."""
    if not isinstance(kind, str):
        return ""
    if kind == "plan":
        return _PLAN
    if kind not in ("rc", "fc", "cil"):
        return ""
    text = trial16.render(kind)
    return text.replace("merlin-alpha16", "merlin-alpha17").replace(
        "merlin-h16", "merlin-h17"
    )


def main():
    """Write the argv[1] selection to stdout."""
    sys.stdout.write(render(sys.argv[1] if len(sys.argv) > 1 else ""))


if __name__ == "__main__":
    main()
