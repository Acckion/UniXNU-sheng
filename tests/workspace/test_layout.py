#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check project ownership, offline isolation and the suite's command names."""
import fnmatch
from pathlib import Path
import runpy
import subprocess
import sys
import tomllib
import unittest

BOARD = Path(__file__).resolve().parents[2]
SUITE = BOARD / "scripts/check-tablet-suite.py"


class Layout(unittest.TestCase):
    def test_porting_owners(self):
        areas = tomllib.loads((BOARD / "porting.toml").read_text())["area"]
        rules = {pattern for area in areas for pattern in area["paths"]}
        for folder in ("scripts", "patches"):
            for path in (BOARD / folder).rglob("*"):
                if not path.is_file() or path.name.startswith(".") or "__pycache__" in path.parts:
                    continue
                relative = path.relative_to(BOARD).as_posix()
                if any(part.startswith(".") for part in Path(relative).parts):
                    continue
                with self.subTest(path=relative):
                    self.assertTrue(any(fnmatch.fnmatchcase(relative, rule) for rule in rules), relative)

    def test_offline_guard(self):
        guard = runpy.run_path(str(BOARD / "tests/dual/run_offline.py"))["offline"]
        for event in ("socket.connect", "socket.getaddrinfo"):
            with self.assertRaises(RuntimeError):
                guard(event, ())

    def test_selection(self):
        def listed(*names):
            args = [arg for name in names for arg in ("--only", name)]
            return subprocess.run([sys.executable, "-B", SUITE, "--list", *args],
                                  cwd=BOARD, capture_output=True, text=True, check=False)

        full = listed()
        self.assertEqual(full.returncode, 0, full.stderr)
        paths = full.stdout.splitlines()
        self.assertEqual(len(paths), len(set(paths)))
        self.assertIn("scripts/checks/check-tablet-gpu.py", paths)
        for test in (BOARD / "tests/dual").glob("test_*.py"):
            self.assertIn(test.relative_to(BOARD).as_posix(), paths)
        case = "tests/tablet-display/replay.py"
        self.assertEqual(listed(case).stdout.splitlines(), [case])
        self.assertEqual(listed("test_layout.py").stdout.splitlines(), ["tests/workspace/test_layout.py"])
        for names in [("unknown.py",), ("replay.py",), (case, "replay.py")]:
            result = listed(*names)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("unknown or ambiguous", result.stderr)


if __name__ == "__main__":
    unittest.main()
