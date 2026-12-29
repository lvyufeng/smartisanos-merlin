#!/usr/bin/env python3
"""Prepare a TWRP device tree from local sources without network access."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import stat
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple


SUPPORTED_FILES = ("BoardConfig.mk", "system.prop", "twrp_merlin.mk")

_BOARD_ASSIGN_RE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<name>[A-Za-z_][A-Za-z0-9_]*)"
    r"(?P<gap>[ \t]*)(?P<op>:=|\+=)(?P<after>[ \t]*)(?P<value>.*)$"
)
_ANY_ASSIGN_RE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<name>[A-Za-z_][A-Za-z0-9_]*)"
    r"(?P<gap>[ \t]*)(?P<op>:=|\+=|\?=|=)(?P<after>[ \t]*)(?P<value>.*)$"
)

_DROP_BOARD_VARS = frozenset(
    {
        "PLATFORM_SECURITY_PATCH",
        "VENDOR_SECURITY_PATCH",
        "PLATFORM_VERSION",
        "TW_SKIP_COMPATIBILITY_CHECK",
        "SEPOLICY_IGNORE_NEVERALLOWS",
        "SELINUX_IGNORE_NEVERALLOWS",
        "TW_INCLUDE_RESETPROP",
    }
)
_SUPER_PARTITION_SIZE_VALUES = {
    "6012043264": "7516192768",
    "7516192768": "7516192768",
}
_MAIN_SIZE_VALUES = {
    "6012043264": "7514095616",
    "7514095616": "7514095616",
}
_SIZE_TRANSFORMS = {
    "BOARD_SUPER_PARTITION_SIZE": _SUPER_PARTITION_SIZE_VALUES,
    "BOARD_MAIN_SIZE": _MAIN_SIZE_VALUES,
}

_DROP_BOARD_COMMENT = "# Hack: prevent anti rollback"
_SYSTEM_PROP_DELETE = frozenset({"ro.secure=0", "ro.adb.secure=0"})
_PRODUCT_MODEL = "Redmi 10X 4G"
_PRODUCT_RELEASE_NAME = "Redmi 10X 4G"

_STOCK_ARTIFACTS: Tuple[Tuple[str, Path], ...] = (
    ("kernel", Path("prebuilt") / "Image.gz"),
    ("dtb", Path("prebuilt") / "dtb" / "mt6768.dtb"),
    ("recovery_dtbo", Path("prebuilt") / "dtbo.img"),
)


class RecoveryTreeError(RuntimeError):
    """Raised when the tree cannot be prepared safely."""


def _split_lines(text: str) -> List[str]:
    """Split text into lines while retaining each line ending."""
    lines: List[str] = []
    start = 0
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char == "\n":
            lines.append(text[start : index + 1])
            index += 1
            start = index
        elif char == "\r":
            if index + 1 < length and text[index + 1] == "\n":
                lines.append(text[start : index + 2])
                index += 2
            else:
                lines.append(text[start : index + 1])
                index += 1
            start = index
        else:
            index += 1
    if start < length:
        lines.append(text[start:])
    return lines


def _split_line_ending(line: str) -> Tuple[str, str]:
    if line.endswith("\r\n"):
        return line[:-2], "\r\n"
    if line.endswith("\n"):
        return line[:-1], "\n"
    if line.endswith("\r"):
        return line[:-1], "\r"
    return line, ""


def _restore_final_newline(result: str, original: str) -> str:
    """Keep the original text's trailing-newline convention."""
    if not result:
        return result
    original_has_newline = original.endswith(("\n", "\r"))
    result_has_newline = result.endswith(("\n", "\r"))
    if original_has_newline and not result_has_newline:
        if original.endswith("\r\n"):
            result += "\r\n"
        elif original.endswith("\n"):
            result += "\n"
        else:
            result += "\r"
    elif not original_has_newline and result_has_newline:
        if result.endswith("\r\n"):
            result = result[:-2]
        elif result.endswith("\n") or result.endswith("\r"):
            result = result[:-1]
    return result


