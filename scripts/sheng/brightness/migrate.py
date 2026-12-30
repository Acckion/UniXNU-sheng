#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""One-time import of the locally built, ad-hoc signed 24A446 sheng B1 endpoint.

This tool is not imported by the runtime builder. It accepts only the pinned
tablet build and never writes to the input or an installed OS volume.
"""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from sheng.brightness import b1
import sheng_addon

PREVIOUS_SHA256 = "e23b63bf05c68204ad0b14ab93a6be7b390411ae748e1f831abda9d2c3c21b1d"
PREVIOUS_NAME = "/usr/lib/UniXNUAppSync.dylib"


def metadata(path):
    subprocess.run(["codesign", "--verify", "--strict", path], check=True)
    imports = subprocess.check_output(["xcrun", "otool", "-L", path], text=True).splitlines()[1:]
    entitlements = subprocess.check_output(["codesign", "-d", "--entitlements", ":-", path],
                                          stderr=subprocess.PIPE)
    return imports, entitlements


def migrate(program, destination):
    if sha256(program).hexdigest() != PREVIOUS_SHA256:
        raise ValueError("expected the previous sheng B1 endpoint")
    if destination.name != "backboardd" or destination.exists() or destination.is_symlink():
        raise ValueError("choose a new private output named backboardd")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        work = Path(scratch) / "backboardd"
        work.write_bytes(program)
        work.chmod(0o755)
        imports, entitlements = metadata(work)
        # Relink the existing dependency without adding a library or changing
        # executable code. Preserve the input's signing metadata and page size.
        subprocess.run(["xcrun", "install_name_tool", "-change", PREVIOUS_NAME, b1.INSTALL_NAME, work],
                       check=True)
        subprocess.run(["codesign", "--force", "--sign", "-", "--pagesize", "4096",
                        "--preserve-metadata=identifier,entitlements,flags,requirements,runtime",
                        work], check=True)
        expected = [line.replace(PREVIOUS_NAME, b1.INSTALL_NAME) for line in imports]
        if expected == imports or metadata(work) != (expected, entitlements):
            raise ValueError("unexpected import or entitlement change")
        if sha256(work.read_bytes()).hexdigest() != b1.ENDPOINT_SHA256:
            raise ValueError("new display endpoint differs from the reviewed build")
        # Publish only verified bytes and never replace a concurrent output.
        os.link(work, destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--archive", type=Path, help="previous sheng NGPUADD2 archive")
    source.add_argument("--endpoint", type=Path, help="previous sheng B1 executable")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.archive:
        entries = sheng_addon.read(args.archive.read_bytes())
        program = entries["sheng-b1/libexec/backboardd"][1]
    else:
        program = args.endpoint.read_bytes()
    migrate(program, args.out)
    print("Verified sheng backlight endpoint", b1.ENDPOINT_SHA256)


if __name__ == "__main__":
    main()
