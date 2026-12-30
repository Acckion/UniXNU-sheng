# SPDX-License-Identifier: GPL-3.0-or-later
"""Apply the sheng build patch to a private copy of upstream AppSync."""
from hashlib import sha256
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

import appinst_policy as policy

BOARD = Path(__file__).resolve().parents[1]
PATCH = BOARD / "patches/tablet-appsync/native-client-only.patch"


def build(tree, work):
    upstream = Path(tree) / "scripts/appsync"
    if not upstream.exists():
        upstream = BOARD.parent / "UniXNU/scripts/appsync"
    with tempfile.TemporaryDirectory(prefix="sheng-appinst-") as tmp:
        stage = Path(tmp)
        # Keep the client and build recipe from the same checkout. No hooks,
        # signer modules or system binaries are inputs to the client build.
        for name in ("build.py", "appinst.m"):
            shutil.copyfile(upstream / name, stage / name)
        result = subprocess.run(["git", "apply", "--whitespace=nowarn", str(PATCH)],
                                cwd=stage, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(f"AppSync in {upstream} changed. Review {PATCH}. {result.stderr}")
        recipe = runpy.run_path(str(stage / "build.py"))
        recipe["build_native_client"](work, pagesize=16384)
    tool = work / "libexec" / policy.NAME
    if tool.is_symlink() or not tool.is_file() or set(tool.parent.iterdir()) != {tool}:
        raise ValueError("unexpected AppSync client output")
    return tool, sha256(tool.read_bytes()).hexdigest()