def _transform_board_config(text: str) -> str:
    output: List[str] = []
    for line in _split_lines(text):
        body, ending = _split_line_ending(line)
        if body.strip() == _DROP_BOARD_COMMENT:
            continue

        match = _BOARD_ASSIGN_RE.match(body)
        if match is None:
            output.append(line)
            continue

        name = match.group("name")
        if name in _DROP_BOARD_VARS:
            continue

        value = match.group("value")
        if name in _SIZE_TRANSFORMS:
            raw_value = value.strip()
            normalized = _SIZE_TRANSFORMS[name].get(raw_value)
            if normalized is None:
                raise ValueError(
                    "unsupported value for {}: {!r}".format(name, raw_value)
                )
            output.append("{} := {}{}".format(name, normalized, ending))
            continue

        if name == "BOARD_KERNEL_CMDLINE":
            tokens = [
                token
                for token in value.split()
                if token != "androidboot.selinux=permissive"
            ]
            rebuilt = "{}{} {}".format(match.group("indent"), name, match.group("op"))
            if tokens:
                rebuilt += " " + " ".join(tokens)
            output.append(rebuilt + ending)
            continue

        output.append(line)

    return _restore_final_newline("".join(output), text)


def _transform_system_prop(text: str) -> str:
    output: List[str] = []
    for line in _split_lines(text):
        body, _ = _split_line_ending(line)
        if body in _SYSTEM_PROP_DELETE:
            continue
        output.append(line)
    return _restore_final_newline("".join(output), text)


def _transform_twrp_merlin(text: str) -> str:
    output: List[str] = []
    for line in _split_lines(text):
        body, ending = _split_line_ending(line)
        match = _ANY_ASSIGN_RE.match(body)
        if match is not None and match.group("name") == "PRODUCT_MODEL":
            output.append("PRODUCT_MODEL := {}{}".format(_PRODUCT_MODEL, ending))
        elif match is not None and match.group("name") == "PRODUCT_RELEASE_NAME":
            output.append(
                "PRODUCT_RELEASE_NAME := {}{}".format(
                    _PRODUCT_RELEASE_NAME, ending
                )
            )
        else:
            output.append(line)
    return _restore_final_newline("".join(output), text)


def recovery_mounts(text: str, skip_additional_fstab: bool = False) -> str:
    """Return text unchanged unless the caller opts into the diagnostic edit.

    The diagnostic TWRP02 build that injects ``TW_SKIP_ADDITIONAL_FSTAB := true``
    was observed to loop without ADB on the matching merlin tree, so this is
    opt-in only and callers keep the first-version text verbatim by default.
    """
    if not skip_additional_fstab:
        return text

    values: Dict[str, str] = {}
    for line in _split_lines(text):
        body, _ = _split_line_ending(line)
        match = _ANY_ASSIGN_RE.match(body)
        if match is None:
            continue
        name = match.group("name")
        operator = match.group("op")
        value = match.group("value").strip()
        if operator == "+=":
            previous = values.get(name, "")
            values[name] = "{}{}".format(
                previous, (" " + value) if previous and value else value
            )
        elif operator == "?=":
            if name not in values:
                values[name] = value
        else:
            values[name] = value

    if (
        values.get("TARGET_BOARD_PLATFORM") != "mt6768"
        or values.get("BOARD_RECOVERYIMAGE_PARTITION_SIZE") != "67108864"
    ):
        return text

    crlf_count = text.count("\r\n")
    lf_count = text.count("\n") - crlf_count
    newline = "\r\n" if crlf_count > lf_count else "\n"
    if crlf_count == 0 and lf_count == 0 and "\r" in text:
        newline = "\r"

    output: List[str] = []
    for line in _split_lines(text):
        body, _ = _split_line_ending(line)
        match = _ANY_ASSIGN_RE.match(body)
        if match is not None and match.group("name") == "TW_SKIP_ADDITIONAL_FSTAB":
            continue
        output.append(line)

    prefix = "".join(output)
    if prefix and not prefix.endswith(("\n", "\r")):
        prefix += newline
    return prefix + "TW_SKIP_ADDITIONAL_FSTAB := true" + newline


def transform(name: str, text: str) -> str:
    """Transform one supported configuration file without side effects."""
    if name == "BoardConfig.mk":
        return _transform_board_config(text)
    if name == "system.prop":
        return _transform_system_prop(text)
    if name == "twrp_merlin.mk":
        return _transform_twrp_merlin(text)
    raise ValueError("unsupported file name: {!r}".format(name))


