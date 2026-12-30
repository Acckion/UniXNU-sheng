# SPDX-License-Identifier: MIT
"""Host-only policy replay and configuration checks."""
import copy
import gzip
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

from test_perf import ROOT, line2, rlog, perf
from sheng import sheng_ui_policy as ui
from sheng.sheng_scene_phases import describe

verify = runpy.run_path(str(ROOT / 'scripts/verify-dual-candidate.py'))


def vector(n, mode=0):
    return [mode, 1] + [v*n for v in
                        (200, 100, 50, 99, 9, 9 if mode == 1 else 0, 7 if mode == 1 else 0, 8,
                         199, 2, 2 if mode == 2 else 0, 1 if mode == 2 else 0, 21, 90, 11, 1, 82)]


def line(n, *points, mode=0, **changes):
    props = {k: [0]*v for k, v in perf.R20.items()}
    props.update(governor=vector(n, mode))
    props.update(changes)
    return line2(n, *points, **props)


def sample(n, *points, **changes):
    return perf.parse(line(n, *points, **changes))


class Profiles(unittest.TestCase):
    def test_configuration_and_linked_marker(self):
        mode = ui.profile()
        blob = ui.MARKER + str(mode).encode() + b"\0"
        self.assertEqual(ui.kernel_tag(blob), ui.PROFILES[mode][1])
        self.assertEqual(ui.kernel_tag(blob), "dual-p23")
        self.assertEqual(ui.state_tag(blob), "dual-r24")
        self.assertEqual((ROOT/'board.toml').read_text().count("build-tag=" + ui.RELEASES["R25"].decode()), 1)
        for name in ("R25", "R25F", "R25U", "R25B", "R25G", "R25T"):
            self.assertEqual(ui.TAGS[ui.RELEASES[name]], ui.TAGS[ui.RELEASES["R24"]])
            self.assertNotEqual(ui.RELEASES[name], ui.RELEASES["R24"])
        self.assertEqual(ui.TAGS[ui.RELEASES["R24"]], ui.TAGS[ui.RELEASES["R23P"]])
        self.assertNotEqual(ui.RELEASES["R24"], ui.RELEASES["R23P"])
        for bad in (blob+blob, b"", blob[:-1], ui.MARKER + str((mode+1)%3).encode() + b"\0"):
            with self.assertRaises(ValueError):
                ui.kernel_tag(bad)
        with tempfile.TemporaryDirectory() as work:
            p = Path(work)/"package"
            p.mkdir()
            for text in ("", "constexpr Mode kMode = More;", "constexpr Mode kMode = Gold;\n"*2):
                (p/"ShengUiPolicy.h").write_text(text)
                with self.assertRaises(ValueError):
                    ui.profile(p.parent)

    def test_cpp_snapshot_and_guard_matrix(self):
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work)/'guards'
            subprocess.run([os.environ.get('CXX','clang++'),'-std=c++17','-Wall','-Wextra','-Werror','-O2',
                            '-I',ROOT/'package',ROOT/'tests/tablet-gpu/ui_policy.cpp','-o',exe], check=True)
            subprocess.run([exe], check=True, timeout=40)

    def test_only_expected_efi_changes(self):
        payload = verify['payload']
        old = dict(kernel_args='epoch=9 build-tag=dual-r23 log=1', kernel_sha256='r23',
                   payload_kernel_sha256='base', firmware_files={k:'old' for k in payload.FILES},
                   tablet_model='same')
        new = copy.deepcopy(old)
        new.update(kernel_args='epoch=10 build-tag=dual-p23 log=1', kernel_sha256='p',
                   payload_kernel_sha256='new')
        for k in (payload.CONFIG,payload.KERNEL,payload.KERNEL+'.adt',payload.KERNEL+'.crypto-hmac.json'):
            new['firmware_files'][k] = 'p'
        verify['compare_policy'](old,new,'dual-p23')
        for k in payload.FILES:
            bad = copy.deepcopy(new)
            bad['firmware_files'][k] = 'old' if new['firmware_files'][k] != 'old' else 'bad'
            with self.assertRaises(ValueError):
                verify['compare_policy'](old,bad,'dual-p23')
        for arg in ('build-tag=dual-d23', 'epoch=10', 'unexpected=1'):
            with self.assertRaises(ValueError):
                verify['compare_policy'](old,dict(new,kernel_args=new['kernel_args']+' '+arg),'dual-p23')


    def test_state_graphics_only(self):
        payload = verify['payload']
        compare = verify['compare_r22']
        old = dict(kernel_args='epoch=9 build-tag=dual-p23 log=1', kernel_sha256='p',
                   payload_kernel_sha256='packed', firmware_files={k:'old' for k in payload.FILES},
                   tablet_model='same')
        new = copy.deepcopy(old)
        new['kernel_args'] = 'epoch=10 build-tag=dual-r24 log=1'
        changed = {payload.CONFIG, payload.KERNEL+'.adt', payload.KERNEL+'.gpuaddon', payload.KERNEL+'.trustcache'}
        for k in changed:
            new['firmware_files'][k] = 'new'
        compare(old,new,state=True)
        for k in payload.FILES:
            bad = copy.deepcopy(new)
            bad['firmware_files'][k] = 'old' if k in changed else 'bad'
            with self.assertRaises(ValueError):
                compare(old,bad,state=True)
        for key in ('kernel_sha256','payload_kernel_sha256','tablet_model','kernel_args'):
            with self.assertRaises(ValueError):
                compare(old,dict(new, **{key:'other'}),state=True)
        with self.assertRaises(ValueError):
            compare(old,new,state=True,viewport=True)


