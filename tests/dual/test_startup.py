#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replays of the v5 sheng startup, role-switch and display counters."""
import json
from pathlib import Path
import runpy
import unittest

lib = runpy.run_path(str(Path(__file__).resolve().parents[2] / 'scripts/summarize-sheng-startup.py'))
summarize, decode = lib['summarize'], lib['events']
block, slots, first, span = (lib[k] for k in ('BLOCK', 'COUNT', 'FIRST', 'SPAN'))
TAG = 'dual-r3'


def usb(st=12, identifier='33310201'):
    return (f'[usb] st={st} id={identifier} hw=1/2/3 gdsc=1/1 smmu=4 rpt=1 rails=f '
            'vbus=0 irq=24 on=2 off=0').encode()


def core(load=0):
    return f'[usb core] reset=1 dsts=0 dcfg=0 gctl=0 phy=1 start=1 power=1 load={load:x}'.encode()


class Startup(unittest.TestCase):
    def setUp(self):
        self.raw = bytearray(32 << 20)

    def header(self, tag=TAG, count=1, lba=257737472):
        lib['CODEC']['HEADER'].pack_into(self.raw, 0, b'SHLOG001', 5, 168, 42, lba,
                                        8192, 1, 32, 4, first, span, slots, count,
                                        10, 11, 0, 0, 0, 2, tag.encode())

    def stage(self, off, seq, stage, tag=TAG, pid=0):
        start = (lib['TAIL'] + off) * block
        body = (f'SHSTG001\ntag={tag}\nsequence={seq}\npid={pid}\nstage={stage}\n'
                'thread=123\ncaller=private-id\n').encode()
        self.raw[start:start+len(body)] = body

    def slot(self, n, tag=TAG, seq=None, payload=None):
        begin = (first + (n % slots) * span) * block
        seq = n if seq is None else seq
        lines = [f'#slot {seq} t={n+2}s tag={tag}'.encode(), usb(), core(),
                 b'[usb host] role=10101 n=4 xhci=0 cmd=0 sts=0 port=0/0 hcs=0 dev=0 last=0',
                 b'[swap stats] validated 66 kicks 42 flips 42 latches 41 retires 40 slow 1',
                 b'private-id', b'\x00' + usb(-1)]
        body = b'\n'.join(lines) if payload is None else payload
        self.raw[begin:begin+len(body)] = body

    def test_checkpoint_before_any_header(self):
        self.stage(0, 1, 'root-plan-ready')
        r = summarize(self.raw, TAG)
        self.assertEqual(r['header'], 'absent-or-unrecognized')
        self.assertEqual(r['checkpoints'][0]['stage'], 'root-plan-ready')
        self.assertEqual(r['matched_slots'], 0)

    def test_new_tail_old_header_not_a_new_userspace_boot(self):
        self.header('dual-as1')
        self.stage(1, 3, 'data-start')
        self.stage(2, 2, 'root-plan-ready')
        self.stage(4, 4, 'private-id', pid=1)
        self.stage(0, 8, 'log-start', tag='dual-as1')
        self.slot(0)
        r = summarize(self.raw, TAG)
        self.assertEqual(r['header'], 'different-tag')
        self.assertEqual([s['stage'] for s in r['checkpoints']], ['root-plan-ready', 'data-start', 'other'])
        self.assertFalse(r['history'])
        self.assertNotIn('private-id', json.dumps(r))

    def test_slot_rollover_and_stale_bytes(self):
        self.header(count=slots+2)
        self.slot(slots-1)
        self.slot(slots)
        self.slot(slots+1)
        r = summarize(self.raw, TAG)
        self.assertEqual(r['matched_slots'], 3)
        self.assertEqual(r['rejected_slots'], slots - 3)
        self.assertEqual([x['slot'] for x in r['history']], [slots-1, slots, slots+1])
        self.assertEqual(r['phases'], {'published': 3})
        self.assertEqual(r['history'][-1]['core'], 'device')
        self.assertEqual(r['history'][-1]['display']['retires'], 40)
        self.assertNotIn('private-id', json.dumps(r))

    def test_no_cross_tag_or_uncommitted_slot(self):
        self.header(count=3)
        self.slot(0, tag='dual-as1')
        self.slot(1, seq=1+slots)
        self.slot(2, payload=b'#slot 2 t=1s tag=dual-r3-other\n' + usb())
        self.slot(3)
        r = summarize(self.raw, TAG)
        self.assertEqual(r['matched_slots'], 0)
        self.assertEqual(r['rejected_slots'], 3)

    def test_short_window_bad_geometry_duplicate_fields(self):
        with self.assertRaises(ValueError):
            summarize(self.raw[:-1], TAG)
        with self.assertRaises(ValueError):
            summarize(self.raw, '')
        self.header(lba=0)
        self.slot(0)
        self.stage(0, 1, 'root-plan-ready\ntag=dual-as1')
        r = summarize(self.raw, TAG)
        self.assertEqual(r['header'], 'incompatible-layout')
        self.assertFalse(r['history'])
        self.assertFalse(r['checkpoints'])

    def test_controller_and_loader_errors_are_distinct(self):
        self.assertEqual(decode([usb(-9, '0')])['phase'], 'controller-id')
        self.assertEqual(decode([usb(-9), core(0xe00002d8)])['phase'], 'xdci-load')
        self.assertEqual(decode([usb(-9)])['phase'], 'id-or-xdci-load')
        self.assertEqual(decode([usb(-16)])['phase'], 'controller-start')
        self.assertEqual(decode([usb(-5)])['phase'], 'smmu')
        self.assertNotIn('phase', decode([core()]))
        self.assertNotIn('core', decode([b'[usb host] role=0 n=0 xhci=0']))
        self.assertEqual(decode([b'[usb host] role=20102 n=1 xhci=0'])['wanted'], 'device')
        self.assertEqual(decode([b'[usb host] role=20102 n=1 xhci=0'])['core'], 'host')


if __name__ == '__main__':
    unittest.main()
