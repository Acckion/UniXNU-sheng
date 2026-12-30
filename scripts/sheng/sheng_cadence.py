#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Measure delivered frames on an intact, touch-bounded test. No panel clock inference."""
import argparse
import json
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sheng import sheng_perf as perf
from sheng.sheng_scene_phases import describe


def cadence(spans):
    """Nearest 120 Hz cycle within 1 ms. Keep every interval in the total."""
    spans = list(spans)
    if any(type(dt) is not int or dt <= 0 for dt in spans):
        raise ValueError("invalid timestamp gap")
    counts = {str(cycles): 0 for cycles in range(1, 6)}
    counts['other'] = 0
    best = current = 0
    for dt in spans:
        cycles = (dt * 120 + 500_000) // 1_000_000
        if 1 <= cycles <= 5 and abs(dt*120 - cycles*1_000_000) <= 120_000:
            counts[str(cycles)] += 1
        else:
            counts['other'] += 1
        current = current + 1 if abs(dt*120 - 1_000_000) <= 120_000 else 0
        best = max(best, current)
    return dict(**perf.frame_stats(spans), near_120hz_cycles=counts,
                consecutive_8ms=best, under_12ms=sum(t < 12_000 for t in spans))


def analyze(rows, first, last):
    """The full run and the contact-bounded interval have distinct denominators."""
    out = describe(rows, first, last)
    run, = (r for r in perf.touch_runs(rows) if r[0][2] == first and r[-1][2] == last)
    if any(r["panic_us"] or any(r["lost"]) for r in rows if first <= r["seq"] <= last):
        raise ValueError("dropped frame records or panic")
    stamps = [t for t, _, _ in run]
    delta = [r-l for l, r in zip(stamps, stamps[1:])]
    c = [i for i, (_, phase, _) in enumerate(run) if phase == 1]
    if len(c) < 2:
        raise ValueError("two contact timestamps required")
    all_frames = cadence(delta)
    if not all(all_frames[k] == value for k, value in out['groups']['all'].items() if k in all_frames):
        raise ValueError("inconsistent frame windows")
    # A continuous chain is assessed only over the unpartitioned timestamps.
    # Do not join distant clusters of touch frames to infer a sustained burst.
    return dict(slots=[first, last], recent_touch=all_frames, contact_bounded=cadence(delta[c[0]:c[-1]]),
                receiving_latch_groups=out['groups'], physical_refresh='not-measured')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('capture', type=Path)
    p.add_argument('first', type=int)
    p.add_argument('last', type=int)
    a = p.parse_args()
    try:
        out = analyze(perf.load_rows(a.capture), a.first, a.last)
    except (OSError, ValueError, KeyError, TypeError):
        p.error("one complete, uniquely bounded touch run is required")
    print(json.dumps(out, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
