# SPDX-License-Identifier: MIT
"""Synthetic samples for an observation-only R25T build. No devices."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from sheng import sheng_metal_stats as metal
from sheng import sheng_refresh as refresh
from sheng import sheng_rotation_paths as rotation


def log_rows(**end):
    for n in (256, 512):
        for name, fields in rotation.FIELDS.items():
            # The legacy blur group has its own "other" counter.
            values = dict.fromkeys(fields, 0)
            if n == 512:
                for key in fields:
                    if name != "blur" or key != "other":
                        values[key] = end.get(key, 0)
            values["n"] = n
            yield [n, name, values]


class Rotation(unittest.TestCase):
    def test_markers_and_disjoint_counts(self):
        names = [f for g in rotation.GROUPS for f in rotation.FIELDS[g] if f != "n"]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(refresh.ROTATION_MARKERS, tuple(
            (metal.SCHEMAS[k][0] + " ").encode() for k in rotation.GROUPS))

    def test_numeric_only(self):
        for group in rotation.GROUPS:
            prefix, fields = metal.SCHEMAS[group]
            msg = prefix + " " + " ".join(f"{key}=1" for key in fields.split())
            self.assertEqual(metal.decode(msg)[0], group)
            for bad in (msg + " extra=1", msg.replace("n=1 ", "n=0 "), msg + " private",
                        msg.replace("n=1 ", "n=18446744073709551616 ")):
                self.assertIsNone(metal.decode(bad))

    def test_previous_measurements_do_not_imply_zero(self):
        rows = [r for r in log_rows(fr3=3, frag=4) if r[1] == "blur"]
        out = rotation.summarize(rows, 256, 512)
        self.assertEqual(out["status"], "legacy-no-rotation-observation")
        self.assertNotIn("rotpack", out["delta"])
        self.assertNotIn("priority_signal", out)

    def test_missing_and_partial(self):
        with self.assertRaises(ValueError):
            rotation.summarize(list(log_rows())[:-1], 256, 512)
        with self.assertRaises(ValueError):
            rotation.summarize([r for r in log_rows() if r[1] != "rotpack"], 256, 512)
        with self.assertRaises(ValueError):
            rotation.summarize(log_rows(), 256, 1024)

    def test_invalid_intervals(self):
        rows = list(log_rows())
        for seq in (list(reversed(rows)), rows + rows):
            with self.assertRaises(ValueError):
                rotation.summarize(seq, 256, 512)
        for end in (dict(src3=-1), dict(src3=2**64), dict(src3=True),
                    dict(policy=1), dict(fb=3, cap=0)):
            with self.assertRaises(ValueError):
                rotation.summarize(log_rows(**end), 256, 512)

    def test_skew_before_suggestion(self):
        out = rotation.summarize(log_rows(src3=4, cold=4), 256, 512)
        self.assertEqual(out["status"], "boundary-skew")
        self.assertEqual(out["priority_signal"], "check-snapshot-boundaries")

    def test_ambiguous_and_first_use(self):
        out = rotation.summarize(log_rows(src3=1, shared=1), 256, 512)
        self.assertEqual(out["priority_signal"], "classify-ambiguous-stages")
        def outcome(**counts):
            result = rotation.summarize(log_rows(src3=1, read=1, gpu=1, norm=1, other=1,
                                                 **counts), 256, 512)
            self.assertEqual(result["status"], "observed")
            return result["priority_signal"]
        self.assertEqual(outcome(cold=1, same=1), "check-first-use-order")
        self.assertEqual(outcome(cold=1, same=1, badWH=1), "check-packed-geometry-or-address")
        self.assertEqual(outcome(covered=1, same=1, sameFetch=1), "inspect-same-output-feedback")
        self.assertEqual(outcome(copied=1, offPart=1, toSide=1, sideNorm=1), "inspect-intermediate-uv")


if __name__ == "__main__":
    unittest.main()
