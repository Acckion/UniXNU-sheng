# SPDX-License-Identifier: MIT
"""Exercise aligned R24 and baseline measurements without a device."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from sheng import sheng_state_windows as windows


def sample(n, i):
    def scaled(**values):
        return {"n": n, **{k: v*i for k, v in values.items()}, "lost": 0}

    size = scaled(sys=18, small=10, medium=2, large=2, over=4, pixels=10_000_000,
                  one=10, fb=3, vp=14, elide=9)
    rt = scaled(single=17, clear=8, load=9, store=17, tiled=1, ubwc=10, fp16=15)
    state = scaled(single=17, hit=15, direct=9, big=3, clear=1, load=2, ubwc=2, fb=1, one=3)
    encode = scaled(batches=6, ns=4_500_000, us250=3, ms1=2, ms3=1)
    passes = dict.fromkeys(windows.stats.SCHEMAS["passes"][1].split(), 0)
    del passes["ios_rej"]
    passes.update(dict.fromkeys(windows.stats.REJECTIONS, 0))
    # Uninstrumented batches before n=16 can add an arbitrary constant offset.
    passes.update(submits=n, sysmem=18*i+50)
    return [(n, label, group) for label, group in (
        ("size", size), ("rt", rt), ("state", state), ("encode", encode), ("passes", passes))]


def sequence():
    return sample(256, 1) + sample(512, 2) + sample(768, 3)


class TestStateWindows(unittest.TestCase):
    def test_totals(self):
        r = windows.report(sequence(), 256, 768)
        self.assertEqual(r["status"], "observed")
        self.assertEqual(len(r["steps"]), 2)
        t = r["total"]
        self.assertEqual(t["submits"], 512)
        self.assertEqual(t["large_fp16"]["big"], 6)
        self.assertEqual(t["replay"], dict(direct=18, split=12, hit_pct=88.24, reused_dwords=1170))
        self.assertEqual(t["encoding"]["mean_us"], 750)
        self.assertEqual(t["encoding"]["batches"], 12)
        self.assertEqual(t["over_1mp_min_pixels"], 2*(10_000_000-10*65536-2*262144-2*1048576))

    def test_empty_is_not_zero_work(self):
        self.assertEqual(windows.report([], 256, 512)["status"], "unavailable")
        data = [r for r in sequence() if r[1] not in ("state", "encode")]
        self.assertEqual(windows.report(data, 256, 512)["missing"], ["state", "encode"])
        t = windows.report(data, 256, 512, baseline=True)["total"]
        self.assertNotIn("encoding", t)
        self.assertEqual(t["sysmem_passes"], 18)
        empty = windows.report(sample(16, 0)+sample(64, 0)+sample(256, 0), 16, 256)["total"]
        self.assertIsNone(empty["encoding"]["mean_us"])
        self.assertIsNone(empty["replay"]["hit_pct"])
        self.assertIsNone(empty["over_1mp_min_share_pct"])

    def test_missing_and_invalid_cadence(self):
        rows = sequence()
        for data in [rows[:7]+rows[8:], rows[:5]+rows[10:], rows[:-1], rows[1:],
                     rows[:2]+rows[1:], rows+rows, rows[:6]+[(62, *rows[6][1:])]+rows[7:]]:
            with self.assertRaises(ValueError):
                windows.report(data, 256, 768)
        for a, b in [(0, 256), (8, 64), (16, 16), (64, 16), (256, 513), (256, 2**32)]:
            with self.assertRaises(ValueError):
                windows.report(rows, a, b)

    def test_per_step_proof(self):
        # Endpoint deltas still look plausible when an intermediate snapshot is invalid.
        full = sequence()
        full[7][2]["hit"] = 32  # 17/17 is possible in just the first step.
        self.assertEqual(windows.report(full, 256, 768)["steps"][0]["replay"]["hit_pct"], 100)
        for column, field, value in [(4, "sysmem", 87), (1, "single", 35),
                                     (0, "elide", 17), (2, "hit", 33),
                                     (2, "big", 8), (2, "fb", 5), (3, "batches", 0),
                                     (2, "lost", 1), (2, "direct", True), (2, "big", 6.0),
                                     (0, "other", 1), (0, "one", -1), (3, "ns", 2**64)]:
            rows = sequence()
            rows[5+column][2][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                windows.report(rows, 256, 768)

    def test_json_and_unknown_keys(self):
        with tempfile.TemporaryDirectory() as folder:
            f = Path(folder)/"private.jsonl"
            f.write_text("".join(json.dumps(x)+"\n" for x in sequence()))
            self.assertEqual(windows.report(windows.read(f), 512, 768),
                             windows.report(sequence(), 512, 768))
            for bad in ['[16,"size",{"n":16,"n":16}]', "x"*4097, "{", "null",
                        '[16,"unexpected",{}]', '[true,"size",{}]']:
                f.write_text(bad)
                with self.assertRaises(ValueError):
                    windows.report(windows.read(f), 512, 768)

    def test_constant_offset_and_invalid_complement(self):
        for field, offset in [("single", 1), ("clear", -1), ("one", 1)]:
            rows = sequence()
            for _, name, counters in rows:
                if name == "state":
                    counters[field] += offset
            with self.subTest(field=field), self.assertRaises(ValueError):
                windows.report(rows, 256, 768)


if __name__ == "__main__":
    unittest.main()
