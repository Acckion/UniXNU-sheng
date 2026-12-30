#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Rehearse the two pending UFS queue changes in scratch files. Never write a boot image."""
import argparse
import hashlib
import io
import os
from pathlib import Path
import runpy
import shutil
import subprocess as sp
import tarfile
import tempfile

BOARD = Path(__file__).resolve().parents[2]
PATCHES = BOARD / "patches/tablet-ufs"
TESTS = BOARD / "tests/dual"
RECIPE = runpy.run_path(str(BOARD / "scripts/build-sheng-dual-ufs.py"))
PINS = {
    "ShengUfs": ("d9cdb02ce0f9a601224612cbbc791dc71c101801", "a0c884e654f281035d3b51be437792a99aa311499c5476fb856ce62c434e5b41"),
    "RamBlock": ("847e7207056bd9d2b93543b43cc272fdf6ebf57d", "5a2235476c9ad70a29f33016064626ca49efad6e1b717ed7c0b83b733363d5a4"),
}


def apply(path, patch):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(path.parent)
    sp.run(["git", "apply", "--whitespace=error", "--no-index", str(patch)],
           cwd=path, env=env, check=True)


def source(tree, base, name):
    repo = (tree / "drivers" / name).resolve(strict=True)
    pin, expected = PINS[name]
    git = ["git", "-C", str(repo)]
    if sp.check_output(git + ["rev-parse", "HEAD"], text=True).strip() != pin:
        raise ValueError("Unexpected driver revision for " + name)
    sp.run(git + ["diff", "--exit-code", "--quiet", "HEAD", "--"], check=True)
    target = base / "drivers" / name
    target.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(sp.check_output(git + ["archive", pin]))) as archive:
        archive.extractall(target, filter="data")
    patch = PATCHES / (name + ".patch")
    if hashlib.sha256(patch.read_bytes()).hexdigest() != expected:
        raise ValueError("Review upstream patch " + name)
    return target


def section(path, first, last):
    text = path.read_text()
    if text.count(first) != 1 or text.count(last) != 1:
        raise ValueError("Review fixture source " + path.name)
    return text[text.index(first):text.index(last, text.index(first))]


def stage(tree, work):
    # Stage the ordinary board first. Never apply the queue patch to a build tree.
    board = work / "base"
    ufs = source(tree, board, "ShengUfs")
    ram = source(tree, board, "RamBlock")
    for name in ("board.toml", "package/ShengDualLayout.h", "package/SourceStorage.cpp",
                 "package/BootTime.h", "patches/tablet-ufs/dual-root.patch"):
        (board / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(BOARD / name, board / name)
    root = work / "trial"
    RECIPE["stage"](board, root)
    driver = root / "drivers/ShengUfs"
    shutil.copytree(ufs / "tests", driver / "tests")
    disk = root / "drivers/RamBlock"
    shutil.copytree(ram, disk)
    for name in PINS:
        apply(root / "drivers" / name, PATCHES / (name + ".patch"))
    apply(root, PATCHES / "dual-guard.patch")
    if "hostStoreRunsValid" not in (driver / "RootCommands.h").read_text() or \
       "lastIndex >= ov.pages" not in (disk / "DirectDisk.h").read_text():
        raise ValueError("Guard not applied")
    # Keep the controller model and write API identical to those under test.
    (driver / "tests/model.inc").write_text(section(driver / "tests/RootCommands.cpp",
                                                       '#include "RootCommandsBridge.cpp"', "int main()"))
    (driver / "store.inc").write_text(section(driver / "NativeUfs.cpp", "static int storeWrite (",
                                             'extern "C" int native_ufs_store_sync (void)'))
    return root


def run(root, tsan=False):
    ufs, ram = root / "drivers/ShengUfs", root / "drivers/RamBlock"
    cases = [TESTS / "Windows.cpp", TESTS / "QueueWindows.cpp", TESTS / "QueueOverlay.cpp"]
    cases += [ram / "Test" / (name + ".cpp") for name in ("direct", "writeback", "concurrent")]
    runs = [(path, "address,undefined") for path in cases]
    if tsan:
        runs.append((ram / "Test/concurrent.cpp", "thread"))
    for path, sanitizer in runs:
        binary = root / (path.stem + ("-tsan" if sanitizer == "thread" else ""))
        sp.run([os.environ.get("CXX", "c++"), "-std=c++17", "-O1", "-g", "-UNDEBUG",
                "-fsanitize=" + sanitizer, "-fno-sanitize-recover=all", "-fno-omit-frame-pointer",
                "-I", ufs, "-I", ram, path, "-o", binary], check=True)
        sp.run([binary], check=True)
    print("PASS: scratch-only queue tests completed. No prelink, image build or device I/O.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--tree", type=Path, required=True, help="Assembled sheng 24A446 tree")
    cli.add_argument("--tsan", action="store_true", help="Also run RamBlock concurrency with ThreadSanitizer")
    args = cli.parse_args()
    with tempfile.TemporaryDirectory(prefix="sheng-queue-") as scratch:
        run(stage(args.tree, Path(scratch).resolve()), args.tsan)
