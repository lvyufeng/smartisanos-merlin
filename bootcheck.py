#!/usr/bin/env python3
"""Read-only boot-state check for a Redmi 10X 4G (merlin)."""

import argparse
import json
import re
import subprocess
import sys
import time


_MERLIN = "merlin"
_HOME_PACKAGES = {
    "com.smartisanos.launcher",
}
_USB_RE = re.compile(r"usb:[1-9][0-9]*-[1-9][0-9]*(?:\.[1-9][0-9]*)?")
_PRODUCT_RE = re.compile(
    r"^[ \t]*product[ \t]*:[ \t]*([^\s]+)[ \t]*\r?$",
    re.IGNORECASE | re.MULTILINE,
)
_RESUMED_LINE_RE = re.compile(r"(?:^|\s)mResumedActivity[ \t]*:")
_COMPONENT_RE = re.compile(
    r"(?<![A-Za-z0-9_.])([A-Za-z0-9_][A-Za-z0-9_.]*)/[^\s}]+"
)
_PACKAGE_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.]*")
_POLL_INTERVAL = 3.0
_MAX_COMMAND_TIME = 5.0


def _text(sample: dict, key: str):
    value = sample.get(key) if isinstance(sample, dict) else None
    return value if isinstance(value, str) else None


def _valid_version(version) -> bool:
    if not isinstance(version, str):
        return False
    return version == "8.5.3" or version.startswith("8.5.3-")


def classify(sample: dict) -> str:
    if not isinstance(sample, dict):
        return "offline"

    transport = _text(sample, "transport")
    if transport is None or transport == "offline":
        return "offline"
    if transport == "unauthorized":
        return "unauthorized"
    if transport == "fastboot":
        if _text(sample, "device") == _MERLIN:
            return "fastboot"
        return "wrong-device"
    if transport != "adb":
        return "offline"

    if _text(sample, "device") != _MERLIN:
        return "wrong-device"

    if _text(sample, "bootmode") == "recovery":
        twrp = _text(sample, "twrp")
        if twrp is not None and twrp.strip():
            return "twrp"
        return "recovery"

    if _text(sample, "completed") != "1":
        return "booting"
    if not _valid_version(_text(sample, "version")):
        return "booting"
    if _text(sample, "systemui") != "running":
        return "booting"

    home = _text(sample, "home")
    if home not in _HOME_PACKAGES:
        return "booting"
    if _text(sample, "resumed") != home:
        return "booting"
    return "desktop"


def _remaining(deadline: float):
    remaining = deadline - time.monotonic()
    return remaining if remaining > 0 else None


