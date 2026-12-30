#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Summarize a saved sheng v5 log window. No transport, raw messages or screen data."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import runpy
import struct

CODEC = runpy.run_path(str((Path(__file__).resolve().parents[1] / 'read-sheng-log.py')))
BLOCK = 4096
BLOCKS = 8192
FIRST = 33
SPAN = 16
COUNT = (BLOCKS - FIRST) // SPAN
TAIL = FIRST + COUNT * SPAN
# Exact independent LUN0 layout used by this tablet. Never derive read offsets
# from the header. A new root checkpoint can precede the first new header.
FIRST_LBA = 257737472
STORAGE = set('''root-plan-ready storage-family root-policies apfs-family storage-classes
platform-provider ufs-start data-start log-start log-check storage-benchmark storage-return
bsd-apfs-load bsd-apfs-ready bsd-iogpu-load bsd-iogpu-ready bsd-mobile-graphics-load
bsd-mobile-graphics-ready'''.split())
BOOTSTRAP = set('''bsd_init kdebug_free_early_buf resume_cluster_powerdown serial_keyboard_init
thread_bind vm_free_delayed_pages vm_page_init_local_q vm_pageout vm_pages_array_finalize'''.split())
# QcomDwc3 7a21e1b4 and package/UsbProbe.cpp. Both use -9.
NEGATIVE = {-1: 'mmio', -2: 'rails', -3: 'power-domains', -4: 'clocks-and-resets',
            -5: 'smmu', -6: 'repeater', -8: 'controller-window', -10: 'metaclass-preload',
            -11: 'metaclass-postload', -12: 'platform-nub', -13: 'nub-attach',
            -14: 'controller-init', -15: 'controller-attach', -16: 'controller-start',
            -17: 'role-resources'}
ROLES = {0: 'none', 1: 'device', 2: 'host'}
MARK = re.compile(rb'#slot (\d{1,10}) t=(\d{1,10})s tag=([A-Za-z0-9._-]{1,31})(?: diag=1 export-at=\d{1,10}s)?')
USB = re.compile(rb'\[usb\] st=(-?\d{1,4}) id=([0-9a-f]{1,8}) .{1,240} irq=(\d{1,10}) on=(\d{1,10}) off=(\d{1,10})')
CORE = re.compile(rb'\[usb core\] .{1,200} start=(\d{1,10}) power=[0-9a-f]{1,8} load=([0-9a-f]{1,8})')
ROLE = re.compile(rb'\[usb host\] role=([0-9a-f]{1,8}) n=(\d{1,10}) .*')
SWAPS = re.compile(rb'\[swap stats\] validated (\d{1,10}) .{1,260} flips (\d{1,10}) latches (\d{1,10}) retires (\d{1,10}) .*')
UCSI = re.compile(rb'\[usb ucsi\] state=([0-9a-f]{1,8}) status=([0-9a-f]{1,8}) cci=[0-9a-f]{1,8} changes=([0-9a-f]{1,8})')
PHY = re.compile(rb'\[usb ss\] retimer=([0-9a-f]{1,8}) pcs=([0-9a-f]{1,8}) reverse=([01]) vbus=[0-9a-f]{1,8} '
                 rb'ltssm=[0-9a-f]{1,8}/[0-9a-f]{1,8} pipe=[0-9a-f]{1,8} cycle=\d{1,10}')
PREPARE = re.compile(rb'prepare calls=(\d{1,10}) failures=(\d{1,10}) retried=(\d{1,10}) max_attempts=\d{1,10} '
                     rb'waited_ms=(\d{1,20}) vsync hz=(\d{1,10}) sent=(\d{1,20}) arms=\d{1,20} .*')
