#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Read only sheng's in-kernel audio startup counters. No playback or recording."""
import argparse
import asyncio
import json
import logging
import struct
import sys
import time

WIRE = struct.Struct('<56I')
STAGES = ('idle', 'constructing', 'prepared', 'attaching', 'starting', 'started',
          'create-failed', 'clock-failed', 'properties-failed', 'attach-failed', 'start-failed')
GROUPS = ('identity', 'clock', 'timing', 'port', 'custom', 'format', 'controls')
TIMES = ('prepared', 'start', 'client', 'memory', 'stream')
NAMES = ('speaker', 'mic')
POLICY = struct.Struct('<3I')
MIC = struct.Struct('<4I')
RESULTS = ('failed', 'created', 'match', 'removed', 'absent', 'conflict')


def decode_input(raw):
    if isinstance(raw, bytes) and len(raw) == MIC.size:
        version, physical, channels, frames = MIC.unpack(raw)
        if (version, physical, channels) == (1, 1, 4):
            return dict(physical=physical, channels=channels, frames=frames)
    raise ValueError('missing or malformed ShengAudioInput')


def decode_policy(raw):
    if isinstance(raw, bytes) and len(raw) == POLICY.size:
        mode, rc, outcome = POLICY.unpack(raw)
        allowed = {1: (0, 1, 2, 5), 2: (0, 3, 4, 5)}
        if (outcome in allowed.get(mode, ()) and rc < 4096 and
                (rc != 0) == (outcome in (0, 5))):
            return dict(mode='set-if-new' if mode == 1 else 'remove-matching',
                        error=rc, state=RESULTS[outcome])
    raise ValueError('missing or malformed ShengAudioPolicy')


def require(valid):
    if not valid:
        raise ValueError('missing or malformed ShengAudioInit v1')


def decode(raw):
    require(isinstance(raw, bytes) and len(raw) == WIRE.size)
    v = WIRE.unpack(raw)
    require(v[0] == 0x31494153 and v[3] <= 1 and v[4] <= 3 and v[5] <= 3)
    report = dict(at_ms=v[1], publish_rc=v[2] if v[2] != 0xffffffff else None,
                  published=bool(v[3]), endpoints={})
    for i, name in enumerate(NAMES):
        r = v[6 + i * 20:26 + i * 20]
        path = v[46 + i * 5:51 + i * 5]
        require(r[1] < 128 and r[2] <= 1 and r[3] < len(STAGES) and r[14] <= 7)
        require(path[0] < 1 << 17 and path[3] <= 8)
        # The writer samples counters independently. Preserve transient mismatches,
        # but do not interpret them as permanent outstanding requests.
        def requests(n):
            return dict(entered=r[n], returned=r[n+1], success=r[n+2], first_error=r[n+3])
        report['endpoints'][name] = dict(
            ready=bool(v[4] & (1 << i)), running=bool(v[5] & (1 << i)),
            attempts=r[0], failed_groups=[g for j, g in enumerate(GROUPS) if r[1] & (1 << j)],
            recovered=bool(r[2]), stage=STAGES[r[3]], client=requests(4), memory=requests(8),
            stream=dict(entered=r[12], success=r[13], invalid_mask=r[14]),
            first_ms=dict(zip(TIMES, r[15:20])), flags=path[0],
            control=dict(entered=path[1], returned=path[2], phase=path[3], last_rc=path[4]))
    return report


def classify(ep):
    # Prefer positive evidence. A missing observation is not a negative test.
    if ep['stage'] != 'started':
        return ep['stage']
    if ep['running']:
        return 'engine-requested'
    if ep['stream']['success']:
        return 'stream-returned'
    if ep['stream']['invalid_mask']:
        return 'bad-stream-request'
    if ep['memory']['success']:
        return 'memory-request-succeeded'
    if ep['memory']['first_error']:
        return 'memory-error'
    if ep['memory']['entered']:
        return 'memory-request-seen'
    if ep['client']['success']:
        return 'client-opened'
    if ep['client']['first_error']:
        return 'client-error'
    if ep['client']['entered']:
        return 'client-request-seen'
    return 'no-client-seen'


