#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compare one paired sheng's clock to this Mac. Reading is the default."""
import argparse
import asyncio
import json
import logging
import math
import statistics
from pathlib import Path
import sys
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

KEY = 'TimeIntervalSince1970'
# Clock bounds constrain this lab tool. They are not server acceptance limits.
MIN_TIME, MAX_TIME = 1767225600, 4102444800
MAX_RTT = 0.75
MAX_STEP = 86400
SAMPLE_COUNT = 3


def valid(value):
    return type(value) in (int, float) and MIN_TIME <= value < MAX_TIME and math.isfinite(value)


def elapsed(start, reply, end, rtt):
    if not all(valid(v) for v in (start, reply, end)):
        raise ValueError('invalid time')
    if not 0 <= rtt <= MAX_RTT or end < start or abs(end - start - rtt) > 0.15:
        raise ValueError('unreliable sample')
    return reply - (start + end) / 2


def summarize(offsets):
    if len(offsets) != SAMPLE_COUNT or not all(math.isfinite(v) for v in offsets):
        raise ValueError('no stable sample')
    if max(offsets) - min(offsets) > 1.5:
        raise ValueError('time changed during sampling')
    offset = statistics.median(offsets)
    return dict(samples=len(offsets), tablet_minus_mac_s=round(offset, 2),
                spread_s=round(max(offsets) - min(offsets), 2),
                band=('within-two-seconds' if abs(offset) <= 2 else
                      'within-minute' if abs(offset) <= 60 else 'over-minute'))


async def sample(client):
    offsets, types = [], set()
    for i in range(SAMPLE_COUNT):
        if i:
            await asyncio.sleep(0.26)
        then, tick = time.time(), time.monotonic()
        raw = await asyncio.wait_for(client.get_value(key=KEY), 3)
        offsets.append(elapsed(then, raw, time.time(), time.monotonic()-tick))
        types.add(type(raw))
    if len(types) != 1:
        raise ValueError('unstable type')
    return summarize(offsets), types.pop()


def target_ok(product):
    # Require the sheng-specific diagnostic layout in addition to the exact OS
    # and board checked by sheng_perf.connect. A retail device is not a target.
    return isinstance(product, dict) and all(
        isinstance(product.get(k), bytes) and len(product[k]) == n
        for k, n in [('ShengMotion', 76), ('ShengMotionDetail', 112), ('ShengMotionDelivery', 100)]
    ) and product['ShengMotionDelivery'][:4] == b'\x01\x00\x00\x00'


async def measure(client, advance=False):
    # Single key and one attempt, following libimobiledevice's idevicedate.
    # Do not change automatic time, the time zone, supervision or trust.
    before, kind = await sample(client)
    info = dict(reference='mac-local-clock', before=before, write='not-requested',
                sign_in='untested', survives_restart='untested')
    if not advance:
        return info
    skew = before['tablet_minus_mac_s']
    if -15 <= skew or skew < -MAX_STEP:
        info['write'] = 'outside-forward-window'
        return info
    # Re-read after sampling. A native network update wins any race we can see.
    t0, tick = time.time(), time.monotonic()
    old = await asyncio.wait_for(client.get_value(key=KEY), 3)
    delta = elapsed(t0, old, time.time(), time.monotonic()-tick)
    if type(old) is not kind or abs(delta-skew) > 1.5 or not -MAX_STEP <= delta < -15:
        info['write'] = 'clock-changed'
        return info
    now = time.time()
    if not valid(now) or not 15 < now - old <= MAX_STEP:
        info['write'] = 'outside-forward-window'
        return info
    # The high-level set_value() in this host's pymobiledevice3 can retry on
    # disconnect. Send one standard request on the same paired session. Never
    # replay a stale timestamp, reconnect to write, or follow a challenge.
    request = dict(Label=client.label, Request='SetValue', Key=KEY, Value=kind(now))
    info.update(write='outcome-unknown', observed_alignment=None)
    try:
        reply = await asyncio.wait_for(client.service.send_recv_plist(request), 4)
    except Exception:
        # A lost response leaves framing uncertain. Close this session without
        # reading another reply. Use the default read-only check separately.
        return info
    if not isinstance(reply, dict):
        return info
    if 'Error' in reply or reply.get('Result') == 'Failure':
        info['write'] = 'not-accepted'
    elif reply.get('Request') == 'SetValue' and reply.get('Result', 'Success') == 'Success':
        info['write'] = 'acknowledged'
    else:
        return info
    try:
        await asyncio.sleep(1)
        info['after'] = (await sample(client))[0]
        info['observed_alignment'] = info['after']['band'] == 'within-two-seconds'
    except Exception:
        info['observed_alignment'] = None
    return info


async def paired(advance):
    from sheng.sheng_perf import connect
    from pymobiledevice3.services.diagnostics import DiagnosticsService
    c = await asyncio.wait_for(connect(), 10)
    try:
        async with asyncio.timeout(8):
            async with DiagnosticsService(c) as d:
                product = await d.ioregistry(name='product')
                if not target_ok(product):
                    raise ValueError('missing sheng motion counters')
        return await measure(c, advance)
    finally:
        await c.close()


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument('--advance-to-mac', action='store_true',
                   help='explicitly ask the paired tablet once to advance its UTC to this Mac if behind 15s to 24h')
    args = p.parse_args()
    logging.disable(logging.CRITICAL)  # Suppress device-library diagnostics on stderr.
    try:
        result = asyncio.run(paired(args.advance_to_mac))
    except Exception:
        sys.exit('No reliable result. Recheck the paired sheng in read-only mode.')
    print(json.dumps(result, sort_keys=True, indent=2))
    if args.advance_to_mac and not (result.get('observed_alignment') or
                                     result['before']['band'] == 'within-two-seconds'):
        sys.exit(2)


if __name__ == '__main__':
    main()