PIXELS = re.compile(rb' direct (\d{1,10}) gpu (\d{1,10})/(\d{1,10}) cpu (\d{1,10})/(\d{1,10})$')
IOKIT = re.compile(rb'\[iokit busy\] (\d{1,3}) s IOKit busy (\d{1,10}):.{0,160}')
# The driver records at most eight openers and twelve MetalPluginName readers.
# Keep only counters for these system clients, never arbitrary process names.
UI = {b'backboardd': 'backboardd', b'PreBoard': 'PreBoard', b'SpringBoard': 'SpringBoard'}
CLIENT = re.compile(rb' ([A-Za-z0-9_+.-]{1,19}) (\d{1,10})/(\d{1,10})/(\d{1,10}) s[0-7-] \d{1,10}M r[0-9a-f]{1,8}')
ASKER = re.compile(rb' ([A-Za-z0-9_+.-]{1,19}):(\d{1,10})')
DATA = re.compile(rb'D st=(\d{1,10}) hdr=\d{1,10} gpt=[0-9a-f]{1,8}/[0-9a-f]{1,8} lba=[0-9a-f]{1,16} '
                  rb'pres=\d{1,20} ld=(\d{1,20}) wr=(\d{1,20}) cm=\d{1,20} er=(\d{1,20}) pages=\d{1,20}')
ADDON = re.compile(rb'A files=(-?\d{1,10}) wr=(-?\d{1,10}) same=(-?\d{1,10}) fail=(-?\d{1,10}) err=(-?\d{1,10})'
                   + b''.join(rb' mount' + n + rb'=(-?\d{1,10})/(-?\d{1,10})' for n in (b'', b'2', b'3', b'4', b'5')))
BACKLIGHT = re.compile(rb'L st=(-?\d{1,10}) req=(-?\d{1,10}) lvl=(-?\d{1,10}) a=(-?\d{1,10}) b=(-?\d{1,10}) '
                       rb'xerr=(-?\d{1,10}) irq=[0-9a-f]{1,8} ea=[0-9a-f]{1,8} eb=[0-9a-f]{1,8} '
                       rb'err=(-?\d{1,10}) goal=-?\d{1,10} fade=-?\d{1,10}')


def counters(keys, values):
    return dict(zip(keys.split(), map(int, values), strict=True))


def connector(fields):
    # QcomUcsi.h ucsi_apply_conn_status and QcomDwc3.cpp ucsiStats. The log
    # omits status_valid. A zero word may precede the first status response.
    state, status, changes = (int(s, 16) for s in fields)
    result = dict(state=state & 65535, changes=changes & 65535, errors=changes >> 16)
    if status:
        result.update(connected_bit=bool(status & (1 << 19)), usb_bit=bool(status & (1 << 21)),
                      partner_bits=status >> 29)
    return result


def checkpoints(window, target):
    results = []
    for i in range(TAIL, BLOCKS):
        row = bytes(window[i*BLOCK:(i+1)*BLOCK]).split(b'\0', 1)[0]
        if not row.startswith(b'SHSTG001\n'):
            continue
        fields = [part.partition(b'=') for part in row.splitlines()[1:]]
        item = {k: v for k, sep, v in fields if sep}
        if len(item) != len(fields) or item.get(b'tag') != target:
            continue
        seq = item.get(b'sequence', b'')
        pid = item.get(b'pid', b'')
        if not re.fullmatch(rb'[1-9]\d{0,18}', seq) or not re.fullmatch(rb'\d{1,10}', pid):
            continue
        name = item.get(b'stage', b'').decode('ascii', errors='replace')
        m = re.fullmatch(r'bootstrap: (\w+) (enter|returned)', name)
        if name not in STORAGE and not (m and m[1] in BOOTSTRAP):
            name = 'other'
        results.append(dict(sequence=int(seq), role='init' if pid == b'1' else 'kernel-or-other', stage=name))
    return sorted(results, key=lambda entry: entry['sequence'])


def stage_label(state, identifier, load):
    if state == -9:
        if identifier is None:
            return 'id-or-xdci-load'
        if identifier >> 16 not in (0x5533, 0x3331, 0x3332):
            return 'controller-id'
        return 'xdci-load' if load else 'id-or-xdci-load'
    if state == 12:
        return 'published'
    if state == 0:
        return 'no-progress-reported'
    return NEGATIVE.get(state, 'driver-in-progress' if 1 <= state <= 11 else 'unknown')


