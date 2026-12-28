#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Reuse the same local read-only 24A446 system for every pass through the runtime builder."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from tablet_runtime import HERE, check, digest, validate

MODULES = {
    "StaticTrustCache": ("043-68950-668.dmg.aea.trustcache",
                         "dc3642e0b44bcb3912126b19770cffcf07b9fb40f7196df32d54bb54acc0550a"),
    "Cryptex1,SystemTrustCache": ("043-69086-713.dmg.aea.trustcache",
                                  "34d6186ffd6278b66ac06c9b86961ba3dd195bd120ce2b8278c0f89d48eda7db"),
    "Cryptex1,AppTrustCache": ("043-69297-793.dmg.trustcache",
                               "821af680e62806b57e777f65a97c88a696eb0ce6f87d9aebf91570380de527d7"),
}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("status", "tree", "os-root", "ipsw-cache", "seed", "out"):
        ap.add_argument("--" + name, type=Path, required=True)
    ap.add_argument("--hardware-runtime", nargs=2, type=Path, metavar=("RUNTIME", "CHECK"),
                    help="reuse only the verified display plugin and Wi-Fi program from the control build")
    args = ap.parse_args()
    os.umask(0o077)
    tree = args.tree.resolve(strict=True)
    root = args.os_root.resolve(strict=True)
    check(os.statvfs(root).f_flag & os.ST_RDONLY, "use a read-only OS mount")
    status = json.loads(args.status.read_text())
    board = status["board"]
    spec = board["payload"]["runtime"]
    check("install" not in board["payload"] and board["ipsw"]["build"] == "24A446"
          and spec["tool"] == "device:scripts/build-sheng-runtime.py", "expected the sheng dual profile")
    check(spec["trust_components"] == list(MODULES), "incorrect IPSW module order")
    original = []
    for name, checksum in MODULES.values():
        item = (args.ipsw_cache / name).resolve(strict=True)
        check(digest(item) == checksum, f"unexpected system component {name}")
        original.append(str(item))
    out = args.out.absolute()
    check(not out.is_symlink(), "choose a new output directory")
    request = dict(spec, tree=str(tree), device=str(HERE.parent), output=str(out),
                   os_image=str(root), init_data=False, data_ramdisk=str(args.seed.resolve(strict=True)),
                   bluetooth_component=str((HERE.parent / "drivers/QcaBluetooth").resolve(strict=True)),
                   gpu_addon_enabled=True, gpu_addon=None, trust_cache=None,
                   trust_modules=original, page_size=16384)
    if args.hardware_runtime:
        base, receipt = (item.resolve(strict=True) for item in args.hardware_runtime)
        control = json.loads(receipt.read_text())
        check(control["build"] == "24A446" and control["files"] == 68
              and control["verified_executables"] == 8 and control["exact_apple_modules"] == 3
              and control["seed_sha256"] == digest(Path(request["data_ramdisk"])),
              "expected verified control runtime for this build and seed")
        request["hardware_runtime"] = {"root": str(base), "sha256": control["addon_sha256"]}
    validate(request)
    out.mkdir(parents=True)
    path = out / "request.json"
    path.write_text(json.dumps(request, indent=2) + "\n")
    subprocess.run([sys.executable, "-B", HERE / "build-sheng-runtime.py",
                    "--request", path, "--mounted-os", root], cwd=tree, check=True,
                   env=dict(os.environ, UNIXNU_DEVICE=str(HERE.parent), UNIXNU_PAGE_SIZE="16384"))


if __name__ == "__main__":
    main()
