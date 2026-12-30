#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read sheng R18/R19/R20/R22/R22C/R23 counters from paired USB or a saved v5 window. No screenshots or raw system logs."""
import argparse
import asyncio
import collections
import gzip
import json
import math
import os
from pathlib import Path
import re
import runpy
import struct
import sys
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sheng import sheng_ui_policy as policy

MIB = 1 << 20
LAYOUT = {
    "seq": 1, "us": 1, "panic_us": 1, "usb_fail": 1, "events": 2, "touch": 2, "wdt": 8,
    "mem": 13, "cpu": 9, "heat": 4, "gpu": 6, "dpu": 12, "lost": 3,
}
# The initial 10 GiB trial lacked these counters. Decode complete old or new
# rows, without quietly treating missing counters as successful measurements.
EXTENSION = {"logger_s": 1, "unsupported": 1, "idle": 8, "irq": 8}
LIMIT = 1 << 32
PHASE = ("no_recent_touch", "contact", "release_0_200ms", "release_200_1000ms")
LINE = b"[perf1] "
LINE2 = b"[perf2] "
V2 = {"start_us": 1, "pressure": 6, "usb_link": 3, "planes": 11, "work": 11, "buffers": 10}
V2_NAMES = {
    "pressure": "available_pages level_pct vm_pressure free_waiters privileged_waiters cleaned_pages",
    "usb_link": "vbus_override on off",
    "planes": "high_published scanout_queries hits high_hits plan_hits misses bypasses multi_layer "
              "ubwc_pipe_programs ubwc_flips ubwc_errors",
    "work": "validated retired blanks vsync_sent vsync_late jobs over_8ms over_16ms over_33ms over_100ms longest_us",
    "buffers": "system_created refused live_MiB peak_MiB imported_live imported_KiB imported_peak_KiB "
               "shared_tables trimmed_tables avoided_bytes",
}
# R20 extends perf2 without changing frame encoding. Never fill missing
# channels with zeros when reading a legacy recording.
R20_NAMES = {
    "phases": "timed sw_gt8 sw_gt16 sw_gt33 cp cp_gt8 cp_gt16 cp_gt33 total_gt16 total_gt33 replays unstamped ws_submits ws_queued queued low_role top_opp ws_intervals ws_gap_gt16 ws_gap_gt33 ws_timed ws_cp",
    "phase_us": "sw cp total ws_gap ws_total ws_cp",
    "issue_us": "calls validate audit cache log publish total",
    "scan_wait": "waits completions deadlines max_us current changed rechecked",
    "fence_wake": "interrupts cp_interrupts passes woken slept deadlines periodic",
    "idle_us": "c0 c1 c2 c3 c4 c5 c6 c7",
    "route": "fast full ready mode registry stamped",
    "speed": "busy_pm top_pct warm_caps cooling_samples e_ratio g_ratio prime_ratio"
}
R20 = {k: len(names.split()) for k, names in R20_NAMES.items()}
WIDE = {"phase_us", "issue_us", "fence_wake", "idle_us"}
UNKNOWN, CLIPPED = 65535, 65534
WINDOW = 32 * MIB
PAGE = 16384


def require(condition, error):
    if not condition:
        raise ValueError(error)


def number_format(name, index):
    if name == "heat" or (name == "wdt" and index == 3):
        return "%d"
    if (name in WIDE or name in ("us", "panic_us", "start_us") or (name == "mem" and index < 3) or
            (name == "buffers" and index == 9)):
        return "%llu"
    return "%u"


def parse(raw):
    """Reject untrusted/partial data. Only numeric fields can appear in the output file."""
    require(isinstance(raw, bytes) and raw.startswith((LINE, LINE2)), "not a performance row")
    v2 = raw.startswith(LINE2)
    require(len(raw) <= (10240 if v2 else 4096), "oversized performance row")
    pairs = [item.partition(b"=") for item in raw[len(LINE):].strip().split(b" ")]
    fields = {k.decode("ascii"): v for k, _, v in pairs}
    layout = LAYOUT | EXTENSION if "logger_s" in fields else LAYOUT
    if v2:
        layout = LAYOUT | EXTENSION | V2
        if "phases" in fields:
            layout |= R20
            if "governor" in fields:
                layout |= policy.LAYOUT
                if "eco" in fields:
                    layout |= policy.ECO_LAYOUT
    require(len(fields) == len(pairs) and set(fields) == set(layout) | {"frames"} and
            all(eq for _, eq, _ in pairs), "unexpected counter set")
    sample = {}
    for name, size in layout.items():
        values = fields[name].split(b",")
        require(len(values) == size and all(re.fullmatch(rb"-?[0-9]{1,20}", x) for x in values),
                "invalid counter array " + name)
        ints = list(map(int, values))
        for i, value in enumerate(ints):
            fmt = number_format(name, i)
            if fmt == "%d":
                require(-(1 << 31) <= value < (1 << 31), "signed counter out of range")
            else:
                require(0 <= value < 1 << (64 if fmt == "%llu" else 32), "unsigned counter out of range")
        sample[name] = ints if size > 1 else ints[0]
    require(0 < sample["us"] and sample["panic_us"] <= sample["us"], "invalid clock")
    encoded = fields["frames"]
    if encoded == b"-":
        encoded = b""
    width = 20 if v2 else 8
    require(len(encoded) <= width*360 and len(encoded) % width == 0 and
            re.fullmatch(rb"[0-9a-f]*", encoded) is not None, "invalid frame vector")
    points = []
    if v2:
        require(0 < sample["start_us"] <= sample["us"] and sample["usb_link"][0] in (0, 1),
                "invalid session start or USB flag")
        sample["stages"] = []
    for i in range(0, len(encoded), width):
        value = int(encoded[i:i+8], 16)
        t = sample["us"] - (value & ((1 << 30) - 1))
        require(t > (points[-1][0] if points else 0), "invalid latch order")
        points.append([t, value >> 30])
        if v2:
            stage = [int(encoded[j:j+4], 16) for j in (i+8, i+12, i+16)]
            queued, wait, latch = stage
            require(stage == [UNKNOWN]*3 or (UNKNOWN not in stage and wait <= queued and
                                             queued + latch <= t), "invalid timing tuple")
            sample["stages"].append(stage)
    n = (sample["events"][1] - sample["events"][0]) & 0xffffffff
    require(n >= len(points) and n >= sample["lost"][0], "missing event count")
    require(sample["mem"][0] == 10 << 30 and
            0 < sample["mem"][1] <= sample["mem"][0] and
            0 < sample["mem"][3] * PAGE <= sample["mem"][0] and
            sample["mem"][5] <= sample["mem"][3], "unexpected 16 KiB VM accounting")
    require(sample["wdt"][6] <= 1 and sample["wdt"][7] <= 1, "invalid ping flags")
    if "governor" in sample:
        policy.check_vector(sample["governor"])
        if "eco" in sample:
            policy.check_interaction(sample["governor"], sample["eco"])
    sample["frames"] = points
    return sample


