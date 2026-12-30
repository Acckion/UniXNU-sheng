#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compare R25T, R26 and R26 with the historical cache gates, host only."""
from pathlib import Path
import argparse
import collections
import json
import tempfile

import compose


def trials(before, after):
    cases = compose.corpus()
    totals = collections.Counter()
    histogram = collections.Counter()
    prefix = 'NATIVE_METAL_DISABLE_'
    switches = {prefix+'FAST_CLEAR_SYNC': '0', prefix+'CS_TEX_UCHE': '0'}
    for start in range(0, len(cases), 24):
        batch = cases[start:start+24]
        legacy = compose.replay(*before, batch, 1)
        updated = compose.replay(*after, batch, 1)
        reverted = compose.replay(*after, batch, 1, **switches)
        for case, (a, ref), (b, new), (c, control) in zip(batch, legacy, updated, reverted, strict=True):
            compose.require(a == c and ref == control, 'R25T packets changed with historical gates', case)
            compose.require(a[0] == b[0] and a[4:6] == b[4:6], 'route or draw count changed', case, a, b)
            if case[11]:
                compose.require(a == b and ref == new, 'A750 should not use A740 gates', case)
                totals['a750'] += 1
            totals['cases'] += 1
            totals['draws'] += a[4]
            totals['old_words'] += len(ref)
            totals['new_words'] += len(new)
            totals['wait_delta'] += b[3] - a[3]
            totals['color_clean_delta'] += b[2] - a[2]
            totals['changed'] += int(ref != new)
            totals['equal'] += int(ref == new)
            histogram[len(new)-len(ref)] += 1
    compose.require(totals['changed'] and totals['a750'], 'cache comparison lacks coverage')
    return dict(counters=dict(totals), words_delta=dict(histogram), all_reverted_packets_equal=True,
                synthetic=True, device_tested=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for n in ('control', 'candidate'):
        p.add_argument(n, type=Path)
    p.add_argument('--objects', nargs=2, type=Path, help='optional pair of existing host object directories')
    args = p.parse_args()
    with tempfile.TemporaryDirectory(prefix='sheng-emit-delta-') as work:
        builds = []
        for i, tree in enumerate((args.control, args.candidate)):
            out = Path(work) / str(i)
            out.mkdir()
            obj = args.objects[i].resolve() if args.objects else None
            builds.append(compose.build(tree.resolve(), out, True, 'opt', obj))
        print(json.dumps(trials(*builds), sort_keys=True))


if __name__ == '__main__':
    main()
