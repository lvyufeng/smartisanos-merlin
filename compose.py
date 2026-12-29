#!/usr/bin/env python3
"""Compose the R2 system tree on an expanded, disposable merlin ext4 image."""
import argparse
import hashlib
import os
import re
from pathlib import Path
import shutil
import subprocess
from ciltrim import trim

# Omit implementations for Qualcomm hardware. Keep the Java APIs in the boot classpath.
OMIT = {
    "priv-app/" + name for name in (
        "com.qualcomm.location", "ims", "qcrilmsgtunnel", "com.qualcomm.qti.services.systemhelper",
        "WfdService", "seccamservice", "xrvdservice",
    )
} | {
    "app/" + name for name in (
        "QtiTelephonyService", "QCC", "QCC-AUTHMGR", "QTIDiagServices",
        "imssettings", "DynamicDDSService", "uceShimService", "WigigTetheringRRO",
    )
} | {
    "etc/init/" + name for name in (
        "com.qualcomm.qti.sigma_miracast@1.0-service.rc", "init.qti.bt.logger.rc",
        "qspmsvc.rc", "qvrd_ext.rc", "sxrd_ext.rc",
        "vendor.qti.hardware.qccsyshal@1.0-service.rc", "wfdservice.rc",
    )
}


def excluded(rel):
    return any(rel == prefix or rel.startswith(prefix + "/") for prefix in OMIT)


def merlin_media_profiles(text):
    # R2 lists a missing vendor profile XML twice; merlin only ships the V1_0 file.
    old = "media.settings.xml=/vendor/etc/media_profiles_vendor.xml"
    new = "media.settings.xml=/vendor/etc/media_profiles_V1_0.xml"
    lines = re.split(r"(\r\n|\n|\r)", text)
    for i in range(0, len(lines), 2):
        if lines[i] == old:
            lines[i] = new
    return "".join(lines)


def plain(path):
    if path != path.resolve(strict=True):
        raise ValueError(f"unexpected symlink in {path}")
    return path


def cp(src, dst):
    if os.path.lexists(dst):
        raise FileExistsError(dst)
    subprocess.run(["cp", "-a", "--", src, dst], check=True)


def copy_ext(src, dst, rel=""):
    if not rel or any(x.startswith(rel + "/") for x in OMIT):
        plain(src)
        dst.mkdir()
        for child in sorted(src.iterdir()):
            name = (rel + "/" + child.name).lstrip("/")
            if child.name != "lost+found" and not excluded(name):
                copy_ext(child, dst / child.name, name)
        st = src.stat()
        os.chown(dst, st.st_uid, st.st_gid)
        shutil.copystat(src, dst)
    else:
        cp(src, dst)
    for key in ("security.selinux", "security.capability"):
        if key in os.listxattr(src, follow_symlinks=False):
            if os.getxattr(src, key, follow_symlinks=False) != os.getxattr(dst, key, follow_symlinks=False):
                raise ValueError(f"{key} lost on {rel}")


def tighten(base, layer, count):
    pol = plain(base / "etc/selinux")
    cil = plain(pol / (layer + "_sepolicy.cil"))
    mapping = plain(pol / "mapping/30.0.cil")
    digest = plain(pol / (layer + "_sepolicy_and_mapping.sha256"))
    text = cil.read_text()
    out = trim(text, layer)
    if text.count("\n") - out.count("\n") != count:
        raise ValueError(f"unknown {layer} policy")
    cil.write_text(out)
    digest.write_text(hashlib.sha256(cil.read_bytes() + mapping.read_bytes()).hexdigest() + "\n")


def compose(root, ext, stock, adb=False):
    paths = (root, ext, stock)
    if len(set(paths)) != 3 or any(x in y.parents for x in paths for y in paths):
        raise ValueError("need three disjoint mounts")
    for path in paths:
        if path == Path("/") or not path.is_absolute() or not plain(path).is_mount():
            raise ValueError(f"not a dedicated mount: {path}")
        if bool(os.statvfs(path).f_flag & os.ST_RDONLY) != (path != root):
            raise ValueError("only the working copy may be writable")
    system = plain(root / "system")
    stub, target = plain(root / "system_ext"), system / "system_ext"
    if os.readlink(target) != "/system_ext" or any(stub.iterdir()):
        raise ValueError("unexpected R2 layout")
    if os.readlink(stock / "system_ext") != "/system/system_ext":
        raise ValueError("unexpected merlin layout")
    if "ro.product.system.device=merlin\n" not in plain(stock / "system/build.prop").read_text():
        raise ValueError("wrong target")
    plain(ext / "priv-app/SmartisanSystemUI/SmartisanSystemUI.apk")
    plain(system / "priv-app/LauncherSmartisanNew/LauncherSmartisanNew.apk")
    target.unlink()
    stub.rmdir()
    copy_ext(ext, target)
    cp(stock / "system_ext", stub)
    if not os.path.lexists(root / "cust"):
        cp(plain(stock / "cust"), root / "cust")
    cp(plain(stock / "system/system_ext/etc/init/hw"), plain(target / "etc/init") / "hw")
    tighten(system, "plat", 2)
    tighten(target, "system_ext", 9)
    prop = plain(system / "build.prop")
    text = prop.read_text()
    for key, value in (
        ("ro.build.product", "merlin"),
        ("ro.smartisan.version", "8.5.3-202207181710-user-drw"),
        ("ro.modversion", "8.5.3-202207181710-user-drw"),
    ):
        if not any(line.startswith(key + "=") for line in text.splitlines()):
            text = text.rstrip("\n") + "\n" + key + "=" + value + "\n"
    text = merlin_media_profiles(text)
    prop.write_text(text)
    if adb:
        default = plain(system / "etc/prop.default")
        text = default.read_text()
        if "ro.adb.secure=1\n" not in text or "persist.sys.usb.config=none\n" not in text:
            raise ValueError("unknown USB defaults")
        default.write_text(text.replace("persist.sys.usb.config=none\n", "persist.sys.usb.config=adb\n"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "ext", "stock"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--apply", action="store_true", required=True)
    parser.add_argument("--adb", action="store_true", help="request USB debugging with Android host authentication")
    args = parser.parse_args()
    compose(args.root, args.ext, args.stock, args.adb)