def validate(row):
    """Apply the same validation to numeric JSONL input as to on-device rows."""
    require(isinstance(row, dict), "invalid sample")
    fields = LAYOUT | EXTENSION if "logger_s" in row else LAYOUT
    v2 = "start_us" in row
    if v2:
        fields = LAYOUT | EXTENSION | V2
        if "phases" in row:
            fields |= R20
            if "governor" in row:
                fields |= policy.LAYOUT
                if "eco" in row:
                    fields |= policy.ECO_LAYOUT
    require(set(row) == set(fields) | ({"frames", "stages"} if v2 else {"frames"}), "incomplete sample")
    terms = []
    for key, size in fields.items():
        values = row[key] if size > 1 else [row[key]]
        require(type(values) is list and len(values) == size and all(type(x) is int for x in values),
                "not a numeric vector")
        terms.append(key + "=" + ",".join(map(str, values)))
    require(type(row["frames"]) is list and len(row["frames"]) <= 360, "frame count")
    tokens = []
    if v2:
        require(type(row["stages"]) is list and len(row["stages"]) == len(row["frames"]), "bad stage count")
    for i, point in enumerate(row["frames"]):
        require(type(point) is list and len(point) == 2 and all(type(x) is int for x in point),
                "bad frame data")
        stamp, phase = point
        age = row["us"] - stamp
        require(0 <= age < 1 << 30 and 0 <= phase < 4, "bad frame age or phase")
        code = f"{(phase << 30) | age:08x}"
        if v2:
            stage = row["stages"][i]
            require(type(stage) is list and len(stage) == 3 and
                    all(type(x) is int and 0 <= x <= UNKNOWN for x in stage), "bad stage duration")
            code += "".join(f"{x:04x}" for x in stage)
        tokens.append(code)
    terms.append("frames=" + ("".join(tokens) or "-"))
    return parse((LINE2 if v2 else LINE) + " ".join(terms).encode("ascii"))


def load_rows(path):
    out = []
    with path.open("rb") as stream:
        for line in stream:
            require(0 < len(line) <= 32768, "oversized JSONL record")
            envelope = json.loads(line)
            require(isinstance(envelope, dict) and "sample" in envelope, "expected a USB capture")
            out.append(validate(envelope["sample"]))
    return out


def memory_snapshot(node):
    """Read the handoff, never return addresses, identifiers or unrelated registry properties."""
    def prop(key):
        value = node.get(key)
        require(isinstance(value, bytes) and len(value) == 8, "missing " + key)
        return int.from_bytes(value, "little")

    def table(key):
        raw = node.get(key)
        require(isinstance(raw, bytes) and len(raw) == 1024, "missing range table " + key)
        intervals = []
        for base, size in struct.iter_unpack("<QQ", raw):
            if not size:
                continue
            require(base + size <= 1 << 64 and not (base | size) % 4096, "invalid memory interval")
            intervals.append((base, base + size))
        intervals.sort()
        require(all(b <= c for (_, b), (c, _) in zip(intervals, intervals[1:])), "overlapping intervals")
        return intervals

    require(isinstance(node, dict), "no chosen node")
    window = prop("darwinboot-memory-size")
    floor = prop("darwinboot-memory-floor")
    excluded = table("darwinboot-memory-excluded")
    outside = table("darwinboot-memory-outside")
    require(window == 10 << 30 and floor == 0x8c0000000, "unexpected boot window")
    require(node.get("darwinboot-memory-outside-kept") == struct.pack("<QQ", 0xd0000000, 0x70000),
            "missing fixed DMA reservation")
    holes = sum(b - a for a, b in excluded)
    require(holes < window and not any(a < d and b > c for a, b in excluded for c, d in outside),
            "invalid usable window")
    return dict(window_bytes=window, excluded_count=len(excluded), excluded_bytes=holes,
                outside_count=len(outside), outside_table_bytes=sum(b - a for a, b in outside),
                outside_use="handoff-only", dma_kept_bytes=0x70000)


