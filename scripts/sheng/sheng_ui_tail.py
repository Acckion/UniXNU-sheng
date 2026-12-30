#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Join a paired USB capture to the surviving R25 or R26 slots after a short RF01B boot.

Read saved files only. An overwritten header cannot tell us whether a residual
slot committed, what followed the last sample, or what caused a restart.
"""
import argparse
import json
from pathlib import Path
import re
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sheng import sheng_perf as perf
from sheng import sheng_refresh as refresh


def selected(lines, pattern):
    """Never forward text, names, addresses or ambiguous matches."""
    vals = [int(m[1]) for line in lines if (m := re.match(pattern, line))]
    return vals[0] if len(vals) == 1 and vals[0] <= 0xffffffff else None


def counters(blob, row):
    at = (33 + (row['seq'] % 509) * 16) * 4096
    lines = blob[at:at+65536].partition(b'\0')[0].splitlines()
    m = perf.mem_stats(row)
    poster = [v for line in lines if line.startswith(b'[gpu clients] ')
              for v in re.findall(rb' MercuryPosterExtens (\d{1,10})/(\d{1,10})/(\d{1,10}) s', line)]
    counts = (dict(zip(('opens', 'refused', 'closes'), map(int, poster[0]), strict=True))
              if len(poster) == 1 and max(map(int, poster[0])) < perf.LIMIT else None)
    return dict(seq=row["seq"], logger_s=row["logger_s"],
                free_MiB=m['free_MiB'], wired_MiB=m['wired_MiB'],
                available_MiB=round(row['pressure'][0]*perf.PAGE/perf.MIB, 3),
                vm_pressure=row['pressure'][2], free_waiters=sum(row['pressure'][3:5]),
                system_buffer_MiB=row['buffers'][2], imports_KiB=row['buffers'][5],
                refused=row['buffers'][1], latches=row['dpu'][1], jobs=row['work'][5],
                gpu_tables=selected(lines, rb'\[gpu tables\].*?\blive (\d+) peak '),
                poster_clients=counts,
                ufs_timeouts=selected(lines, rb'UFS direct=.*?\btimeouts=(\d+)\b'),
                inner_timeouts=selected(lines, rb'\[fence wait\] calls=\d+ timeouts=(\d+) '),
                last_inner_fence=selected(lines, rb'\[fence wait\] calls=\d+ timeouts=\d+ last timed-out fence=(\d+) '),
                latest_slow_cp_fence=max((int(m[1]) for line in lines if
                    (m := re.match(rb'\[gpu slow\] fence=(\d{1,10}) .*? src=1 ', line))), default=None),
                wake_deadlines=selected(lines, rb'\[fence wake\].*? deadline=(\d+)\b'),
                stuck=selected(lines, rb'stuck threads now (\d+) '))


def report(blob, h, usb, release):
    perf.require(release in refresh.RELEASES and usb, 'R25 or R26 stream required')
    written = h['slots_written']
    perf.require(h['tag'].rstrip(b'\0') == b'rf01b-18' and 0 < written < 509,
                 'expected a partially overwritten RF01B log')
    tag = refresh.RELEASES[release].encode()
    perf.summarize(usb)
    clock = usb[0].get('start_us')
    perf.require(clock and all(perf.policy.matches_release(r, tag) for r in usb), 'unexpected USB session')
    slots = []
    for i in range(written, 509):
        slot = perf.read_slot(blob, i, tag)
        if slot and slot['start_us'] == clock:
            slots.append(slot)
    perf.require(len(slots) >= 3, 'at least three residual slots required')
    slots.sort(key=lambda x: x['seq'])
    perf.require(all(b['seq'] == a['seq'] + 1 for a, b in zip(slots, slots[1:])),
                 'discontinuous residual series')
    matches = perf.compare(slots, usb)
    overlap = {r['seq'] for r in slots} & {r['seq'] for r in usb}
    perf.require(any(k+1 in overlap for k in overlap), 'two adjacent exact USB matches required')
    ordered = {r['seq']: r for r in usb+slots}
    rows = [ordered[k] for k in sorted(ordered)]
    summary = perf.summarize(rows)
    perf.require(not summary['missing_slots'] and not summary['lossy_samples'] and
                 all(a['events'][1] == b['events'][0] for a, b in zip(rows, rows[1:])),
                 'gaps in the merged trace')
    # A trailing USB-only interval must never be paired with older text counters.
    perf.require(rows[-1] == slots[-1], 'USB extends beyond the saved window')
    tail = slots[-3:]
    first, _, last = tail
    return dict(release=release, source='RF01B residual slots', prior_commit_known=False,
                later_activity_known=False, replaced_slots=written,
                usb_samples=len(usb), residual_samples=len(slots), **matches,
                added=sorted(r['seq'] for r in slots if r['seq'] not in overlap),
                continuous=[rows[0]['seq'], last['seq']], samples=len(rows),
                duration_s=summary['duration_s'], panic_seen=any(r['panic_us'] for r in rows),
                watchdog=summary['watchdog'], gpu=summary['gpu'], display=summary['display'],
                final_memory=summary['last_memory'], peak_vm_pressure=summary['pressure_peak'],
                final_intervals=[counters(blob, r) for r in tail],
                last_two_intervals=perf.timing_window(first, last),
                last_irq_delta=perf.hardware_summary(tail)['irq_delta'])


def main():
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument('release', choices=refresh.RELEASES)
    arg.add_argument('usb', type=Path)
    arg.add_argument('window', type=Path)
    a = arg.parse_args()
    try:
        result = report(*perf.read_window(a.window), perf.load_rows(a.usb), a.release)
    except (OSError, ValueError, TypeError, KeyError, EOFError):
        arg.error('need a continuous R25 capture and matching previous slots')
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
