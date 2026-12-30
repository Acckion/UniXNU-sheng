#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build the 24A446 dual-boot UFS archive in an isolated copy of the pinned driver."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib

PROFILE = "ipados-27.0.1-24A446"
DRIVER = Path("drivers/ShengUfs")
LAYOUT = {"first_lba": 190636800, "last_lba": 257745663, "lba_bytes": 4096}
INPUTS = {
    "drivers/ShengUfs/RootLayout.h": "a188e7886917d5b8e02f6e7dbab648f5b6ca798584557f1216f5abfcdde67ea9",
    "drivers/ShengUfs/RootCommands.h": "67f4f42f342c0c91bfc51f97ec03fba6bb38b5e812564578c64e1da06dcb5601",
    "drivers/ShengUfs/NativeUfs.cpp": "7fba7f220eae323f86a79d7a7a452db062250efcd621872f458974eedb6a18d3",
    # Pin the entire tablet source, including the fuxi comparison note after the last function.
    "package/SourceStorage.cpp": "d4ef71e05ce56c058a5eb55619de8bcdbd377921103693bce317e344f58c2f6a",
}
# This entrypoint must select both NativeUfs.cpp and SourceStorage.cpp from --device.
CORE_BUILDER = "ba566a8614adb95449ad116ce18cc170e73d19f25b0dbec7fe2d8df1c5e7300a"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stage(device, target):
    """Make a fresh source overlay. Never apply a patch in the submodule checkout."""
    board = tomllib.loads((device / "board.toml").read_text())
    override = board["os_overrides"][PROFILE]
    require(board["board"]["name"] == "sheng" and override["userdata"] == LAYOUT,
            "wrong board or darwin extent")
    require(board["payload"]["runtime"]["data_gib"] == 215, "unexpected Data capacity")
    require(not target.exists() and not target.is_symlink(), "overlay already exists")
    driver = target / DRIVER
    driver.mkdir(parents=True)
    (target / "package").mkdir()
    for path in (device / DRIVER).glob("*.h"):
        shutil.copyfile(path, driver / path.name)
    for name in INPUTS:
        if not name.endswith(".h"):
            shutil.copyfile(device / name, target / name)
        require(digest(target / name) == INPUTS[name], "review changed input " + name)
    for folder in (driver, target / "package"):
        shutil.copyfile(device / "package/ShengDualLayout.h", folder / "ShengDualLayout.h")
    shutil.copyfile(device / "package/BootTime.h", target / "package/BootTime.h")
    # An enclosing Git repository can silently skip paths for an out-of-index
    # apply in a subdirectory. Bound repository discovery to the scratch tree.
    patch = device / "patches/tablet-ufs/dual-root.patch"
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(target.resolve().parent)
    subprocess.run(["git", "apply", "--no-index", "--whitespace=error", str(patch.resolve())],
                   cwd=target, env=env, check=True)
    for name in INPUTS:
        require(digest(target / name) != INPUTS[name], "patch skipped " + name)
    require('wanted[] = "darwin"' in (driver / "RootLayout.h").read_text(),
            "wrong partition selector")
    require('native_ufs_part_find("userdata"' not in (target / "package/SourceStorage.cpp").read_text(),
            "benchmark still targets Android")


def build(tree, device, *, check_inputs=False):
    require(os.environ.get("UNIXNU_IPSW_BUILD") == "24A446" and
            Path(os.environ.get("UNIXNU_OS_PROFILE", "")).parent.name == PROFILE and
            os.environ.get("UNIXNU_XNU_TARGET") == "ios", "expected the sheng iPadOS 27 target")
    require((tree / DRIVER).resolve(strict=True) == (device / DRIVER).resolve(strict=True),
            "the resolved driver must be the device's pinned submodule")
    core = tree / "scripts/build-sheng-source-storage.py"
    require(digest(core) == CORE_BUILDER, "review the upstream storage builder before use")
    with tempfile.TemporaryDirectory(prefix="sheng-dual-") as scratch:
        target = Path(scratch).resolve() / "device"
        stage(device, target)
        command = [sys.executable, str(core), "--tree", str(tree), "--device", str(target)]
        if check_inputs:
            command.append("--check-inputs")
        subprocess.run(command, cwd=tree, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-inputs", action="store_true")
    args = parser.parse_args()
    build(Path.cwd().resolve(), Path(os.environ["UNIXNU_DEVICE"]).resolve(),
          check_inputs=args.check_inputs)
