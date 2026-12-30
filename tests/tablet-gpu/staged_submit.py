#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the Adreno scheduling fixtures on the exact sheng overlays in an isolated tree."""
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile

device = Path(__file__).resolve().parents[2]
board = runpy.run_path(str(device / "scripts/sheng/sheng_tablet_drivers.py"))
tree = Path(sys.argv[1]).resolve(strict=True)
kit = tree / "drivers/Adreno740"
with tempfile.TemporaryDirectory(prefix="sheng-submit-") as tmp:
    root = Path(tmp)
    (root / "kits").symlink_to(tree / "kits", target_is_directory=True)
    checker = root / "scripts/checks/check-native-adreno-scheduling.py"
    checker.parent.mkdir(parents=True)
    shutil.copyfile(device / checker.relative_to(root), checker)
    private = root / "drivers/Adreno740"
    private.mkdir(parents=True)
    for item in kit.iterdir():
        if item.name not in (board["MEMORY"], board["SUBMIT"], ".git"):
            (private / item.name).symlink_to(item, target_is_directory=item.is_dir())
    shutil.copyfile(device / "package/ShengGpuTiming.h", private / "ShengGpuTiming.h")
    for name in (board["MEMORY"], board["SUBMIT"]):
        actual = board["stage"](kit, name, private)
        built = tree / "build/adreno740/sheng" / name
        if built.exists() and built.read_bytes() != actual.read_bytes():
            raise ValueError("built driver overlay is stale: " + name)
    subprocess.run([sys.executable, "-B", checker], check=True)
