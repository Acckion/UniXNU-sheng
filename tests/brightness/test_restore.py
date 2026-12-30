#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build the independent display adapter and exercise the actual B1 dispatch code."""
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
from sheng.brightness import b1


def check_library(out):
    lib = out / Path(b1.LIBRARY).name
    b1.build_adapter(lib)
    identity = sp.check_output(["xcrun", "otool", "-D", lib], text=True).splitlines()
    if identity[1:] != [b1.INSTALL_NAME]:
        raise ValueError("B1 endpoint cannot resolve display adapter")
    deps = sp.check_output(["xcrun", "otool", "-L", lib], text=True).splitlines()[1:]
    imports = {line.strip().split(" (", 1)[0] for line in deps}
    expected = {b1.INSTALL_NAME, "/usr/lib/libobjc.A.dylib", "/usr/lib/libSystem.B.dylib",
                "/System/Library/Frameworks/Foundation.framework/Foundation",
                "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"}
    if imports != expected or not any("Foundation.framework/Foundation " in line and "reexport" in line
                                      for line in deps):
        raise ValueError("unexpected display adapter dependencies")
    print("PASS standalone iPadOS brightness adapter, B1 binary interface and system library imports")


def main():
    with tempfile.TemporaryDirectory() as directory:
        out = Path(directory)
        with patch.dict(os.environ, TMPDIR=directory, CLANG_MODULE_CACHE_PATH=directory + "/modules"):
            check_library(out)
            sp.run(["xcrun", "clang", "-fobjc-arc", "-fblocks", "-Wall", "-Wextra", "-Werror",
                    "-O1", "-fno-omit-frame-pointer", "-I", b1.SOURCE.parent,
                    "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                    "-framework", "Foundation", HERE / "display_host.m", "-o", out / "test"], check=True)
            sp.run([out / "test"], check=True, timeout=10)


if __name__ == "__main__":
    main()
