"""Read-only summarizer for authorized kernel boot-log error lines.

Reads at most 16 MiB of UTF-8 stdin (with replacement) and prints one JSON line
containing only fixed category counts, a truncation flag, and a line count.
"""

from __future__ import annotations

import io
import json
import re
import sys

MAX_INPUT_BYTES = 16 * 1024 * 1024

_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("panic", ("kernel panic",)),
    ("init-exit", ("attempted to kill init", "no working init")),
    ("init-exec", ("failed to exec", "cannot link executable", "execv(")),
    ("sysrq", ("trigger a crash", "sysrq")),
    (
        "exception",
        ("unable to handle kernel", "fatal exception", "internal error: oops"),
    ),
    ("watchdog", ("watchdog bite", "soft lockup", "hard lockup")),
    ("first-stage", ("init first stage",)),
    ("second-stage", ("init second stage",)),
    (
        "mount-failure",
        ("failed to mount", "mount failed", "unable to mount root"),
    ),
    ("verity", ("dm-verity", "avb_slot_verify", "avbhandle")),
    (
        "policy-error",
        (
            "failed to load selinux",
            "failed to compile secilc",
            "cannot load policy",
        ),
    ),
    ("selinux-denial", ("avc: denied",)),
    ("apex", ("apexd",)),
    ("display", ("surfaceflinger",)),
    ("zygote", ("zygote",)),
    ("server", ("systemserver",)),
)

# Longest-first ordering prevents a shorter pattern from winning at the same
# start position; searching again from the next character also finds overlaps.
_PATTERN_ENTRIES = sorted(
    (
        (pattern, category)
        for category, patterns in _RULES
        for pattern in patterns
    ),
    key=lambda entry: len(entry[0]),
    reverse=True,
)
_PATTERN_GROUPS = {
    f"p{index}": category
    for index, (_, category) in enumerate(_PATTERN_ENTRIES)
}
_PATTERN_RE = re.compile(
    "|".join(
        f"(?P<p{index}>{re.escape(pattern)})"
        for index, (pattern, _) in enumerate(_PATTERN_ENTRIES)
    ),
    re.IGNORECASE | re.ASCII,
)


def categories(line: str) -> list[str]:
    """Return all categories matching line, in fixed rule order."""
    if not isinstance(line, str) or not line or line.isspace():
        return []

    matched: set[str] = set()
    position = 0
    while True:
        match = _PATTERN_RE.search(line, position)
        if match is None:
            break
        matched.add(_PATTERN_GROUPS[match.lastgroup])  # type: ignore[index]
        position = match.start() + 1

    return [category for category, _ in _RULES if category in matched]


def _read_limited() -> tuple[str, bool]:
    """Read at most MAX_INPUT_BYTES of UTF-8 input and report truncation."""
    stream = sys.stdin
    raw_stream = getattr(stream, "buffer", None)

    if raw_stream is not None:
        data = raw_stream.read(MAX_INPUT_BYTES + 1)
        if isinstance(data, str):
            raw = data.encode("utf-8", errors="replace")
        else:
            raw = bytes(data)
    else:
        data = stream.read(MAX_INPUT_BYTES + 1)
        if isinstance(data, bytes):
            raw = data
        else:
            raw = data.encode("utf-8", errors="replace")

    truncated = len(raw) > MAX_INPUT_BYTES
    if truncated:
        raw = raw[:MAX_INPUT_BYTES]
    return raw.decode("utf-8", errors="replace"), truncated


def main() -> None:
    """Summarize stdin and print the single-line JSON result."""
    text, truncated = _read_limited()

    totals: dict[str, int] = {}
    line_count = 0
    for line in io.StringIO(text, newline=None):
        line_count += 1
        for category in categories(line):
            totals[category] = totals.get(category, 0) + 1

    counts = {
        category: totals[category]
        for category, _ in _RULES
        if totals.get(category, 0) > 0
    }
    payload = {"counts": counts, "truncated": truncated, "lines": line_count}
    sys.stdout.write(json.dumps(payload) + "\n")


if __name__ == "__main__":
    main()
