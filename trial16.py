"""Alpha16 trial text generator for the Merlin vendor combo.

Pure functions only: no firmware, device, command, or file operations. The
inherited rc keeps automatic Recovery diagnostics armed; deny_xml only
supplements missing privileged-permission denials and never grants a
permission or edits existing declarations.
"""

import json
import re
import sys

import trial15

_IDENT = re.compile(
    r"[a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)+"
)


def render(kind):
    """Return updated rc, fc, or cil text; '' for other or invalid kinds."""
    if not isinstance(kind, str) or kind not in ("rc", "fc", "cil"):
        return ""
    text = trial15.render(kind)
    return text.replace("merlin-alpha15", "merlin-alpha16").replace(
        "merlin-h15", "merlin-h16"
    )


def deny_xml(pairs):
    """Return deny-permission XML for valid audited [pkg, perm] pairs."""
    if not isinstance(pairs, list) or not pairs:
        return ""
    denied = {}
    for row in pairs:
        if not isinstance(row, list) or len(row) != 2:
            return ""
        pkg, perm = row
        if not isinstance(pkg, str) or not isinstance(perm, str):
            return ""
        if not _IDENT.fullmatch(pkg) or not _IDENT.fullmatch(perm):
            return ""
        denied.setdefault(pkg, set()).add(perm)
    lines = ["<permissions>"]
    for pkg in sorted(denied):
        lines.append('    <privapp-permissions package="{}">'.format(pkg))
        for perm in sorted(denied[pkg]):
            lines.append('        <deny-permission name="{}"/>'.format(perm))
        lines.append("    </privapp-permissions>")
    lines.append("</permissions>")
    return "\n".join(lines) + "\n"


def main():
    """Write render(kind) or deny XML; exit 1 on invalid or empty output."""
    kind = sys.argv[1] if len(sys.argv) > 1 else ""
    if kind == "deny":
        try:
            pairs = json.loads(sys.stdin.read())
        except ValueError:
            sys.exit(1)
        text = deny_xml(pairs)
    else:
        text = render(kind)
    if not text:
        sys.exit(1)
    sys.stdout.write(text)


if __name__ == "__main__":
    main()
