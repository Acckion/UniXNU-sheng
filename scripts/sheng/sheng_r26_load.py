#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Find simultaneous CPU and allocation bursts in saved sheng counters. No device access."""
import argparse
import json
from pathlib import Path
import re
from statistics import median
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sheng import sheng_perf as perf
from sheng import sheng_ui_tail as tail
from sheng_addon import require
from sheng.sheng_r26_review import LABELS, kernel_tag

RELEASES = ("R25G", *LABELS)


def plugin_activity(lines):
    """Bounded counters, not a PID trace. X3 refresh and a logger tick need not coincide."""
    # GpuPowerProbe.gicRow truncates the last plugin accessor to six bytes.
    # No raw text escapes. 4 is ambiguous (Weather can be a widget or an app).
    hints = (b'Mercur', b'Poster', b'AegirP', b'Weathe')
    samples = [m for l in lines if (m := re.fullmatch(
        rb'X3 L e\d+/\d+ p\d+/\d+/\d+ .{0,6} b(\d{1,10})/\d+ B(\d{1,10}) (.{0,6})', l))]
    binary = bundle = hint = None
    if len(samples) == 1:
        m = samples[0]
        if max(int(m[1]), int(m[2])) < 2**32:
            binary, bundle = int(m[1]), int(m[2])
            hint = 1 + hints.index(m[3]) if m[3] in hints else 0
    # BootLog.c prints at most 12 named Metal property readers. Zero
    # is not evidence of absence once this list has filled.
    known = {b'MercuryPosterExtens', b'EmojiPosterExtensio', b'HelloPosterExtensio',
             b'Unity2025Poster', b'PosterBoard', b'AegirPosterExtensio', b'WeatherPosterExtens'}
    readers = [l for l in lines if l.startswith(b'[metal askers]')]
    n = matched = reads = None
    if len(readers) == 1 and re.fullmatch(rb'\[metal askers\](?: [^:\x00\n]{1,19}:\d{1,10}){0,12}', readers[0]):
        fields = re.findall(rb' ([^:\x00\n]{1,19}):(\d{1,10})', readers[0][len(b'[metal askers]'):])
        if all(int(v) < 2**32 for _, v in fields) and len(dict(fields)) == len(fields):
            n = len(fields)
            hits = [int(v) for k, v in fields if k in known]
            matched, reads = len(hits), sum(hits)
    return dict(binary_lookups=binary, bundle_lookups=bundle, last_prefix_class=hint,
                listed_readers=n, listed_poster_readers=matched, listed_poster_queries=reads)


def ownership(lines):
    """Internal only: the log is a bounded list, not a complete process census."""
    rows = [line for line in lines if line.startswith(b"[bo owners]")]
    if len(rows) != 1 or not re.fullmatch(
            rb"\[bo owners\](?: \d{1,10}:\d{1,10}/\d{1,10}\(\d{1,10}\)){0,24}", rows[0]):
        return None
    active = {}
    for item in re.finditer(rb"(\d+):(\d+)/(\d+)\((\d+)\)", rows[0]):
        pid, mib, count, peak = map(int, item.groups())
        if pid in active or not count or max(pid, mib, count, peak) > 0xffffffff:
            return None
        active[pid] = (mib, count, peak)
    compositor = tail.selected(lines, rb"\[obs3 ws\].*? pid=(\d+)\b")
    return active, compositor


def owner_changes(prior, current):
    """Only report aggregates. Moving into this list does not imply a new process."""
    if prior is None or current is None:
        return None
    before, old_id = prior
    after, new_id = current
    appeared = [after[k] for k in after.keys() - before.keys()]
    disappeared = [before[k] for k in before.keys() - after.keys()]
    stable = old_id == new_id and old_id in before and old_id in after
    return dict(listed_before=len(before), listed_after=len(after),
                appeared=len(appeared), disappeared=len(disappeared),
                appeared_MiB=sum(v[0] for v in appeared),
                disappeared_MiB=sum(v[0] for v in disappeared),
                common_delta_MiB=sum(after[k][0]-before[k][0] for k in before.keys() & after.keys()),
                compositor_delta_MiB=after[new_id][0]-before[old_id][0] if stable else None,
                appeared_19_19_19=appeared.count((19, 19, 19)))


