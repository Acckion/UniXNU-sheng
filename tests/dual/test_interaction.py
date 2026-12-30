# SPDX-License-Identifier: MIT
"""R26 host tests. Decode only synthetic samples and local files."""
from copy import deepcopy
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

from test_ui_policy import line, sample, perf, ui, verify, ROOT
from test_rotation_paths import log_rows
from sheng import sheng_metal_stats as metal
from sheng import sheng_refresh as refresh
from sheng import sheng_r26_review as review
from sheng import sheng_r26_load as burst


def counts(n, on=True):
    return [int(on)] + [v*n*int(on) for v in (40, 1, 5, 3, 2, 149, 41)] + [n]


def record(i, *, on=True, frames=True, **changes):
    points = [(25000, 1, 123, 0, 80)] if frames else []
    args = dict(eco=counts(i, on), dpu=[i, i if frames else 0]+[0]*10)
    args.update(changes)
    return sample(i, *points, **args)


def geometry(r26=True, *, display=True, **changes):
    status = dict(src3=3, read=3, gpu=3, reversed=3, offPart=3, mixed=3, other=3, toSide=3)
    rows = list(log_rows(**status if display else {}))
    for n in (256, 512):
        data = dict.fromkeys(metal.SCHEMAS["fsuv"][1].split(), 0)
        if display and n == 512:
            data.update(reads=3, tagged=3, ready=5, shape=5, dynamic=5, active=5 if r26 else 0, slot1=3)
            data.update(changes)
        data["n"] = n
        rows.append([n, "fsuv", data])
    return rows


class Build(unittest.TestCase):
    def test_private_pm4_path_only(self):
        stable = runpy.run_path(str(ROOT / "scripts/build-sheng-runtime.py"))["stable_pm4_command"]
        source = ROOT.resolve()/"NativeMetal"
        cmd = ["/usr/bin/clang++", "-O3", "-c", source/"cpp/pm4-a740/src/emitter.cpp", "-o", "e.o"]
        result = stable(cmd, source)
        self.assertEqual(result[1], f"-fmacro-prefix-map={source}=NativeMetal")
        self.assertEqual(result[:1] + result[2:], cmd)
        for other in (cmd[:1], cmd[:3], cmd[:3]+[source/"cpp/pm4-a740/src2/f.cpp"],
                      cmd[:3]+[source/"objc/plugin.mm"], ["ar", *cmd[1:]], ["clang++", "-bundle"]):
            self.assertIs(stable(other, source), other)


