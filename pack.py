#!/usr/bin/env python3
"""Assemble an experimental merlin super and AVB chain. Never contacts a device."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
from layout import parse_layout, _report, _image


def run(*argv, capture=False):
    print("running", argv[0], argv[1], flush=True)
    return subprocess.run(argv, check=True, stdout=subprocess.PIPE if capture else None).stdout


def acceptable_fsck(code: int) -> bool:
    return code in (0, 1)


def chain_path(name: str) -> str:
    """Return the public key filename for a chained AVB partition."""
    if name == "vbmeta_system":
        return "system.avbpubkey"
    return name + ".avbpubkey"


def requires_erase(size: int, fs_size: int, magic: bytes) -> bool:
    """Return True only when the image has an old AVB footer past its ext4 filesystem."""
    if (isinstance(size, bool) or not isinstance(size, int)
            or isinstance(fs_size, bool) or not isinstance(fs_size, int)):
        raise ValueError("image sizes must be integers")
    if size < 0 or fs_size < 0:
        raise ValueError("image sizes must be non-negative")
    if not isinstance(magic, (bytes, str)) or len(magic) != 4:
        raise ValueError("footer magic must be 4 bytes")
    if size < fs_size:
        raise ValueError("image is shorter than its ext4 filesystem")
    if magic in (b"AVBf", "AVBf"):
        if size == fs_size:
            raise ValueError("AVB footer magic inside filesystem")
        return True
    if size == fs_size:
        return False
    raise ValueError("trailing data without AVB footer")


def public_key(image):
    """Read a chained image's embedded AVB public key, including images with a footer."""
    with image.open("rb") as f:
        f.seek(-64, 2)
        footer = f.read(64)
        off = struct.unpack_from(">Q", footer, 20)[0] if footer[:4] == b"AVBf" else 0
        f.seek(off)
        hdr = f.read(256)
        if hdr[:4] != b"AVB0" or struct.unpack_from(">I", hdr, 120)[0] != 0:
            raise ValueError("expected a verified AVB header with flags 0")
        auth = struct.unpack_from(">Q", hdr, 12)[0]
        pos, length = struct.unpack_from(">QQ", hdr, 64)
        f.seek(off + 256 + auth + pos)
        key = f.read(length)
        if length not in (520, 1032) or len(key) != length:
            raise ValueError("unexpected AVB public key")
        return key


def pack(stock, tree, product, ops, keys, dest):
    budget = parse_layout(ops.read_text())
    if budget != dict(main=7514095616, system=4469026816, vendor=852410368, product=248840192):
        raise ValueError("not the tested merlin R layout")
    dest.mkdir(mode=0o700)
    for part in ("boot", "vbmeta_vendor", "recovery", "dtbo", "vendor"):
        f = stock / (part + ".img")
        if f.is_symlink() or not f.is_file():
            raise ValueError(part)
        shutil.copyfile(f, dest / f.name)
    for part, src in (("system", tree), ("product", product)):
        f = dest / (part + ".img")
        shutil.copyfile(src, f)
        if part == "product":
            info = _image(f)
            with f.open("rb") as stream:
                stream.seek(-64, 2)
                footer = stream.read(64)
            if len(footer) != 64:
                raise ValueError("truncated AVB footer")
            if requires_erase(info["byte_size"], info["fs_length"], footer[:4]):
                run("avbtool", "erase_footer", "--image", f)
        args = ["--partition_size", str(budget[part]), "--hash_algorithm", "sha256", "--fec_num_roots", "2"]
        maximum = int(run("avbtool", "add_hashtree_footer", *args, "--calc_max_image_size", capture=True))
        run("e2fsck", "-fn", f)
        if f.stat().st_size > maximum:
            if maximum % 4096:
                raise ValueError("unexpected alignment")
            proc = subprocess.run(("e2fsck", "-f", "-p", f))
            if not acceptable_fsck(proc.returncode):
                raise subprocess.CalledProcessError(proc.returncode, proc.args)
            run("resize2fs", f, str(maximum // 4096))
            run("e2fsck", "-fn", f)
        run("avbtool", "add_hashtree_footer", "--image", f, "--partition_name", part, *args,
            "--prop", f"com.android.build.{part}.os_version:11",
            "--prop", f"com.android.build.{part}.security_patch:2022-06-10")
    print(_report(str(dest), budget), flush=True)
    signing = ["avbtool", "make_vbmeta_image", "--algorithm", "SHA256_RSA4096", "--padding_size", "4096"]
    run(*signing, "--key", keys / "system.pem", "--output", dest / "vbmeta_system.img",
        "--include_descriptors_from_image", dest / "product.img",
        "--include_descriptors_from_image", dest / "system.img")
    chain_args = []
    verify_chain_args = []
    for name, slot in [("recovery", 1), ("vbmeta_system", 2), ("vbmeta_vendor", 4), ("boot", 3)]:
        if name == "vbmeta_system":
            path = keys / chain_path(name)
        else:
            path = dest / chain_path(name)
            path.write_bytes(public_key(stock / (name + ".img")))
        chain_args += ["--chain_partition", f"{name}:{slot}:{path}"]
        verify_chain_args += ["--expected_chain_partition", f"{name}:{slot}:{path}"]
    run(*signing, "--key", keys / "root.pem", "--rollback_index", "1",
        "--output", dest / "vbmeta.img", *chain_args)
    run("avbtool", "verify_image", "--image", dest / "vbmeta.img", "--key", keys / "root.pem",
        *verify_chain_args)
    run("avbtool", "verify_image", "--image", dest / "vbmeta_system.img", "--key", keys / "system.pem")
    for name in ("recovery", "vbmeta_vendor", "boot"):
        run("avbtool", "verify_image", "--image", dest / (name + ".img"))
    lp = ["lpmake", "--sparse", "--metadata-size", "65536", "--metadata-slots", "2",
          "--super-name", "super", "--device", "super:7516192768", "--group", f"main:{budget['main']}"]
    for name in ("system", "vendor", "product"):
        lp += ["--partition", f"{name}:readonly:{budget[name]}:main",
               "--image", f"{name}={dest / (name + '.img')}"]
    run(*lp, "--output", dest / "super.img")
    with (dest / "SHA256SUMS").open("x") as output:
        for file in sorted(dest.glob("*.img")):
            with file.open("rb") as stream:
                print(hashlib.file_digest(stream, "sha256").hexdigest(), " " + file.name, file=output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("stock", "tree", "product", "ops", "keys", "dest"):
        parser.add_argument(name, type=Path)
    os.umask(0o077)
    pack(**vars(parser.parse_args()))
