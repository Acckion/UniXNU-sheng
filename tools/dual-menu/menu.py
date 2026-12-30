#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Build or verify the sheng two-entry boot menu from local inputs only."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from types import SimpleNamespace

import menu_payload as payload
from menu_payload import MIB, require, sha

HERE = Path(__file__).resolve().parent
SOURCE = "1a7620e16d9ac5560080680d4a5de183dd4ab289"
PATCH = "01279a72c5dcfd5471d62dc753860929252a1cd5244340f2df2fef2f868e198e"
RUNTIME = "061d6335a55f3d7bc55cc5984406cf458cff5c009fa2a07fd0af67c1166e4f9d"
DEPS = {
    "lib/CrDK": "b6c3335136b7f6b28271917de11e8f11982975fc",
    "lib/picolibc": "f7edb0869e64b9d687f46961adeef7154921fe92",
    "third_party/lvgl": "7f07a129e8d77f4984fff8e623fd5be18ff42e74",
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checked_output(path):
    path = path.expanduser().absolute()
    require(not path.exists() and not path.is_symlink(), f"output exists: {path}")
    require(not path.resolve().is_relative_to(HERE.parents[1]), "put private outputs outside the repository")
    require(path.parent.is_dir(), f"missing output directory: {path.parent}")
    return path


def export(tree, revision, destination, *names):
    """Use exactly the selected committed files, including when the checkout has local edits."""
    destination.mkdir(parents=True, exist_ok=True)
    command = ["git", "--no-replace-objects", "-C", str(tree), "archive", revision, "--", *names]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as proc:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as archive:
            archive.extractall(destination, filter="data")
        require(proc.wait() == 0, f"git archive failed for {revision}")


def build_runtime(args, work):
    patch = HERE / "kshim-dual.patch"
    require(digest(patch) == PATCH, "unexpected menu patch")
    destination = checked_output(args.out)
    src = work / "src"
    export(args.kshim, SOURCE, src, "config/sheng_ipados_defconfig", "vendor/kshim")
    for subdir, rev in DEPS.items():
        origin = ((args.deps or args.kshim / "vendor/kshim") / subdir).resolve()
        target = src / "vendor/kshim" / subdir
        if subdir == "lib/CrDK":
            # Upstream checks HEAD and runs git archive itself. Its patches target only the build tree.
            actual = subprocess.check_output(["git", "-C", origin, "rev-parse", "HEAD"], text=True)
            require(actual.strip() == rev, "CrDK revision mismatch")
            target.symlink_to(origin, target_is_directory=True)
        else:
            export(origin, rev, target)
    subprocess.run(["git", "apply", "--no-index", "--whitespace=nowarn", str(patch)],
                   cwd=src, check=True)
    config = importlib.util.find_spec("kconfiglib")
    require(config and config.origin, "install kconfiglib in the selected Python environment")
    prefix = str(args.toolchain.resolve() / "aarch64-none-elf-")
    # The pinned validator expects this name even with a bare-metal compiler.
    (work / "aarch64-linux-gnu-nm").symlink_to(prefix + "nm")
    env = dict(os.environ, SOURCE_DATE_EPOCH="1798156800", USER="local", HOSTNAME="localhost",
               TMPDIR=str(work), PYTHONPATH=str(Path(config.origin).parent),
               PYTHONDONTWRITEBYTECODE="1", CMAKE_POLICY_VERSION_MINIMUM="3.5",
               KSHIM_TOOLCHAIN_PREFIX=prefix, CXX=prefix + "g++",
               PATH=os.pathsep.join([str(work), str(Path(sys.executable).parent),
                                     str(args.toolchain.resolve()), os.environ["PATH"]]))
    out = work / "runtime"
    cmd = [sys.executable, "vendor/kshim/tools/build_runtime.py", "--config",
           "config/sheng_ipados_defconfig", "--out", str(out), "--jobs", str(args.jobs)]
    try:
        subprocess.run(cmd, cwd=src, env=env, check=True, stdout=sys.stderr)
    except subprocess.CalledProcessError:
        for log in ("configure.log", "build.log"):
            if (out / log).exists():
                print((out / log).read_text(errors="replace")[-1800:], file=sys.stderr)
        raise
    data = out / "kShimC.bin"
    require(data.stat().st_size == 4194304 and digest(data) == RUNTIME,
            "runtime differs from the reviewed solid-background build")
    with destination.open("xb") as dest, data.open("rb") as source:
        shutil.copyfileobj(source, dest)
    require(digest(destination) == RUNTIME, "runtime copy mismatch")
    return dict(revision=SOURCE, patch_sha256=PATCH, runtime_sha256=RUNTIME,
                dependencies=DEPS, bytes=data.stat().st_size, device_tested=False)


# Verified sheng HyperOS 4.0.4.0.XNXCNXM input profile and matching boot container.
STOCK = {96 * MIB: "687e0ae27ee3bbc1ff7d747edb8d5ed125008cd6a6289dcb5345b94e970046d3",
         192 * MIB: "6d525db3c1fa0586ef5cb266d0814f6447f823fc228e66b7b5a628b34b890687"}
# 16 KiB XNU uses TTBR1 L2 blocks of 32 MiB. BootShim + FD have the same
# length in AS1/R2, so neither a successful FAT check nor the geometry of
# the kShim manifest can distinguish the old 2 MiB loader from this one.
UEFI = "e69dd63be4ba60c205e45cfac74958e45834d88d2842413ff981ea46f2d09c3f"
LEGACY_UEFI = "d835825e7d0cac642e2ccc27382bf4e4c3bc5958eb1c4e6fcaffbbe15d53fde3"
BOOTSHIM = "f7ee5e091c70ece86710bcc99256974a66b41134b5b07d77ceea2cfa9f758d16"
FD = "8a316a1ef67ebbed554e87bde6c4d56586cf8ed10733489448dea808d543cc91"
DARWIN_BOOT = "e27fa7b0708023282b7bc9850e2b913efe96b51c"
DARWIN_BOOT_PE = "e4594d1d3999261a1d57a1080ba9c2f04da9af3f31aa86c1bf74444a131b27db"
# Same BootShim, DTB, 16 KiB / 32 MiB DarwinBoot source. New platform SEC
# and 16 GiB descriptors from uefi-sheng f8cd578. The earlier tuple remains
# usable for exact historical verification and rollback, never for 10 GiB releases.
UEFI_16G = "61b80a5c84d82c84840fa0621039b690697fcba943176444f918438bdbe7a692"
FD_16G = "ae63ac9668e4c332229be0a3bc859028301e495f8607c785f547d8149e998573"
PE_16G = "bf2ef92644333f7d2df94804d9c8f9bbc2edb16604e10949b017de2f6253b1cc"
LOADERS = {UEFI: (FD, DARWIN_BOOT_PE), UEFI_16G: (FD_16G, PE_16G)}
DONOR_DTB = "508c3ab6e62f06f093c921a4a3ff40691b41d0ae3ca731ebbe253bbfa452831c"
MENU_DTB = "6ef01d8c2467955f0e4412e6c41967ea66b993b729416e7a3884515a85ce680b"
# K2 and AS1 have identical manifest bytes after normalizing the initrd length.
# The iPadOS-first profile changes just the u32 default_entry at offset 12.
# Each profile pins all flags, offsets, timeout and original Android words.
MANIFEST = {
    "android": "37e453236142dd93336fc31b528ff42a3ae0be5fe0bc598844ef9602f38d456a",
    "ipados": "46675f3a39f3d808fc6e20f5372a1b7b6014e1292a9e07122d5f8798998340c5",
}
BRANCH = "f0dc89ce2fbde227b54d651490829e8cab016b23a2cfe5ab52dc8ca2f9629541"
SLOT, LIMIT, PAGE = 192 * MIB, 176 * MIB, 4096
INITRD, MANIFEST_BYTES = 56623104, 396
MAX_BLOB = (LIMIT - PAGE - INITRD - MANIFEST_BYTES) & ~7


def toolkit(kshim, work):
    src = work / "kshim"
    export(kshim, SOURCE, src, "tools/make_ipados_boot.py", "tools/compress_initrd_lz4.py",
           "tools/repack_fat32.py", "packer", "vendor/packer")
    sys.path.insert(0, str(src / "tools"))
    import make_ipados_boot as upstream
    import compress_initrd_lz4 as codec
    import repack_fat32 as fat
    return SimpleNamespace(src=src, upstream=upstream, boot=upstream.bootimg, codec=codec,
                           manifest=upstream.manifest, fat=fat)


def check_loader(raw):
    require(len(raw) == 0x3000C0 and raw[56:60] == b"ARM\x64" and
            struct.unpack_from("<QQ", raw, 8) == (0xA7100000, len(raw)), "wrong sheng BootShim header")
    identity = sha(raw)
    require(identity != LEGACY_UEFI, "2 MiB DarwinBoot in a 16 KiB XNU build, use the 32 MiB loader")
    require(identity in LOADERS and sha(raw[:192]) == BOOTSHIM and sha(raw[192:]) == LOADERS[identity][0],
            "unqualified sheng firmware or BootShim")
    return identity


def prepare_loader(uefi, dtb, new_fd, has_payload):
    require(sha(dtb) == DONOR_DTB, "unknown appended DTB")
    if new_fd is not None:
        # A previous same-board v0 file can supply just the shim and FDT.
        # Never silently combine an older FAT with another loader.
        require(has_payload, "--uefi-fd also requires a separately verified --payload")
        require(sha(uefi) in (*LOADERS, LEGACY_UEFI) and sha(uefi[:192]) == BOOTSHIM,
                "unrecognized donor for sheng firmware replacement")
        require(new_fd.is_file() and new_fd.stat().st_size == 0x300000, "wrong firmware volume size")
        uefi = uefi[:192] + new_fd.read_bytes()
    check_loader(uefi)
    return uefi


def inputs(tool, args, work):
    size = args.stock_boot.stat().st_size
    require(size in STOCK, "expected a stock 96 MiB image or 192 MiB B-slot backup")
    original = args.stock_boot.read_bytes()
    require(sha(original) == STOCK[size], "wrong HyperOS base or modified stock boot")
    stock = tool.boot.parse(original)
    require(len(stock["kernel"]) == 47643136 and stock["page_size"] == PAGE, "wrong Android layout")
    require(args.ipados_boot.stat().st_size <= SLOT, "iPadOS donor too large")
    donor = tool.boot.parse(args.ipados_boot.read_bytes())
    require(donor["version"] == 0, "expected a UniXNU v0 boot image")
    uefi, dtb = tool.upstream.extract.gunzip(donor["kernel"])
    uefi = prepare_loader(uefi, dtb, args.uefi_fd, args.payload is not None)
    files, inventory, payload_sha = payload.load_input(tool, donor, args, work)
    args_xnu = tomllib.loads(files[payload.CONFIG].decode())["entry"][0]["args"].split()
    tags = [v for v in args_xnu if v.startswith("build-tag=")]
    require(len(tags) == 1, "missing or conflicting release tag")
    extended = tags[0] in ("build-tag=dual-r18", "build-tag=dual-r19", "build-tag=dual-r20", "build-tag=dual-r22",
                           "build-tag=dual-c22", "build-tag=dual-r23", "build-tag=dual-p23",
                           "build-tag=dual-s23", "build-tag=dual-d23", "build-tag=dual-r24",
                           "build-tag=dual-r25", "build-tag=dual-f25", "build-tag=dual-u25", "build-tag=dual-b25",
                           "build-tag=dual-g25", "build-tag=dual-t25", "build-tag=dual-r26",
                           "build-tag=dual-b26", "build-tag=dual-c26")
    require((sha(uefi) == UEFI_16G) == extended, "payload and RAM SKU differ")
    if extended:
        require([v for v in args_xnu if v.startswith("window-auto=")] == ["window-auto=0"],
                "10 GiB releases require a fixed memory window")
        # Also check the actual handoff properties when menu.py is used alone.
        import runpy
        scripts = HERE.parents[1] / "scripts"
        before = sys.path[:]
        try:
            sys.path.insert(0, str(scripts))
            pack = runpy.run_path(str(scripts / "pack-sheng-dual.py"))
            tree = pack["read_adt"](files[payload.KERNEL + ".adt"])
            pack["check_memory"](tree)
            pack["check_integrated_payload"](files[payload.KERNEL], tree, tags[0].partition("=")[2])
            if tags[0].partition("=")[2] in pack["refresh"].MODES:
                pack["refresh"].profile(args_xnu)
                pack["refresh"].check_display({}, tree)
        finally:
            sys.path[:] = before
    return stock, uefi, dtb, files, inventory, payload_sha


BOOT_ITEMS = {"android": ("Image-00", 0, "Android"), "ipados": ("Image-01", 1, "iPadOS 27")}


def menu_default(target):
    require(target in BOOT_ITEMS, "unsupported menu default")
    return BOOT_ITEMS[target]


def assemble(tool, stock, uefi, dtb, files, runtime, work, target):
    require(runtime.stat().st_size == 4 * MIB and digest(runtime) == RUNTIME, "wrong menu runtime")
    blob = payload.compact(tool, files, work)
    require(len(blob) <= MAX_BLOB, "compressed initrd exceeds the tested layout")
    with tempfile.TemporaryDirectory(dir=work) as path:
        stage = Path(path)
        for name, data in (("android", stock["kernel"]), ("uefi", uefi),
                           ("initrd", blob), ("runtime", runtime.read_bytes())):
            (stage / name).write_bytes(data)
        tool.upstream.patch_sheng_dtb(dtb, str(stage / "dtb"), initrd_index=3)
        require(digest(stage / "dtb") == MENU_DTB, "unexpected handoff DTB")
        names = {name: name for name in ("android", "uefi", "dtb", "packed")}
        options = SimpleNamespace(runtime="runtime", default_section=menu_default(target)[0], timeout_ms=5000,
                                  entry_name="iPadOS 27", fat32="initrd", deepin_boot=None)
        ini = stage / "pack.ini"
        tool.upstream.write_pack_ini(str(ini), options, names)
        config = ini.read_text()
        require(config.count("Align = 20") == 1, "unexpected upstream UEFI alignment")
        # 1 MiB alignment would move the DTB into the +54 MiB decompression window.
        ini.write_text(config.replace("Align = 20", "Align = 16"))
        cmds = (["cmake", "-S", tool.src / "vendor/packer", "-B", "build", "-G", "Ninja",
                 "-DBUILD_SHIMS=OFF", "-DCMAKE_BUILD_TYPE=Release"],
                ["cmake", "--build", "build", "--target", "MultiBootKernelPatcher"],
                ["build/MultiBootKernelPatcher", "pack.ini"])
        for cmd in cmds:
            subprocess.run(cmd, cwd=stage, stdout=subprocess.DEVNULL, check=True)
        packed = (stage / "packed").read_bytes()
        options.fat32 = str(stage / "initrd")
        tool.upstream.verify_packed(packed, stock, {k: str(stage / v) for k, v in names.items()}, options)
        return tool.boot.build(stock, packed)


def verify_header(tool, image, stock, target, expected_loader=None):
    require(len(image) <= LIMIT or len(image) == SLOT, "unknown outer image size")
    boot = tool.boot.parse(image)
    kernel = boot["kernel"]
    length = (PAGE + len(kernel) + PAGE - 1) & -PAGE
    require(length <= LIMIT and (len(image) == length or len(image) == SLOT)
            and not any(memoryview(image)[length:]), "bad menu size or nonzero slot padding")
    require(tool.boot.build(stock, kernel) == memoryview(image)[:length],
            "Android boot header, ramdisk or padding mismatch")
    table = tool.manifest.parse(kernel)
    end = table["manifest_offset"]
    require(table["version"] == "0.1" and table["manifest_size"] == MANIFEST_BYTES
            and end + MANIFEST_BYTES == table["image_size"] == len(kernel)
            and table["default_entry"] == menu_default(target)[1] and table["timeout_ms"] == 5000,
            "unexpected manifest size, default or timeout")
    entries = table["entries"]
    require([e["name"] for e in entries] ==
            ["Android", "iPadOS 27", "sheng-dtb", "initrd", "Attached Shim"], "wrong entries")
    size = entries[3]["size"]
    require(0 < size <= MAX_BLOB and end == ((INITRD + size + 7) & ~7), "initrd bounds")
    require(size >= 32 and kernel[INITRD:INITRD+8] == b"KSHMLZ41"
            and struct.unpack_from("<I", kernel, INITRD + 24)[0] == size,
            "manifest and KSHMLZ41 lengths differ")
    # v0.1 entry 3 starts at byte 260. Its second u64 is the only variable field.
    normalized = bytearray(kernel[end:])
    struct.pack_into("<Q", normalized, 268, 0)
    require(sha(normalized) == MANIFEST[target] and table["shim_offset"] == entries[4]["offset"],
            "unexpected manifest flags, offsets or Android backup")
    require(sha(kernel[:8]) == BRANCH, "wrong menu entry branch")
    original = bytearray(kernel[:entries[0]["size"]])
    for key, offset in (("instructions", 0), ("image_size", 16), ("manifest_offset", 32),
                        ("manifest_size", 40), ("shim_offset", 48)):
        struct.pack_into("<Q", original, offset, table["base_image"][key])
    require(original == stock["kernel"], "stock Android kernel differs")
    cursor = 0
    for entry in sorted(entries, key=lambda item: item["offset"]):
        start = entry["offset"]
        require(start >= cursor and not any(kernel[cursor:start]), "entry overlap or gap bytes")
        cursor = start + entry["size"]
    require(cursor == INITRD + size and not any(kernel[cursor:end]), "trailing initrd bytes")
    loader = entries[1]
    actual = check_loader(kernel[loader["offset"]:loader["offset"] + loader["size"]])
    require(expected_loader is None or expected_loader == actual, "different firmware in menu")
    for index, expected in ((2, MENU_DTB), (4, RUNTIME)):
        entry = entries[index]
        start = entry["offset"]
        require(sha(kernel[start:start+entry["size"]]) == expected,
                f"unexpected {entry['name']} bytes")
    return kernel[INITRD:INITRD+size], length


def package(args, work):
    require(importlib.util.find_spec("lz4.block"), "install lz4 in the selected Python environment")
    if args.action == "build":
        destination = checked_output(args.out)
    tool = toolkit(args.kshim, work)
    stock, uefi, dtb, files, inventory, payload_sha = inputs(tool, args, work)
    if args.action == "build":
        image = assemble(tool, stock, uefi, dtb, files, args.runtime, work, args.default_os)
        if args.pad_to_slot:
            image = image.ljust(SLOT, b"\0")
    else:
        require(args.image.stat().st_size <= SLOT, "oversized input image")
        image = args.image.read_bytes()
    loader = check_loader(uefi)
    fd_sha, pe_sha = LOADERS[loader]
    blob, length = verify_header(tool, image, stock, args.default_os, loader)
    raw = payload.unpack(blob)
    require(len(raw) == payload.compact_size(sum(map(len, files.values()))), "unexpected compact FAT size")
    check = work / "verify.fat"
    check.write_bytes(raw)
    payload.fsck(check)
    require(payload.fat_files(tool, raw) == files, "menu EFI content differs from source")
    if args.action == "build":
        with destination.open("xb") as out:
            out.write(image)
            out.flush()
            os.fsync(out.fileno())
        require(digest(destination) == sha(image), "output readback mismatch")
    return dict(upstream=SOURCE, menu_sha256=sha(image[:length]), menu_bytes=length,
                file_sha256=sha(image), file_bytes=len(image), slot_bytes=SLOT,
                initrd_bytes=len(blob), initrd_limit=MAX_BLOB, compact_bytes=len(raw),
                payload_sha256=payload_sha, uefi_sha256=loader, runtime_sha256=RUNTIME,
                firmware_fd_sha256=fd_sha, bootshim_sha256=BOOTSHIM, darwin_boot_revision=DARWIN_BOOT,
                qualified_driver_sha256=pe_sha, cpu_page_bytes=16384, l2_block_bytes=32 * MIB,
                default=menu_default(args.default_os)[2], entries=["Android", "iPadOS 27"], timeout_ms=5000,
                efi_files_compared=len(inventory), stock_kernel_equal=True, device_tested=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    rt = sub.add_parser("runtime", help="compile the pinned menu from local source")
    rt.add_argument("--kshim", type=Path, required=True)
    rt.add_argument("--deps", type=Path, help="kshim source root containing lib/ and third_party/")
    rt.add_argument("--toolchain", type=Path, required=True, help="Arm GNU bare-metal bin directory")
    rt.add_argument("--out", type=Path, required=True, help="new 4 MiB runtime file outside this repo")
    rt.add_argument("--jobs", type=int, default=6)
    kernel = sub.add_parser("check-kernel", help="check dual UFS markers in an object or kernel")
    kernel.add_argument("--kernel", type=Path, required=True)
    for name, help_text in (("build", "assemble and verify a new image"),
                            ("verify", "audit an existing dual menu without rebuilding")):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("--kshim", type=Path, required=True)
        cmd.add_argument("--default-os", choices=tuple(BOOT_ITEMS), default="ipados",
                         help="five-second timeout target, also checked during verification")
        cmd.add_argument("--stock-boot", type=Path, required=True)
        cmd.add_argument("--ipados-boot", type=Path, required=True, help="firmware and default payload donor")
        cmd.add_argument("--uefi-fd", type=Path, help="replace only the FD of a pinned donor, requires --payload")
        cmd.add_argument("--report", type=Path, required=True, help="matching payload.json")
        cmd.add_argument("--payload", type=Path, help="replace the donor RAM disk with this UniXNU FAT")
        cmd.add_argument("--unixnu", type=Path, help="core checkout for decoding UNXNFAT1")
        if name == "build":
            cmd.add_argument("--runtime", type=Path, required=True)
            cmd.add_argument("--out", type=Path, required=True)
            cmd.add_argument("--pad-to-slot", action="store_true", help="zero-pad output to 192 MiB")
        else:
            cmd.add_argument("--image", type=Path, required=True)
    args = parser.parse_args()
    require(__debug__, "run without -O so upstream assertions are active")
    os.umask(0o077)
    if args.action == "check-kernel":
        data = args.kernel.read_bytes()
        payload.check_kernel(data)
        print(json.dumps(dict(sha256=sha(data), darwin_markers=len(payload.MARKERS),
                              legacy_root_markers=0, device_tested=False), indent=2))
        return
    with tempfile.TemporaryDirectory(prefix="sheng-menu-") as tmp:
        require(not Path(tmp).resolve().is_relative_to(HERE.parents[1]), "set TMPDIR outside the device repository")
        handler = build_runtime if args.action == "runtime" else package
        report = handler(args, Path(tmp))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, ImportError, struct.error, subprocess.CalledProcessError, tarfile.TarError) as exc:
        sys.exit(f"menu: {exc}")
