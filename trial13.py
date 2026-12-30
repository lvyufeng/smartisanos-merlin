"""One-shot alpha13 engineering trial assembler for this Merlin vendor combo.

Pure text output only; this module performs no device or file operations.
The CIL adds only the specified read-only rules for this Merlin vendor
combination and no other permissions. It does not map fake temperatures or
change any thresholds. If R2 quiet-therm-adc does not match, the original
unsupported branch is still taken; engineering automatic recovery reboots
remain armed, so use this trial once and remove it afterward.
"""

import sys

_CIL = (
    "(genfscon sysfs /class/thermal (u object_r sysfs_thermal ((s0) (s0))))\n"
    "(allow system_server sysfs_thermal (dir (read getattr open search)))\n"
    "(allow system_server sysfs_thermal (lnk_file (read getattr)))\n"
    "(allow system_server sysfs_therm (dir (getattr search)))\n"
    "(allow system_server sysfs_therm (file (getattr open read)))\n"
    "(allow hal_thermal_default sysfs_thermal (dir (search)))\n"
    "(allow hal_thermal_default sysfs_thermal (lnk_file (read getattr)))\n"
)


def render(kind):
    """Return cil, rc, or fc text; return '' for unknown or non-string kinds."""
    if not isinstance(kind, str):
        return ""
    if kind == "cil":
        return _CIL
    if kind in ("rc", "fc"):
        import trial12

        return trial12.render(kind).replace(
            "merlin-alpha12", "merlin-alpha13"
        ).replace("merlin-h12", "merlin-h13")
    return ""


def main():
    """Write the sys.argv[1] selection to stdout without inspecting files."""
    sys.stdout.write(render(sys.argv[1] if len(sys.argv) > 1 else ""))


if __name__ == "__main__":
    main()