async def inspect(duration):
    from pymobiledevice3.services.diagnostics import DiagnosticsService
    from sheng.sheng_perf import connect
    client = await asyncio.wait_for(connect(), 8)
    try:
        async with DiagnosticsService(client) as diag:
            start = time.monotonic()
            last = None
            while True:
                node = await asyncio.wait_for(diag.ioregistry(name='product'), 6)
                require(isinstance(node, dict))
                current = decode(node.get('ShengAudioInit'))
                if 'ShengAudioPolicy' in node:
                    current['policy'] = decode_policy(node['ShengAudioPolicy'])
                if 'ShengAudioInput' in node:
                    current['input'] = decode_input(node['ShengAudioInput'])
                if current != last:
                    states = {k: classify(v) for k, v in current['endpoints'].items()}
                    print(json.dumps(dict(current, stages=states)), flush=True)
                    last = current
                if time.monotonic() - start >= duration:
                    break
                await asyncio.sleep(1)
    finally:
        await asyncio.wait_for(client.close(), 3)


def test():
    def check(x):
        if not x:
            raise AssertionError('audio decoding mismatch')
    row = [0x31494153, 5130, 0, 1, 3, 2] + [0]*50
    row[6:10] = [2, 32, 1, 5]
    row[26:30] = [1, 0, 0, 5]
    row[36] = 9
    row[45] = 5012
    row[46:51] = [257, 1, 1, 8, 0]
    row[51:56] = [1, 0, 0, 0, 0]
    x = decode(WIRE.pack(*row))['endpoints']
    check(x['speaker']['flags'] == 257 and x['speaker']['failed_groups'] == ['format'])
    check(x['mic']['first_ms']['stream'] == 5012 and x['mic']['memory']['success'] == 9)
    check(classify(x['mic']) == 'engine-requested' and classify(x['speaker']) == 'no-client-seen')
    for col, result in ((10, 'client-request-seen'), (13, 'client-error'), (12, 'client-opened'),
                        (14, 'memory-request-seen'), (17, 'memory-error'), (16, 'memory-request-succeeded'),
                        (20, 'bad-stream-request'), (19, 'stream-returned')):
        row[col] = 1
        check(classify(decode(WIRE.pack(*row))['endpoints']['speaker']) == result)
    for invalid in [None, 0, b'', bytes(224), bytes(225), WIRE.pack(*row)[:-1]]:
        try:
            decode(invalid)
        except ValueError:
            continue
        raise AssertionError('accepted invalid snapshot')
    for mode, states in ((1, (0, 1, 2, 5)), (2, (0, 3, 4, 5))):
        for state in states:
            rc = 17 if state in (0, 5) else 0
            result = decode_policy(POLICY.pack(mode, rc, state))
            check(result['state'] == RESULTS[state] and result['error'] == rc)
            check(result['mode'] == ('set-if-new' if mode == 1 else 'remove-matching'))
    for invalid in (None, b'', bytes(11), bytes(12), bytes(13), POLICY.pack(2, 0, 1),
                    POLICY.pack(1, 0, 3), POLICY.pack(1, 0, 5), POLICY.pack(2, 17, 4),
                    POLICY.pack(1, 4096, 0), POLICY.pack(3, 0, 1)):
        try:
            decode_policy(invalid)
        except ValueError:
            continue
        raise AssertionError('accepted invalid policy')
    for frames in (0, 1, 480, 0xffffffff):
        check(decode_input(MIC.pack(1, 1, 4, frames)) == dict(physical=1, channels=4, frames=frames))
    for raw in (None, b'', bytes(15), bytes(17), MIC.pack(1, 1, 1, 0),
                MIC.pack(2, 1, 4, 0), MIC.pack(1, 4, 4, 0)):
        try:
            decode_input(raw)
        except ValueError:
            continue
        raise AssertionError('accepted invalid input metadata')
    print('PASS sheng audio wire v1, endpoints, stage evidence, policy, input counters, malformed records')


if __name__ == '__main__':
    logging.disable(logging.CRITICAL)
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--self-test', action='store_true')
    action.add_argument('--paired', type=int, metavar='SECONDS')
    args = parser.parse_args()
    if args.self_test:
        test()
    elif 0 <= args.paired <= 300:
        try:
            asyncio.run(inspect(args.paired))
        except Exception as exc:
            sys.exit('Audio status unavailable (' + type(exc).__name__ + ')')
    else:
        parser.error('paired interval must be between 0 and 300 seconds')