def _run(argv: list, timeout: float):
    try:
        return subprocess.run(
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None


def _adb_shell(usb: str, shell_args: list, deadline: float):
    remaining = _remaining(deadline)
    if remaining is None:
        return None
    timeout = min(remaining, _MAX_COMMAND_TIME)
    return _run(["adb", "-s", usb, "shell", *shell_args], timeout)


def _adb_transport_error(
    stdout: str, stderr: str, returncode: int, trust_stdout: bool = True
):
    chunks = [stderr]
    if trust_stdout or returncode != 0:
        chunks.append(stdout)
    text = "\n".join(chunks).lower()
    if "unauthorized" in text:
        return "unauthorized"
    if "offline" in text and (returncode != 0 or "device offline" in text):
        return "offline"
    return None


def _parse_home(output: str):
    for line in reversed(output.splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        match = _COMPONENT_RE.search(stripped)
        if match and "." in match.group(1):
            return match.group(1)
        if "." in stripped and _PACKAGE_RE.fullmatch(stripped):
            return stripped
    return None


def _parse_resumed(output: str):
    for line in output.splitlines():
        match = _RESUMED_LINE_RE.search(line)
        if not match:
            continue
        tail = line[match.end():]
        component = _COMPONENT_RE.search(tail)
        if component:
            return component.group(1)
        for token in tail.split():
            cleaned = token.strip("{}")
            if "." in cleaned and _PACKAGE_RE.fullmatch(cleaned):
                return cleaned
    return None


def _probe_adb(usb: str, deadline: float):
    proc = _adb_shell(
        usb, ["getprop", "ro.product.vendor.device"], deadline
    )
    if proc is None:
        return None

    error = _adb_transport_error(
        proc.stdout or "", proc.stderr or "", proc.returncode
    )
    if error is not None:
        return {"transport": error}
    if proc.returncode != 0:
        return None

    device = (proc.stdout or "").strip()
    if not device:
        proc = _adb_shell(usb, ["getprop", "ro.product.device"], deadline)
        if proc is not None:
            error = _adb_transport_error(
                proc.stdout or "", proc.stderr or "", proc.returncode
            )
            if error is not None:
                return {"transport": error}
            if proc.returncode == 0:
                device = (proc.stdout or "").strip()

    if not device:
        return {"transport": "offline"}
    if device != _MERLIN:
        return {"transport": "adb", "device": device}

    sample = {
        "transport": "adb",
        "device": device,
    }
    properties = (
        ("bootmode", "ro.bootmode"),
        ("twrp", "ro.twrp.version"),
        ("completed", "sys.boot_completed"),
        ("version", "ro.smartisan.version"),
    )
    for key, prop in properties:
        proc = _adb_shell(usb, ["getprop", prop], deadline)
        if proc is None:
            sample[key] = ""
            continue
        error = _adb_transport_error(
            proc.stdout or "", proc.stderr or "", proc.returncode
        )
        if error is not None:
            return {"transport": error}
        sample[key] = (proc.stdout or "").strip() if proc.returncode == 0 else ""

    if sample["twrp"] and sample["bootmode"] != "recovery":
        flag = _adb_shell(usb, ["getprop", "ro.twrp.boot"], deadline)
        if flag and flag.returncode == 0 and flag.stdout.strip() == "1":
            sample["bootmode"] = "recovery"
    if sample["completed"] != "1" or sample["bootmode"] == "recovery":
        return sample

    proc = _adb_shell(usb, ["pidof", "com.android.systemui"], deadline)
    if proc is not None:
        error = _adb_transport_error(
            proc.stdout or "", proc.stderr or "", proc.returncode
        )
        if error is not None:
            return {"transport": error}
        if proc.returncode == 0 and re.fullmatch(r"[1-9][0-9]*(?:\s+[1-9][0-9]*)*", proc.stdout.strip()):
            sample["systemui"] = "running"
        else:
            sample["systemui"] = "stopped"
    else:
        sample["systemui"] = "stopped"

    proc = _adb_shell(
        usb,
        [
            "cmd",
            "package",
            "resolve-activity",
            "--brief",
            "-a",
            "android.intent.action.MAIN",
            "-c",
            "android.intent.category.HOME",
        ],
        deadline,
    )
    if proc is not None:
        error = _adb_transport_error(
            proc.stdout or "", proc.stderr or "", proc.returncode
        )
        if error is not None:
            return {"transport": error}
        if proc.returncode == 0:
            home = _parse_home(proc.stdout or "")
            if home is not None:
                sample["home"] = home

    proc = _adb_shell(
        usb, ["dumpsys activity activities | grep -m 1 mResumedActivity"], deadline
    )
    if proc is not None:
        error = _adb_transport_error(
            proc.stdout or "",
            proc.stderr or "",
            proc.returncode,
            trust_stdout=False,
        )
        if error is not None:
            return {"transport": error}
        if proc.returncode == 0:
            resumed = _parse_resumed(proc.stdout or "")
            if resumed is not None:
                sample["resumed"] = resumed

    return sample


def _probe_fastboot(usb: str, deadline: float):
    remaining = _remaining(deadline)
    if remaining is None:
        return {"transport": "offline"}
    timeout = min(remaining, 2.0)
    proc = _run(
        ["fastboot", "-s", usb, "getvar", "product"],
        timeout,
    )
    if proc is None or proc.returncode != 0:
        return {"transport": "offline"}

    output = (proc.stdout or "") + "\n" + (proc.stderr or "")
    match = _PRODUCT_RE.search(output)
    if match:
        return {
            "transport": "fastboot",
            "device": match.group(1).strip(),
        }
    return {"transport": "offline"}


def need_fastboot(sample) -> bool:
    """Only fall back to fastboot when ADB is None or explicitly offline.

    Examples:
        need_fastboot(None) -> True
        need_fastboot({"transport": "offline"}) -> True
        need_fastboot({"transport": "unauthorized"}) -> False
        need_fastboot({"transport": "adb", "device": "other"}) -> False
        need_fastboot({"transport": "adb", "device": "merlin"}) -> False
    """
    if sample is None:
        return True
    if not isinstance(sample, dict):
        return False
    return sample.get("transport") == "offline"


def _probe(usb: str, deadline: float):
    sample = _probe_adb(usb, deadline)
    if not need_fastboot(sample):
        return sample
    return _probe_fastboot(usb, deadline)


def _emit(state: str, seconds: int, final: bool) -> None:
    line = json.dumps(
        {"state": state, "seconds": seconds, "final": final},
        separators=(",", ":"),
    )
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def _timeout_value(value: str) -> int:
    try:
        result = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("timeout must be an integer")
    if result < 1 or result > 900:
        raise argparse.ArgumentTypeError("timeout must be between 1 and 900")
    return result


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Read-only boot check for merlin.",
        allow_abbrev=False,
    )
    parser.add_argument("--usb", required=True)
    parser.add_argument("--timeout", type=_timeout_value, default=180)
    parser.add_argument(
        "--goal",
        choices=("desktop", "twrp", "fastboot"),
        default="desktop",
    )
    args = parser.parse_args(argv)
    if _USB_RE.fullmatch(args.usb) is None:
        parser.error(
            "--usb must be a physical port like usb:2-3 or usb:3-1.2"
        )
    return args


def _run_check(usb: str, timeout: int, goal: str) -> int:
    start = time.monotonic()
    deadline = start + timeout
    next_poll = start
    last_state = None
    current_state = "offline"
    desktop_streak = 0

    while True:
        now = time.monotonic()
        if now < next_poll:
            sleep_for = min(next_poll - now, deadline - now)
            if sleep_for > 0:
                time.sleep(sleep_for)
            now = time.monotonic()
        if now >= deadline:
            break

        poll_started = time.monotonic()
        sample = _probe(usb, deadline)
        state = classify(sample)
        current_state = state
        elapsed = max(0, int(time.monotonic() - start))

        if goal == "desktop":
            if state == "desktop":
                desktop_streak += 1
            else:
                desktop_streak = 0
            success = desktop_streak >= 3
        elif goal == "twrp":
            success = state == "twrp"
        else:
            success = state == "fastboot"

        wrong_device = state == "wrong-device"
        timed_out = time.monotonic() >= deadline
        final = success or wrong_device or timed_out

        if state != last_state or final:
            _emit(state, elapsed, final)
            last_state = state

        if success and not timed_out:
            return 0
        if wrong_device:
            return 1
        if timed_out:
            return 1

        next_poll = poll_started + _POLL_INTERVAL

    elapsed = max(0, int(time.monotonic() - start))
    _emit(current_state, elapsed, True)
    return 1


def main(argv=None) -> int:
    args = _parse_args(argv)
    return _run_check(args.usb, args.timeout, args.goal)


if __name__ == "__main__":
    raise SystemExit(main())
