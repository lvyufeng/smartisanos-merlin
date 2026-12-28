"""Compare VINTF system SDK and vendor NDK versions; does not replace checkvintf."""

from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET

_FIELDS = ("system-sdk", "vendor-ndk")
_INTEGER_RE = re.compile(r"[0-9]+")


def _parse_xml(text: str, label: str) -> ET.Element:
    """Parse XML text and turn parser failures into ValueError."""
    if not isinstance(text, str):
        raise ValueError(f"{label} must be an XML string")
    try:
        return ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"invalid XML in {label}: {exc}") from exc


def _validated_root(
    text: str, label: str, expected_tag: str, expected_type: str
) -> ET.Element:
    """Return the root after checking the required element and type attribute."""
    root = _parse_xml(text, label)
    if root.tag != expected_tag or root.get("type") != expected_type:
        raise ValueError(
            f"{label} must have root <{expected_tag}> with type={expected_type!r}"
        )
    return root


def _direct_versions(root: ET.Element, field: str) -> set[int]:
    """Collect direct field/version integers from one VINTF root element."""
    values: set[int] = set()
    for section in root.findall(field):
        for version in section.findall("version"):
            if len(version) != 0:
                raise ValueError(f"<{field}/version> must contain only an integer")
            raw = version.text
            if raw is None:
                raise ValueError(f"<{field}/version> is empty")
            text = raw.strip()
            if not _INTEGER_RE.fullmatch(text):
                raise ValueError(f"<{field}/version> is not a positive integer: {raw!r}")
            value = int(text)
            if value <= 0:
                raise ValueError(f"<{field}/version> is not a positive integer: {raw!r}")
            values.add(value)
    return values


def missing(frameworks: list[str], matrix: str) -> dict[str, list[int]]:
    """Return matrix versions absent from the union of framework manifests.

    Only direct system-sdk/version and vendor-ndk/version children are read.
    The matrix is the device compatibility matrix (root compatibility-matrix,
    type device); each framework is a framework manifest (root manifest,
    type framework). Invalid input raises ValueError; this does not replace checkvintf.
    """
    if not isinstance(frameworks, list) or any(
        not isinstance(item, str) for item in frameworks
    ):
        raise ValueError("frameworks must be a list of XML strings")
    if not isinstance(matrix, str):
        raise ValueError("matrix must be an XML string")

    # Union the versions declared by all framework manifest fragments.
    available = {field: set() for field in _FIELDS}
    for index, xml_text in enumerate(frameworks):
        root = _validated_root(
            xml_text, f"framework manifest[{index}]", "manifest", "framework"
        )
        for field in _FIELDS:
            available[field].update(_direct_versions(root, field))

    # Device compatibility matrix versions are required on the framework side.
    matrix_root = _validated_root(
        matrix, "device compatibility matrix", "compatibility-matrix", "device"
    )
    result: dict[str, list[int]] = {}
    for field in _FIELDS:
        required = _direct_versions(matrix_root, field)
        result[field] = sorted(required - available[field])
    return result


def _read_text(path: str) -> str:
    """Read a UTF-8 XML file from disk."""
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def main(argv: list[str] | None = None) -> int:
    """Run the CLI: MATRIX followed by one or more MANIFEST files."""
    parser = argparse.ArgumentParser(
        description="Check VINTF system-sdk and vendor-ndk versions."
    )
    parser.add_argument("matrix", metavar="MATRIX")
    parser.add_argument("manifests", metavar="MANIFEST", nargs="+")
    args = parser.parse_args(argv)

    try:
        matrix_text = _read_text(args.matrix)
        framework_texts = [_read_text(path) for path in args.manifests]
        result = missing(framework_texts, matrix_text)
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"interfaces.py: error: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(result))
    return 0 if all(not versions for versions in result.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
