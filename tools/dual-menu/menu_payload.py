# SPDX-License-Identifier: GPL-3.0-only
"""Check the two FAT representations against the same sheng 24A446 build."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import tomllib
import zlib

MIB = 1 << 20
FAT_LIMIT = 176 * MIB
PREFIX = "EFI/UniXNU/"
KERNEL = PREFIX + "Payloads/kernel.macho"
CONFIG = PREFIX + "unixnu.toml"
SEED = PREFIX + "Payloads/scratch-data.img"
FIELDS = {KERNEL: "payload_kernel_sha256", KERNEL + ".adt": "adt_sha256",
          KERNEL + ".trustcache": "trust_cache_sha256", KERNEL + ".gpuaddon": "gpu_addon_sha256",
          SEED: "data_ramdisk_sha256"}
FILES = set(FIELDS) | {CONFIG, KERNEL + ".vroot", KERNEL + ".crypto-hmac.json"}
MARKERS = (b"darwin split mismatch", b"no darwin partition", b"duplicate darwin partition",
           b"darwin first block read", b"no valid root manifest in darwin")
BAD_MARKERS = (b"no userdata partition", b"no valid root manifest in userdata")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check_config(raw, expected_args):
    config = tomllib.loads(raw.decode())
    require(config["boot"]["default"] == "xnu" and config["kits"]["autoload"] is False
            and "driver" not in config and config["version"] == 1, "unexpected UniXNU loader")
    entries = config["entry"]
    require([e["id"] for e in entries] == ["xnu", "reset", "shutdown"],
            "expected only XNU, Restart and Power off in the inner menu")
    entry = entries[0]
    require(entry["type"] == "xnu" and entry["path"] == "Payloads/kernel.macho"
            and entry["initrd"] == "Payloads/scratch-data.img"
            and set(entry) == {"id", "title", "type", "path", "initrd", "args"}, "wrong XNU entry")
    for action in entries[1:]:
        require(action["type"] == "action" and action["action"] == action["id"]
                and set(action) == {"id", "title", "type", "action"}, "unexpected action")
    require(entry["args"] == expected_args, "boot arguments differ from the build report")
    arguments = expected_args.split()
    for key, value in (("native-source-storage", "1"), ("native-ufs-root", "1"), ("data-persist", "2")):
        require([a for a in arguments if a.split("=")[0] == key] == [key + "=" + value],
                f"required exactly one {key}={value}")
    require(not any(a.lower().lstrip("-").startswith(
        ("data-reset", "autoreset", "erase", "ufsbench")) for a in arguments),
        "unexpected reset, erase or benchmark argument")


def check_kernel(kernel):
    # A legacy report alone cannot distinguish patched UFS from a single-system kernel.
    # This is a regression guard, not proof of the mounted device's GPT.
    require(all(s in kernel for s in MARKERS) and not any(s in kernel for s in BAD_MARKERS),
            "missing dedicated darwin UFS markers or legacy userdata root detected")
    return dict(required_partition="darwin", darwin_markers=len(MARKERS),
                legacy_root_markers=0, live_gpt_checked=False)


def validate_files(files, meta):
    require(set(files) == FILES and all(files.values()), "unexpected EFI file set")
    hashes = {key: sha(data) for key, data in files.items()}
    for key, field in FIELDS.items():
        require(hashes[key] == meta[field], f"file differs from build report: {key}")
    if "firmware_files" in meta:
        require(meta["firmware_files"] == hashes, "legacy EFI inventory mismatch")
    require(meta.get("independent_storage_required", "darwin") == "darwin",
            "non-darwin build report")
    check_config(files[CONFIG], meta["kernel_args"])
    check_kernel(files[KERNEL])
    return hashes


def fsck(path):
    checker = shutil.which("fsck_msdos") or shutil.which("fsck.fat")
    if not checker and Path("/sbin/fsck_msdos").is_file():
        checker = "/sbin/fsck_msdos"
    require(checker, "install fsck_msdos or fsck.fat")
    subprocess.run([checker, "-n", path], stdout=subprocess.DEVNULL, check=True)


def fat_files(tool, raw):
    require(0 < len(raw) <= FAT_LIMIT and len(raw) % 512 == 0, "unexpected FAT size")
    tree = tool.fat.parse_fat32_tree(raw)
    require(tree["spc"] == 4 and tree["bps"] == 512 and tree["avail_clus"] >= 65525
            and tree["tot32"] * 512 == len(raw), "unexpected FAT32 geometry")
    files = {name.removeprefix("/"): data for name, data in tree["files"].items()}
    require(len(files) == len(tree["files"]) and set(files) == FILES, "missing or extra EFI files")
    return files


def load_input(tool, boot, args, work):
    meta = json.loads(args.report.read_text())
    size = meta["payload_bytes"]
    require(0 < size <= FAT_LIMIT, "unsupported decoded payload size")
    with tempfile.TemporaryDirectory(dir=work) as folder:
        dest = Path(folder) / "input.fat"
        if args.payload:
            require(args.payload.stat().st_size == size, "payload byte count mismatch")
            raw = args.payload.read_bytes()
            dest.write_bytes(raw)
        else:
            rd = boot["ramdisk"]
            if rd.startswith(b"UNXNFAT1"):
                require(len(rd) >= 24 and struct.unpack_from("<Q", rd, 8)[0] == size,
                        "UNXNFAT1 size mismatch")
                require(args.unixnu, "specify --unixnu for the compressed boot RAM disk")
                source = args.unixnu.resolve() / "scripts/unixnu/ramdisk.py"
                module = importlib.util.spec_from_file_location("unixnu_ramdisk", source)
                decoder = importlib.util.module_from_spec(module)
                module.loader.exec_module(decoder)
                compressed = Path(folder) / "ramdisk"
                compressed.write_bytes(rd)
                decoder.decode(compressed, dest, args.unixnu.resolve())
                raw = dest.read_bytes()
            else:
                raw = rd
                dest.write_bytes(raw)
        require(len(raw) == size and sha(raw) == meta["payload_sha256"], "wrong payload SHA-256")
        fsck(dest)
        files = fat_files(tool, raw)
    return files, validate_files(files, meta), meta["payload_sha256"]


def compact_size(total):
    size = max(136 * MIB, ((total + 5 * MIB + 8 * MIB - 1) // (8 * MIB)) * 8 * MIB)
    require(size <= FAT_LIMIT, "EFI files exceed the 171 MiB content budget")
    return size


def compact(tool, files, work):
    size = compact_size(sum(len(data) for data in files.values()))
    env = dict(os.environ, TZ="UTC", SOURCE_DATE_EPOCH="315532800")
    with tempfile.TemporaryDirectory(dir=work) as folder:
        root = Path(folder)
        for name, data in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        for item in root.rglob("*"):
            os.utime(item, (315532800, 315532800))
        fat = root / "compact.fat"
        subprocess.run(["mformat", "-C", "-F", "-c", "4", "-T", str(size // 512), "-i", fat,
                        "-N", "53484e47", "-v", "SHENGESP", "::"], env=env, check=True)
        subprocess.run(["mcopy", "-s", "-Q", "-m", "-i", fat, root / "EFI", "::/"],
                       env=env, check=True)
        raw = fat.read_bytes()
        require(len(raw) == size and fat_files(tool, raw) == files, "compact FAT content drift")
        return tool.codec.compress_kshmlz41(raw)


def unpack(blob):
    """Check extent, both CRCs and exact decoded length before accepting any content."""
    import lz4.block
    require(len(blob) >= 32, "short LZ4 header")
    magic, size, step, blocks, crc, total, hcrc = struct.unpack_from("<8s6I", blob)
    require(magic == b"KSHMLZ41" and 0 < size <= FAT_LIMIT and step == 4 * MIB
            and blocks == (size + step - 1) // step and total == len(blob)
            and zlib.crc32(blob[:28]) == hcrc, "invalid KSHMLZ41 header")
    out = bytearray()
    at = 32
    for _ in range(blocks):
        require(at + 4 <= total, "missing LZ4 block length")
        length, = struct.unpack_from("<I", blob, at)
        at += 4
        require(0 < length <= total - at, "invalid LZ4 block length")
        expected = min(step, size - len(out))
        try:
            data = lz4.block.decompress(blob[at:at+length], uncompressed_size=expected)
        except lz4.block.LZ4BlockError as error:
            raise ValueError("corrupt LZ4 block") from error
        require(len(data) == expected, "decoded LZ4 block size mismatch")
        out.extend(data)
        at += length
    require(at == total and len(out) == size and zlib.crc32(out) == crc, "invalid KSHMLZ41 payload")
    return bytes(out)