def _require_directory(path: Path, label: str) -> None:
    try:
        info = os.lstat(path)
    except OSError as exc:
        raise RecoveryTreeError(
            "{} directory is not accessible: {}: {}".format(label, path, exc)
        ) from exc
    if stat.S_ISLNK(info.st_mode):
        raise RecoveryTreeError(
            "{} must not be a symlink: {}".format(label, path)
        )
    if not stat.S_ISDIR(info.st_mode):
        raise RecoveryTreeError("{} must be a directory: {}".format(label, path))


def _require_regular_file(path: Path, label: str) -> None:
    try:
        info = os.lstat(path)
    except OSError as exc:
        raise RecoveryTreeError(
            "{} is missing or inaccessible: {}: {}".format(label, path, exc)
        ) from exc
    if stat.S_ISLNK(info.st_mode):
        raise RecoveryTreeError(
            "{} must not be a symlink: {}".format(label, path)
        )
    if not stat.S_ISREG(info.st_mode):
        raise RecoveryTreeError(
            "{} must be a regular file: {}".format(label, path)
        )


def _assert_tree_has_no_symlinks(root: Path) -> None:
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as iterator:
                entries = sorted(iterator, key=lambda entry: entry.name)
                for entry in entries:
                    info = entry.stat(follow_symlinks=False)
                    if stat.S_ISLNK(info.st_mode):
                        raise RecoveryTreeError(
                            "tree must not contain symlinks: {}".format(entry.path)
                        )
                    if stat.S_ISDIR(info.st_mode):
                        stack.append(Path(entry.path))
        except OSError as exc:
            raise RecoveryTreeError(
                "cannot scan tree directory {}: {}".format(current, exc)
            ) from exc


def _canonical(path: Path) -> Path:
    return Path(os.path.realpath(os.fspath(path)))


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
    except ValueError:
        return False
    return True


def _reject_overlap(first: Path, second: Path, first_label: str, second_label: str) -> None:
    if _is_within(first, second) or _is_within(second, first):
        raise RecoveryTreeError(
            "{} and {} must not contain one another".format(first_label, second_label)
        )


def _copy_tree(src: Path, dst: Path, transform_targets: List[Path]) -> None:
    try:
        with os.scandir(src) as iterator:
            entries = [
                (entry.name, entry.path, entry.stat(follow_symlinks=False))
                for entry in sorted(iterator, key=lambda entry: entry.name)
            ]
    except OSError as exc:
        raise RecoveryTreeError(
            "cannot read tree directory {}: {}".format(src, exc)
        ) from exc

    for entry_name, entry_path, info in entries:
        if entry_name == ".git":
            continue
        src_child = Path(entry_path)
        dst_child = dst / entry_name
        if stat.S_ISLNK(info.st_mode):
            raise RecoveryTreeError(
                "tree must not contain symlinks: {}".format(src_child)
            )
        if stat.S_ISDIR(info.st_mode):
            os.mkdir(dst_child)
            _copy_tree(src_child, dst_child, transform_targets)
        elif stat.S_ISREG(info.st_mode):
            shutil.copy2(src_child, dst_child, follow_symlinks=False)
            if entry_name in SUPPORTED_FILES:
                transform_targets.append(dst_child)
        else:
            raise RecoveryTreeError(
                "unsupported entry type in tree: {}".format(src_child)
            )


def _read_text(path: Path) -> str:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return handle.read()


def _write_text(path: Path, text: str) -> None:
    info = os.lstat(path)
    mode = stat.S_IMODE(info.st_mode)
    changed_mode = False
    if not (mode & stat.S_IWUSR):
        os.chmod(path, mode | stat.S_IWUSR)
        changed_mode = True
    try:
        with path.open("w", encoding="utf-8", newline="") as handle:
            handle.write(text)
    finally:
        if changed_mode:
            os.chmod(path, mode)


def _find_named_files(root: Path, names: Sequence[str]) -> List[Path]:
    wanted = set(names)
    found: List[Path] = []
    for directory, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [name for name in dirnames if name != ".git"]
        for filename in filenames:
            if filename in wanted:
                found.append(Path(directory) / filename)
    found.sort(key=lambda path: path.relative_to(root).as_posix())
    return found