def read_window(path):
    """Read one bounded, local v5 window without decoding unrelated log content."""
    with path.open("rb") as source:
        zipped = source.read(2) == b"\x1f\x8b"
        source.seek(0)
        stream = gzip.GzipFile(fileobj=source) if zipped else source
        data = stream.read(WINDOW + 1)
    require(len(data) == WINDOW, "expected just the 32 MiB log window")
    lib = runpy.run_path(str((Path(__file__).resolve().parents[1] / "read-sheng-log.py")))
    h = lib["header"](data)
    require((h["header_bytes"], h["msg_first"], h["msg_blocks"]) == (168, 1, 32),
            "unexpected v5 header")
    require((h["magic"], h["version"], h["first_lba"], h["window_blocks"], h["slot_first"],
             h["slot_blocks"], h["slot_count"]) ==
            (b"SHLOG001", 5, 257737472, 8192, 33, 16, 509), "wrong log layout or release")
    return data, h


# Same counters, separate build identities. A displaced log has no header.
PHASE_TAGS = (b"dual-r20", b"dual-r22", b"dual-c22", b"dual-r23", *policy.TAGS)


def read_slot(data, index, tag):
    """Check a slot's physical position, version, sequence and logger clock together."""
    at = (33 + index * 16) * 4096
    lines = data[at:at+65536].split(b"\0", 1)[0].splitlines()
    if not lines:
        return None
    head = re.fullmatch(rb"#slot ([0-9]{1,10}) t=([0-9]{1,10})s tag=" + re.escape(tag), lines[0])
    if not head or int(head[1]) % 509 != index:
        return None
    values = [x for x in lines if x.startswith((LINE, LINE2))]
    if len(values) != 1 or not values[0].startswith(LINE2 if tag in (b"dual-r19", *PHASE_TAGS) else LINE):
        return None
    try:
        row = parse(values[0])
    except ValueError:
        return None
    if (tag in PHASE_TAGS) != ("phases" in row) or not policy.matches_release(row, tag):
        return None
    if row["seq"] != int(head[1]) or row.get("logger_s", int(head[2])) != int(head[2]):
        return None
    return row


def window_rows(path):
    """Trust committed slots of the newest R18/R19/R20/R22/R22C/R23 boot only, including after a wrap."""
    data, h = read_window(path)
    tag = h["tag"].rstrip(b"\0")
    require(tag in (b"dual-r18", b"dual-r19", *PHASE_TAGS), "wrong log layout or release")
    count, written = h["slot_count"], h["slots_written"]
    stats = {k: h[k] for k in ("slots_written", "rounds", "state", "write_errors", "uptime_s")}
    out = []
    for i in range(max(0, written - count), written):
        row = read_slot(data, i % count, tag)
        if row and row["seq"] == i:
            out.append(row)
    stats["unreadable"] = min(count, written) - len(out)
    return out, stats


def compare(local, usb, written=None):
    """Use the committed range even when rows on either edge were unreadable."""
    slots = {r["seq"]: r for r in local}
    checked = 0
    last = -1
    for row in usb:
        require(row["seq"] > last, "USB comparison needs strictly increasing slots")
        last = row["seq"]
        if row["seq"] in slots:
            require(slots[row["seq"]] == row, "USB and v5 data differ")
            checked += 1
    require(checked, "no overlapping slots")
    # Rows inside the surviving bounds may be damaged, not overwritten.
    lower, upper = (min(slots), max(slots)) if written is None else (max(0, written-509), written-1)
    outside = sum(r["seq"] < lower or r["seq"] > upper for r in usb)
    result = dict(usb_verified=checked, usb_outside_retained_rows=outside)
    if missing := len(usb) - checked - outside:
        result["usb_without_matching_slot"] = missing
    return result


def residual_rows(path, usb, *, r22=False, r22c=False, r23=False, release=None):
    """Find a displaced R19, R20, R22, R22C or R23 run, anchored by two consecutive matching numeric USB rows.

    No previous header survives. These rows are evidence only and never counted
    as current or committed. A first-sample clock alone is not a boot identity.
    """
    require(usb and all("start_us" in r for r in usb), "recovery requires R19 or later USB data")
    require(sum((r22, r22c, r23, release is not None)) <= 1, "choose a single residual release")
    require(not (r22 or r22c or r23) or "phases" in usb[0], "R22 and later require phase counters")
    expected = b"dual-r20" if "phases" in usb[0] else b"dual-r19"
    if release is not None:
        require(release in policy.RELEASES, "unknown policy release")
        expected = policy.RELEASES[release]
    elif r23:
        expected = b"dual-r23"
    elif r22 or r22c:
        expected = b"dual-c22" if r22c else b"dual-r22"
    require(all(policy.matches_release(r, expected) for r in usb), "wrong governor record for requested release")
    summarize(usb)
    data, h = read_window(path)
    count, written = h["slot_count"], h["slots_written"]
    current = h["tag"].rstrip(b"\0")
    require(current in (b"dual-r17", b"dual-r18", b"dual-r19", *PHASE_TAGS) and 0 < written < count,
            "no qualified residual range")
    clock = usb[0]["start_us"]
    if current == expected:
        latest = [read_slot(data, i, current) for i in range(written)]
        require(all(r and r["seq"] == i and r["start_us"] != clock for i, r in enumerate(latest)),
                "current session is ambiguous or matches the recording")
    rows = []
    for i in range(written, count):
        row = read_slot(data, i, expected)
        if row and row["start_us"] == clock:
            rows.append(row)
    rows.sort(key=lambda r: r["seq"])
    require(rows and rows[-1]["seq"] - rows[0]["seq"] < count, "no single residual generation")
    checked = compare(rows, usb)
    matches = {r["seq"] for r in rows} & {r["seq"] for r in usb}
    require(any(i+1 in matches for i in matches), "need two consecutive exact USB matches")
    # Adjacent anchors alone do not catch a clock reset in a gap between
    # fragments. Check chronology across both sources, but report only slots.
    summarize(sorted(rows + usb, key=lambda r: r["seq"]))
    # The 1000-byte boot line has room for eight tag bytes.
    label = "R22C" if expected == b"dual-c22" else expected.removeprefix(b"dual-").decode().upper()
    return rows, dict(source=(release or label) + " residual slots",
                      previous_header_available=False,
                      current_slots_written=written, residual_samples=len(rows), **checked)