def saved_counters(blob, row, label, *, owners=None):
    """Extract fixed numeric fields only. No names or addresses in the report."""
    slot = row["seq"] % 509
    require(label in RELEASES and perf.read_slot(blob, slot, kernel_tag(label)) == row,
            "saved row does not belong to this slot and version")
    at = (33 + slot*16)*4096
    lines = blob[at:at+65536].partition(b"\0")[0].splitlines()
    def value(rx):
        return tail.selected(lines, rx)
    def temperature():
        items = [int(m[1]) for line in lines if (
            m := re.match(rb"\[battery\] st=4 .*? temp=(-?\d{1,5}) fl=", line))]
        # Same scale as ShengBattery.cpp. Firmware readings may repeat.
        return items[0]*10 if len(items) == 1 and -4000 <= items[0] <= 9000 else None
    holders = ownership(lines)
    if owners is not None:
        owners.append(holders)
    errors = [int(m[1], 16) for line in lines if (
        m := re.match(rb"\[gpu tables\].*? peak \d+ fail ([A-Fa-f0-9]{1,8}) step ", line))]
    return dict(**plugin_activity(lines),
                gpu_tables=value(rb"\[gpu tables\].*? live (\d+) peak "),
                tables_created=value(rb"\[gpu tables\].*? made (\d+) freed "),
                tables_freed=value(rb"\[gpu tables\].*? freed (\d+) live "),
                table_fail=errors[0] if len(errors) == 1 else None,
                queue_create=value(rb"\[gpu methods\+?\].*? 11:(\d+)/"),
                queue_failure=value(rb"\[gpu methods\+?\].*? 11:\d+/(\d+)/"),
                bo_pattern=sum(t == (19, 19, 19) for t in holders[0].values()) if holders else None,
                table_refused=value(rb"\[gpu tables\].*? refused (\d+) ias "),
                ufs_direct=value(rb"UFS direct=(\d+) "),
                ufs_short_waits=value(rb"UFS direct=.*? timeouts=(\d+) "),
                inner_waits=value(rb"\[fence wait\] calls=\d+ timeouts=(\d+) "),
                battery_mC=temperature())


def change(a, b, key):
    if a.get(key) is not None and b.get(key) is not None:
        return b[key]-a[key]
    return None


def interval(a, b, prior=None, current=None):
    """Account even when a display boundary cuts through a logger sample."""
    require(a["seq"] + 1 == b["seq"] and a["us"] < b["us"] and a["start_us"] == b["start_us"]
            and a["events"][1] == b["events"][0], "discontinuous interval")
    prior, current = prior or {}, current or {}
    timing = perf.timing_window(a, b)
    duty = timing["cpu_busy_pct"]
    ok = all(t is not None for t in duty)
    diff = perf.hardware_summary([a, b])["window_deltas"]
    seconds = timing["sample_seconds"]
    measured = (0 < seconds <= 4.5 and ok and not any(a["lost"]) and not any(b["lost"])
                and not a["panic_us"] and not b["panic_us"])
    table_step = change(prior, current, "gpu_tables")
    bo = b["buffers"][2] - a["buffers"][2]
    free = (b["mem"][5] - a["mem"][5])/64
    available = (b["pressure"][0]-a["pressure"][0])/64
    idle = [b["idle"][i] - a["idle"][i] for i in range(8)]
    irq = [b["irq"][i] - a["irq"][i] for i in range(8)]
    require(all(x >= 0 for x in idle+irq) and all(
        b[k][i] >= a[k][i] for k,i in (("work", 5), ("buffers", 1), ("dpu", 1),
                                        ("gpu", 3), ("gpu", 4), ("wdt", 2), ("phases", 12))),
        "counter reversal or wrap")
    busy = min(duty) if ok else None
    high = busy >= 90 if measured else None
    overlap = high and bo > 0 and free < 0 if measured else None
    table_overlap = overlap and table_step > 0 if measured and table_step is not None else None
    typed = {k:change(prior, current, k) for k in
             ("ufs_direct", "ufs_short_waits", "inner_waits", "queue_create", "queue_failure",
              "tables_created", "tables_freed")}
    require(all(v is None or v >= 0 for v in typed.values()), "saved counter reversed")
    for k in ("listed_poster_queries", "binary_lookups", "bundle_lookups"):
        n = change(prior, current, k)
        typed[k] = n if n is not None and n >= 0 else None
    return dict(slots=[a["seq"], b["seq"]], seconds=seconds, logger_s=b["logger_s"],
                min_cpu_pct=busy, cpu_pct=duty, all_ge90=high, cpu_bo_free=overlap,
                cpu_bo_free_tables=table_overlap, gpu_table_growth=table_step,
                system_bo_delta_MiB=bo, import_delta_KiB=b["buffers"][5]-a["buffers"][5],
                allocation_refusals=b["buffers"][1]-a["buffers"][1], free_delta_MiB=round(free, 3),
                available_delta_MiB=round(available, 3), available_MiB=b["pressure"][0]/64,
                vm_pressure=b["pressure"][2], waiters=sum(b["pressure"][3:5]),
                irq_min=min(irq), idle_total=sum(idle), latches=diff["latches"],
                complete_latches=diff["latches"] == len(b["frames"]) and not any(b["lost"]),
                ws_submits=timing["counts"]["ws_submits"], jobs=diff["work"]["jobs"],
                touch_events=diff["hid_reports"], gpu_busy_pm_sample=b["speed"][0],
                gpu_hangs=diff["gpu_hangs"], gpu_faults=diff["faults"],
                watchdog_fail=diff["failed_pings"], panic_seen=bool(b["panic_us"]),
                sample_mC=[v if 0 < v <= 125000 else None for v in b["heat"]],
                saved=current, saved_delta=typed)