class Counters(unittest.TestCase):
    def test_roundtrip(self):
        for mode in range(3):
            rows = [sample(i,mode=mode) for i in range(2,6)]
            self.assertEqual(perf.validate(rows[0]), rows[0])
            report = perf.summarize(rows)['governor']
            self.assertEqual(report['kernel_profile'], ui.PROFILES[mode][2])
            self.assertEqual(report['release'], ui.PROFILES[mode][2] if mode else None)
            if not mode:
                self.assertEqual(report['compatible_releases'],
                                 ['R23P', 'R23F', 'R24', 'R25', 'R25F', 'R25U', 'R25B', 'R25G', 'R25T'])
            self.assertEqual(report['slots'], [2,5])
            self.assertEqual(report['counts']['gold_raised'], 21 if mode == 1 else 0)
            self.assertEqual(report['counts']['memory_sent'], 3 if mode == 2 else 0)
            self.assertEqual(report['counts']['windows'], 600)
        empty = sample(3,governor=[0]*19)
        self.assertIsNone(ui.report([empty])['counts'])
        self.assertEqual(ui.report([sample(2),empty,sample(4)])['missing_samples'],1)

    def test_mixed_or_bad(self):
        for row in (sample(4,mode=1), perf.parse(line2(4)), sample(4, start_us=11_000_000),
                    sample(4,governor=vector(1))):
            with self.assertRaises(ValueError):
                perf.summarize([sample(3),row])
        for index, value in ((0,3),(1,0),(1,2),(2,0),(6,20),(7,1),(8,1),(9,0),
                             (10,0),(11,12),(12,1),(13,1),(14,300),(15,200),
                             (16,200),(17,-1),(18,99)):
            bad = vector(1)
            bad[index] = value
            with self.subTest(index=index), self.assertRaises(ValueError):
                sample(2,governor=bad)
        with self.assertRaises(ValueError):
            sample(2,governor=[0]*18)
        with self.assertRaises(ValueError):
            perf.parse(line2(2,governor=vector(2)))

    def test_complete_latch_run(self):
        rows = [sample(1),
                sample(2, (99800,1,2,1,1), (90000,1,3,0,2), (67200,2,0,0,2), (17000,2,3,0,2)),
                sample(3, (1992000,3,2,1,1), (1975000,1,5,2,3))]
        out = describe(rows,2,3)
        self.assertEqual(out['groups']['all']['intervals'],5)
        self.assertEqual(out['groups']['all']['gt_50_ms'],1)
        self.assertEqual(out['covering_governor']['slots'],[1,3])
        self.assertIsNone(describe(rows[1:],2,3)['covering_governor'])
        self.assertIsNone(describe([dict(rows[0],governor=[0]*19),*rows[1:]],2,3)['covering_governor'])
        for bad in (rows+rows[-1:], [rows[0],rows[1],dict(rows[2],lost=[1,0,0])],
                    [rows[0],rows[1],sample(3,mode=2)]):
            with self.assertRaises(ValueError):
                describe(bad,2,3)

    def test_tag_and_recovery(self):
        buf = bytearray(perf.WINDOW)
        def header(tag,n):
            rlog['HEADER'].pack_into(buf,0,b'SHLOG001',5,168,200,257737472,8192,1,32,30,33,16,
                                     509,n,2*n,n,0,0,0,2,tag)
        header(b'dual-p23',5)
        for n in range(5):
            text = f'#slot {n} t={2*n}s tag=dual-p23\n'.encode()+line(n,mode=n if n<2 else 0)+b'\0'
            offset = (33+n*16)*4096
            buf[offset:offset+len(text)] = text
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'window.gz'
            path.write_bytes(gzip.compress(buf,compresslevel=1))
            rows, info = perf.window_rows(path)
            self.assertEqual(info['unreadable'],1)
            self.assertEqual([r['seq'] for r in rows],[0,2,3,4])
            header(b'dual-r23',1)
            path.write_bytes(gzip.compress(buf,compresslevel=1))
            rows, info = perf.residual_rows(path,rows[1:],release='R23P')
            self.assertEqual(info['usb_verified'],3)
            for kw in ({},{'release':'R23S'},{'release':'R24'},{'r23':True},{'release':'R23P','r22c':True}):
                with self.assertRaises(ValueError):
                    perf.residual_rows(path,rows,**kw)
            for n in range(5):
                offset = (33+n*16)*4096
                buf[offset:offset+64] = buf[offset:offset+64].replace(b'dual-p23',b'dual-r24')
            path.write_bytes(gzip.compress(buf,compresslevel=1))
            trial, meta = perf.residual_rows(path,rows,release='R24')
            self.assertEqual(meta['usb_verified'],3)
            self.assertEqual(trial,rows)
            with self.assertRaises(ValueError):
                perf.residual_rows(path,rows,release='R23P')
