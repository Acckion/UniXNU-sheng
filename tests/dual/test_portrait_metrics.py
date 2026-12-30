# SPDX-License-Identifier: MIT
"""R26D counters: selectors, descriptor emissions, commits, and passes are different units."""
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from sheng import sheng_metal_stats as m
from sheng import sheng_ui_session as ui


def msg(kind, tick, **fields):
    token, names = m.SCHEMAS[kind]
    assert set(fields) <= set(names.split()) - {"n"}
    return token + f" n={tick}" + "".join(
        f" {k}={fields.get(k, 0)}" for k in names.split()[1:])


def result(kind, start, end):
    return m.summarize([(0, *m.decode(msg(kind, 128, **start))),
                        (1000, *m.decode(msg(kind, 256, **end)))])[kind]


class Checks(unittest.TestCase):
    def test_emitter_field_names_and_order(self):
        patches = ROOT / "patches/tablet-gpu/runtime"
        names = ("portrait-sampling.patch", "sheng-fs-uv-r26edge.patch")
        code = "\n".join(line[1:] for file in names for line in
                         (patches / file).read_text().splitlines() if line.startswith('+'))
        for kind in ("fsmix", "rotcost", "fsemit", "fsedge", "fsdrop"):
            prefix, layout = m.SCHEMAS[kind]
            parts = code.split('"' + prefix + " ")
            self.assertEqual(len(parts), 2)
            body = parts[1].split('",', 1)[0]
            self.assertEqual(re.findall(r'([a-zA-Z]+)=%\{public\}(?:llu|u)', body), layout.split())
            self.assertIn(kind, ui.SOURCES["backboardd"])
            for source in ("SpringBoard", "Preferences"):
                self.assertNotIn(kind, ui.SOURCES[source])

    def test_numeric_only(self):
        for kind in ("fsmix", "rotcost", "fsemit", "fsedge", "fsdrop"):
            s = msg(kind, 128)
            self.assertEqual(m.decode(s)[0], kind)
            for t in (s+" uid=4", s[:-1], s.replace('n=128', 'n=-1'),
                      s.replace('n=128', 'n=18446744073709551616'), s+' filename=not_allowed'):
                self.assertIsNone(m.decode(t))

    def test_transition_snapshots_decrease_without_counter_reset(self):
        data = result("fsedge", dict(okWH=(3072 << 16) + 2048, panel=1, draw=1, landscape=1),
                      dict(okWH=(2048 << 16) + 3025, panel=1, draw=3, viewport=1,
                           strip=1, landscape=1, emit=2, lostWH=(2184 << 16) + 3270))
        self.assertEqual(data["last_sizes"], dict(okWH=[2048,3025], lostWH=[2184,3270]))
        self.assertNotIn("okWH", data["delta"])
        self.assertEqual(data["delta"]["draw"], 2)
        for wh in ((2032,3048), (3048,2032), (2048,3024), (0,3072), (2049,3072), (2048,3073)):
            self.assertIsNone(m.decode(msg("fsedge", 256, okWH=(wh[0] << 16) | wh[1])))
        self.assertIsNone(m.decode(msg("fsedge", 256, clipWH=0x100000001)))
        self.assertIsNone(m.decode(msg("fsedge", 256, draw=2, panel=1)))
        self.assertIsNone(m.decode(msg("fsedge", 256, landscape=1)))

    def test_transition_drop_accounting(self):
        self.assertIsNone(m.decode(msg("fsdrop", 256, miss=1, mask=1, source=1)))
        self.assertIsNone(m.decode(msg("fsdrop", 256, miss=4, mask=1, target=2)))
        self.assertEqual(result("fsdrop", {}, dict(miss=2, rect=1, area=1))["delta"]["miss"], 2)

    def test_mixed_coverage_is_not_conflated_with_application(self):
        data = result("fsmix", {}, dict(mixed=8, both=4, inlineOnly=3, multiple=1,
                                         tagged=5, offset=2, mismatch=1, hasPx=1))
        self.assertEqual((data["mixed_bindings"], data["paired_bindings"]), (8, 5))
        self.assertIsNone(m.decode(msg("fsmix", 1, mixed=1, tagged=1)))
        self.assertIsNone(m.decode(msg("fsmix", 1, mixed=1, tagged=1, multiple=1, hasPx=1)))

    def test_draw_and_descriptor_may_differ(self):
        data = result("fsemit", {}, dict(read=5, fixed=2, rim=1, sdf=1, other=1,
            bound=3, bFixed=1, bRim=1, bSdf=1, drawFixed=20, drawRim=2, drawSdf=1))
        self.assertEqual((data["bound_descriptors"], data["selected_draws"]), (3, 23))
        self.assertIsNone(m.decode(msg("fsemit", 1, read=1, fixed=1, bound=1, bSdf=1)))
        torn = result("fsemit", dict(read=1, fixed=1),
                      dict(read=2, fixed=1, other=1, bound=1, bFixed=1))
        self.assertEqual(torn["status"], "incomplete")

    def test_queue_seals_are_independent(self):
        data = result("rotcost", {}, dict(cb=3, present=1, offscreen=2, followers=6, segmented=1,
                       signal=3, conflict=5, cpuBlit=1, reverse=4, loadFull=1, loadPart=2))
        self.assertEqual((data["commands"], data["seals"]), (3, 9))
        for args in (dict(cb=1), dict(cb=1, present=1, wait=2), dict(reverse=1, loadPart=2)):
            self.assertIsNone(m.decode(msg("rotcost", 1, **args)))
        self.assertEqual(result("rotcost", dict(cb=2, offscreen=2), {})["status"],
                         "reset-or-out-of-order")


if __name__ == "__main__":
    unittest.main()
