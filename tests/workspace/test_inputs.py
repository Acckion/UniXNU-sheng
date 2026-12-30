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

    def test_renames_need_the_full_reviewed_series(self):
        file = self.root / "new.patch"
        file.write_bytes(b"same contents")
        sha = CHECK["digest"](file)
        before = [{"path": "old.patch", "sha256": sha}]
        with self.assertRaisesRegex(ValueError, "unreviewed"):
            CHECK["check_patches"]([file], before)

        check = CHECK["check_patches"]
        source = CHECK["series_digest"]([("old.patch", sha)])
        target = CHECK["series_digest"]([("new.patch", sha)])
        namespace = check.__globals__
        original = namespace["REVIEWED_NAMES"]
        try:
            namespace["REVIEWED_NAMES"] = (source, target)
            self.assertEqual(check([file], before), target)
            for wrong in ("other.patch", "Old.patch"):
                with self.assertRaisesRegex(ValueError, "unreviewed"):
                    check([file], [dict(before[0], path=wrong)])
            other = self.root / "alias.patch"
            other.write_bytes(file.read_bytes())
            with self.assertRaisesRegex(ValueError, "unreviewed"):
                check([other], before)
            with self.assertRaisesRegex(ValueError, "unreviewed"):
                check([file, other], before * 2)
            file.write_bytes(b"edited content")
            with self.assertRaisesRegex(ValueError, "changed"):
                check([file], before)
            with self.assertRaisesRegex(ValueError, "unreviewed"):
                check([file], [dict(before[0], sha256=CHECK["digest"](file))])
        finally:
            namespace["REVIEWED_NAMES"] = original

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
