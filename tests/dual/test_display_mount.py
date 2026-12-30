# SPDX-License-Identifier: GPL-3.0-only
"""Checks use synthetic resource names. No system image or USB is required."""
import copy
from hashlib import sha256
import json
from pathlib import Path
from struct import pack
import sys
import tempfile
import unittest
from unittest.mock import patch
import runpy

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from sheng import sheng_display_mount as m
from sheng import sheng_refresh as r

SAMPLE = "synthetic-resource"
CHECK = sha256(SAMPLE.encode()).hexdigest()
TOOLS = runpy.run_path(str(ROOT/"scripts/pack-sheng-dual.py"))
words = lambda n: pack("<I", n)


class DisplayTrial(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tree = Path(tmp.name)/"tree.json"
        self.product = {"artwork-device-subtype": 2752, "artwork-scale-factor": 2,
                        m.CHROME: m.CHROME_NAME, m.FRAME: SAMPLE,
                        "irrelevant": "must not be copied"}
        self.encode()
        self.initial = {"chosen": {"u32": {"preserve": 22}}, "product": {"u32": {"keep": 100}}}
        self.before = {
            m.CHOSEN: {"chip-id": b"x", "unique-chip-id": b"y", "root-matching": b"a",
                       "dram-base": b"b", "dram-size": b"c", "random-seed": bytes(256)},
            m.PRODUCT: {m.CORNERS: pack("<II", 33, 1), "ui-background-quality": words(100),
                        "ui-weather-quality": words(100)},
        }
        self.after = copy.deepcopy(self.before)
        self.after[m.CHOSEN][m.BOOT_KEY] = words(m.BOOT)
        self.after[m.PANEL] = {"name": b"display0\0", "display-scale": words(2),
                               "surface-type": words(0), m.ROTATION: words(m.NATIVE),
                               m.CORNERS: pack("<4f", 33, 33, 33, 33),
                               m.CHROME: m.CHROME_NAME.encode()+b"\0",
                               m.FRAME: SAMPLE.encode()+b"\0"}

    def encode(self):
        self.tree.write_text(json.dumps({"device-tree": {"children": [
            {"product": self.product}, {"chosen": {"do-not-read": 1}}]}}))

    def test_explicit_profile(self):
        self.assertEqual((m.NATIVE, m.BOOT), (90, 270))
        commands = "build-tag=dual-r25 vsync=120 vsync-fixed=0 dpu-vblank=1 dpu-scanout=2 dpu-layers=2".split()
        changed = r.select(commands, ui="mount")
        self.assertEqual(r.profile(changed), "dual-g25")
        self.assertEqual(changed[1:], commands[1:])
        with self.assertRaises(ValueError):
            r.select(commands, ui="mount", fixed=True)

    def test_texture_profile_preserves_coordinates(self):
        keys = "build-tag=dual-r25 vsync=120 vsync-fixed=0 dpu-vblank=1 dpu-scanout=2 dpu-layers=2".split()
        observed = r.select(keys, ui='textures')
        self.assertEqual(r.profile(observed), 'dual-t25')
        self.assertEqual(r.MOUNTED, (r.MOUNT, r.TEXTURES, r.BALANCED, r.UV_PROBE, r.BASELINE))
        self.assertEqual(observed[1:], r.select(keys, ui='mount')[1:])
        self.assertNotIn(r.RENDER, r.MOUNTED)
        self.assertNotIn(r.OBSERVE, r.MOUNTED)
        with self.assertRaises(ValueError):
            r.select(keys, ui='textures', fixed=True)

    def test_panel_and_legacy_coordinate_model(self):
        # Older UI rotations 0, 90, 180, 270 are now 270, 0, 90, 180.
        # The raw axis orientation never changes.
        for old, new in ((0, 270), (90, 0), (180, 90), (270, 180)):
            self.assertEqual((new + m.NATIVE) % 360, old)
        self.assertEqual((m.NATIVE + m.BOOT) % 360, 0)
        for x in (0, 1, 500, 1524, 3046, 3047):
            for y in (0, 1, 601, 1016, 2030, 2031):
                px, py = y, 3047 - x
                self.assertTrue(0 <= px < 2032 and 0 <= py < 3048)
                self.assertEqual((3047 - py, px), (x, y))

    def test_stock_resources_only(self):
        with self.assertRaises(ValueError):
            m.configure(self.initial, self.tree)
        self.assertNotIn(m.BOOT_KEY, self.initial["chosen"]["u32"])
        with patch.object(m, "FRAME_ASSET_SHA256", CHECK):
            m.configure(self.initial, self.tree)
            p = self.initial["product"]["display0"]
            self.assertEqual(p["string"], {k: self.product[k] for k in (m.CHROME, m.FRAME)})
            self.assertNotIn("irrelevant", str(p))
            self.assertEqual(self.initial["chosen"]["u32"], {"preserve": 22, m.BOOT_KEY: m.BOOT})
            self.assertEqual(p["u32"][m.ROTATION], m.NATIVE)
            self.assertEqual(bytes.fromhex(p["bytes"][m.CORNERS]), pack("<4f", 33, 33, 33, 33))
            with self.assertRaises(ValueError):
                m.configure(self.initial, self.tree)

    def test_no_ambiguous_names_or_axes(self):
        with patch.object(m, "FRAME_ASSET_SHA256", CHECK):
            for field in (m.BOOT_KEY, m.ROTATION):
                clone = copy.deepcopy(self.initial)
                clone["chosen"]["u32"][field] = 0
                with self.assertRaises(ValueError):
                    m.configure(clone, self.tree)
            for field in self.product:
                if field == "irrelevant":
                    continue
                with patch.dict(self.product, {field: "unrelated"}):
                    self.encode()
                    with self.assertRaises(ValueError):
                        m.configure(self.initial, self.tree)

    def test_exact_panel_and_orientation(self):
        with patch.object(m, "FRAME_ASSET_SHA256", CHECK):
            m.verify(self.before, self.after)
            for field in self.after[m.PANEL]:
                bad = copy.deepcopy(self.after)
                bad[m.PANEL][field] += b"\0"
                with self.assertRaises(ValueError):
                    m.verify(self.before, bad)
            for node, field, value in ((m.CHOSEN, m.BOOT_KEY, words(0)),
                                       (m.CHOSEN, m.ROTATION, words(90)),
                                       (m.PANEL, "unexpected", words(1)),
                                       (m.PRODUCT, m.CORNERS, pack("<II", 34, 1)),
                                       (m.PRODUCT, "ui-background-quality", words(0)),
                                       ((*m.PRODUCT, "display1"), "surface-type", words(1))):
                bad = copy.deepcopy(self.after)
                bad.setdefault(node, {})[field] = value
                with self.assertRaises(ValueError):
                    m.verify(self.before, bad)


if __name__ == "__main__":
    unittest.main()