def frame_stats(intervals):
    vals = sorted(intervals)
    if not vals:
        return {"intervals": 0, "fps": None}
    def pct(q):
        return round(vals[math.ceil(q*len(vals))-1] / 1000, 3)
    return dict(intervals=len(vals), seconds=round(sum(vals) / 1e6, 3),
                fps=round(1e6 * len(vals) / sum(vals), 2), p50_ms=pct(.50), p95_ms=pct(.95),
                p99_ms=pct(.99), max_ms=pct(1), gt_16_7_ms=sum(x > 16700 for x in vals),
                gt_33_3_ms=sum(x > 33300 for x in vals), gt_50_ms=sum(x > 50000 for x in vals))


def mem_stats(row):
    m = row["mem"]
    return dict(window_MiB=m[0]/MIB, actual_MiB=m[1]/MIB, sane_MiB=m[2]/MIB, managed_pages=m[3],
                kernel_page_bytes=PAGE,
                **{key + "_MiB": round(n * PAGE / MIB, 3) for key, n in zip(
                    ("managed", "excluded_pages", "free", "free_min", "free_target", "wired",
                     "active", "inactive", "speculative", "compressor_logical"), m[3:])})


def timing_window(first, end):
    """Counter intervals cover whole samples. They are not per-frame timestamps."""
    require("phases" in first and "phases" in end and first["start_us"] == end["start_us"] and
            end["us"] >= first["us"], "inconsistent R20 window")
    def diff(k):
        mod = 1 << (64 if k in WIDE else 32)
        return {name: (b-a) % mod for name, a, b in
                zip(R20_NAMES[k].split(), first[k], end[k], strict=True)}

    def ratio(n, d, scale=1):
        return round(n * scale / d, 3) if d else None

    phase, sums, issue = map(diff, ("phases", "phase_us", "issue_us"))
    sw, route, speed = map(diff, ("scan_wait", "route", "speed"))
    elapsed = end["us"] - first["us"]
    idle = diff("idle_us")
    # A suspended interval can cross a reset in the platform idle clock.
    # Keep unavailable readings null rather than reporting an idle core at 100%.
    busy = [ratio(max(0, elapsed-v), elapsed, 100) if v <= elapsed + 250 else None for v in idle.values()]
    return dict(sample_seconds=elapsed / 1e6, cpu_busy_pct=busy,
                cp_coverage_pct=ratio(phase["cp"], phase["timed"], 100), counts=phase,
                mean_us={name: ratio(sums[name], phase[count]) for name, count in (
                    ("sw", "timed"), ("cp", "cp"), ("total", "timed"),
                    ("ws_total", "ws_timed"), ("ws_cp", "ws_cp"), ("ws_gap", "ws_intervals"))},
                submit_calls=issue["calls"],
                submit_mean_us={k: ratio(v, issue["calls"]) for k, v in issue.items() if k != "calls"},
                waits={k: sw[k] for k in ("waits", "completions", "deadlines", "changed", "rechecked")},
                fence=diff("fence_wake"), warm_caps=speed["warm_caps"], cooling=speed["cooling_samples"],
                path={k: route[k] for k in ("fast", "full", "stamped")})


