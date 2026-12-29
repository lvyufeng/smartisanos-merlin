"""Static Android init RC generator for boot-stage diagnostics."""

import sys

_PREFIX = "property:"
_DIR = "/cache/merlin-alpha05"
_EVENTS = (
    "post-fs", "late-fs", "post-fs-data",
    "zygote-start", "early-boot", "boot",
)
_SERVICES = (
    "apexd", "logd", "vold", "servicemanager", "hwservicemanager",
    "vendor.hwcomposer-2-1", "vendor.gralloc-4-0", "vendor.light-default",
    "surfaceflinger", "bootanim", "zygote", "zygote_secondary",
    "system_suspend", "adbd", "netd",
)
_STATES = ("running", "restarting", "stopped")
_PROPERTIES = (
    "apexd.status=activated", "apexd.status=ready",
    "sys.boot_completed=1", "dev.bootcomplete=1", "service.bootanim.exit=1",
)
_TRIGGERS = (
    _EVENTS
    + tuple(
        f"{_PREFIX}init.svc.{svc}={state}"
        for svc in _SERVICES for state in _STATES
    )
    + tuple(f"{_PREFIX}{prop}" for prop in _PROPERTIES)
)
_ALLOWED = frozenset(_TRIGGERS)


def _filename(trigger: str) -> str:
    raw = trigger[len(_PREFIX):] if trigger.startswith(_PREFIX) else trigger
    return raw.replace("=", ".")


def action(trigger: str) -> str:
    """Return one whitelisted init action, or an empty string."""
    if not isinstance(trigger, str) or trigger not in _ALLOWED:
        return ""
    lines = [f"on {trigger}"]
    if trigger == "post-fs":
        lines.append(f"    mkdir {_DIR} 0700 root root")
    lines.append(f"    write {_DIR}/{_filename(trigger)} 1")
    return "\n".join(lines) + "\n"


def render() -> str:
    """Return the complete deterministic init RC text."""
    return "\n".join(action(trigger) for trigger in _TRIGGERS)


def main() -> None:
    sys.stdout.write(render())


if __name__ == "__main__":
    main()
