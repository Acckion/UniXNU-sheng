#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the sheng QRTR-only light observer with a simulated ADSP channel."""
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "package"
if not (PACKAGE / "ShengAls.c").is_file():
    PACKAGE = ROOT / "kits" / "sheng"
TEST = ROOT / "tests" / "tablet-sensors" / "observer.c"


def main():
    flags = shlex.split(os.environ.get("CC", "clang")) + [
        "-std=c11", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
        "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-I", str(PACKAGE),
    ]
    if sys.platform != "darwin":
        flags.append("-Dweak_import=weak")
    cases = [
        ("iPadOS 27", 1, 0, 270000, True),
        ("iPadOS 17", 1, 0, 170000, False),
        ("iPadOS 26", 1, 0, 260000, False),
        ("iPadOS 28 boundary", 1, 0, 280000, False),
        ("macOS", 0, 1, None, False),
    ]
    with tempfile.TemporaryDirectory() as d:
        exe = Path(d) / "sensor-observer"
        for label, ios, mac, version, enabled in cases:
            defines = [f"-DXNU_TARGET_OS_IOS={ios}", f"-DXNU_TARGET_OS_OSX={mac}",
                       "-U__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__"]
            if version:
                defines.append(f"-D__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__={version}")
            print(label, flush=True)
            subprocess.run([
                *flags, *defines, TEST, PACKAGE / "QcomQrtr.c", PACKAGE / "ShengQrtr.c",
                PACKAGE / "ShengAls.c", "-o", exe,
            ], check=True)
            subprocess.run([exe] if enabled else [exe, "--inactive"], check=True)


if __name__ == "__main__":
    main()