def hardware_summary(rows):
    """Cumulative device counters are separate from deltas across the observation."""
    first, end = rows[0], rows[-1]
    require(all(("eco" in r) == ("eco" in first) for r in rows), "mixed interaction schemas")

    def delta(field, i):
        return (end[field][i] - first[field][i]) % LIMIT

    def named(field, keys):
        return dict(zip(keys.split(), end[field], strict=True))

    result = dict(
        watchdog=named("wdt", "attempts successful failed last_result attempt_age_ms success_age_ms pinging stopped"),
        gpu=named("gpu", "level busy_pct failed_votes hangs faults input_boosts"),
        display=named("dpu", "flips latches copied map_errors slow_latches max_latch_us total_latch_us "
                              "gpu_waits total_gpu_wait_us max_gpu_wait_us waits_ge_250ms waits_ge_8ms"),
        touch=named("touch", "edges hid_reports"),
        cpu_last=[dict(mhz=end["cpu"][d], busy_pct=end["cpu"][d+1],
                       throttled_windows=end["cpu"][d+2]) for d in (0, 3, 6)],
        window_deltas=dict(touch_edges=delta("touch", 0), hid_reports=delta("touch", 1),
                           successful_pings=delta("wdt", 1), failed_pings=delta("wdt", 2),
                           failed_gpu_votes=delta("gpu", 2), gpu_hangs=delta("gpu", 3),
                           faults=delta("gpu", 4), throttle_windows=[delta("cpu", i) for i in (2, 5, 8)],
                           **{k: delta("dpu", i) for i, k in enumerate((
                               "flips", "latches", "copied", "map_errors", "slow_latches", None, None,
                               "gpu_waits", "total_gpu_wait_us", None, "waits_ge_250ms", "waits_ge_8ms")) if k}))
    if "irq" in end:
        # A quiet core does not prove failure. Never infer halted CPUs from idle time alone.
        clocks = [first["us"]] * 8
        silence = [0] * 8
        for prev, row in zip(rows, rows[1:]):
            for i in range(8):
                if (row["seq"] != prev["seq"] + 1 or row["irq"][i] != prev["irq"][i]
                        or row["idle"][i] != prev["idle"][i]):
                    clocks[i] = row["us"]
                silence[i] = max(silence[i], row["us"] - clocks[i])
        result.update(unsupported_requests=end["unsupported"], logger_seconds=end["logger_s"],
                      unsupported_in_window=end["unsupported"] - first["unsupported"],
                      first_positive_unsupported_slot=next(
                          (row["seq"] for row in rows if row["unsupported"]), None),
                      max_irq_and_idle_quiet_s=[round(n / 1e6, 2) for n in silence],
                      irq_delta=[delta("irq", i) for i in range(8)],
                      idle_entries_delta=[delta("idle", i) for i in range(8)])
    if "stages" in end:
        result.update({key: named(key, names) for key, names in V2_NAMES.items()})
        result["start_us"] = end["start_us"]
        if "phases" in end:
            result["timing"] = timing_window(first, end)
            if "governor" in end:
                result["governor"] = policy.report(rows)
            result["r20_latest"] = {k: named(k, keys) for k, keys in R20_NAMES.items()}
        result["window_deltas"].update(
            {key: {name: delta(key, i) for i, name in enumerate(V2_NAMES[key].split())
                   if name not in ("longest_us", "vbus_override")} for key in ("planes", "work", "usb_link")})
        result["window_deltas"]["table_bytes_avoided"] = (
            end["buffers"][9] - first["buffers"][9]) % (1 << 64)
        result["pressure_peak"] = max(row["pressure"][2] for row in rows)
        result["samples_waiting_for_free_pages"] = sum(
            any(r["pressure"][3:5]) for r in rows)
    return result


def touch_runs(rows):
    """Group recent-touch latch intervals without cutting long frames by duration.

    A quiet latch, loss or discontinuity ends a run. Retain short runs as well
    as long ones. A separate bracket drops only unbounded head/tail intervals.
    This is a latch grouping, not a classifier for gestures or applications.
    """
    run = []
    prev = None
    for row in rows:
        if (any(row["lost"]) or prev is None or row["seq"] != prev["seq"] + 1 or
                row["events"][0] != prev["events"][1]):
            if run:
                yield run
            run = []
        prev = row
        if any(row["lost"]):
            continue
        for us, phase in row["frames"]:
            if phase:
                run.append((us, phase, row["seq"]))
            elif run:
                yield run
                run = []
    if run:
        yield run


def duration_stats(values):
    if not values:
        return {"n": 0}
    ordered = sorted(values)
    return dict(n=len(values), mean_us=round(sum(values) / len(values), 2),
                p95_us=ordered[math.ceil(.95*len(values))-1],
                p99_us=ordered[math.ceil(.99*len(values))-1], max_us=ordered[-1])


def stage_shares(points):
    """Clip the current request to the interval since the previous latch.

    Stage boundaries describe validation, flip and latch only. Before validation
    may include CPU and GPU work or a deliberate pause. The recorded fence is
    inside the queue span and cannot be localized within a clipped interval.
    """
    groups = {}
    def charge(name, span, parts):
        group = groups.setdefault(name, dict(intervals=0, duration_us=0, missing=0,
            unknown_us=0, before_validation_us=0, queue_us=0, latch_us=0, overlaps=0))
        group["intervals"] += 1
        group["duration_us"] += span
        if parts is None:
            group["missing"] += 1
            group["unknown_us"] += span
        else:
            q, _, latch = parts
            visible = min(span, latch)
            pending = min(span - visible, q)
            group["before_validation_us"] += span - visible - pending
            group["queue_us"] += pending
            group["latch_us"] += visible
            group["overlaps"] += int(q + latch > span)

    prev = None
    for t, (q, f, latch) in points:
        if prev is not None:
            span = t - prev
            require(span > 0, "nonincreasing latch times")
            parts = (q, f, latch)
            if CLIPPED in parts or UNKNOWN in parts:
                parts = None
            else:
                require(0 <= f <= q and 0 <= latch and q + latch <= t, "invalid request interval")
            charge("all", span, parts)
            charge("gt_33_3_ms" if span > 33300 else "le_33_3_ms", span, parts)
            if span > 50000:
                charge("gt_50_ms", span, parts)
        prev = t
    return groups


def pipeline(points):
    """Per-request timings. Intervals can overlap. Do not charge fence time twice."""
    points = list(points)
    queue, fence, latch, before = [], [], [], []
    validation_dt, submit_dt = [], []
    prev_v = prev_q = None
    reversed_v = reversed_q = 0
    clipped = missing = overlap = 0
    prev = None
    for stamp, stages in points:
        if UNKNOWN in stages:
            missing += 1
            prev_v = prev_q = None
        elif CLIPPED in stages:
            clipped += 1
            prev_v = prev_q = None
        else:
            q, f, l = stages
            # Rebuild adjacent submissions before refresh quantization. A
            # missing stage breaks both series, never bridge the gap.
            v, sent = stamp-l-q, stamp-l
            if prev_v is not None:
                if v > prev_v:
                    validation_dt.append(v-prev_v)
                else:
                    reversed_v += 1
                if sent > prev_q:
                    submit_dt.append(sent-prev_q)
                else:
                    reversed_q += 1
            prev_v, prev_q = v, sent
            queue.append(q)
            fence.append(f)
            latch.append(l)
            if prev is not None:
                gap = stamp - prev - q - l
                if gap < 0:
                    overlap += 1
                else:
                    before.append(gap)
        prev = stamp
    return dict(unknown=missing, saturated=clipped, overlapping=overlap,
                stage_shares=stage_shares(points),
                validation_interval=frame_stats(validation_dt), flip_interval=frame_stats(submit_dt),
                nonincreasing_validations=reversed_v, nonincreasing_flips=reversed_q,
                previous_latch_to_validation=duration_stats(before),
                validation_to_flip=duration_stats(queue), fence_inside_validation_to_flip=duration_stats(fence),
                flip_to_latch=duration_stats(latch))


