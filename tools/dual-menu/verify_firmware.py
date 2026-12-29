#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Check the sheng 16 KiB handoff in a local EDK II build. No device access."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile

import menu
from menu_payload import require, sha

GUID = "1B64AF87-8415-4B57-9B16-680D70913B9F"
# Universal macOS UEFIExtract A76. The board importer verifies the ZIP first.
EXTRACTOR = "8809ae1a11de79998ce2ab8b34f997e04ad8711e74854f66ba2f1eff4cf04c79"


def validate(fd, shim, driver, extractor):
    require(len(fd) == 0x300000 and len(shim) == 192, "incorrect sheng image size")
    identity = menu.check_loader(shim + fd)
    require(sha(driver) == menu.LOADERS[identity][1], "wrong DarwinBoot binary for this profile")
    require(menu.digest(extractor) == EXTRACTOR, "use the board's reviewed A76 UEFIExtract")
    with tempfile.TemporaryDirectory(prefix="sheng-fd-check-") as scratch:
        folder = Path(scratch)
        binary = folder / "sheng.fd"
        binary.write_bytes(fd)
        subprocess.run([extractor, binary, "all"], check=True, cwd=folder, capture_output=True, timeout=90)
        sections = []
        for info in (folder / "sheng.fd.dump").rglob("info.txt"):
            if re.search(r"(?m)^File GUID: " + GUID + r"$", info.read_text(errors="replace")):
                sections.append(list(info.parent.glob("* PE32 image section/body.bin")))
        require(len(sections) == 1 and len(sections[0]) == 1, "expected one DarwinBoot PE32 section")
        require(sections[0][0].read_bytes() == driver, "compiled and embedded DarwinBoot differ")
    return dict(uefi_sha256=sha(shim + fd), firmware_fd_sha256=sha(fd),
                bootshim_sha256=sha(shim), embedded_pe_sha256=sha(driver),
                cpu_page_bytes=16384, l2_block_bytes=32 << 20, device_tested=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("fd", "shim", "driver", "extractor"):
        parser.add_argument("--" + key, required=True, type=lambda x: Path(x).resolve(strict=True))
    args = parser.parse_args()
    print(json.dumps(validate(args.fd.read_bytes(), args.shim.read_bytes(), args.driver.read_bytes(),
                              args.extractor), indent=2))


if __name__ == "__main__":
    main()
