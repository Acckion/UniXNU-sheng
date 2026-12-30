# SPDX-License-Identifier: GPL-3.0-only
"""Shared menu reader and packer bindings for the private release checks."""
import hashlib
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parents[1]
BASE = HERE.parent
TOOLS = BASE / "tools/dual-menu"
sys.path.insert(0, str(TOOLS))
import menu_payload as payload
import menu

pack = runpy.run_path(str(HERE / "pack-sheng-dual.py"))


def hashfile(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()
