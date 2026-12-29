#!/usr/bin/env python3
"""Verify merlin boot. Default read-only; --start-system/--recover may reboot."""

import argparse
import json
import sys
import time

import bootcheck
import pstore_summary

_MODEL = "Redmi 10X 4G"
_PSTORE_CONSOLE = "/sys/fs/pstore/console-ramoops-0"
_PSTORE_CONSOLE_FALLBACK = "/sys/fs/pstore/console-ramoops"
_PSTORE_DMESG = "/sys/fs/pstore/dmesg-ramoops-0"
_PSTORE = (
    _PSTORE_CONSOLE,
    _PSTORE_DMESG,
)

def decide(state, streak, departed, requested):
    if state in ("wrong-device", "unauthorized"):
        return "stop"
    if not departed:
        return "wait"
    if state == "desktop" and streak >= 3:
        return "success"
    if state == "fastboot" and not requested:
        return "recover"
    if state == "twrp":
        return "collect"
    return "wait"

def _emit(status, counts=None):
    payload = {"status": status}
    if counts is not None:
        payload["counts"] = counts
    sys.stdout.write(json.dumps(payload, separators=(",", ":")) + "\n")
    sys.stdout.flush()

def _run(argv, deadline):
    remaining = bootcheck._remaining(deadline)
    if remaining is None:
        return None
    return bootcheck._run(argv, min(remaining, bootcheck._MAX_COMMAND_TIME))

def _model_ok(usb, deadline):
    proc = _run(["adb", "-s", usb, "shell", "getprop", "ro.product.model"], deadline)
    return (proc is not None and proc.returncode == 0
            and (proc.stdout or "").rstrip("\r\n") == _MODEL)

def _read_pstore(usb, path, deadline):
    proc = _run(["adb", "-s", usb, "shell", "cat", path], deadline)
    if proc is None or proc.returncode != 0:
        return None
    text = proc.stdout or ""
    return text if text.strip() else None

def _collect(usb, deadline):
    counts = {name: 0 for name, _ in pstore_summary._RULES}
    texts = []
    console = _read_pstore(usb, _PSTORE_CONSOLE, deadline)
    if console is None:
        console = _read_pstore(usb, _PSTORE_CONSOLE_FALLBACK, deadline)
    if console is not None:
        texts.append(console)
    dmesg = _read_pstore(usb, _PSTORE_DMESG, deadline)
    if dmesg is not None:
        texts.append(dmesg)
    for text in texts:
        for line in text.splitlines():
            for category in pstore_summary.categories(line):
                counts[category] += 1
    return counts if texts else None

def _summarize(usb, deadline):
    counts = _collect(usb, deadline)
    if counts is not None and time.monotonic() < deadline:
        _emit("collected", counts)
        return True
    _emit("no-records" if counts is None else "timeout")
    return False

def _confirm_merlin(usb, deadline):
    proc = _run(["fastboot", "-s", usb, "getvar", "product"], deadline)
    if proc is None or proc.returncode != 0:
        return False
    output = (proc.stdout or "") + "\n" + (proc.stderr or "")
    match = bootcheck._PRODUCT_RE.search(output)
    return match is not None and match.group(1).strip() == bootcheck._MERLIN

def _timeout_value(value):
    try:
        result = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("timeout must be an integer")
    if result < 30 or result > 900:
        raise argparse.ArgumentTypeError("timeout must be between 30 and 900")
    return result

def _parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Verify merlin boot; default read-only, --start-system/--recover may reboot.",
        allow_abbrev=False,
    )
    parser.add_argument("--usb", required=True)
    parser.add_argument("--timeout", type=_timeout_value, default=180)
    parser.add_argument("--start-system", action="store_true", help="Reboot once via adb, then verify.")
    parser.add_argument("--recover", action="store_true", help="Allow one fastboot reboot recovery.")
    args = parser.parse_args(argv)
    if bootcheck._USB_RE.fullmatch(args.usb) is None:
        parser.error("--usb must be a physical port like usb:2-3 or usb:3-1.2")
    return args

def _cycle(usb, timeout, start_system, recover):
    deadline = time.monotonic() + timeout
    sample = bootcheck._probe(usb, deadline)
    if bootcheck.classify(sample) != "twrp" or not _model_ok(usb, deadline):
        _emit("rejected")
        return 1
    if not start_system:
        return 0 if _summarize(usb, deadline) else 1
    proc = _run(["adb", "-s", usb, "reboot"], deadline)
    if proc is None or proc.returncode != 0:
        _emit("reboot-failed")
        return 1
    departed = requested = False
    streak = 0
    next_poll = time.monotonic()
    while True:
        now = time.monotonic()
        if now < next_poll:
            time.sleep(min(next_poll - now, max(0.0, deadline - now)))
            now = time.monotonic()
        if now >= deadline:
            _emit("timeout")
            return 1
        poll_started = time.monotonic()
        state = bootcheck.classify(bootcheck._probe(usb, deadline))
        if time.monotonic() >= deadline:
            _emit("timeout")
            return 1
        if state != "twrp":
            departed = True
        streak = streak + 1 if state == "desktop" else 0
        action = decide(state, streak, departed, requested)
        if action == "stop":
            _emit("stopped")
            return 1
        if action == "success":
            _emit("success")
            return 0
        if action == "collect":
            if not _model_ok(usb, deadline):
                _emit("rejected")
                return 1
            _summarize(usb, deadline)
            return 1
        if action == "recover":
            if not recover or not _confirm_merlin(usb, deadline):
                _emit("stopped")
                return 1
            proc = _run(["fastboot", "-s", usb, "reboot", "recovery"], deadline)
            if proc is None or proc.returncode != 0:
                _emit("recover-failed")
                return 1
            requested = True
        next_poll = poll_started + bootcheck._POLL_INTERVAL

def main(argv=None):
    args = _parse_args(argv)
    return _cycle(args.usb, args.timeout, args.start_system, args.recover)

if __name__ == "__main__":
    raise SystemExit(main())
