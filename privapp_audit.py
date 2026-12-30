"""Offline SDK 30 privileged-permission audit for ONE preinstalled partition.

Use the installed framework-res.apk xmltree for every partition. Supply the
APK permission dumps and XML declarations for just one partition at a time.
Review all results against device logs before preparing any policy changes.
This tool never grants permissions.
"""

import json
import re
import sys
import xml.etree.ElementTree as ET

_PKG = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+")
_ELEM = re.compile(r"^\s*E:")
_PERM_ELEM = re.compile(r"^\s*E:\s+permission(?:\s|\(|$)")
_NAME = re.compile(r':name\(0x01010003\)=\s*"([^"]*)"')
_LEVEL_KEY = ":protectionLevel(0x01010009)="
_LEVEL = re.compile(r"(0[xX][0-9a-fA-F]+|[0-9]+)(?:\s.*)?$")
_USES = re.compile(r"^uses-permission(?:-sdk-23)?:\s*name=(['\"])([^\s'\"]+)\1(.*)$")
_MAX = re.compile(r"""^maxSdkVersion=(['"]?)([0-9]+)\1$""")

def _level(line):
    """Integer of a :protectionLevel value, else ValueError.
    SDK 30 aapt2 xmltree writes one hex or decimal integer after '='; only a
    whitespace-separated annotation may follow it.  String flags, complex
    expressions and the old aapt "(type ...)" form are unsupported input."""
    match = _LEVEL.match(line.split(_LEVEL_KEY, 1)[1].strip())
    if match is None: raise ValueError("malformed protectionLevel")
    text = match.group(1)
    return int(text, 16) if text[:2].lower() == "0x" else int(text, 10)

def _privileged(framework):
    """Names whose level has bit 0x10 or a low nibble of 3; no level is normal."""
    if not isinstance(framework, str): raise ValueError("framework must be text")
    found, active, name, level = set(), False, "", None
    declarations = 0
    for line in framework.splitlines() + ["E:"]:
        if _ELEM.match(line):
            if active:
                if not name:
                    raise ValueError("missing permission name")
                declarations += 1
                if level is not None and (level & 0x10 or (level & 0x0F) == 3):
                    found.add(name)
            active, name, level = bool(_PERM_ELEM.match(line)), "", None
            continue
        if not active: continue
        match = _NAME.search(line)
        if match: name = match.group(1)
        if _LEVEL_KEY in line: level = _level(line)
    if not declarations:
        raise ValueError("no framework permission declarations")
    return found

def _requests(apps):
    if not isinstance(apps, list): raise ValueError("apps must be a list")
    requests = set()
    for blob in apps:
        if not isinstance(blob, str): raise ValueError("app dump must be text")
        package = None
        for raw in blob.splitlines():
            line = raw.strip()
            if not line: continue
            if line.startswith("package:"):
                value = line[len("package:"):].strip()
                if not _PKG.fullmatch(value): raise ValueError("unrecognized package name")
                if package is not None and package != value: raise ValueError("multiple packages")
                package = value
                continue
            if line.startswith("permission: "):
                continue  # Declared by the app, not requested.
            match = _USES.match(line)
            if not match: raise ValueError("unrecognized app dump line")
            if package is None: raise ValueError("unrecognized package name")
            tail = match.group(3).strip()
            if tail:
                limit = _MAX.match(tail)
                if not limit: raise ValueError("malformed maxSdkVersion")
                if int(limit.group(2)) < 30: continue
            requests.add((package, match.group(2)))
        if package is None: raise ValueError("unrecognized package name")
    return requests

def _tag(elem):
    return elem.tag.rsplit("}", 1)[-1]

def _declared(xmls):
    if not isinstance(xmls, list): raise ValueError("xmls must be a list")
    handled = set()
    for text in xmls:
        if not isinstance(text, str): raise ValueError("XML input must be text")
        try: root = ET.fromstring(text)
        except (ET.ParseError, LookupError) as exc: raise ValueError("malformed XML") from exc
        for node in root:
            if _tag(node) != "privapp-permissions": continue
            package = node.get("package")
            if not package or not _PKG.fullmatch(package):
                raise ValueError("unrecognized XML package name")
            for child in node:
                if _tag(child) in ("permission", "deny-permission"):
                    permission = child.get("name")
                    if not permission or not permission.strip():
                        raise ValueError("malformed XML permission name")
                    handled.add((package, permission))
    return handled

def missing(framework, apps, xmls):
    privileged = _privileged(framework)
    requested = _requests(apps)
    handled = _declared(xmls)
    gaps = {(pkg, perm) for pkg, perm in requested if perm in privileged}
    return [[pkg, perm] for pkg, perm in sorted(gaps - handled)]

def main():
    try:
        data = json.load(sys.stdin)
        if not isinstance(data, dict): raise ValueError("input must be a JSON object")
        result = missing(data.get("framework"), data.get("apps"), data.get("xmls"))
    except ValueError as exc:
        sys.stderr.write("error: {}\n".format(exc))
        return 1
    print(json.dumps(result))
    return 0

if __name__ == "__main__": sys.exit(main())