def interruptions(rows):
    """Flag an input/no-latch coincidence for review, never declare a freeze."""
    samples = []
    for left, right in zip(rows, rows[1:]):
        if (right["seq"] != left["seq"] + 1 or right["events"][0] != left["events"][1]
                or any(left["lost"]) or any(right["lost"]) or right["frames"]
                or left["dpu"][1] != right["dpu"][1] or left["touch"][1] == right["touch"][1]):
            continue
        flag = dict(slot=right["seq"], interval_us=right["us"]-left["us"],
                    reports=(right["touch"][1]-left["touch"][1]) % LIMIT,
                    free_MiB=mem_stats(right)["free_MiB"], irq_progress=None)
        if "irq" in right:
            flag["irq_progress"] = sum(i != j for i, j in zip(right["irq"], left["irq"]))
        if "stages" in right:
            flag.update(validations=(right["work"][0]-left["work"][0]) % LIMIT,
                        gpu_jobs=(right["work"][5]-left["work"][5]) % LIMIT,
                        pressure=right["pressure"][2], free_waiters=right["pressure"][3:5],
                        usb_changed=left["usb_link"] != right["usb_link"])
        samples.append(flag)
    return dict(count=len(samples), last=samples[-8:])


def touch_summary(rows):
    # Hardware deltas come from whole samples. An edge sample can cover
    # more than one run. Never attribute them to an individual frame.
    by_seq = {row["seq"]: row for row in rows}
    timings = {stamp: stage for row in rows if not any(row["lost"])
               for (stamp, _), stage in zip(row["frames"], row.get("stages", []))}
    runs = []
    for run in touch_runs(rows):
        contacts = [i for i, (_, phase, _) in enumerate(run) if phase == 1]
        dt = [r[0] - l[0] for l, r in zip(run, run[1:])]
        bounded = dt[contacts[0]:contacts[-1]] if contacts else []
        start, end = run[0][2], run[-1][2]
        baseline = by_seq.get(start - 1)
        counters = None
        if (baseline and not any(baseline["lost"]) and
                baseline["events"][1] == by_seq[start]["events"][0]):
            sample_rows = [by_seq[i] for i in range(start, end+1)]
            peaks = [max((r["heat"][i] for r in sample_rows
                          if -50000 <= r["heat"][i] <= 180000), default=None) for i in range(4)]
            window = hardware_summary([baseline, by_seq[end]])
            deltas = window["window_deltas"]
            counters = dict(baseline_slot=start-1, peak_mC=peaks,
                            min_free_MiB=round(min(r["mem"][5] for r in sample_rows)*PAGE/MIB, 3),
                            **{k: deltas[k] for k in ("throttle_windows", "gpu_waits", "total_gpu_wait_us",
                                                     "waits_ge_8ms", "gpu_hangs", "faults", "copied",
                                                     "map_errors", "slow_latches")})
        runs.append(dict(slot_range=[start, end], contact_latches=len(contacts),
                         recent=frame_stats(dt), contact_bounded=frame_stats(bounded),
                         whole_slot_counters=counters))
        starts = [i for i in contacts if i == 0 or run[i-1][1] != 1]
        runs[-1]["contact_segments"] = len(starts)
        # Report the edge intervals too. No automatic trimming of slow frames.
        if len(starts) >= 2 and contacts[-1] > starts[1]:
            core = starts[1]
            last = contacts[-1]
            runs[-1]["brackets"] = dict(first=frame_stats(dt[:core]),
                                          steady=frame_stats(dt[core:last]), tail=frame_stats(dt[last:]))
        if counters is not None and "planes" in deltas:
            counters["planes"] = deltas["planes"]
            counters["work"] = deltas["work"]
            if "timing" in window:
                counters["timing"] = window["timing"]
        if timings:
            runs[-1]["pipeline"] = pipeline((stamp, timings[stamp]) for stamp, _, _ in run)
    return runs