def graphics_clients(row, prefix, pattern, limit, keys):
    pos = len(prefix)
    result = {}
    for _ in range(limit):
        if pos == len(row):
            break
        entry = pattern.match(row, pos)
        if not entry:
            return {}
        pos = entry.end()
        name = UI.get(entry[1])
        if name:
            fields = counters(keys, entry.groups()[1:])
            if name in result or max(fields.values()) > 0xffffffff:
                return {}
            result[name] = fields
    return result if pos == len(row) else {}


def events(lines):
    values = {}
    identifier = None
    for row in lines:
        if len(row) > 768:
            continue
        if m := USB.fullmatch(row):
            identifier = int(m[2], 16)
            values.update(stage=int(m[1]), irq=int(m[3]), on=int(m[4]), off=int(m[5]))
        elif m := CORE.fullmatch(row):
            values.update(start=int(m[1]), load=int(m[2], 16))
        elif m := ROLE.fullmatch(row):
            role = int(m[1], 16)
            # A zero sample count is not evidence of an unplugged cable.
            values['role_cycles'] = int(m[2])
            if values['role_cycles']:
                for i, key in enumerate(('requested', 'wanted', 'core')):
                    values[key] = ROLES.get((role >> (8*i)) & 255, 'unknown')
        elif m := SWAPS.fullmatch(row):
            values['display'] = dict(zip(('validated', 'flips', 'latches', 'retires'), map(int, m.groups())))
        elif m := UCSI.fullmatch(row):
            values['ucsi'] = connector(m.groups())
        elif m := PHY.fullmatch(row):
            # The low half of retimer is a chip ID. Only report the step.
            step = int(m[1], 16) >> 16
            values['phy'] = dict(retimer_step=step)
            if step:
                values['phy']['reverse_bit'] = int(m[3])
            if step == 7:
                values['phy']['pcs_status_bit6'] = (int(m[2], 16) >> 6) & 1
        elif m := PREPARE.fullmatch(row):
            values['prepare'] = counters('calls failed retried waited_ms vsync_hz vsync_sent', m.groups())
            if paths := PIXELS.search(row):
                values['prepare']['paths'] = counters('direct gpu8 gpu16 cpu8 cpu16', paths.groups())
        elif m := DATA.fullmatch(row):
            values['data'] = counters('state loaded writes errors', m.groups())
        elif m := ADDON.fullmatch(row):
            fields = m.groups()
            addon = counters('files written same failed error', fields[:5])
            for i, name in enumerate(('plugin', 'job', 'wallpaper', 'audio', 'wallpaper_layer')):
                addon[name] = counters('stage status', fields[5+2*i:7+2*i])
            values['addon'] = addon
        elif m := BACKLIGHT.fullmatch(row):
            values['panel'] = counters('stage requests level initial_a initial_b transfer_errors error', m.groups())
        elif m := IOKIT.fullmatch(row):
            # This is the most recent change recorded by busyReport, not a live sample.
            if 10 <= int(m[1]) <= 600 and int(m[1]) % 10 == 0 and int(m[2]) <= 0xffffffff:
                values['iokit_last_change'] = counters('probe_seconds busy', m.groups())
        elif row.startswith(b'[gpu clients]'):
            clients = graphics_clients(row, b'[gpu clients]', CLIENT, 8, 'opens refused closes')
            if clients:
                values['gpu_clients'] = clients
        elif row.startswith(b'[metal askers]'):
            clients = graphics_clients(row, b'[metal askers]', ASKER, 12, 'reads')
            if clients:
                values['metal_lookup'] = clients
    if 'stage' in values:
        values['phase'] = stage_label(values['stage'], identifier, values.get('load'))
    return values


