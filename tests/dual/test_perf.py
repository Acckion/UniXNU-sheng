#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Host-only replay of R18/R19/R20 handoffs, latch encoding and v5 slots using invented data."""
import gzip
import json
import os
from pathlib import Path
import runpy
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from sheng import sheng_perf as perf

pack = runpy.run_path(str(ROOT / "scripts/pack-sheng-dual.py"))
rlog = runpy.run_path(str(ROOT / "scripts/read-sheng-log.py"))
M = 1 << 20


def handoff():
    return {"darwinboot-memory-size": struct.pack("<Q", 10 << 30),
            "darwinboot-memory-floor": struct.pack("<Q", 0x8c0000000),
            "darwinboot-memory-excluded": bytes(1024),
            "darwinboot-memory-outside": bytes(1024),
            "darwinboot-memory-outside-kept": struct.pack("<QQ", 0xd0000000, 0x70000),
            "darwinboot-loader-inputs": bytes(64)}


def line(n, pts=(), extended=True, **change):
    us = 20_000_000 + n * 2_000_000
    frames = "".join(f"{(phase << 30) + age:08x}" for age, phase in pts)
    fields = dict(seq=n, us=us, panic_us=0, usb_fail=0, events=[4*n, 4*n+4], touch=[1, 10],
                  wdt=[n, n, 0, 0, 1, 2, 1, 0],
                  mem=[10 << 30, 10 << 30, 10090*M, 640000, 0, 40000, 1000, 2000,
                       4000, 2000, 6000, 10, 50],
                  cpu=[2000, 0, n, 1700, 88, 2*n, 3000, 10, 0],
                  heat=[41500, 43000, 46000, -2147483648],
                  gpu=[2, 85, 0, 0, 0, 7], dpu=[n, n] + [0]*10,
                  frames=frames or "-", lost=[0, 0, 0])
    if extended:
        fields.update(logger_s=2*n, unsupported=n//3, idle=[111]*8, irq=[n]*7+[1])
    fields.update(change)
    def val(v):
        return ",".join(map(str, v)) if isinstance(v, list) else str(v)
    return perf.LINE + " ".join(f"{k}={val(v)}" for k, v in fields.items()).encode() + b"\n"


def sample(n, *args, **kwargs):
    return perf.parse(line(n, *args, **kwargs))


class Memory(unittest.TestCase):
    def test_checked_adt(self):
        node = handoff()
        tree = {("device-tree", "chosen"): node}
        self.assertEqual(len(pack["check_memory"](tree)), 6)
        for k in node:
            with self.subTest(key=k), self.assertRaises(ValueError):
                pack["check_memory"]({("root", "chosen"): {**node, k: b"\x01"+node[k][1:]}})
        with self.assertRaises(ValueError):
            pack["check_memory"]({**tree, ("another", "chosen"): node})

    def test_handoff_only(self):
        node = handoff()
        node["darwinboot-memory-excluded"] = struct.pack("<QQ", 0x9c0000000, 4096) + bytes(1008)
        node["darwinboot-memory-outside"] = struct.pack("<QQ", 0x80000000, M) + bytes(1008)
        result = perf.memory_snapshot(node)
        self.assertEqual(result["excluded_bytes"], 4096)
        self.assertEqual(result["outside_use"], "handoff-only")
        self.assertEqual(result["outside_table_bytes"], M)
        self.assertEqual(result["window_bytes"], 10 << 30)
        self.assertNotIn("0x80000000", str(result))
        self.assertEqual(perf.mem_stats(sample(2))["managed_MiB"], 10000)
        self.assertEqual(perf.mem_stats(sample(2))["free_MiB"], 625)

    def test_bad_map(self):
        node = handoff()
        for suffix, val in (("floor", bytes(8)), ("size", struct.pack("<Q", 12 << 30)),
                            ("outside-kept", bytes(16)), ("outside", bytes(16)),
                            ("outside", struct.pack("<QQ", 1, 4096) + bytes(1008)),
                            ("excluded", struct.pack("<QQ", 2**64-4096, 8192) + bytes(1008)),
                            ("outside", struct.pack("<QQQQ", M, M, M, M) + bytes(992))):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                perf.memory_snapshot({**node, "darwinboot-memory-"+suffix: val})
        for key in tuple(node)[:-1]:
            with self.assertRaises(ValueError):
                perf.memory_snapshot({k: v for k, v in node.items() if k != key})


def line2(n, *points, **change):
    props = dict(start_us=11_500_000, pressure=[512, 18, 1, 1, 2, 88], usb_link=[1, 1, 0],
                 planes=[n]*11, work=[n]*11, buffers=[n]*9 + [2**35 + n])
    props.update(change)
    encoded = "".join(f"{(phase<<30)|age:08x}{q:04x}{f:04x}{l:04x}" for age, phase, q, f, l in points)
    return line(n, frames=encoded or "-", **props).replace(perf.LINE, perf.LINE2, 1)


class Perf2(unittest.TestCase):
    def test_r20_timing(self):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d)/"gpu-timing"
            subprocess.run([os.environ.get("CXX", "c++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-I", ROOT/"package", Path(__file__).with_name("gpu_timing.cpp"),
                            "-o", exe], check=True)
            subprocess.run([exe], check=True)

    def test_r20_phases_and_mixed_rows(self):
        extra = {k: [0]*n for k, n in perf.R20.items()}
        a = perf.parse(line2(2, **extra))
        extra["phases"][0] = 10
        extra["phases"][4] = 9
        extra["phase_us"][0:3] = [230000, 108000, 250000]
        extra["issue_us"][0] = 10
        extra["issue_us"][6] = 1250
        extra["route"][0] = 11
        extra["speed"][0] = 821
        extra["idle_us"][0] = 1_000_000
        extra["idle_us"][1] = 4_000_000
        b = perf.parse(line2(3, **extra))
        a["route"][0] = 2**32 - 1
        m = perf.summarize([a, b])["timing"]
        self.assertEqual(m["cp_coverage_pct"], 90)
        self.assertEqual(m["mean_us"]["sw"], 23000)
        self.assertEqual(m["mean_us"]["cp"], 12000)
        self.assertEqual(m["mean_us"]["total"], 25000)
        self.assertEqual(m["submit_mean_us"]["total"], 125)
        self.assertEqual(m["path"]["fast"], 12)
        self.assertEqual(m["cpu_busy_pct"][0], 50)
        self.assertIsNone(m["cpu_busy_pct"][1])
        with self.assertRaises(ValueError):
            perf.summarize([perf.parse(line2(2)), b])
        for name in perf.R20:
            with self.subTest(field=name), self.assertRaises(ValueError):
                perf.parse(line2(2, **{k: v for k, v in extra.items() if k != name}))


    def test_intervals_break_on_incomplete_samples(self):
        unknown = [perf.UNKNOWN]*3
        clipped = [perf.CLIPPED]*3
        p = perf.pipeline([(20000,[1000,100,500]), (30000,unknown),
                           (50000,[2000,250,500]), (70000,[1000,0,200]),
                           (82000,clipped), (100000,[10,0,11])])
        self.assertEqual(p["validation_interval"]["intervals"], 1)
        self.assertEqual(p["validation_interval"]["p50_ms"], 21.3)
        self.assertEqual(p["flip_interval"]["p50_ms"], 20.3)
        self.assertEqual((p["unknown"],p["saturated"]), (1,1))
        p = perf.pipeline([(20000,[0,0,0]),(22000,[1000,0,2500])])
        self.assertEqual(p["nonincreasing_flips"], 1)
        self.assertEqual(p["nonincreasing_validations"], 1)

    def test_brackets_keep_edges(self):
        a = sample(2, [(205000,1),(180000,2),(109000,1),(94000,1)])
        b = sample(3, [(1988000,2)])
        run = perf.touch_summary([a,b])[0]
        groups = run["brackets"]
        self.assertEqual(run["contact_segments"], 2)
        self.assertEqual(groups["steady"]["p50_ms"], 15)
        self.assertEqual(groups["first"]["gt_50_ms"], 1)
        self.assertEqual(groups["tail"]["gt_50_ms"], 1)
        self.assertEqual(sum(s["intervals"] for s in groups.values()), run["recent"]["intervals"])

    def test_phase_costs(self):
        trace = line2(1, (53000, 1, 3100, 2500, 1000), (41000, 1, 10, 0, 2000),
                      (35000, 1, 7000, 2000, 3000), (389, 2, 65535, 65535, 65535))
        decoded = perf.parse(trace)
        self.assertEqual(perf.validate(decoded), decoded)
        out = perf.summarize([decoded])
        self.assertEqual(out["planes"]["high_hits"], 1)
        self.assertEqual(out["buffers"]["avoided_bytes"], 2**35 + 1)
        stages = out['touch_runs'][0]['pipeline']
        self.assertEqual(stages['validation_to_flip']['mean_us'], 3370)
        self.assertEqual(stages['fence_inside_validation_to_flip']['mean_us'], 1500)
        self.assertEqual(stages['previous_latch_to_validation']['mean_us'], 9990)
        self.assertEqual(stages['overlapping'], 1)
        self.assertEqual(stages['unknown'], 1)
        self.assertEqual(out['samples_waiting_for_free_pages'], 1)

    def test_saturation_and_invalid_inputs(self):
        raw = line2(1, (100000, 1, 65534, 100, 21), (1000, 2, 100, 80, 52))
        s = perf.parse(raw)
        self.assertEqual(perf.summarize([s])["touch_runs"][0]["pipeline"]["saturated"], 1)
        for data in [raw.replace(b"[perf2]", b"[perf1]"), raw + b"x"*12000,
                     raw.replace(b"usb_link=1,", b"usb_link=2,"), raw.replace(b"fffe0064", b"ffff0064"),
                     line2(1, (500, 1, 100, 101, 0)), line2(1, start_us=0),
                     line2(1, buffers=[0]*9 + [2**64])]:
            with self.assertRaises(ValueError):
                perf.parse(data)
        for data in [dict(s, stages=[]), dict(s, stages=[[0,0,False]]*2),
                     dict(s, stages=[[1, 0, -1]]*2), dict(s, stages=[[1, 0, 65536]]*2)]:
            with self.assertRaises(ValueError):
                perf.validate(data)
        for later in (perf.parse(line2(2, start_us=11_500_001)), sample(2)):
            with self.assertRaises(ValueError):
                perf.summarize([s, later])

    def test_activity_without_submission(self):
        left = perf.parse(line2(4, (321, 1, 71, 10, 48)))
        right = perf.parse(line2(5, touch=[2,60], dpu=left["dpu"], work=[4]*5 + [78]*6,
                                 usb_link=[0, 1, 1]))
        out = perf.summarize([left, right])
        self.assertEqual(out["input_without_latch"]["last"][0],
                         dict(slot=5, interval_us=2000000, reports=50, free_MiB=625,
                              irq_progress=7, validations=0, gpu_jobs=74, pressure=1,
                              free_waiters=[1, 2], usb_changed=True))
        for bad in [dict(right, lost=[1, 0, 0]), dict(right, seq=7), dict(right, events=[24, 28])]:
            self.assertEqual(perf.interruptions([left, bad])["count"], 0)

    def test_max_and_v5(self):
        raw = line2(1, *((i, 1, 50, 30, 30) for i in range(360, 0, -1)), events=[1, 1801])
        self.assertLessEqual(len(raw), 10240)
        self.assertEqual(len(perf.parse(raw)["stages"]), 360)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "private.gz"
            buf = bytearray(perf.WINDOW)
            rlog["HEADER"].pack_into(buf, 0, b"SHLOG001", 5, 168, 200, 257737472,
                                     8192, 1, 32, 30, 33, 16, 509, 3, 4, 3, 0, 0, 0, 2, b"dual-r19")
            for n, record in enumerate((line(0), raw, line2(2)+line(2))):
                at = (33 + n*16)*4096
                data = f"#slot {n} t={2*n}s tag=dual-r19\n".encode() + record + b"[private] skip\n"
                buf[at:at+len(data)] = data
            path.write_bytes(gzip.compress(buf, compresslevel=1))
            rows, stats = perf.window_rows(path)
            self.assertEqual(rows, [perf.parse(raw)])
            self.assertEqual(stats["unreadable"], 2)


class Frames(unittest.TestCase):
    def test_published_sampler_to_host(self):
        with tempfile.TemporaryDirectory() as d:
            src = (ROOT / "package/ShengPerf.inc").read_text()
            # Supply storage for the kernel externs in this translation unit.
            # Keep the sampling function and its format arguments intact.
            declarations, body = src[src.index('extern "C" {'):].split('\n}', 1)
            body = declarations.replace('\nextern ', '\n') + '\n}' + body
            body = body.replace('__attribute__((section("__DATA_CONST,__const")))', '')
            (Path(d)/"perf_body.inc").write_text(body)
            exe = Path(d)/"perf-snapshot"
            subprocess.run([os.environ.get("CXX", "c++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-I", ROOT/"package", "-I", d, Path(__file__).with_name("perf_snapshot.cpp"),
                            "-o", exe], check=True)
            data = subprocess.check_output([exe]).splitlines()
            self.assertEqual(len(data), 3)
            a, b, c = rows = [perf.parse(raw) for raw in data]
            self.assertEqual([len(r["frames"]) for r in rows], [0, 360, 0])
            self.assertEqual([r["usb_fail"] for r in rows], [0, 1, 1])
            self.assertEqual(c["panic_us"], c["us"])
            self.assertEqual(a["start_us"], b["start_us"])
            self.assertEqual(b["stages"], [[1000, 250, 800]] * 360)
            self.assertEqual(b["wdt"][3], -1)
            self.assertEqual(b["irq"], list(range(20, 28)))
            self.assertEqual(b["planes"], list(range(5, 14))+[19, 20])
            self.assertEqual(b["buffers"][9], (1 << 37)+7)
            self.assertEqual(b["phases"], list(range(30, 52)))
            self.assertEqual(b["phase_us"], [(1 << 36)+i for i in range(6)])
            self.assertEqual(b["fence_wake"][4], (1 << 34)+2)
            self.assertEqual(b["issue_us"][6], (1 << 33)+3)
            self.assertEqual(b["idle_us"], list(range(12345, 12353)))
            self.assertEqual(b["route"][5], 101)
            self.assertIsNone(perf.summarize(rows)["timing"]["cp_coverage_pct"])
            self.assertEqual(b["pressure"][4], 3)
            self.assertEqual(b["heat"][1], -(1 << 31))
            self.assertEqual(b["usb_link"][0], 1)
            self.assertEqual(perf.summarize(rows)["first_observed_panic_slot"], 2)

    def test_encoder(self):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "perf-events"
            subprocess.run([os.environ.get("CXX", "c++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-I", ROOT/"package", Path(__file__).with_name("perf_events.cpp"),
                            "-o", exe], check=True)
            subprocess.run([exe], check=True)

    def test_nearest_rank_and_boundaries(self):
        durations = [8_333]*90 + [16_700]*5 + [33_300]*3 + [50_000, 100_000]
        s = perf.frame_stats(durations)
        self.assertEqual([s[k] for k in ("p50_ms", "p95_ms", "p99_ms")], [8.333, 16.7, 50])
        self.assertEqual([s[k] for k in ("gt_16_7_ms", "gt_33_3_ms", "gt_50_ms")], [5, 2, 1])
        self.assertEqual(s["fps"], round(1e8 / sum(durations), 2))
        self.assertIsNone(perf.frame_stats([])["fps"])

    def test_contact_and_release(self):
        a = sample(2, [(58999, 0), (42999, 1), (32999, 1), (12999, 2)])
        b = sample(3, [(1_982_999, 3), (1_952_999, 0)])
        result = perf.summarize([a, a, b])
        self.assertEqual(result["duplicates"], 1)
        self.assertEqual(result["window_deltas"]["throttle_windows"], [1, 2, 0])
        self.assertEqual(result["irq_delta"], [1]*7+[0])
        self.assertEqual(result["max_irq_and_idle_quiet_s"], [0.0]*7+[2.0])
        self.assertIsNone(result["cpu_gpu_peak_mC"][3])
        self.assertEqual(result["quiet_boundary_intervals"], 2)
        self.assertEqual(result["pacing"]["contact"]["fps"], 100)
        self.assertEqual(result["pacing"]["release_0_200ms"]["fps"], 50)
        self.assertEqual(result["pacing"]["release_200_1000ms"]["p50_ms"], 30)
        self.assertEqual(result["pacing"]["interactive"]["fps"], 50)

    def test_touch_runs(self):
        # Two contact latches span a long frame. The quiet edge and final
        # release stay in the full metrics, but not the contact bracket.
        a = sample(1, [(700000, 0), (640000, 1), (140000, 2), (40000, 1)])
        b = sample(2, [(1940000, 3), (1939000, 0), (1938999, 2)])
        c = sample(3, [(1999000, 1)], lost=[0, 1, 0])
        d = sample(4, [(9000, 1), (1000, 1)])
        e = sample(6, [(1000, 1)])
        f = sample(7, [(1000, 1)], events=[22, 23])
        x = perf.summarize([a, a, b, c, d, e, f])
        runs = x["touch_runs"]
        self.assertEqual([r["slot_range"] for r in runs], [[1, 2], [2, 2], [4, 4], [6, 6], [7, 7]])
        self.assertEqual(runs[0]["recent"]["seconds"], .7)
        self.assertEqual(runs[0]["contact_bounded"]["seconds"], .6)
        self.assertEqual(runs[0]["contact_bounded"]["max_ms"], 500)
        self.assertIsNone(runs[1]["contact_bounded"]["fps"])
        self.assertEqual(runs[2]["recent"]["fps"], 125)
        self.assertTrue(all(r["whole_slot_counters"] is None for r in (runs[0], *runs[2:])))
        self.assertEqual(runs[1]["whole_slot_counters"]["throttle_windows"], [1, 2, 0])
        self.assertEqual(runs[1]["whole_slot_counters"]["baseline_slot"], 1)
        self.assertIsNone(runs[1]["whole_slot_counters"]["peak_mC"][3])
        self.assertEqual(sum(r["recent"]["intervals"] for r in runs),
                         x["pacing"]["interactive"]["intervals"])
        self.assertEqual(x["first_positive_unsupported_slot"], 3)
        self.assertEqual(x["unsupported_in_window"], 2)

    def test_platform_refusal(self):
        """Execute only the checked-in error branch, with no system or security service."""
        patch = (ROOT / "patches/ipados27-dual/sheng-unsupported-proposal.patch").read_text()
        lines = [s[1:] for s in patch.splitlines() if s.startswith("+") and not s.startswith("+++")]
        guard = "\n".join(lines[lines.index(next(s for s in lines if "if (oid->oid_name" in s)):])
        harness = r"""
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <string.h>
struct endpoint { const char *oid_name; };
static uint32_t sheng_platform_unsupported, normal_calls;
static int check(const char *namestring, const char *leaf, int access_error) {
    int error = access_error;
    struct endpoint item = {leaf};
    struct endpoint *oid = &item;
    if (error) goto dropref;
    INSERT_BRANCH
    ++normal_calls;
dropref:
    return error;
}
int main(void) {
    const char *name = "security.mac.image4.nonce.generate_proposal";
    assert(check(name, "generate_proposal", EPERM) == EPERM);
    assert(check(name, "generate_proposal", 0) == ENOTSUP);
    assert(check(name, "other", 0) == 0);
    assert(check("other.generate_proposal", "generate_proposal", 0) == 0);
    assert(check("security.mac.image4.image.activate", "activate", 0) == 0);
    assert(sheng_platform_unsupported == 1 && normal_calls == 3);
}
""".replace("INSERT_BRANCH", guard)
        with tempfile.TemporaryDirectory() as d:
            binary = Path(d)/"guard"
            subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra",
                            "-Werror", "-x", "c", "-", "-o", binary], check=True, text=True, input=harness)
            subprocess.run([binary], check=True)

    def test_loss(self):
        a = sample(1, [(0, 1)])
        b = sample(2, [(1, 2)], lost=[0, 1, 0])
        c = sample(3, [(1, 2)])
        d = sample(5, [(1, 2)])
        e = sample(6, [(1, 2)], events=[23, 26])
        s = perf.summarize([a, b, c, d, e])
        self.assertEqual(s["lossy_samples"], 1)
        self.assertEqual(s["missing_slots"], 1)
        self.assertEqual(s["discontinuities"], 2)
        self.assertIsNone(s["pacing"]["interactive"]["fps"])

    def test_legacy_and_reset(self):
        a, b = sample(1, extended=False), sample(2, extended=False)
        self.assertNotIn("irq_delta", perf.summarize([a, b]))
        for rows in ([], [b, a], [a, sample(2)], [a, dict(a, usb_fail=3)],
                     [sample(0, panic_us=1000), sample(1)]):
            with self.assertRaises(ValueError):
                perf.summarize(rows)
        s = perf.summarize([sample(1, panic_us=22000000), sample(2, panic_us=22000000)])
        self.assertEqual(s["recorded_after_panic_s"], 2.0)
        self.assertEqual(s["first_observed_panic_slot"], 1)

    def test_sanitize(self):
        good = sample(2, [(30, 1), (0, 3)])
        self.assertEqual(perf.validate(good), good)
        for bad in (dict(good, frames=[[0, 0]]), dict(good, name="extra"),
                    dict(good, seq=True), dict(good, touch=["1", 2]),
                    dict(good, frames=[[good["us"], 4]])):
            with self.assertRaises(ValueError):
                perf.validate(bad)
        for raw in (line(2) + b" seq=3", line(2, usb_fail=-1), line(2, us=0),
                    line(2, frames="f"), line(1, frames="not-numeric"), line(2, idle=[1]),
                    line(2, heat=[2**31]*4), line(2, mem=[10]*13),
                    line(2, [(0, 1), (4, 3)]), line(2, panic_us=10**12), b"[panic] test"):
            with self.assertRaises(ValueError):
                perf.parse(raw)


class Recorder(unittest.TestCase):
    def test_comparison_coverage(self):
        s = [sample(n) for n in range(6)]
        self.assertEqual(perf.compare([s[1], s[4]], s),
                         dict(usb_verified=2, usb_outside_retained_rows=2, usb_without_matching_slot=2))
        self.assertEqual(perf.compare([s[1], s[4]], s, written=6),
                         dict(usb_verified=2, usb_outside_retained_rows=0, usb_without_matching_slot=4))
        for usb in ([s[1], s[1]], [s[2], s[1]], [s[0]], [dict(s[1], usb_fail=2)]):
            with self.assertRaises(ValueError):
                perf.compare([s[1], s[4]], usb)

    def test_v5_window_and_usb(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "capture.gz"
            buf = bytearray(perf.WINDOW)
            rlog["HEADER"].pack_into(buf, 0, b"SHLOG001", 5, 168, 200, 257737472,
                                     8192, 1, 32, 30, 33, 16, 509, 512, 1022, 512,
                                     0, 0, 0, 2, b"dual-r18")

            def insert(n, release="dual-r18", record=None):
                offset = (33 + n % 509 * 16)*4096
                head = f"#slot {n} t={2*n}s tag={release}\n".encode()
                data = head + (line(n) if record is None else record) + b"[other] private\n\0"
                buf[offset:offset+len(data)] = data

            # Slots 0-2 rolled over, and 512 is not committed in the header.
            insert(3)
            insert(509)
            insert(510)
            insert(511)
            insert(512)
            insert(4, release="dual-r17")
            insert(5, record=line(4))
            insert(6, record=b"[perf1] bad\n")
            insert(7, record=line(7)+line(7))
            insert(8, record=line(8, logger_s=20))
            path.write_bytes(gzip.compress(buf, compresslevel=1))
            rows, info = perf.window_rows(path)
            self.assertEqual(rows, [sample(i) for i in (509, 510, 511)])
            self.assertEqual(info["unreadable"], 506)
            tape = Path(d)/"trace.jsonl"
            tape.write_text("\n".join(json.dumps({"sample": sample(i)}) for i in [1, 509, 511]))
            self.assertEqual(perf.compare(rows, perf.load_rows(tape)),
                             {"usb_verified": 2, "usb_outside_retained_rows": 1})
            with self.assertRaises(ValueError):
                perf.compare(rows, [sample(510, usb_fail=1)])
            with self.assertRaises(ValueError):
                perf.compare(rows, [sample(1)])
            self.assertNotIn("private", json.dumps(info))
            buf[0] = 0
            path.write_bytes(buf)
            with self.assertRaises(ValueError):
                perf.window_rows(path)
            path.write_bytes(b"partial")
            with self.assertRaises(ValueError):
                perf.window_rows(path)

    def test_displaced_r19_with_matching_usb_anchor(self):
        # Simulate the two surviving ranges of a 964-sample recording after a
        # 193-slot fallback boot. This is invented V2 data, not an R19 run.
        buf = bytearray(perf.WINDOW)
        def header(tag=b"dual-r17", count=193):
            rlog["HEADER"].pack_into(buf, 0, b"SHLOG001", 5, 168, 200, 257737472,
                                     8192, 1, 32, 30, 33, 16, 509, count, count*2, count, 0, 0, 0, 2, tag)
        def write(n, index=None, **extra):
            pos = n % 509 if index is None else index
            at = (33 + pos*16)*4096
            data = f"#slot {n} t={2*n}s tag=dual-r19\n".encode() + line2(n, **extra) + b"[private] text\n\0"
            buf[at:at+len(data)] = data
        header()
        for n in range(455, 964):
            write(n)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"window.gz"
            def save():
                path.write_bytes(gzip.compress(buf, compresslevel=1))
            save()
            usb = [perf.parse(line2(n)) for n in range(4, 569)]
            with self.assertRaises(ValueError):
                perf.window_rows(path)
            rows, stats = perf.residual_rows(path, usb)
            self.assertEqual(stats["usb_verified"], 54)
            self.assertFalse(stats["previous_header_available"])
            self.assertEqual([r["seq"] for r in rows], [*range(455,509), *range(702,964)])
            summary = perf.summarize(rows)
            self.assertEqual(summary["missing_slots"], 193)
            self.assertNotIn("private", json.dumps(summary))
            for bad in ([], [sample(456), sample(457)], usb[:452], usb[452:490:2],
                        usb[:454] + [dict(usb[454], usb_fail=1)], usb[::-1]):
                with self.assertRaises(ValueError):
                    perf.residual_rows(path, bad)
            # Two independently monotonic sources can still contradict one
            # another at the boundary of a gap without sharing those slots.
            with self.assertRaises(ValueError):
                perf.residual_rows(path, usb[:-1] + [dict(usb[-1], us=2_000_000_000)])
            # Never consume occupied positions. Reject inconsistent slot numbers
            # and different clocks even after an independent anchor succeeded.
            write(964, index=194)
            write(704, start_us=1)
            save()
            self.assertEqual(len(perf.residual_rows(path, usb)[0]), 314)
            header(b"dual-r19", 1)
            write(0)
            save()
            with self.assertRaises(ValueError):
                perf.residual_rows(path, usb)
            header(count=509)
            save()
            with self.assertRaises(ValueError):
                perf.residual_rows(path, usb)

    def test_r20_slot_and_residual_identity(self):
        buf = bytearray(perf.WINDOW)
        extra = {k: [0]*n for k, n in perf.R20.items()}
        def header(tag, n):
            rlog["HEADER"].pack_into(buf, 0, b"SHLOG001", 5, 168, 200, 257737472,
                                     8192, 1, 32, 30, 33, 16, 509, n, 2*n, n, 0, 0, 0, 2, tag)
        header(b"dual-r20", 5)
        usb = []
        for n in range(5):
            tag = "dual-r19" if n == 1 else "dual-r20"
            data = line2(n, **(extra if n else {}))
            if n >= 2:
                usb.append(perf.parse(data))
            at = (33 + n*16)*4096
            body = f"#slot {n} t={2*n}s tag={tag}\n".encode() + data + b"\0"
            buf[at:at+len(body)] = body
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"window.gz"
            path.write_bytes(gzip.compress(buf, compresslevel=1))
            rows, info = perf.window_rows(path)
            self.assertEqual(rows, usb)
            self.assertEqual(info["unreadable"], 2)
            header(b"dual-r19", 1)
            path.write_bytes(gzip.compress(buf, compresslevel=1))
            rows, info = perf.residual_rows(path, usb)
            self.assertEqual(rows, usb)
            self.assertEqual(info["source"], "R20 residual slots")
            self.assertEqual(info["usb_verified"], 3)
            with self.assertRaises(ValueError):
                perf.residual_rows(path, [perf.parse(line2(i)) for i in range(2,5)])

    def test_r22_cannot_be_mistaken_for_r20(self):
        buf = bytearray(perf.WINDOW)
        extra = {k: [0]*n for k, n in perf.R20.items()}
        def header(tag, n):
            rlog["HEADER"].pack_into(buf, 0, b"SHLOG001", 5, 168, 200, 257737472,
                                     8192, 1, 32, 30, 33, 16, 509, n, 2*n, n, 0, 0, 0, 2, tag)
        header(b"dual-r22", 5)
        usb = []
        for n in range(5):
            tag = "dual-r20" if n == 1 else "dual-r22"
            data = line2(n, **(extra if n else {}))
            if n >= 2:
                usb.append(perf.parse(data))
            at = (33 + n*16)*4096
            body = f"#slot {n} t={2*n}s tag={tag}\n".encode() + data + b"\0"
            buf[at:at+len(body)] = body
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"window.gz"
            path.write_bytes(gzip.compress(buf, compresslevel=1))
            rows, info = perf.window_rows(path)
            self.assertEqual(rows, usb)
            self.assertEqual(info["unreadable"], 2)
            header(b"dual-r20", 1)
            path.write_bytes(gzip.compress(buf, compresslevel=1))
            with self.assertRaises(ValueError):
                perf.residual_rows(path, usb)
            rows, info = perf.residual_rows(path, usb, r22=True)
            self.assertEqual(rows, usb)
            self.assertEqual(info["source"], "R22 residual slots")
            self.assertEqual(info["usb_verified"], 3)
            with self.assertRaises(ValueError):
                perf.residual_rows(path, [perf.parse(line2(i)) for i in range(2,5)], r22=True)

    def test_latch_partition_edges_and_fence(self):
        times = [(20000, [0, 0, 0]), (30000, [1000, 999, 2500]), (31000, [900, 300, 400]),
                 (32000, [0, 0, 2500]), (65300, [perf.CLIPPED]*3), (115300, [perf.UNKNOWN]*3),
                 (165301, [5000, 1, 3000])]
        groups = perf.stage_shares(times)
        d = groups["all"]
        self.assertEqual(d["queue_us"], 6600)
        self.assertEqual(d["latch_us"], 6900)
        self.assertEqual(d["before_validation_us"], 48501)
        self.assertEqual(d["unknown_us"], 83300)
        self.assertEqual((d["overlaps"], d["missing"]), (2, 2))
        self.assertEqual(groups["gt_33_3_ms"]["intervals"], 2)
        self.assertEqual(groups["gt_50_ms"]["duration_us"], 50001)
        for g in groups.values():
            self.assertEqual(g["duration_us"], sum(g[k] for k in (
                "unknown_us", "before_validation_us", "queue_us", "latch_us")))
        with self.assertRaises(ValueError):
            perf.stage_shares([(100, [0]*3), (99, [0]*3)])
        with self.assertRaises(ValueError):
            perf.stage_shares([(100, [0]*3), (150, [10, 11, 0])])

    def test_r22c_cannot_be_mistaken_for_r22(self):
        buf = bytearray(perf.WINDOW)
        extra = {k: [0]*n for k, n in perf.R20.items()}
        def header(tag, n):
            rlog["HEADER"].pack_into(buf, 0, b"SHLOG001", 5, 168, 200, 257737472,
                                     8192, 1, 32, 30, 33, 16, 509, n, 2*n, n, 0, 0, 0, 2, tag)
        header(b"dual-c22", 5)
        usb = []
        for n in range(5):
            tag = "dual-r22" if n == 1 else "dual-c22"
            data = line2(n, **(extra if n else {}))
            if n >= 2:
                usb.append(perf.parse(data))
            at = (33 + n*16)*4096
            body = f"#slot {n} t={2*n}s tag={tag}\n".encode() + data + b"\0"
            buf[at:at+len(body)] = body
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"window.gz"
            path.write_bytes(gzip.compress(buf, compresslevel=1))
            rows, info = perf.window_rows(path)
            self.assertEqual(rows, usb)
            self.assertEqual(info["unreadable"], 2)
            header(b"dual-r22", 1)
            path.write_bytes(gzip.compress(buf, compresslevel=1))
            with self.assertRaises(ValueError):
                perf.residual_rows(path, usb)
            with self.assertRaises(ValueError):
                perf.residual_rows(path, usb, r22=True)
            with self.assertRaises(ValueError):
                perf.residual_rows(path, usb, r22=True, r22c=True)
            with self.assertRaises(ValueError):
                perf.residual_rows(path, usb, r23=True)
            rows, info = perf.residual_rows(path, usb, r22c=True)
            self.assertEqual(rows, usb)
            self.assertEqual(info["source"], "R22C residual slots")
            self.assertEqual(info["usb_verified"], 3)
            with self.assertRaises(ValueError):
                perf.residual_rows(path, [perf.parse(line2(i)) for i in range(2,5)], r22c=True)
            buf = buf.replace(b"tag=dual-c22", b"tag=dual-r23")
            path.write_bytes(gzip.compress(buf, compresslevel=1))
            with self.assertRaises(ValueError):
                perf.residual_rows(path, usb, r22c=True)
            rows, info = perf.residual_rows(path, usb, r23=True)
            self.assertEqual(rows, usb)
            self.assertEqual(info["source"], "R23 residual slots")
            self.assertEqual(info["usb_verified"], 3)

    def test_stop_marker_is_local_and_flushes_the_last_sample(self):
        import asyncio
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as d:
            tape, stop = Path(d) / "trace.jsonl", Path(d) / "done"
            phone = AsyncMock()
            sample = perf.parse(line2(1))

            async def stop_after_flush(delay):
                self.assertEqual(perf.load_rows(tape), [sample])
                stop.write_text("done")

            with patch.object(perf, "connect", return_value=phone), \
                    patch.object(perf, "read_usb", return_value=(sample, {})) as read, \
                    patch.object(perf.asyncio, "sleep", side_effect=stop_after_flush):
                rows, meta = asyncio.run(perf.capture(1200, tape, 60, stop))
            self.assertEqual(rows, [sample])
            self.assertEqual(meta["end"], "operator stop")
            self.assertEqual(stop.read_text(), "done")
            read.assert_awaited_once_with(phone)
            phone.close.assert_awaited_once()

    def test_stale_or_colliding_marker_never_opens_usb(self):
        import asyncio
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d, patch.object(perf, "connect") as connect:
            tape, stop = Path(d) / "trace.jsonl", Path(d) / "done"
            stop.touch()
            for marker in (tape, tape.parent / "missing" / "stop", stop):
                with self.assertRaises(ValueError):
                    asyncio.run(perf.capture(1200, tape, 60, marker))
                self.assertFalse(tape.exists())
            connect.assert_not_called()

    def test_usb_time_limits_and_clean_marker_exit(self):
        from unittest.mock import patch
        runs = [(["--usb", "tape"], 90, None),
                (["--usb", "tape", "--stop-file", "done"], 1200, Path("done")),
                (["--usb", "tape", "--stop-file", "done", "--seconds", "15"], 15, Path("done"))]
        mask = os.umask(0o077)
        try:
            for args, seconds, marker in runs:
                end = "operator stop" if marker else "duration"
                with patch.object(sys, "argv", ["sheng_perf.py", *args]), \
                        patch.object(perf, "capture", return_value=([], {"end": end})) as capture, \
                        patch.object(perf, "summarize", return_value={}):
                    self.assertEqual(perf.main(), 0)
                    capture.assert_awaited_once_with(seconds, Path("tape"), 20, marker)
        finally:
            os.umask(mask)

    def test_non_overwriting(self):
        import asyncio
        with tempfile.TemporaryDirectory() as d:
            tape = Path(d) / "trace.jsonl"
            tape.write_text("before")
            with self.assertRaises(FileExistsError):
                asyncio.run(perf.capture(1, tape, 1))
            self.assertEqual(tape.read_text(), "before")


if __name__ == "__main__":
    unittest.main()
