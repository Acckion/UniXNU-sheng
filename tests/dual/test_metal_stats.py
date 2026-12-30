#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline fixtures for filtered NativeMetal statistics."""
import asyncio
import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from sheng import sheng_metal_stats as stats

REGION = "nmv2-sheng-region-v1 n=16 ext=10 disjoint=8 later=3 full=0"
AIR = "nmv2-sheng-air-v1 q=16 hit=9 miss=7 store=6 evict=0 purge=0 entries=6 bytes=8192"
PASSES = ("nmv2-pass-emit submits=16 gmem=10 sysmem=2 a740_demote=1 msaa_gmem=1 fb_gmem=0 "
          "fb_sysmem=1 pool_h=20 pool_m=2 stage_a=0 ios_h=5 ios_ah=2 ios_m=3 ios_e=7 "
          "ios_rej=1/2/3/4 nc_h=3 nc_m=2 th=19 tm=1 sa=23")


def record(ms, text):
    return (ms, *stats.decode(text))


class TestMetal(unittest.TestCase):
    def test_compositor_counts(self):
        size = ("nmv2-sheng-size-v1 n=16 sys=1 small=1 medium=0 large=0 over=0 "
                "pixels=65000 one=0 fb=0 vp=0 elide=0 lost=0")
        rt = "nmv2-sheng-rt-v1 n=16 single=1 clear=1 load=0 store=1 tiled=0 ubwc=0 fp16=1 lost=0"
        size2 = ("nmv2-sheng-size-v1 n=64 sys=3 small=1 medium=1 large=1 over=0 "
                 "pixels=500000 one=1 fb=0 vp=2 elide=1 lost=0")
        rt2 = "nmv2-sheng-rt-v1 n=64 single=3 clear=2 load=1 store=3 tiled=0 ubwc=1 fp16=1 lost=0"
        result = stats.summarize([record(0, size), record(0, rt), record(15, size2), record(15, rt2)])
        self.assertEqual(result["size"]["elided_pct"], 50)
        self.assertEqual(result["size"]["viewport_bytes_avoided"], 120)
        self.assertEqual(result["rt"]["delta"]["load"], 1)
        self.assertEqual(result["rt"]["delta"]["fp16"], 0)
        for bad in (size.replace("sys=1", "sys=0"), size.replace("vp=0", "vp=2"),
                    size2.replace("pixels=500000", "pixels=10000"), size2 + " name=X",
                    rt2.replace("tiled=0", "tiled=3"), rt2.replace("clear=2", "clear=3")):
            self.assertIsNone(stats.decode(bad))
        for end in (size2.replace("lost=0", "lost=1"), size2.replace("pixels=500000", "pixels=340000")):
            result = stats.summarize([record(0, size), record(2, end)])["size"]
            self.assertEqual(result["status"], "incomplete")
            self.assertNotIn("elided_pct", result)

    def test_strict_allowlist(self):
        for text in (AIR + " new=value", "other " + AIR, REGION.replace("16", "-2"),
                     PASSES.replace("/3", ""), AIR.replace("8192", "4194305"),
                     AIR.replace("entries=6", "entries=513"), REGION.replace("16", "0"),
                     PASSES.replace("sysmem=2", "key=2"), AIR.replace("16", str(1 << 64)),
                     AIR.replace("8192", "<private>"), AIR.replace("16", "１"), None):
            with self.subTest(text=text):
                self.assertIsNone(stats.decode(text))

    def test_process_selection(self):
        self.assertEqual(stats.pid_for({"52": {"ProcessName": "backboardd"}}, "backboardd"), 52)
        for keys in ((0,), (-1,), ("11", 20), ("all",), (2**31,), ()):
            with self.assertRaises(ValueError):
                stats.pid_for({k: {"ProcessName": "backboardd"} for k in keys}, "backboardd")
        with self.assertRaises(ValueError):
            stats.pid_for({3: {"ProcessName": "foreign"}}, "foreign")

    def test_deltas_distinguish_missing_and_zero(self):
        second = AIR.replace("q=16 hit=9 miss=7", "q=64 hit=45 miss=19").replace(
            "purge=0 entries=6 bytes=8192", "purge=1 entries=2 bytes=4096")
        passes = PASSES.replace("submits=16", "submits=64").replace("th=19 tm=1", "th=27 tm=3")
        report = stats.summarize([record(0, AIR), record(1, PASSES), record(5, REGION),
                                  record(6, second), record(9, passes)])
        self.assertEqual(report["region"]["status"], "insufficient")
        self.assertEqual(report["passes"]["transient_hit_pct"], 80)
        self.assertIsNone(report["passes"]["pool_hit_pct"])
        self.assertEqual(report["air"]["hit_pct"], 75)
        self.assertEqual(report["air"]["sampled_peak_bytes"], 8192)
        self.assertEqual(report["air"]["final_bytes"], 4096)
        self.assertEqual(report["air"]["delta"]["purge"], 1)
        self.assertNotIn("bytes", report["air"]["delta"])

    def test_restarts_are_not_counted(self):
        for last in (REGION, REGION.replace("n=16", "n=1"),
                     REGION.replace("n=16", "n=64").replace("ext=10", "ext=1")):
            r = stats.summarize([record(0, REGION), record(1, last)])["region"]
            self.assertEqual(r["status"], "reset-or-out-of-order")
            self.assertNotIn("delta", r)

    def test_stream_retains_only_numbers(self):
        async def source():
            for pid, msg in [(10, AIR), (40, "personal"), (40, AIR + " path=/example"),
                             (40, REGION), (40, REGION.replace("n=16", "n=256"))]:
                yield SimpleNamespace(pid=pid, message=msg)
        stream = io.StringIO()
        out = asyncio.run(stats.collect(source(), 40, 1, stream))
        rows = [json.loads(line) for line in stream.getvalue().splitlines()]
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(label == "region" and all(type(v) is int for v in data.values())
                            for _, label, data in rows))
        self.assertNotIn("personal", stream.getvalue())
        self.assertEqual(out["region"]["delta"]["n"], 240)
        self.assertEqual(out["region"]["delta"]["ext"], 0)
        self.assertEqual(out["air"]["samples"], 0)

    def test_link_timeout_is_not_a_completed_capture(self):
        async def source():
            yield SimpleNamespace(pid=1, message=REGION)
            raise TimeoutError("transport")
        with self.assertRaises(TimeoutError):
            asyncio.run(stats.collect(source(), 1, 1, io.StringIO()))
