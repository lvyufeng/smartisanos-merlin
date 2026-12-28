#!/usr/bin/env python3
"""Restore an ext4 image from a full-OTA transfer list and new.dat."""
import argparse, contextlib, os, re, sys
from bisect import bisect_left

BLOCK_SIZE = 4096
MAX_BLOCKS = (8 * 1024 ** 3) // BLOCK_SIZE
CHUNK = 1 << 20
_UINT = re.compile(r"[0-9]+")

def _uint(text):
    if not isinstance(text, str) or not _UINT.fullmatch(text): raise ValueError("expected a non-negative decimal integer")
    return int(text)

def parse_ranges(spec: str):
    """Parse the AOSP comma-delimited endpoint count and half-open pairs."""
    if not isinstance(spec, str):
        raise ValueError("range must be a string")
    nums = [_uint(part) for part in spec.split(",")]
    if len(nums) < 3 or nums[0] % 2 or nums[0] != len(nums) - 1:
        raise ValueError("invalid endpoint count")
    ranges = []
    for i in range(1, len(nums), 2):
        start, end = nums[i], nums[i + 1]
        if start >= end or (ranges and start < ranges[-1][1]):
            raise ValueError("ranges must be non-empty, ascending, non-overlapping")
        ranges.append([start, end])
    return ranges

def plan(text: str):
    """Validate a v4 full-OTA transfer list; return [(cmd, ranges), ...]."""
    if not isinstance(text, str): raise ValueError("transfer list must be text")
    lines = text.splitlines()
    if len(lines) < 4: raise ValueError("transfer list needs a 4-line header")
    header = [_uint(line) for line in lines[:4]]
    if header[0] != 4 or not 0 < header[1] <= MAX_BLOCKS or any(header[2:]): raise ValueError("unsupported version or transfer list exceeds 8 GiB")
    ops, data_blocks, written = [], 0, []  # written: disjoint ranges from 'new'
    for line in lines[4:]:
        parts = line.split()
        cmd = parts[0] if parts else ""
        if cmd not in ("new", "erase", "zero"): raise ValueError("empty, incremental, or unsupported command")
        ranges = parse_ranges(" ".join(parts[1:]))
        for start, end in ranges:
            if end > MAX_BLOCKS: raise ValueError("block range exceeds 8 GiB limit")
            idx = bisect_left(written, (end,))
            if idx and written[idx - 1][1] > start: raise ValueError("command overwrites blocks already written by new")
        if cmd != "erase":
            data_blocks += sum(end - start for start, end in ranges)
            if data_blocks > MAX_BLOCKS: raise ValueError("transfer list exceeds 8 GiB limit")
        if cmd == "new":
            for start, end in ranges: written.insert(bisect_left(written, (start,)), (start, end))
        ops.append((cmd, ranges))
    if data_blocks != header[1]: raise ValueError("new/zero block count does not match header")
    return ops

def _write_new_data(fd, src, ops):
    for cmd, ranges in ops:
        if cmd != "new": continue
        for start, end in ranges:
            offset, remaining = start * BLOCK_SIZE, (end - start) * BLOCK_SIZE
            while remaining:
                want = min(remaining, CHUNK)
                data = src.read(want)
                if len(data) != want: raise ValueError("new.dat is missing data")
                view = memoryview(data)
                while view:
                    n = os.pwrite(fd, view, offset)
                    if n <= 0: raise OSError("short write to output")
                    view, offset = view[n:], offset + n
                remaining -= want
    if src.read(1): raise ValueError("new.dat has trailing data")

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("transfer_list", "new_dat", "output"): parser.add_argument(name)
    parser.add_argument("--size", required=True, help="output image size in bytes")
    args = parser.parse_args(argv)
    fd, owned, ok = None, False, False
    try:
        size = _uint(args.size)
        if not 0 < size <= MAX_BLOCKS * BLOCK_SIZE or size % BLOCK_SIZE: raise ValueError("--size must be a positive multiple of 4096 up to 8 GiB")
        with open(args.transfer_list, encoding="utf-8") as f:
            ops = plan(f.read())
        end = max((e for _, rs in ops for _, e in rs), default=0)
        if end > size // BLOCK_SIZE: raise ValueError("--size is too small for transfer ranges")
        with open(args.new_dat, "rb") as src:
            # O_EXCL creates a new file and never overwrites an existing path.
            fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
            owned = True
            os.ftruncate(fd, size)  # sparse file; zero/erase blocks stay holes
            _write_new_data(fd, src, ops)
            os.close(fd)
            fd = None
        ok = True
        return 0
    except (ValueError, OSError) as exc:
        print("blockota: %s" % exc, file=sys.stderr)
        return 1
    finally:
        if fd is not None:
            with contextlib.suppress(OSError): os.close(fd)
        if owned and not ok:
            with contextlib.suppress(OSError): os.unlink(args.output)

if __name__ == "__main__":
    sys.exit(main())