def analyze(rows, label, *, blob=None):
    """Groups are descriptive only. A final observed interval is not necessarily the failure."""
    require(label in RELEASES and len(rows) >= 2, "need at least two samples")
    perf.summarize(rows)
    require(all(perf.policy.matches_release(r, kernel_tag(label)) for r in rows),
            "unexpected governor layout")
    owners = []
    extra = [saved_counters(blob, r, label, owners=owners) if blob is not None else {} for r in rows]
    steps = []
    for i, (a, b) in enumerate(zip(rows, rows[1:])):
        require(b["seq"] > a["seq"], "duplicate sample")
        if b["seq"] == a["seq"]+1 and b["events"][0] == a["events"][1]:
            step = interval(a, b, extra[i], extra[i+1])
            step["holders"] = owner_changes(owners[i], owners[i+1]) if owners else None
            steps.append(step)
    require(steps, "no adjacent intervals")
    tail_step = steps[-1] if steps[-1]["slots"][1] == rows[-1]["seq"] else None
    before = [s for s in steps if s is not tail_step]
    def distribution(key):
        values = [s[key] for s in before if s[key] is not None]
        return dict(count=len(values), minimum=min(values, default=None),
                    median=round(median(values), 4) if values else None, maximum=max(values, default=None))
    markers = ("all_ge90", "cpu_bo_free", "cpu_bo_free_tables")
    indicators = {}
    for k in markers:
        flags = [s for s in before if s[k] is not None]
        indicators[k] = dict(prior_measured=len(flags), prior_matching=sum(int(s[k]) for s in flags),
                             matching_before_final_10s=sum(int(s[k]) for s in flags
                                 if s["logger_s"] <= rows[-1]["logger_s"]-10),
                             terminal=tail_step[k] if tail_step else None)
    result = dict(version_requested=label, source="matched-storage" if blob is not None else "numeric-usb",
                  range=[rows[0]["seq"], rows[-1]["seq"]], duration_s=(rows[-1]["us"]-rows[0]["us"])/1e6,
                  steps=len(steps), discontinuities=len(rows)-1-len(steps),
                  invalid_steps=sum(s["all_ge90"] is None for s in steps),
                  latch_boundary_mismatches=sum(not s["complete_latches"] for s in steps),
                  earlier_ranges={k: distribution(k) for k in
                            ("min_cpu_pct", "gpu_table_growth", "system_bo_delta_MiB", "free_delta_MiB")},
                  indicators=indicators, last_interval=tail_step,
                  evidence_only=True, cause_known=False)
    return result, steps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", choices=RELEASES)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--window", type=Path, help="optional compressed log from the same boot")
    args = parser.parse_args()
    try:
        usb = perf.load_rows(args.capture)
        rows, data = usb, None
        if args.window:
            data, header = perf.read_window(args.window)
            require(header["tag"].rstrip(b"\0") == kernel_tag(args.release),
                    "not the requested boot")
            rows, meta = perf.window_rows(args.window)
            matched = perf.compare(rows, usb, meta["slots_written"])
            overlap = {a["seq"] for a in rows} & {a["seq"] for a in usb}
            require(not meta["unreadable"] and matched["usb_verified"] >= 2 and
                    any(n+1 in overlap for n in overlap), "need two consecutive exact matches")
        result, _ = analyze(rows, args.release, blob=data)
    except (OSError, KeyError, IndexError, EOFError, TypeError, ValueError):
        parser.error("expected an ordered numeric capture and matching optional log")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