class Burst(unittest.TestCase):
    def test_property_readers_are_bounded_and_aggregated(self):
        row = b'[metal askers] notSystem:7 HelloPosterExtensio:9 PosterBoard:2 FakePoster:9'
        banner = b'X3 L e0/0 p0/1/1 foo b190/0 B170 AegirP'
        info = burst.plugin_activity([row, banner])
        self.assertEqual(info, dict(listed_readers=4, listed_poster_readers=2,
            listed_poster_queries=11, binary_lookups=190, bundle_lookups=170, last_prefix_class=3))
        for bad in (row+b' broken', row+b' notSystem:1', row+b' X:4294967296'):
            self.assertIsNone(burst.plugin_activity([bad])['listed_poster_queries'])
        self.assertIsNone(burst.plugin_activity([banner, banner])['binary_lookups'])
        self.assertEqual(burst.plugin_activity([banner[:-6]+b'Other'])['last_prefix_class'], 0)

    def test_bad_clocks_gaps_and_unknown_sources(self):
        a, b = record(1), record(2)
        b["mem"][5] -= 64
        b["buffers"][2] += 30
        summary, steps = burst.analyze([a, b], 'R26')
        self.assertTrue(steps[0]['cpu_bo_free'])
        self.assertIsNone(steps[0]['holders'])
        self.assertIsNone(steps[0]['cpu_bo_free_tables'])
        self.assertIsNone(steps[0]['saved_delta']['queue_create'])
        self.assertFalse(summary['cause_known'])
        self.assertEqual(burst.kernel_tag("R25G"), refresh.RELEASES["R25G"].encode())
        for label in ("R26D", "R26E"):
            self.assertIn(label, burst.RELEASES)
            variant, steps_v = burst.analyze([a, b], label)
            self.assertEqual(steps_v, steps)
            self.assertEqual(variant["version_requested"], label)
        self.assertIsNone(burst.interval(a, dict(b, lost=[0, 0, 1]))['all_ge90'])
        self.assertIsNone(burst.interval(a, dict(b, us=a['us']+4700000))['all_ge90'])
        self.assertFalse(burst.interval(a, dict(b, idle_us=[900000]+[0]*7))['all_ge90'])
        for other in [dict(b, seq=5), dict(b, us=a['us']), dict(b, start_us=1)]:
            with self.assertRaises(ValueError):
                burst.interval(a, other)
        with self.assertRaises(ValueError):
            burst.interval(a, b, {'queue_create':12}, {'queue_create':2})
        with self.assertRaises(ValueError):
            burst.analyze([a, b], 'R26B')
        result, _ = burst.analyze([a, b, record(4)], 'R26')
        self.assertIsNone(result['last_interval'])
        self.assertEqual(result['discontinuities'], 1)

    def test_bounded_owner_aggregate(self):
        ws = b'[obs3 ws] submit pid=159357'
        prior = b'[bo owners] 159357:90/40(100) 51:7/1(7)'
        now = b'[bo owners] 159357:87/37(100) 961802:19/19(19)'
        p, q = burst.ownership([ws, prior]), burst.ownership([ws, now])
        d = burst.owner_changes(p, q)
        self.assertEqual((d['appeared_MiB'], d['disappeared_MiB'], d['appeared_19_19_19']), (19, 7, 1))
        self.assertEqual(d['compositor_delta_MiB'], -3)
        self.assertNotIn('159357', str(d))
        self.assertNotIn('961802', str(d))
        self.assertIsNone(burst.owner_changes(p, burst.ownership([now]))['compositor_delta_MiB'])
        for items in ([], [prior, prior], [prior+b' 51:3/1(1)'], [prior+b' text'], [now[:-1]]):
            self.assertIsNone(burst.owner_changes(p, burst.ownership(items)))

    def test_match_storage_and_classify_without_ids(self):
        data = bytearray(2*65536 + 33*4096 + 65536)
        rows = []
        for i in (1, 2):
            at = (33+i*16)*4096
            body = (f'#slot {i} t={i*2}s tag=dual-r26\n'.encode()
                    + line(i, eco=counts(i)) + b'\n'
                    + f'[gpu methods+] 11:{i}/0/{356*i}\n'.encode()
                    + f'[gpu tables] cp 0 live {i} peak 8 fail ab step 2\n'.encode()
                    + b'[bo owners] 491023:19/19(19)\n\0')
            data[at:at+len(body)] = body
            rows.append(perf.read_slot(bytes(data), i, b'dual-r26'))
        report, steps = burst.analyze(rows, 'R26', blob=bytes(data))
        self.assertNotIn('491023', str(report))
        self.assertEqual(steps[0]['saved_delta']['queue_create'], 1)
        self.assertEqual(steps[0]['saved']['bo_pattern'], 1)
        self.assertEqual(steps[0]['saved']['table_fail'], 0xab)
        with self.assertRaises(ValueError):
            burst.analyze(rows, 'R26C', blob=bytes(data))
        with self.assertRaises(ValueError):
            burst.saved_counters(bytes(data), dict(rows[0], us=1), 'R26')


