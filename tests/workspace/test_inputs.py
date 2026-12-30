#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Regression tests for the read-only preflight, with no local kernel dependency."""
from pathlib import Path
import runpy
import tempfile
import unittest

CHECK = runpy.run_path(str(Path(__file__).resolve().parents[2] / "tools/workspace/check_inputs.py"))


class Preflight(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_moved_prefix_only(self):
        a, b = self.root / "a.patch", self.root / "b.patch"
        a.write_bytes(b"a")
        b.write_bytes(b"b")
        receipt = [{"path": "/old/" + p.name, "sha256": CHECK["digest"](p)} for p in (a, b)]
        self.assertEqual(len(CHECK["check_patches"]([a, b], receipt)), 64)
        for sequence in ([b, a], [a], [a, a], []):
            with self.assertRaises(ValueError):
                CHECK["check_patches"](sequence, receipt)
        b.write_bytes(b"c")
        with self.assertRaises(ValueError):
            CHECK["check_patches"]([a, b], receipt)

    def test_wrong_kernel_version(self):
        profile = {"os": {"xnu_revision": "original"}}
        self.assertEqual(CHECK["check_revision"](profile, {"commit": "original"}), "original")
        with self.assertRaisesRegex(ValueError, "commit"):
            CHECK["check_revision"](profile, {"commit": "another"})

    def test_declared_board_and_tree_commands(self):
        board, tree = self.root / "board", self.root / "tree"
        for root in (board, tree):
            (root / "scripts").mkdir(parents=True)
        (board / "scripts/a.py").touch()
        (tree / "scripts/b.py").touch()
        config = {"profiles": [{"tool": "device:scripts/a.py"}, {"preflight": ["scripts/b.py --flag"]}]}
        self.assertEqual(CHECK["check_tools"](config, board, tree), 2)
        for name in ("device:scripts/b.py", "scripts/a.py", "scripts/../scripts/b.py"):
            with self.assertRaisesRegex(ValueError, "board tool"):
                CHECK["check_tools"]({"tool": name}, board, tree)

    def test_overlay_and_stale_script_detection(self):
        core, board, tree = (self.root / s for s in ("core", "board", "tree"))
        for path in core, board, tree:
            (path / "host").mkdir(parents=True)
            (path / "host/check.py").write_text("a")
        core.joinpath("host/check.py").write_text("b")
        self.assertEqual(CHECK["check_scripts"](tree, [core, board]), 1)
        legacy = tree / "check.py"
        legacy.write_text("a")
        with self.assertRaisesRegex(ValueError, "orphaned check.py"):
            CHECK["check_scripts"](tree, [core, board])
        legacy.unlink()
        (tree / "host/check.py").write_text("b")
        with self.assertRaisesRegex(ValueError, "changed host/check.py"):
            CHECK["check_scripts"](tree, [core, board])
        (tree / "host/check.py").unlink()
        with self.assertRaisesRegex(ValueError, "missing host/check.py"):
            CHECK["check_scripts"](tree, [core, board])


if __name__ == "__main__":
    unittest.main()
