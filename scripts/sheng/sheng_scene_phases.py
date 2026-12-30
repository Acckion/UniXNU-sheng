#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Replay one continuous latch run. Touch states refer to the receiving latch."""
import argparse
from collections import defaultdict
from pathlib import Path
import json
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sheng import sheng_perf as perf
from sheng import sheng_ui_policy as policy


def describe(rows, first, last):
    """Partition intervals, preserving late latches as well as short ones."""
    if not rows or "stages" not in rows[0] or len({r.get("start_us") for r in rows}) != 1:
        raise ValueError("one recording per analysis")
    perf.summarize(rows)
    matches = [run for run in perf.touch_runs(rows)
               if run[0][2] == first and run[-1][2] == last]
    if len(matches) != 1 or len(matches[0]) < 2:
        raise ValueError("one complete run required")
    run = matches[0]
    indexed = {r["seq"]: r for r in rows}
    if len(rows) != len(indexed):
        raise ValueError("duplicate sequence number")
    selected = [indexed[n] for n in range(first, last+1)]
    stages = {t: v for row in selected for (t, _), v in
              zip(row["frames"], row["stages"], strict=True)}
    if len(stages) != sum(len(r["frames"]) for r in selected):
        raise ValueError("repeated timestamp")
    groups = defaultdict(list)
    for (t0, prev, _), (t1, phase, _) in zip(run, run[1:]):
        if not 1 <= phase <= 3 or t1 <= t0:
            raise ValueError("invalid latch")
        key = ("contact" if prev == 1 else "enter_contact") if phase == 1 else (
            "enter_release" if prev == 1 else "release_200ms") if phase == 2 else "release_late"
        span = t1 - t0
        for name in ("all", key):
            groups[name].append((span, stages[t1]))
    result = {}
    for name, items in groups.items():
        spans = [i[0] for i in items]
        stats = perf.frame_stats(spans)
        # At 120 Hz an interval >20.833ms is closer to three refreshes
        # than two. Keep raw timing percentiles as the primary evidence.
        valid = [(span, st) for span, st in items if max(st) < perf.CLIPPED]
        late = [s for s in spans if s >= 20834]
        stats.update(near_three_or_more=len(late), stage_valid=len(valid),
                     fence_waits=sum(f > 0 for _, (_, f, _) in valid),
                     before_validation_us=sum(max(0, n-q-l) for n, (q, _, l) in valid),
                     valid_us=sum(n for n, _ in valid),
                     excess_60_us=sum(max(0, s-16667) for s in spans))
        result[name] = stats
    if sum(v['intervals'] for k, v in result.items() if k != "all") != len(run)-1:
        raise ValueError("incomplete phase classification")
    scene = {"slots": [first, last], "groups": result}
    if "governor" in rows[0]:
        # Counter snapshots cover whole logger slots. Do not assign votes to a
        # particular frame or interpolate a missing opening or closing bracket.
        anchor = indexed.get(first-1)
        match = (anchor and not any(anchor["lost"]) and
                 anchor["events"][1] == selected[0]["events"][0])
        bracket = [anchor, *selected] if match else []
        data = policy.report(bracket) if bracket else None
        scene["covering_governor"] = data if data and data.get("slots") == [first-1, last] else None
    return scene


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("files", nargs="+", type=Path)
    p.add_argument("--slots", nargs=2, type=int, required=True)
    args = p.parse_args()
    rows = {}
    for f in args.files:
        for row in perf.load_rows(f):
            if rows.setdefault(row["seq"], row) != row:
                raise ValueError("recording conflict")
    print(json.dumps(describe([rows[i] for i in sorted(rows)], *args.slots), indent=2))


if __name__ == "__main__":
    main()