class Interaction(unittest.TestCase):
    def test_compiled_policy(self):
        with tempfile.TemporaryDirectory() as root:
            exe = Path(root)/'interaction'
            subprocess.run([os.environ.get("CXX", "clang++"), "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror",
                            "-I", ROOT/'package', ROOT/'tests/tablet-cpu/interaction.cpp', '-o', exe], check=True)
            subprocess.run([exe], timeout=30, check=True, capture_output=True)

    def test_active_and_control(self):
        for on in (True, False):
            rows = [record(i, on=on) for i in range(1, 4)]
            self.assertEqual(perf.validate(rows[0]), rows[0])
            g = perf.summarize(rows)['governor']
            self.assertEqual(g["kernel_profile"], "R26")
            self.assertEqual(g["interaction"]["adaptive"], on)
            self.assertEqual(g["interaction"]["counts"]["lower_prime"], 4 if on else 0)
            self.assertEqual(g["interaction"]["counts"]["gpu_resync"], 2)
            self.assertEqual(set(g["compatible_releases"]), {"R26", "R26C"} if on else {"R26B"})
            self.assertNotIn("R26", ui.report([sample(1)])["compatible_releases"])
            self.assertFalse(ui.matches_release(rows[0], b'dual-t25'))
            self.assertFalse(ui.matches_release(sample(1), b'dual-r26'))
            self.assertFalse(ui.matches_release({}, b'dual-unknown'))
            self.assertFalse(ui.matches_release({}, b'dual-r26'))

    def test_missing_governor_snapshot(self):
        empty = sample(0, governor=[0]*19, eco=[0]*9)
        self.assertIsNone(ui.report([empty])["interaction"]["adaptive"])
        partial = ui.report([empty, record(1), record(2)])
        self.assertEqual(partial["missing_samples"], 1)
        self.assertEqual(partial["interaction"]["slots"], [1, 2])
        with self.assertRaises(ValueError):
            review.window([empty, record(1), record(2)], 0, 2, "R26")

    def test_invalid_and_reversed(self):
        for idx, bad in ((0, 2), (0, 0), (1, 101), (2, 110), (3, 41), (4, 41), (5, 41),
                         (6, 80), (7, 110), (8, -1), (8, 2**32)):
            eco = counts(1)
            eco[idx] = bad
            with self.subTest(idx=idx), self.assertRaises(ValueError):
                sample(1, eco=eco)
        for bad in (counts(1)[:-1], counts(1)+[0]):
            with self.assertRaises(ValueError):
                sample(1, eco=bad)
        with self.assertRaises(ValueError):
            sample(1, mode=1, eco=counts(1))
        with self.assertRaises(ValueError):
            perf.validate(dict(record(1), eco=[True] + counts(1)[1:]))
        for bad in (sample(2), record(2, on=False), record(2, start_us=123),
                    record(2, eco=counts(0)), record(2, eco=[1,46,2,40,6,4,150,43,2])):
            with self.subTest(bad=bad.get("eco")), self.assertRaises(ValueError):
                perf.summarize([record(1), bad])

    def test_slot_binding(self):
        for tag, on in (("dual-c26", True), ("dual-r26", True), ("dual-b26", False), ("dual-t25", None)):
            head = f"#slot 1 t=2s tag={tag}\n".encode()
            for actual in (None, True, False):
                args = {} if actual is None else dict(eco=counts(1, actual))
                data = bytes((33+16)*4096) + head + line(1, **args) + b"\0"
                row = perf.read_slot(data, 1, tag.encode())
                self.assertEqual(row is not None, on == actual)

    def test_sampled_times(self):
        rows = [record(i) for i in range(1, 5)]
        for label in ("R26", "R26C"):
            out = review.window(rows, 1, 4, label)
            self.assertEqual((out["seconds"], out["latches"]), (6.0, 3))
            self.assertIsNone(out["samples_mC"]["gpu"]["peak_mC"])
            self.assertEqual(out["samples_mC"]["gpu"]["missing"], 4)
            self.assertIsNone(out["mean_stamped_cp_us"])
            self.assertIsNone(out["stamped_gpu_sum_per_latch_us"])
            self.assertIsNone(out["cp_coverage_pct"])
            result = review.motion(rows, 1, 4, label)
            self.assertFalse(result["tag_verified_by_performance_alone"])
            self.assertEqual(result["scene"]["recent_touch"]["intervals"], 3)
            self.assertEqual(result["interior"]["latches"], 2)
        idle = [record(i, frames=False) for i in range(1, 5)]
        self.assertIsNone(review.window(idle, 1, 4, "R26")["submissions_per_latch"])
        with self.assertRaises(ValueError):
            review.motion(idle, 1, 4, "R26")
        for wrong in ("R26B", "R25T", "R27"):
            with self.assertRaises(ValueError):
                review.window(rows, 1, 4, wrong)

    def test_find_runs_preserves_boundaries(self):
        # Five two-second gaps, with a neutral latch before and after.
        rows = [record(i) for i in range(1, 9)]
        for row in (rows[0], rows[-1]):
            row["frames"] = [(row["frames"][0][0], 0)]
        out = review.motions(rows, "R26")["runs"]
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["slots"], [2, 7])
        self.assertEqual(out[0]["status"], "bounded")
        self.assertEqual(out[0]["delivered"]["intervals"], 5)
        for cut in (rows[:-1], rows[1:]):
            self.assertEqual(review.motions(cut, "R26")["runs"],
                             [dict(slots=[2, 7], status="invalid-interval")])
        self.assertEqual(review.motions(rows[1:4], "R26")["runs"], [])
        for bad in (rows[::-1], rows + rows, [*rows, record(9, start_us=100)]):
            with self.assertRaises(ValueError):
                review.motions(bad, "R26")
        with self.assertRaises(ValueError):
            review.motions(rows, "R26B")

    def test_no_interpolation_or_false_continuity(self):
        altered = (
            dict(panic_us=100), dict(lost=[1,0,0]), dict(events=[1,8]), dict(start_us=100),
            dict(seq=1), dict(dpu=[2,1]+[0]*10), dict(us=22_000_000), dict(speed=[1001]+[0]*6),
            dict(wdt=[2,2,1,0,1,1,1,0]), dict(gpu=[1,40,0,1,0,1]),
            dict(phases=[1]+[0]*21), dict(phase_us=[1]+[0]*5))
        for bad in altered:
            rows = [record(i) for i in range(1, 5)]
            rows[1].update(bad)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                review.window(rows, 1, 4, "R26")
        with self.assertRaises(ValueError):
            review.window([record(1), record(3)], 1, 3, "R26")

    def test_release_switches_and_adt_bounds(self):
        p = verify["payload"]
        preset = "build-tag=dual-r25 vsync=120 vsync-fixed=0 dpu-vblank=1 dpu-scanout=2 dpu-layers=2".split()
        assignment = {"balanced":"dual-r26", "uv-probe":"dual-c26", "baseline":"dual-b26"}
        source = dict(kernel_args="epoch=8 "+" ".join(refresh.select(preset, ui="textures")),
                      firmware_files={k: "old" for k in p.FILES}, tablet_model="panel")
        for mode, tag in assignment.items():
            selected = refresh.select(preset, ui=mode)
            self.assertEqual(refresh.profile(selected), tag)
            for flag in ("sheng-rotation=0", "sheng-uv-pair=1", "vsync-fixed=1", "build-tag=dual-r26"):
                with self.assertRaises(ValueError):
                    refresh.profile(selected + [flag])
            candidate = deepcopy(source)
            candidate["kernel_args"] = "epoch=9 "+" ".join(selected)
            for key in p.FILES:
                if key not in (p.SEED, p.KERNEL+".vroot"):
                    candidate['firmware_files'][key] = "new"
            compare = verify["compare_interaction"]
            compare(source, candidate)
            for key in p.FILES:
                bad = deepcopy(candidate)
                bad["firmware_files"][key] = "x" if bad["firmware_files"][key] == "old" else "old"
                with self.assertRaises(ValueError):
                    compare(source, bad)
            for change in (" epoch=4", " build-tag="+tag, " unreviewed=1", " "+"x"*1000):
                with self.assertRaises(ValueError):
                    compare(source, dict(candidate, kernel_args=candidate["kernel_args"]+change))
            with self.assertRaises(ValueError):
                compare(source, dict(candidate, tablet_model="other"))


