#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replays of the v5 sheng startup, role-switch and display counters."""
import json
from pathlib import Path
import re
import runpy
import unittest

lib = runpy.run_path(str(Path(__file__).resolve().parents[2] / 'scripts/diagnostics/summarize-sheng-startup.py'))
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

    def test_cable_hints_are_separate_from_device_mode(self):
        row = b'[usb ucsi] state=1100009 status=20280000 cci=0 changes=10002'
        phy = b'[usb ss] retimer=75169 pcs=40 reverse=1 vbus=10000 ltssm=0/0 pipe=0 cycle=0'
        r = decode([row, phy])
        self.assertEqual(r['ucsi'], dict(state=9, connected_bit=True, usb_bit=True, partner_bits=1,
                                         changes=2, errors=1))
        self.assertEqual(r['phy'], dict(retimer_step=7, reverse_bit=1, pcs_status_bit6=1))
        self.assertFalse({'core', 'phase', 'wanted'}.intersection(r))
        self.assertNotIn('5169', json.dumps(r))
        empty = decode([b'[usb ucsi] state=0 status=0 cci=0 changes=0',
                        phy.replace(b'75169', b'0')])
        self.assertNotIn('connected_bit', empty['ucsi'])
        self.assertEqual(empty['phy'], {'retimer_step': 0})

    def test_storage_and_addon_stages(self):
        data = b'D st=5 hdr=1 gpt=0/0 lba=deadbeef pres=2 ld=3 wr=4 cm=5 er=6 pages=7'
        addon = (b'A files=68 wr=12 same=55 fail=1 err=2 mount=5/0 mount2=5/0 '
                 b'mount3=3/-22 mount4=2/0 mount5=0/0')
        self.header()
        self.slot(0, payload=b'#slot 0 t=2s tag=dual-r3\n[data]\n' + data + b'\n' + addon)
        s = summarize(self.raw, TAG)['history'][0]
        self.assertEqual(s['data'], dict(state=5, loaded=3, writes=4, errors=6))
        self.assertEqual(s['addon']['wallpaper'], dict(stage=3, status=-22))
        self.assertEqual(s['addon']['plugin']['stage'], 5)
        self.assertEqual(s['addon']['failed'], 1)
        self.assertNotIn('deadbeef', json.dumps(s))
        self.assertEqual(decode([addon[:-1], data+b' extra']), {})

    def test_visible_layers_are_separate_from_installation(self):
        self.header(count=4)
        for n, fields in enumerate((
                b'files=-1 wr=-1 same=-1 fail=-1 err=0 mount=0/0 mount2=0/0',
                b'files=68 wr=1 same=67 fail=1 err=16 mount=5/0 mount2=4/2',
                b'files=68 wr=0 same=67 fail=0 err=0 mount=5/0 mount2=5/2',
                b'files=68 wr=0 same=68 fail=0 err=0 mount=5/0 mount2=5/0')):
            prefix = f'#slot {n} t={2*n}s tag={TAG}\n'.encode()
            data = b'D st=5 hdr=1 gpt=0/0 lba=2 pres=2 ld=3 wr=4 cm=5 er=6 pages=7\n'
            tail = b' mount3=0/0 mount4=0/0 mount5=0/0'
            self.slot(n, payload=prefix + data + b'A ' + fields + tail)
        firsts = summarize(self.raw, TAG)['first_observed']
        self.assertEqual({k: v['slot'] for k, v in firsts.items()}, dict(
            data_error=0, addon_failed=1, plugin_visible=1, addon_files_complete=3, job_visible=3))
        self.assertEqual(firsts['job_visible']['writer_seconds'], 6)

    def test_only_known_gpu_clients_and_counts(self):
        samples = [b'[gpu clients] private-id 3/1/2 s0 12M rdeadbeef SpringBoard 1/0/0 s1 20M r0'
                   b' PreBoard 0/2/0 s- 0M rdeadbeef',
                   b'[metal askers] backboardd:3 private-id:7 SpringBoard:0',
                   b'[iokit busy] 10 s IOKit busy 3:private-id',
                   b'[iokit busy] 40 s IOKit busy 0:private-id']
        r = decode(samples)
        self.assertEqual(r['gpu_clients'], dict(SpringBoard=dict(opens=1, refused=0, closes=0),
                                                PreBoard=dict(opens=0, refused=2, closes=0)))
        self.assertEqual(r['metal_lookup'], dict(backboardd=dict(reads=3), SpringBoard=dict(reads=0)))
        self.assertEqual(r['iokit_last_change'], dict(probe_seconds=40, busy=0))
        for fragment in ('private-id', 'deadbeef', '20M'):
            self.assertNotIn(fragment, json.dumps(r))

    def test_invalid_or_truncated_client_rows(self):
        for row in (b'[gpu clients] backboardd 1/2/3 s8 0M r0',
                    b'[gpu clients] backboardd 1/2/3 s1 0M r0 SpringBoard 4/',
                    b'[gpu clients] SpringBoard 4294967296/0/0 s1 20M r0',
                    b'[gpu clients] PreBoard 1/0/0 s1 20M r0' + 8 * b' x 1/0/0 s- 0M r0',
                    b'[metal askers] backboardd:4 backboardd:5',
                    b'[metal askers] SpringBoard:1' + 12 * b' private-id:5',
                    b'[metal askers] PreBoard:4294967296', b'[metal askers] example:1',
                    b'[iokit busy] 3 s IOKit busy 1:private-id',
                    b'[iokit busy] 610 s IOKit busy 1:private-id',
                    b'[iokit busy] 10 s IOKit busy 4294967296:private-id'):
            with self.subTest(row=row):
                self.assertEqual(decode([row]), {})

    def test_usb_and_graphics_timelines_are_independent(self):
        self.header(count=7)
        phases = [usb().replace(b'irq=24', b'irq=0') + b'\n[usb host] role=10201 n=1 xhci=0',
                  b'[usb host] role=10101 n=5 xhci=0',
                  b'[metal askers] backboardd:3',
                  b'[gpu clients] backboardd 0/1/0 s- 1M r1',
                  b'[gpu clients] backboardd 1/1/0 s1 20M r0\n'
                  b'[swap stats] validated 1 kicks 1 flips 1 latches 1 retires 0 slow 0',
                  b'[swap stats] validated 4 kicks 3 flips 3 latches 2 retires 1 slow 0',
                  usb()]
        for n, body in enumerate(phases):
            self.slot(n, payload=f'#slot {n} t={2*n}s tag={TAG}\n'.encode() + body)
        firsts = summarize(self.raw, TAG)['first_observed']
        self.assertEqual({k: v['slot'] for k, v in firsts.items()}, dict(
            usb_published=0, usb_device_role=1, backboardd_lookup=2, backboardd_refusal=3,
            backboardd_open=4, display_validated=4, display_retired=5, usb_interrupt=6))
        self.assertEqual(summarize(self.raw, 'dual-r3d')['first_observed'], {})
        self.assertNotIn('display_prepare', firsts)

    def test_presentation_counts_do_not_imply_visible_content(self):
        row = (b'prepare calls=45 failures=2 retried=3 max_attempts=1 waited_ms=4 vsync hz=120 '
               b'sent=99 arms=150 idle=1 late=0 start=1 refresh=1 fmt 3/4/5 no 0:00000000')
        self.assertNotIn('paths', decode([row])['prepare'])
        s = decode([row + b' direct 31 gpu 3/4 cpu 5/0',
                    b'L st=3 req=6 lvl=133 a=121 b=123 xerr=0 irq=1 ea=ab eb=ac err=0 goal=140 fade=5'])
        self.assertEqual(s['prepare']['calls'], 45)
        self.assertEqual(s['prepare']['paths'], dict(direct=31, gpu8=3, gpu16=4, cpu8=5, cpu16=0))
        self.assertEqual((s['panel']['initial_a'], s['panel']['initial_b']), (121, 123))
        self.assertNotIn('display', s)
        self.assertNotIn('panel', decode([row]))

    def test_board_format_strings(self):
        # Replay the producer strings, so a format change cannot silently turn
        # a missing row into an apparent zero counter.
        root = Path(__file__).resolve().parents[2] / 'package'
        source = (root / 'BootLog.c').read_text() + (root / 'LegacyDisplayProbe.cpp').read_text()

        def render(prefix):
            fmt = re.search('"' + re.escape(prefix) + '([^"]*)"', source)
            self.assertIsNotNone(fmt, prefix)
            return re.sub(r'%(?:08)?(?:ll)?[uxd]', '1', prefix + fmt[1]).encode()

        rows = [render(x) for x in ('D st=', 'A files=', 'L st=', '[usb] st=', '[usb core] reset=',
                                    '[usb host] role=', '[usb ss] retimer=', '[usb ucsi] state=',
                                    '[swap stats] validated ')]
        rows.append(render('prepare calls=') + render(' fmt %u/'))
        result = decode(rows)
        for k in ('data', 'addon', 'panel', 'prepare', 'display', 'stage', 'start',
                  'role_cycles', 'ucsi', 'phy'):
            self.assertIn(k, result)
        self.assertIn('paths', result['prepare'])


if __name__ == '__main__':
    unittest.main()
