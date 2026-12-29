#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compile the tablet Metal staging helper without hardware or a system image."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class Scratch(unittest.TestCase):
    def test_columns(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "scratch"
            subprocess.run([os.getenv("CXX", "c++"), "-std=c++20", "-O0", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-I", ROOT / "scripts/tablet-graphics",
                            Path(__file__).with_name("retire_scratch.cpp"), "-o", binary], check=True)
            subprocess.run([binary], check=True)


if __name__ == "__main__":
    unittest.main()