def summarize(rows):
    require(rows, "no valid R18/R19/R20/R22/R22C/R23 samples")
    intervals = collections.defaultdict(list)
    prev = last = None
    skipped = missing = duplicates = segments = idle_gaps = 0
    unique = []
    total = clean = 0
    first_panic = None
    max_wdt = None
    peaks = [None]*4
    for row in rows:
        if prev:
            if row["seq"] == prev["seq"] and row["us"] == prev["us"]:
                require(row == prev, "conflicting duplicate")
                duplicates += 1
                continue
            require(row["seq"] > prev["seq"] and row["us"] > prev["us"], "mixed boots or time reversal")
            require(("irq" in row, "phases" in row) == ("irq" in prev, "phases" in prev), "mixed counter versions")
            require(policy.mode(row) == policy.mode(prev), "mixed governor profiles")
            require(row.get("start_us") == prev.get("start_us"), "mixed sessions or counter versions")
            require(not prev["panic_us"] or prev["panic_us"] == row["panic_us"], "changed panic marker")
            if "irq" in row:
                require(row["logger_s"] >= prev["logger_s"] and
                        row["unsupported"] >= prev["unsupported"], "counter reset")
            gap = row["seq"] - prev["seq"] - 1
            missing += gap
            if gap or row["events"][0] != prev["events"][1]:
                segments += 1
                last = None
        total += 1
        unique.append(row)
        prev = row
        if row["panic_us"] and first_panic is None:
            first_panic = row["panic_us"]
            first_seen = row
        w = row["wdt"]
        if w[6] and not w[7] and w[5] != 0xffffffff:
            max_wdt = max(w[5], max_wdt or 0)
        for i, mc in enumerate(row["heat"]):
            if -50000 <= mc <= 180000:
                peaks[i] = max(mc, peaks[i] if peaks[i] is not None else mc)
        if any(row["lost"]):
            skipped += 1
            last = None
            continue
        clean += len(row["frames"])
        for us, category in row["frames"]:
            if last:
                dt = us - last[0]
                require(dt > 0, "nonmonotonic frame data")
                # Only include intervals bounded by recent touch at both ends.
                # Report stationary gaps separately rather than inventing frames.
                if category and last[1]:
                    intervals["interactive"].append(dt)
                    intervals[PHASE[category]].append(dt)
                else:
                    idle_gaps += 1
            last = us, category
    return dict(samples=total, duplicates=duplicates, missing_slots=missing, discontinuities=segments,
                lossy_samples=skipped, valid_latches=clean, quiet_boundary_intervals=idle_gaps,
                duration_s=round((prev["us"]-rows[0]["us"])/1e6, 3),
                slot_range=[rows[0]["seq"], prev["seq"]],
                first_seen_panic_clock_s=first_panic / 1e6 if first_panic else None,
                first_observed_panic_slot=first_seen["seq"] if first_panic else None,
                recorded_after_panic_s=round((prev["us"] - first_panic) / 1e6, 3) if first_panic else None,
                max_active_ping_age_ms=max_wdt, property_failures=prev["usb_fail"],
                cpu_gpu_peak_mC=peaks, last_memory=mem_stats(prev),
                min_free_MiB=round(min(row["mem"][5] for row in rows)*PAGE/MIB, 3),
                samples_below_free_min=sum(r["mem"][5] < r["mem"][6] for r in unique),
                **hardware_summary(unique),
                touch_runs=touch_summary(unique), input_without_latch=interruptions(unique),
                pacing={k: frame_stats(intervals[k]) for k in ("interactive", *PHASE[1:])})


async def connect():
    from pymobiledevice3.lockdown import create_using_usbmux
    from pymobiledevice3.usbmux import list_devices
    usb = [d for d in await list_devices() if str(d.connection_type) == "USB"]
    require(len(usb) == 1, "expected one paired USB tablet")
    phone = await create_using_usbmux(serial=usb[0].serial, connection_type="USB", autopair=False)
    try:
        require(phone.paired, "unlock and trust this computer first")
        for key, expected in (("ProductType", "iPad17,3"), ("BuildVersion", "24A446"),
                              ("HardwareModel", "J820AP")):
            require(await phone.get_value(key=key) == expected, "unexpected release")
        return phone
    except BaseException:
        await phone.close()
        raise


async def read_usb(phone):
    from pymobiledevice3.services.diagnostics import DiagnosticsService
    async with DiagnosticsService(phone) as service:
        node = await service.ioregistry(name="chosen")
    require(isinstance(node, dict), "chosen unavailable")
    present = [key for key in ("ShengPerfV1", "ShengPerfV2") if node.get(key) is not None]
    require(len(present) == 1, "missing or ambiguous R18/R19/R20/R22/R22C/R23 worker snapshot")
    data = node[present[0]]
    require(isinstance(data, bytes) and data.startswith(LINE2 if present[0].endswith("2") else LINE),
            "unexpected telemetry version")
    return parse(data), memory_snapshot(node)


async def close_usb(phone):
    """The service may have cancelled its own stream waiter during a timeout.

    A cancelled transport must not mask the end reason of the capture. An
    explicit cancellation of the recorder itself still propagates.
    """
    try:
        await asyncio.wait_for(phone.close(), 2)
    except asyncio.CancelledError:
        if asyncio.current_task().cancelling():
            raise
    except Exception:
        pass