def first_observed(history):
    """Earliest retained positive samples, measured from the log writer's start."""
    found = {}
    for r in history:
        addon = r.get('addon', {})
        visible = dict(stage=5, status=0)
        signals = {
            'data_error': r.get('data', {}).get('errors', 0) > 0,
            'addon_failed': addon.get('failed', 0) > 0,
            'addon_files_complete': (addon.get('files', 0) > 0
                                     and addon['written'] >= 0 and addon['same'] >= 0
                                     and addon['failed'] == addon['error'] == 0
                                     and addon['written'] + addon['same'] == addon['files']),
            'plugin_visible': addon.get('plugin') == visible,
            'job_visible': addon.get('job') == visible,
            'usb_published': r.get('phase') == 'published',
            'usb_device_role': r.get('requested') == r.get('wanted') == r.get('core') == 'device',
            'usb_interrupt': r.get('irq'),
            'display_prepare': r.get('prepare', {}).get('calls'),
            'display_validated': r.get('display', {}).get('validated'),
            'display_retired': r.get('display', {}).get('retires'),
        }
        for name, item in r.get('metal_lookup', {}).items():
            signals[name + '_lookup'] = item['reads']
        for name, item in r.get('gpu_clients', {}).items():
            signals[name + '_open'] = item['opens']
            signals[name + '_refusal'] = item['refused']
        for key, observed in signals.items():
            if observed:
                found.setdefault(key, dict(slot=r['slot'], writer_seconds=r['seconds']))
    return found


def summarize(window, tag):
    if len(window) != BLOCKS * BLOCK or not re.fullmatch(r'dual-[a-z0-9-]{1,26}', tag):
        raise ValueError('expected a 32 MiB sheng v5 log and an explicit dual build tag')
    target = tag.encode()
    stages = checkpoints(window, target)
    result = dict(schema=1, target=tag, checkpoints=stages, header='absent-or-unrecognized',
                  matched_slots=0, rejected_slots=0, history=[], phases={}, first_observed={})
    if window[:8] != b'SHLOG001' or struct.unpack_from('<I', window, 8)[0] != 5:
        return result
    h = CODEC['header'](window[:BLOCK])
    geometry = (h['header_bytes'], h['first_lba'], h['window_blocks'], h['msg_first'], h['msg_blocks'],
                h['slot_first'], h['slot_blocks'], h['slot_count'])
    if geometry != (168, FIRST_LBA, BLOCKS, 1, 32, FIRST, SPAN, COUNT):
        result['header'] = 'incompatible-layout'
        return result
    if h['tag'].split(b'\0', 1)[0] != target:
        result['header'] = 'different-tag'
        return result
    result.update(header='matched-tag', writer={k: h[k] for k in ('state', 'uptime_s', 'rounds',
                                                                'slots_written', 'write_errors')})
    phases = Counter()
    n = h['slots_written']
    for seq in range(max(0, n - COUNT), n):
        off = (FIRST + seq % COUNT * SPAN) * BLOCK
        slot = window[off:off + SPAN * BLOCK].split(b'\0', 1)[0]
        lines = slot.splitlines()
        marker = MARK.fullmatch(lines[0]) if lines else None
        if not marker or int(marker[1]) != seq or marker[3] != target:
            result['rejected_slots'] += 1
            continue
        values = events(lines[1:])
        result['matched_slots'] += 1
        if 'phase' in values:
            phases[values['phase']] += 1
        if values:
            result['history'].append(dict(slot=seq, seconds=int(marker[2]), **values))
    result['phases'] = dict(phases)
    result['first_observed'] = first_observed(result['history'])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--window', type=Path, required=True)
    parser.add_argument('--tag', required=True)
    args = parser.parse_args()
    if not args.window.is_file() or args.window.stat().st_size != BLOCKS * BLOCK:
        parser.error('expected a saved regular file of exactly 32 MiB')
    with args.window.open('rb') as fp:
        data = fp.read(BLOCKS * BLOCK + 1)
    print(json.dumps(summarize(data, args.tag), indent=2))


if __name__ == '__main__':
    main()
