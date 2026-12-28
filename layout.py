#!/usr/bin/env python3
"""Validate non-A/B dynamic-partition layouts and raw ext4 images."""
import json, os, re, stat, sys

SECTOR = 512
PARTS = ("system", "vendor", "product")
_NUM = re.compile(r"[0-9]+\Z")
_SPARSE = b"\x3a\xff\x26\xed"  # Android sparse image header magic

def _size(token, line):
    """Return a positive, 512-byte-aligned decimal size."""
    if not _NUM.fullmatch(token): raise ValueError(f"line {line}: invalid byte count")
    value = int(token)
    if not value or value % SECTOR: raise ValueError(f"line {line}: unaligned or zero size")
    return value

def parse_layout(text: str) -> dict:
    """Parse a complete OTA dynamic_partitions_op_list into byte sizes."""
    if not isinstance(text, str): raise ValueError("text must be a string")
    removed, limit, sizes = False, None, {}
    added = set()
    for line_no, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"): continue
        f = line.split()
        op = f[0]
        if op == "remove_all_groups" and len(f) == 1:
            if removed or limit is not None or added or sizes:
                raise ValueError(f"line {line_no}: misplaced or duplicate remove_all_groups")
            removed = True
        elif op == "add_group" and len(f) == 3 and f[1] == "main":
            if not removed or limit is not None: raise ValueError(f"line {line_no}: bad add_group")
            limit = _size(f[2], line_no)
        elif op == "add" and len(f) == 3 and f[2] == "main" and f[1] in PARTS:
            if limit is None or f[1] in added: raise ValueError(f"line {line_no}: bad add")
            added.add(f[1])
        elif op == "resize" and len(f) == 3 and f[1] in PARTS:
            if f[1] not in added or f[1] in sizes: raise ValueError(f"line {line_no}: bad resize")
            sizes[f[1]] = _size(f[2], line_no)
        else:
            raise ValueError(f"line {line_no}: invalid operation")
    if not removed or limit is None:
        raise ValueError("missing remove_all_groups or add_group main")
    missing = [p for p in PARTS if p not in added or p not in sizes]
    if missing: raise ValueError(f"missing operations for {', '.join(missing)}")
    if sum(sizes[p] for p in PARTS) > limit:
        raise ValueError("partitions exceed main group limit")
    return {"main": limit, **{p: sizes[p] for p in PARTS}}

def _open(path):
    """Open a non-symlink regular file read-only; return (fd, byte_size)."""
    try:
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode): raise ValueError(f"{path}: symlink rejected")
        if not stat.S_ISREG(st.st_mode): raise ValueError(f"{path}: not a regular file")
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        raise ValueError(f"{path}: {exc}") from None
    return fd, st.st_size

def _image(path):
    """Return byte size, ext4 magic, and nominal filesystem length of a raw image."""
    fd, size = _open(path)
    with os.fdopen(fd, "rb") as stream: head = stream.read(2048)
    if head.startswith(_SPARSE): raise ValueError(f"{path}: Android sparse image rejected")
    if len(head) < 2048: raise ValueError(f"{path}: truncated ext4 superblock")
    sb = head[1024:]  # Ext4 superblock starts at byte 1024; magic is at +0x38.
    magic = int.from_bytes(sb[0x38:0x3A], "little")
    if magic != 0xEF53: raise ValueError(f"{path}: bad ext4 magic 0x{magic:04x}")
    log = int.from_bytes(sb[0x18:0x1C], "little")
    if log > 6: raise ValueError(f"{path}: invalid ext4 block size")
    blocks = int.from_bytes(sb[0x04:0x08], "little")
    if int.from_bytes(sb[0x60:0x64], "little") & 0x80:
        blocks += int.from_bytes(sb[0x150:0x154], "little") << 32
    if not blocks: raise ValueError(f"{path}: empty ext4 filesystem")
    fs_len = (1024 << log) * blocks
    if size < fs_len: raise ValueError(f"{path}: byte size {size} < filesystem length {fs_len}")
    # AVB metadata and the hash tree can follow the ext4 filesystem.
    return {"byte_size": size, "ext4_magic": "0xef53", "fs_length": fs_len}

def _report(directory, layout):
    """Validate images against layout and compute group remaining bytes."""
    check = directory.rstrip(os.sep) or directory
    try: st = os.lstat(check)
    except OSError as exc: raise ValueError(f"{directory}: {exc}") from None
    if stat.S_ISLNK(st.st_mode): raise ValueError(f"{directory}: symlink rejected")
    if not stat.S_ISDIR(st.st_mode): raise ValueError(f"{directory}: not a directory")
    images = {}
    for name in PARTS:
        path = os.path.join(directory, name + ".img")
        info = _image(path)
        if info["byte_size"] != layout[name]:
            raise ValueError(f"{path}: image length {info['byte_size']} != layout {layout[name]}")
        images[name] = info
    used = sum(layout[name] for name in PARTS)
    return {"layout": layout, "images": images, "group_used_bytes": used,
            "group_remaining_bytes": layout["main"] - used}

def main(argv=None):
    """Run the CLI and return its exit status."""
    args = sys.argv[1:] if argv is None else list(argv)
    if len(args) != 2:
        print("usage: python3 layout.py OP_LIST DIRECTORY", file=sys.stderr)
        return 2
    try:
        fd, _ = _open(args[0])
        with os.fdopen(fd, "rb") as stream: data = stream.read()
        try: layout = parse_layout(data.decode("utf-8"))
        except UnicodeDecodeError: raise ValueError(f"{args[0]}: invalid UTF-8") from None
        report = _report(args[1], layout)
    except (ValueError, OSError) as exc:
        print(f"layout.py: error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0

if __name__ == "__main__":
    sys.exit(main())
