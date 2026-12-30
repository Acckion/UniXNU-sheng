#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Host tests of the production parser and the write path. No device access."""
import argparse
import os
from pathlib import Path
import runpy
import shlex
import shutil
import subprocess as sp
import tempfile

DEVICE = Path(__file__).resolve().parents[2]
TESTS = DEVICE / "tests/dual"
RECIPE = runpy.run_path(str(DEVICE / "scripts/build-sheng-dual-ufs.py"))


def check(sanitize):
    flags = [os.environ.get("CXX", "c++"), "-std=c++17", "-O1", "-g", "-UNDEBUG"]
    if sanitize:
        flags += ["-fsanitize=address,undefined", "-fno-omit-frame-pointer",
                  "-fno-sanitize-recover=all"]
    crypto = shlex.split(sp.check_output(["pkg-config", "--cflags", "--libs", "libcrypto"],
                                         text=True))
    with tempfile.TemporaryDirectory(prefix="check-dual-") as tmp:
        root = Path(tmp).resolve() / "stage"
        RECIPE["stage"](DEVICE, root)
        driver = root / RECIPE["DRIVER"]
        test = driver / "tests"
        test.mkdir()
        for name in ("RootLayout.cpp", "RootCommandsBridge.cpp"):
            shutil.copyfile(DEVICE / RECIPE["DRIVER"] / "tests" / name, test / name)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["GIT_CEILING_DIRECTORIES"] = str(root.parent)
        sp.run(["git", "apply", "--no-index", "--whitespace=error",
                TESTS / "root-fixture.patch"], env=env, cwd=root, check=True)
        for source, args in [(test / "RootLayout.cpp", crypto), (TESTS / "Windows.cpp", [])]:
            executable = root / source.stem
            sp.run([*flags, "-I", driver, source, "-o", executable, *args], check=True)
            sp.run([executable], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sanitize", action="store_true")
    check(parser.parse_args().sanitize)