async def capture(duration, path, waiting, stop_file=None):
    """Stop on a local marker, timeout or loss of the measured session."""
    if stop_file is not None:
        require(stop_file.resolve() != path.resolve(), "stop marker must differ from USB output")
        require(stop_file.parent.is_dir() and not os.path.lexists(stop_file),
                "choose a fresh stop marker path in an existing directory")
    phone = None
    errors = collections.Counter()
    rows = []
    started = last = 0
    limit = time.monotonic() + waiting
    reason = "no USB device"
    with path.open("x", encoding="ascii") as stream:
        try:
            while not rows or time.monotonic() - started < duration:
                if stop_file is not None and os.path.lexists(stop_file):
                    require(rows, "stopped before the first USB sample")
                    reason = "operator stop"
                    break
                try:
                    if phone is None:
                        phone = await asyncio.wait_for(connect(), 12)
                    row, handoff = await asyncio.wait_for(read_usb(phone), 7)
                    if not rows:
                        print("R20/R22/R22C/R23 handoff" if "phases" in row else "R19 handoff" if "start_us" in row else "R18 handoff", json.dumps(handoff), flush=True)
                        started = time.monotonic()
                    if rows and (handoff != original_handoff or
                                 (row["seq"] == rows[-1]["seq"] and row != rows[-1])):
                        reason = "different boot or inconsistent snapshot"
                        break
                    original_handoff = handoff
                    if not rows or row["seq"] != rows[-1]["seq"]:
                        if rows and (row["us"] <= rows[-1]["us"] or row["seq"] < rows[-1]["seq"] or
                                     ("phases" in row) != ("phases" in rows[-1]) or
                                     policy.mode(row) != policy.mode(rows[-1]) or
                                     row.get("start_us") != rows[-1].get("start_us")):
                            reason = "new boot"
                            break
                        rows.append(row)
                        last = time.monotonic()
                        print(json.dumps(dict(sample=row, handoff=handoff,
                                              host_elapsed_ms=round(1000*(last-started))), separators=(",", ":")),
                              file=stream, flush=True)
                        if (len(rows) == 1 or len(rows) % 10 == 0 or
                                (len(rows) > 1 and (row["panic_us"] != rows[-2]["panic_us"] or
                                                   row.get("unsupported") != rows[-2].get("unsupported")))):
                            print(f"slot {row['seq']} managed {mem_stats(row)['managed_MiB']} MiB "
                                  f"ping {row['wdt'][5]} ms latches {row['dpu'][1]} "
                                  f"first_panic_us {row['panic_us']} "
                                  f"unsupported {row.get('unsupported', 'n/a')}", flush=True)
                    elif time.monotonic() - last > 12:
                        reason = "worker stopped advancing for 12 seconds"
                        break
                except Exception as exc:
                    reason = type(exc).__name__
                    errors[reason] += 1
                    if phone is not None:
                        await close_usb(phone)
                        phone = None
                    if rows and time.monotonic() - last > 12:
                        break
                    if not rows and time.monotonic() >= limit:
                        raise ValueError("no usable R18/R19/R20/R22/R22C/R23 USB sample before deadline (" + reason + ")") from None
                await asyncio.sleep(.9 if rows else 1.5)
            else:
                reason = "duration"
        finally:
            if phone is not None:
                await close_usb(phone)
    return rows, {"end": reason, "last_sample_age_s": round(time.monotonic()-last, 1),
                  "transport_errors": dict(errors)}


def main():
    os.umask(0o077)
    cmd = argparse.ArgumentParser(description=__doc__)
    group = cmd.add_mutually_exclusive_group(required=True)
    group.add_argument("--usb", type=Path, help="create a new private numeric JSONL file")
    group.add_argument("--window", type=Path, help="local v5 log window (.gz or raw)")
    group.add_argument("--input", type=Path, help="resume analysis of an existing JSONL recording")
    cmd.add_argument("--wait", type=int, default=20, help="seconds to wait for the first trusted USB sample")
    cmd.add_argument("--seconds", type=int, help="USB capture limit in seconds (90, or 1200 with --stop-file)")
    cmd.add_argument("--stop-file", type=Path,
                     help="stop a USB capture when this new local marker appears, leaving both files intact")
    cmd.add_argument("--compare-usb", type=Path, help="verify overlapping USB rows against a --window dump")
    displaced = cmd.add_mutually_exclusive_group()
    displaced.add_argument("--recover", "--recover-r19", "--recover-r20", action="store_true",
                           help="check displaced R19/R20 slots against a saved USB recording after a reboot")
    displaced.add_argument("--recover-r22", action="store_true",
                           help="require R22 slot tags when checking displaced slots against USB")
    displaced.add_argument("--recover-r22c", action="store_true",
                           help="require R22C slot tags when checking displaced slots against USB")
    displaced.add_argument("--recover-r23", action="store_true",
                           help="require R23 slot tags when checking displaced slots against USB")
    displaced.add_argument("--recover-policy", choices=list(policy.RELEASES),
                           help="require the selected release tag and matching governor counters")
    cmd.add_argument("--from-slot", type=int, default=0)
    cmd.add_argument("--to-slot", type=int, default=(1 << 32)-1)
    args = cmd.parse_args()
    if args.stop_file is not None and not args.usb:
        cmd.error("--stop-file requires --usb")
    if args.seconds is None:
        args.seconds = 1200 if args.stop_file is not None else 90
    if not 0 <= args.wait <= 600 or not 1 <= args.seconds <= 86400:
        cmd.error("invalid duration")
    if args.compare_usb and not args.window:
        cmd.error("--compare-usb requires --window")
    recover = args.recover or args.recover_r22 or args.recover_r22c or args.recover_r23 or args.recover_policy
    if recover and not (args.window and args.compare_usb):
        cmd.error("--recover requires --window and --compare-usb")
    if not 0 <= args.from_slot <= args.to_slot < LIMIT:
        cmd.error("invalid slot range")
    if args.usb:
        rows, meta = asyncio.run(capture(args.seconds, args.usb, args.wait, args.stop_file))
    elif recover:
        rows, meta = residual_rows(args.window, load_rows(args.compare_usb), r22=args.recover_r22,
                                   r22c=args.recover_r22c, r23=args.recover_r23, release=args.recover_policy)
    elif args.window:
        rows, meta = window_rows(args.window)
        if args.compare_usb:
            meta.update(compare(rows, load_rows(args.compare_usb), meta["slots_written"]))
    else:
        rows = load_rows(args.input)
        meta = {}
    report = summarize([r for r in rows if args.from_slot <= r["seq"] <= args.to_slot])
    report.update(meta)
    print(json.dumps(report, indent=2))
    if meta.get("end", "duration") not in ("duration", "operator stop"):
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, ImportError, EOFError, RecursionError) as err:
        sys.exit("Cannot read performance data: " + str(err))