class UVSelection(unittest.TestCase):
    def test_r26d_requires_fresh_matching_plugin_streams(self):
        rows = geometry(slot1=0, slot3=3)
        self.assertEqual(review.kernel_tag("R26D"), review.kernel_tag("R26"))
        with self.assertRaises(ValueError):
            review.geometry_span(rows, "R26D", True)
        for group, active in (
                ("fsemit", dict(read=3, fixed=2, other=1, bound=2, bFixed=2, drawFixed=5)),
                ("fsmix", dict(mixed=3, both=3, tagged=3)),
                ("rotcost", dict(cb=4, present=2, offscreen=2, segmented=1, conflict=2))):
            for n in (256, 512):
                data = dict.fromkeys(metal.SCHEMAS[group][1].split(), 0)
                if n == 512:
                    data.update(active)
                data["n"] = n
                rows.append([n, group, data])
        out = review.geometry_span(rows, "R26D", True)
        self.assertEqual(out["status"], "switched")
        self.assertEqual(out["portrait_detail"]["fsemit"]["selected_draws"], 5)
        self.assertEqual(out["portrait_detail"]["fsemit"]["bound_descriptors"], 2)
        self.assertEqual(out["portrait_detail"]["rotcost"]["seals"], 2)
        self.assertEqual(out["visual_confirmation"], "required")
        self.assertEqual(review.kernel_tag("R26E"), review.kernel_tag("R26"))
        with self.assertRaises(ValueError):
            review.geometry_span(rows, "R26E", True)
        for group in ("fsedge", "fsdrop"):
            for n in (256,512):
                data = dict.fromkeys(metal.SCHEMAS[group][1].split(), 0)
                if group == "fsedge":
                    data.update(okWH=3072*65536+2048 if n==256 else 2048*65536+3025)
                    if n == 512:
                        data.update(draw=3, emit=1, panel=2, strip=1)
                data["n"] = n
                rows.append([n, group, data])
        edge = review.geometry_span(rows, "R26E", True)
        self.assertEqual(edge["portrait_detail"]["fsedge"]["delta"]["draw"], 3)
        rows[-1][2].update(miss=1, target=1)
        with self.assertRaises(ValueError):
            review.geometry_span(rows, "R26E", True)
        inconsistent = next(row[2] for row in rows if row[1] == "fsemit" and row[0] == 512)
        inconsistent["drawFixed"] = 4
        with self.assertRaises(ValueError):
            review.geometry_span(rows, "R26D", True)

    def test_common_endpoints_require_every_stream(self):
        rows = geometry()
        observed = review.geometry_span(rows, "R26", True)
        self.assertEqual(observed["scope"], [256, 512])
        self.assertEqual(observed["common_endpoints"], 2)
        self.assertTrue(observed["assumes_single_orientation"])
        self.assertEqual(observed["selected_draws"], 5)
        self.assertTrue(all(v == 0 for v in observed["unpaired_endpoints"].values()))
        for bad in (rows[:-1], rows[::-1], rows + rows):
            with self.assertRaises(ValueError):
                review.geometry_span(bad, "R26", True)
        legacy = [r for r in rows if r[1] != 'fsuv']
        self.assertEqual(review.geometry_span(legacy, "R25T", True)["status"], "historical-control")

    def test_sampling_does_not_count_draws_as_bindings(self):
        for name in ("R26", "R26C", "R26B"):
            rows = geometry(name=="R26")
            out = review.uv(rows, 256, 512, name, portrait=True)
            self.assertEqual(out["status"], "switched" if name=="R26" else "eligible-control")
            self.assertEqual(out["mode3_reads"], 3)
            self.assertEqual(out["matched_draws"], 5)
            self.assertEqual(out["selected_draws"], 5 if name=="R26" else 0)
            self.assertEqual(out["visual_confirmation"], "required")
        rows = geometry(display=False)
        self.assertEqual(review.uv(rows,256,512,"R26",portrait=False)["status"], "no-rotated-input")
        self.assertEqual(review.uv(geometry(),256,512,"R26",portrait=False)["status"],
                         "unexpected-rotation-in-landscape")

    def test_telemetry_required(self):
        r = geometry()[:-2]
        self.assertEqual(review.uv(r,256,512,"R25T")["status"], "historical-control")
        self.assertEqual(review.uv(r,256,512,"R26")["status"], "no-uv-telemetry")
        for data, label in ((geometry(), "R25T"), (geometry(False), "R26"), (geometry(), "R26C"),
                            (geometry(), "R26B"), (geometry()[:-1], "R26"), (geometry(active=6), "R26"),
                            (geometry(reads=4), "R26"), (geometry(embedded=1), "R26"),
                            (geometry(slot3=1), "R26"), (geometry(reads=True), "R26")):
            with self.subTest(label=label), self.assertRaises(ValueError):
                review.uv(data,256,512,label)

    def test_parser_rejects_extra_data(self):
        prefix, names = metal.SCHEMAS["fsuv"]
        value = geometry()[-1][2]
        msg = prefix+" "+" ".join(f"{k}={value[k]}" for k in names.split())
        self.assertEqual(metal.decode(msg), ("fsuv", value))
        for bad in (msg+" text", msg.replace("ready=5","ready=4"), msg.replace("n=512","n=0"),
                    msg.replace("reads=3","reads=18446744073709551616")):
            self.assertIsNone(metal.decode(bad))


if __name__ == "__main__":
    unittest.main()