def _effective_assignments(paths: Sequence[Path]) -> Dict[str, str]:
    values: Dict[str, str] = {}
    for path in paths:
        text = _read_text(path)
        for line in _split_lines(text):
            body, _ = _split_line_ending(line)
            match = _ANY_ASSIGN_RE.match(body)
            if match is None:
                continue
            name = match.group("name")
            operator = match.group("op")
            value = match.group("value").strip()
            if operator == "+=":
                previous = values.get(name, "")
                values[name] = "{}{}".format(
                    previous, (" " + value) if previous and value else value
                )
            elif operator == "?=":
                if name not in values:
                    values[name] = value
            else:
                values[name] = value
    return values


def _validate_device_features(out: Path) -> None:
    board_files = _find_named_files(out, ("BoardConfig.mk",))
    twrp_files = _find_named_files(out, ("twrp_merlin.mk",))
    board_values = _effective_assignments(board_files)
    twrp_values = _effective_assignments(twrp_files)

    checks = (
        ("TARGET_BOARD_PLATFORM", "mt6768", board_values),
        ("BOARD_RECOVERYIMAGE_PARTITION_SIZE", "67108864", board_values),
        ("PRODUCT_DEVICE", "merlin", twrp_values),
    )
    for name, expected, values in checks:
        actual = values.get(name)
        if actual != expected:
            raise RecoveryTreeError(
                "device feature {} must be {!r}, got {!r}".format(
                    name, expected, actual
                )
            )


def prepare_tree(tree: Path, stock: Path, out: Path) -> None:
    """Validate inputs, copy the tree, transform it, and overlay stock files."""
    tree = Path(tree)
    stock = Path(stock)
    out = Path(out)

    if os.path.lexists(out):
        raise RecoveryTreeError("output path already exists: {}".format(out))

    _require_directory(tree, "tree")
    _require_directory(stock, "stock")

    tree_real = _canonical(tree)
    stock_real = _canonical(stock)
    out_real = _canonical(out)
    _reject_overlap(tree_real, stock_real, "tree", "stock")
    _reject_overlap(tree_real, out_real, "tree", "out")
    _reject_overlap(stock_real, out_real, "stock", "out")

    _assert_tree_has_no_symlinks(tree)
    for source_name, relative_destination in _STOCK_ARTIFACTS:
        _require_regular_file(
            tree / relative_destination, "existing prebuilt target"
        )
        _require_regular_file(stock / source_name, "stock input file")

    created = False
    try:
        out.mkdir(parents=True, exist_ok=False)
        created = True

        transform_targets: List[Path] = []
        _copy_tree(tree, out, transform_targets)

        for path in transform_targets:
            original_text = _read_text(path)
            transformed_text = transform(path.name, original_text)
            _write_text(path, transformed_text)
            if _read_text(path) != transformed_text:
                raise RecoveryTreeError(
                    "failed to persist transform for {}".format(path)
                )

        _validate_device_features(out)

        board_config = out / "BoardConfig.mk"
        if board_config.is_file():
            original_text = _read_text(board_config)
            transformed_text = recovery_mounts(original_text)
            if transformed_text != original_text:
                _write_text(board_config, transformed_text)
                if _read_text(board_config) != transformed_text:
                    raise RecoveryTreeError(
                        "failed to persist recovery mounts for {}".format(
                            board_config
                        )
                    )

        for source_name, relative_destination in _STOCK_ARTIFACTS:
            source = stock / source_name
            destination = out / relative_destination
            _require_regular_file(source, "stock input file")
            _require_regular_file(destination, "prebuilt target in new tree")
            destination_info = os.lstat(destination)
            destination_mode = stat.S_IMODE(destination_info.st_mode)
            if not (destination_mode & stat.S_IWUSR):
                os.chmod(destination, destination_mode | stat.S_IWUSR)
            shutil.copy2(source, destination, follow_symlinks=False)
    except BaseException:
        if created:
            shutil.rmtree(out, ignore_errors=True)
        raise


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Prepare a TWRP device tree from local tree and stock files."
    )
    parser.add_argument("tree", type=Path, help="community TWRP source tree")
    parser.add_argument("stock", type=Path, help="directory with stock artifacts")
    parser.add_argument("out", type=Path, help="new output tree (must not exist)")
    args = parser.parse_args(argv)

    try:
        prepare_tree(args.tree, args.stock, args.out)
    except (OSError, ValueError, shutil.Error, RecoveryTreeError) as exc:
        print("recovery_tree.py: error: {}".format(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
