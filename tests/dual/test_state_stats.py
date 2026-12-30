# SPDX-License-Identifier: MIT
"""Cross-check the actual compositor messages, valid deltas and impossible counters."""
import re
import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'scripts'))
from sheng import sheng_metal_stats as stats


def parse(a, b):
    left = stats.decode(a)
    right = stats.decode(b)
    return stats.summarize([(50, *left), (80, *right)])[left[0]]


class StateStats(unittest.TestCase):
    STATE = "nmv2-sheng-state-v1 n=16 single=13 hit=11 direct=5 big=4 clear=1 load=2 ubwc=3 fb=2 one=1 lost=0"
    STATE2 = "nmv2-sheng-state-v1 n=64 single=25 hit=20 direct=9 big=9 clear=3 load=4 ubwc=5 fb=3 one=4 lost=0"
    TIME = "nmv2-sheng-encode-v1 n=16 batches=10 ns=3000000 us250=2 ms1=1 ms3=0 lost=0"
    TIME2 = "nmv2-sheng-encode-v1 n=64 batches=20 ns=8000000 us250=5 ms1=3 ms3=1 lost=0"

    def test_accepted_and_interpreted(self):
        state = parse(self.STATE, self.STATE2)
        self.assertEqual(state["replay_pct"], 75)
        self.assertEqual(state["replayed_dwords"], 9*39)
        self.assertEqual(state["delta"]["big"], 5)
        self.assertEqual(parse(self.TIME, self.TIME2)["mean_encode_us"], 500.0)
        self.assertIsNone(parse(self.TIME, self.TIME.replace("n=16", "n=64"))["mean_encode_us"])
        self.assertIsNone(parse(self.STATE, self.STATE.replace("n=16","n=64"))["replay_pct"])

    def test_reject(self):
        for item in [self.STATE+" id=1", self.TIME+" name=something", " "+self.TIME, self.TIME[:-1],
                     self.STATE.replace("hit=11","hit=14"), self.STATE.replace("hit=11","hit=4"),
                     self.STATE.replace("single=13","single=1"),
                     self.STATE.replace("one=1","one=5"), self.STATE.replace("ubwc=3","ubwc=5"),
                     self.STATE.replace("clear=1","clear=3"), self.TIME.replace("ms3=0","ms3=2"),
                     self.TIME.replace("ms1=1","ms1=3"), self.TIME.replace("us250=2","us250=11"),
                     self.TIME.replace("ns=3000000","ns=1249999"),
                     self.TIME.replace("ns=3000000","ns=6000000"),
                     self.TIME.replace("ns=3000000","ns=18446744073709551616")]:
            self.assertIsNone(stats.decode(item),item)

    def test_reject_invalid_segments(self):
        for x,y in [(self.STATE,self.STATE2),(self.TIME,self.TIME2)]:
            self.assertEqual(parse(x,y.replace("lost=0","lost=1"))["status"],"incomplete")
            self.assertEqual(parse(y,x)["status"],"reset-or-out-of-order")
        self.assertEqual(parse(self.STATE,self.STATE2.replace("single=25","single=21"))["status"],"incomplete")
        self.assertEqual(parse(self.TIME,self.TIME2.replace("ns=8000000","ns=7200000"))["status"],"incomplete")
        self.assertEqual(parse(self.TIME,self.TIME2.replace("ns=8000000","ns=7250000"))["status"],"observed")

    def test_format(self):
        text=(ROOT/'patches/tablet-gpu/runtime/a740-compositor.patch').read_text()
        for group in ("state","encode"):
            prefix,keys=stats.SCHEMAS[group]
            raw=re.findall('"('+re.escape(prefix)+' [^"]+)"',text)
            self.assertEqual(len(raw),1)
            self.assertEqual(raw[0],prefix+" n=%{public}u"+"".join(
                f" {k}=%{{public}}llu" for k in keys.split()[1:]))
            self.assertLess(len(raw[0].replace("%{public}llu","9"*20)),900)
        self.assertNotIn("nmv2-sheng-fp16-v1",text)
