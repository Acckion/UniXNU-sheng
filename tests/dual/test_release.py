#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Host checks using invented data only. No mount, tablet or network needed."""
import copy
import hashlib
import json
from pathlib import Path
import plistlib
import re
import runpy
import struct
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch
import zlib

SCRIPTS = Path(__file__).resolve().parents[2] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import sheng_addon
from sheng import sheng_data_volume as volume

service = runpy.run_path(str(SCRIPTS / 'check-apple-services.py'))
pack = runpy.run_path(str(SCRIPTS / 'pack-sheng-dual.py'))
runtime = runpy.run_path(str(SCRIPTS / 'verify-sheng-runtime.py'))
sys.path.insert(0, str(SCRIPTS / 'sheng-prelink'))
import sheng_panic_hook as hook


class DataVolume(unittest.TestCase):
    def setUp(self):
        self.nx = bytearray(4096)
        self.nx[32:36] = b'NXSB'
        self.ap = bytearray(4096)
        self.ap[32:36] = b'APSB'
        self.ap[240:256] = bytes(range(16))
        self.ident = volume.volume_id(215 << 30, [(0, self.nx), (8192, self.ap)])
        self.cfg = 'CONFIG_XNU_OWNER_DATA_VOLUME_UUID="' + self.ident + '"\n'
        self.header = '#define XNU_OWNER_DATA_VOLUME_UUID "' + self.ident + '"\n'
        self.kernel = b'file\0' + self.ident.encode() + b'\0'

    def test_repeated_checkpoint(self):
        self.assertEqual(self.ident, volume.volume_id(215 << 30, [(0, self.nx + self.ap + self.ap)]))
        volume.check_binding(self.ident, self.cfg, self.header, self.kernel)

    def test_ambiguous_or_missing_volume(self):
        other = self.ap.copy()
        other[240] = 99
        empty = self.ap.copy()
        empty[240:256] = bytes(16)
        for extents in ([], [(0, self.nx)], [(0, self.nx + empty)], [(4096, self.nx + self.ap)],
                        [(0, self.nx + self.ap + other)], [(0, self.ap)], [(0, self.nx + self.ap[:-1])]):
            with self.assertRaises(ValueError):
                volume.volume_id(215 << 30, extents)
        with self.assertRaises(ValueError):
            volume.volume_id(214 << 30, [(0, self.nx + self.ap)])

    def test_stale_build_inputs(self):
        c, h, k = self.cfg, self.header, self.kernel
        for args in (('', h, k), (c+c, h, k), (c, '', k), (c, h+h, k), (c, h, b'old'),
                     (c, h, k[:-1]), (c, h, k+k), (c.lower(), h, k)):
            with self.assertRaises(ValueError) as err:
                volume.check_binding(self.ident, *args)
            self.assertNotIn(self.ident, str(err.exception))


def field(data):
    return data + bytes(-len(data) % 8)


def records(names, mode=0o644, size=10, suffix=b''):
    content = zlib.compress(b'x' * 10) + suffix
    body = b''
    for name in names:
        path = name.encode() + b'\0'
        body += struct.pack('<IIQQ', len(path), mode, size, len(content)) + field(path) + field(content)
    return struct.pack('<8sIIQ', b'NGPUADD2', len(names), 0, 24 + len(body)) + body


class Addon(unittest.TestCase):
    def test_rectangular(self):
        self.assertEqual(sheng_addon.read(records(['a/b'])), {'a/b': (0o644, b'x' * 10)})

    def test_name(self):
        for names in (['/a/b'], ['a/../b'], ['a//b'], ['a/./b'], [r'a\b/c'],
                      ['a/B', 'A/b'], ['a/b', 'a/b/c'], ['a/\0b'], ['a/b', 'a/b']):
            with self.subTest(names=names), self.assertRaises(ValueError):
                sheng_addon.read(records(names))

    def test_format(self):
        good = records(['lib/a'])
        for raw in (good + b'x', good[:-1], b'X' + good[1:], records(['lib/a'], 0o777),
                    records(['lib/a'], size=9), records(['lib/a'], size=11),
                    records(['lib/a'], suffix=zlib.compress(b'abc')),
                    records(['lib/a'], size=256 << 20), good[:12]+b'\1'+good[13:],
                    good[:55]+b'\1'+good[56:]):
            with self.subTest(sample=len(raw)), self.assertRaises(ValueError):
                sheng_addon.read(raw)


class Services(unittest.TestCase):
    def setUp(self):
        job = dict(Label='com.apple.apsd', MachServices={'com.apple.apsd': True},
                   Program='/usr/libexec/example', Disabled=False)
        self.base = {'LaunchDaemons': {'original': job}}
        self.image = copy.deepcopy(self.base)
        self.extra = ['/System/Library/LaunchDaemons/' + s + '.plist' for s in sorted(service['OWNER'])]
        for file, label in zip(self.extra, sorted(service['OWNER'])):
            self.image['LaunchDaemons'][file] = dict(Label=label)

    def test_only_owner_jobs(self):
        self.assertEqual(service['compare_cache'](self.base, self.image)[1], {})

    def test_modified_stock(self):
        for key, value in (('Program', '/wrong'), ('Disabled', 0), ('Disabled', True),
                           ('MachServices', {}), ('Label', 'com.apple.adid')):
            candidate = copy.deepcopy(self.image)
            candidate['LaunchDaemons']['original'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                service['compare_cache'](self.base, candidate)

    def test_shadow(self):
        candidate = self.image['LaunchDaemons'][self.extra[0]]
        candidate['MachServices'] = {'com.apple.apsd': True}
        with self.assertRaises(ValueError):
            service['compare_cache'](self.base, self.image)

    def test_duplicate_label(self):
        self.image['LaunchDaemons']['alias'] = self.image['LaunchDaemons']['original']
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            service['compare_cache'](self.base, self.image)

    def test_account_and_store_jobs(self):
        names = {name for group in service['GROUPS'].values() for name in group.split()}
        self.assertLessEqual(set(service['ENDPOINTS']), names)
        self.assertLessEqual(set('adid akd jetpackassetd appstored appstorecomponentsd '
                                 'itunesstored mobile.installd securityd bird cloudd apsd'.split()), names)
        self.assertIn('networkd_privileged', service['ENDPOINTS']['nehelper'])
        self.assertTrue({'bluetoothd', 'sharingd', 'sharing.airdropui', 'nearbyd', 'wifip2pd'} <= names)
        self.assertIn('sharing.airdrop.service', service['ENDPOINTS']['sharingd'])
        self.assertIn('sharing.airdropui.services', service['ENDPOINTS']['sharing.airdropui'])

    def test_incomplete_kernel(self):
        with self.assertRaisesRegex(ValueError, 'missing tablet policy'):
            service['check_kernel'](b'bad', [])

    def test_visibility_probe_paths(self):
        stock, owner, stale = (service[name].encode() + b'\0' for name in
                               ('STOCK_PROBE', 'OWNER_PROBE', 'LEGACY_PROBE'))
        self.assertEqual(owner, b'/System/Library/LaunchDaemons/org.unixnu.sheng-selfcheck.plist\0')
        service['check_mount_probe'](stock + owner)
        for image in (owner, stock + stale, stock + owner[:-1] + b'.bak\0', stock + owner + stale):
            with self.subTest(length=len(image)), self.assertRaisesRegex(ValueError, 'job visibility probe'):
                service['check_mount_probe'](image)

    def test_visibility_probe_is_specific_to_the_overlay(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            stock = root / service['STOCK_PROBE'].lstrip('/')
            owner = root / service['OWNER_PROBE'].lstrip('/')
            stock.parent.mkdir(parents=True)
            stock.write_bytes(plistlib.dumps(dict(Label='com.apple.backboardd')))
            service['check_probe_base'](root)
            owner.symlink_to('absent')
            with self.assertRaisesRegex(ValueError, 'already present'):
                service['check_probe_base'](root)
            owner.unlink()
            stock.write_bytes(plistlib.dumps(dict(Label='another.job')))
            with self.assertRaisesRegex(ValueError, 'unexpected base job'):
                service['check_probe_base'](root)


class Layout(unittest.TestCase):
    def setUp(self):
        module = runpy.run_path(str(SCRIPTS / 'sheng-prelink' / 'sheng_j820_layout.py'))
        self.locate = module['prefix_start']
        self.data = dict(va=0x4830000, fileoff=0x4830000, size=0x35c000, filesize=0x35c000)
        self.start = self.data['va']
        self.taken = [(self.start + 0x1e8000, self.start + 0x1ea000)]
        self.code = self.start - 0x90000

    def test_compact(self):
        self.assertEqual(self.locate(0, self.data, self.code, self.taken, 0x250000),
                         self.start - 0x68000)
        self.assertEqual(self.locate(0, self.data, self.code, self.taken, 0x1dc000), self.start)
        self.assertEqual(self.locate(0, self.data, self.code, [(self.start + 0x1e8050,
                         self.start + 0x1ea000)], 0x250000), self.start - 0x68000)

    def test_compact_boundaries(self):
        for size, base, kept, changes in (
                (0x27c000, 0, self.taken, {}), (1, 0, self.taken, {}), (0, 0, [], {}),
                (0x250000, 0x4000, self.taken, {}), (0x250000, 0, self.taken, {'filesize': 0}),
                (0x250000, 0, [(self.code, self.start)], {}),
                (0x250000, 0, [(self.start, self.start - 1)], {})):
            with self.subTest(size=size, kept=kept, changes=changes), self.assertRaises(ValueError):
                self.locate(base, dict(self.data, **changes), self.code, kept, size)


class ControlImage(unittest.TestCase):
    def setUp(self):
        module = runpy.run_path(str(SCRIPTS / 'verify-dual-candidate.py'))
        self.check, p = module['compare_r4'], module['payload']
        self.display = module['compare_r5']
        self.service = module['compare_r6']
        self.keys = module['compare_r7']
        self.before = dict(kernel_args='epoch=2 build-tag=dual-r4 log=1 awdl=0',
                           firmware_files={k: str(i) for i, k in enumerate(sorted(p.FILES))},
                           payload_kernel_sha256='old')
        self.after = dict(kernel_args='epoch=3 build-tag=dual-r5 log=1 awdl=0',
                          firmware_files=dict(self.before['firmware_files']), payload_kernel_sha256='new')
        self.fixed = [p.SEED] + [p.KERNEL + ext for ext in ('.gpuaddon', '.trustcache', '.vroot')]

    def test_control(self):
        self.check(self.before, self.after)
        with self.assertRaises(ValueError):
            self.check(self.before, dict(self.after, payload_kernel_sha256='old'))
        for f in self.fixed:
            other = copy.deepcopy(self.after)
            other['firmware_files'][f] += 'x'
            with self.subTest(file=f), self.assertRaises(ValueError):
                self.check(self.before, other)

    def test_service_control(self):
        before = dict(self.before, kernel_sha256='first',
                      kernel_args='epoch=4 build-tag=dual-r6 dpu-layers=2 log=1 storage-probe=1')
        after = dict(self.after, kernel_sha256='second',
                     kernel_args='epoch=5 build-tag=dual-r7 dpu-layers=2 log=1 log-audio=1')
        self.service(before, after)
        for arg in ('', 'log-audio=0', 'log-audio=1 storage-probe=1', 'log-audio=1 usb=2', 'log-audio=1 log=1'):
            with self.subTest(arg=arg), self.assertRaises(ValueError):
                self.service(before, dict(after, kernel_args=after['kernel_args'].replace('log-audio=1', arg)))
        for name in self.fixed:
            changed = copy.deepcopy(after)
            changed['firmware_files'][name] += 'changed'
            with self.subTest(entry=name), self.assertRaises(ValueError):
                self.service(before, changed)
        for name in ('kernel_sha256', 'payload_kernel_sha256'):
            with self.subTest(digest=name), self.assertRaises(ValueError):
                self.service(before, dict(after, **{name: before[name]}))

    def test_key_control(self):
        args = 'epoch=4 build-tag=dual-r7 dpu-layers=2 log=1 log-audio=1 buttons=1 sheng-tap-ms=175 audio=4'
        old = dict(self.before, kernel_args=args, kernel_sha256='first')
        updated = args.replace('dual-r7', 'dual-r8').replace('epoch=4', 'epoch=6')
        new = dict(self.after, kernel_args=updated, kernel_sha256='second')
        self.keys(old, new)
        for item in ('buttons=1', 'audio=4', 'log=1', 'log-audio=1', 'dpu-layers=2',
                     'sheng-tap-ms=175', 'epoch=6', 'build-tag=dual-r8'):
            for value in ('', item + ' ' + item, item + 'z'):
                with self.subTest(item=item, value=value), self.assertRaises(ValueError):
                    self.keys(old, dict(new, kernel_args=updated.replace(item, value)))
        for name in self.fixed:
            bad = copy.deepcopy(new)
            bad['firmware_files'][name] += '-bad'
            with self.assertRaises(ValueError):
                self.keys(old, bad)
        for field in ('kernel_sha256', 'payload_kernel_sha256'):
            with self.assertRaises(ValueError):
                self.keys(old, dict(new, **{field: old[field]}))

    def test_r8_wake_audio_usb(self):
        compare = runpy.run_path(str(SCRIPTS / 'verify-dual-candidate.py'))['compare_r8']
        args = ('build-tag=dual-r8 epoch=8 buttons=1 sheng-tap-ms=175 log=1 '
                'dpu-layers=2 audio=4 log-audio=1 usb=1 backlight=1 touch=4')
        old = dict(self.before, kernel_args=args, kernel_sha256='r8')
        new = dict(self.after, kernel_args=args.replace('dual-r8', 'dual-r9'), kernel_sha256='r9')
        compare(old, new)
        for opt in args.split():
            if opt.startswith('build-tag='):
                continue
            with self.subTest(opt=opt), self.assertRaises(ValueError):
                compare(old, dict(new, kernel_args=new['kernel_args'].replace(opt, '')))
        for name in self.fixed:
            bad = copy.deepcopy(new)
            bad['firmware_files'][name] += '-bad'
            with self.assertRaises(ValueError):
                compare(old, bad)

    def test_r10_control(self):
        compare = runpy.run_path(str(SCRIPTS / 'verify-dual-candidate.py'))['compare_r9i']
        args = ('build-tag=dual-r9 epoch=8 buttons=1 sheng-tap-ms=175 log=1 '
                'dpu-layers=2 audio=4 log-audio=1 usb=1 backlight=1 touch=4 '
                'log-power=1 log-display=1 lite=0 gpu-addon=1 fb-half=2 dpu-ubwc=2 dpu-vblank=1')
        old = dict(self.before, kernel_args=args, kernel_sha256='r9')
        new = dict(self.after, kernel_args=args.replace('dual-r9', 'dual-r10'), kernel_sha256='r10')
        for name in self.fixed[1:3]:
            new['firmware_files'][name] += 'probe'
        compare(old, new)
        for opt in args.split()[1:]:
            with self.subTest(opt=opt), self.assertRaises(ValueError):
                compare(old, dict(new, kernel_args=new['kernel_args'].replace(opt, '')))
        for name in self.fixed:
            bad = copy.deepcopy(new)
            bad['firmware_files'][name] = old['firmware_files'][name] if name in self.fixed[1:3] else 'drift'
            with self.subTest(name=name), self.assertRaises(ValueError):
                compare(old, bad)

    def test_r11_keeps_r10_runtime_and_services(self):
        compare = runpy.run_path(str(SCRIPTS / 'verify-dual-candidate.py'))['compare_r10']
        args = ('build-tag=dual-r10 epoch=8 buttons=1 sheng-tap-ms=175 log=1 '
                'dpu-layers=2 audio=4 log-audio=1 usb=1 backlight=1 touch=4 '
                'log-power=1 log-display=1 lite=0 gpu-addon=1 fb-half=2 dpu-ubwc=2 dpu-vblank=1 '
                'awdl=0 board-clock=8 diag=0 log-sys=1')
        old = dict(self.before, kernel_args=args, kernel_sha256='r10')
        new = dict(self.after, kernel_args=args.replace('dual-r10', 'dual-r11'), kernel_sha256='r11')
        compare(old, new)
        for opt in args.split():
            if opt.startswith('build-tag='):
                continue
            with self.subTest(opt=opt), self.assertRaises(ValueError):
                compare(old, dict(new, kernel_args=new['kernel_args'].replace(opt, '')))
        for extra in ('log-sys=0', 'disable-jobs=other', 'usb=1', 'data-reset=2', 'diag=1'):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                compare(old, dict(new, kernel_args=new['kernel_args'] + ' ' + extra))
        for name in self.fixed:
            bad = copy.deepcopy(new)
            bad['firmware_files'][name] += '-bad'
            with self.subTest(name=name), self.assertRaises(ValueError):
                compare(old, bad)

    def test_r13_preserves_services_and_boot_limits(self):
        compare = runpy.run_path(str(SCRIPTS / 'verify-dual-candidate.py'))['compare_r12']
        args = ('build-tag=dual-r12 epoch=8 buttons=1 sheng-tap-ms=175 log=1 '
                'dpu-layers=2 audio=4 log-audio=1 usb=1 backlight=1 touch=4 '
                'smp=1 armcpu-spi-ipi=1 armcpu-self-ipi=1 '
                'log-power=1 log-display=1 lite=0 gpu-addon=1 fb-half=2 dpu-ubwc=2 dpu-vblank=1 '
                'awdl=0 board-clock=8 diag=0 log-sys=1')
        original = 'armcpu-spi-ipi=1 armcpu-self-ipi=1'
        added = 'als=2 dp=1 platform-sleep=1'
        old = dict(self.before, kernel_args=args, kernel_sha256='r12')
        now = args.replace('dual-r12', 'dual-r13').replace(original, added)
        new = dict(self.after, kernel_args=now, kernel_sha256='r13')
        compare(old, new)
        for opt in added.split():
            with self.subTest(opt=opt), self.assertRaises(ValueError):
                compare(old, dict(new, kernel_args=now.replace(opt, '')))
        for extra in ('als=0', 'platform-sleep-psci=1', 'dp-uor=1', 'armcpu-spi-ipi=0',
                      'bt-pace=0', 'qsh-ro=1', 'autoreset=1', 'data-reset=2'):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                compare(old, dict(new, kernel_args=now + ' ' + extra))
        with self.assertRaises(ValueError):
            compare(old, dict(new, kernel_args=now + ' ' * 1000))
        for name in self.fixed:
            bad = copy.deepcopy(new)
            bad['firmware_files'][name] += '-bad'
            with self.subTest(name=name), self.assertRaises(ValueError):
                compare(old, bad)

    def test_r14_enables_awdl_and_preserves_board_controls(self):
        compare = runpy.run_path(str(SCRIPTS / 'verify-dual-candidate.py'))['compare_r13']
        args = ('build-tag=dual-r13 epoch=8 buttons=1 sheng-tap-ms=175 log=1 '
                'dpu-layers=2 audio=4 log-audio=1 usb=1 backlight=1 touch=4 '
                'smp=1 als=2 dp=1 platform-sleep=1 adsp=2 '
                'log-power=1 log-display=1 lite=0 gpu-addon=1 fb-half=2 dpu-ubwc=2 dpu-vblank=1 '
                'awdl=0 board-clock=8 diag=0 log-sys=1')
        old = dict(self.before, kernel_args=args, kernel_sha256='r13')
        now = args.replace('dual-r13', 'dual-r14').replace('awdl=0', 'awdl=1').replace('als=2', 'als=1')
        new = dict(self.after, kernel_args=now, kernel_sha256='r14')
        compare(old, new)
        for anchor in ('awdl=1', 'als=1', 'adsp=2', 'dp=1', 'platform-sleep=1', 'usb=1'):
            with self.subTest(anchor=anchor), self.assertRaises(ValueError):
                compare(old, dict(new, kernel_args=now.replace(anchor, anchor[:-1] + '0')))
        with self.assertRaises(ValueError):
            compare(old, dict(new, kernel_args=now.replace('als=1', 'als=2')))
        for extra in ('awdl=0', 'awdl=1', 'bt-awdl-coex=1', 'bt-pace=1', 'platform-sleep-psci=1',
                      'qsh-ro=1', 'dp-uor=1', 'data-reset=2', ' ' * 1000):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                compare(old, dict(new, kernel_args=now + ' ' + extra))
        for name in self.fixed:
            bad = copy.deepcopy(new)
            bad['firmware_files'][name] += '-bad'
            with self.subTest(name=name), self.assertRaises(ValueError):
                compare(old, bad)

    def test_r16_panel_driver_keeps_r15_runtime(self):
        api = runpy.run_path(str(SCRIPTS / 'verify-dual-candidate.py'))
        compare, mod = api['compare_r15'], api['payload']
        args = ('build-tag=dual-r15 epoch=8 log=1 buttons=1 sheng-tap-ms=175 '
                'dpu-layers=2 audio=4 log-audio=1 offline-legacy-unit-scale=2 usb=1 '
                'als=1 awdl=1 backlight=1 touch=4 diag=0 dpu-ubwc=2 board-clock=8')
        old = dict(self.before, kernel_args=args, kernel_sha256='r15', tablet_model='A3360')
        new = copy.deepcopy(old)
        new['kernel_args'] = args.replace('dual-r15', 'dual-r16').replace('epoch=8', 'epoch=9')
        new.update(kernel_sha256='r16', payload_kernel_sha256='r16-compact')
        changed = {mod.CONFIG, mod.KERNEL, mod.KERNEL + '.adt', mod.KERNEL + '.crypto-hmac.json'}
        for key in changed:
            new['firmware_files'][key] += '-changed'
        compare(old, new)
        for k in ('kernel_sha256', 'payload_kernel_sha256', 'tablet_model'):
            with self.subTest(key=k), self.assertRaises(ValueError):
                compare(old, dict(new, **{k: old[k] if k != 'tablet_model' else 'different'}))
        for key in mod.FILES:
            bad = copy.deepcopy(new)
            bad['firmware_files'][key] = old['firmware_files'][key] if key in changed else 'different'
            with self.subTest(key=key), self.assertRaises(ValueError):
                compare(old, bad)
        for extra in ('als=2', 'awdl=0', 'offline-legacy-unit-scale=3', 'diag=1', 'data-reset=1'):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                compare(old, dict(new, kernel_args=new['kernel_args'] + ' ' + extra))

    def test_r17_keeps_panel_and_limits_delta_to_input_tail(self):
        api = runpy.run_path(str(SCRIPTS / 'verify-dual-candidate.py'))
        compare, mod = api['compare_r16'], api['payload']
        args = ('build-tag=dual-r16 epoch=8 log=1 buttons=1 sheng-tap-ms=175 '
                'dpu-layers=2 audio=4 log-audio=1 offline-legacy-unit-scale=2 usb=1 '
                'gpu-dcvs=1 gpu-dcvs-active-min=5 gpu-metal=1 vsync=120 cpufreq=4 '
                'backlight=1 touch=4 dpu-ubwc=2')
        old = dict(self.before, kernel_args=args, kernel_sha256='r16', tablet_model=pack['TABLET_MODEL'])
        new = copy.deepcopy(old)
        new['kernel_args'] = args.replace('dual-r16', 'dual-r17').replace('epoch=8', 'epoch=9')
        new.update(kernel_sha256='r17', payload_kernel_sha256='r17-compact')
        for key in (mod.CONFIG, mod.KERNEL, mod.KERNEL + '.adt', mod.KERNEL + '.crypto-hmac.json'):
            new['firmware_files'][key] += '-changed'
        compare(old, new)
        for bad in ('gpu-dcvs-boost-ms=100', 'cpufreq=3', 'log=0', 'data-reset=1'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                compare(old, dict(new, kernel_args=new['kernel_args'] + ' ' + bad))
        with self.assertRaises(ValueError):
            compare(old, dict(new, tablet_model='different'))
        for key in self.fixed:
            bad = copy.deepcopy(new)
            bad['firmware_files'][key] += '-bad'
            with self.subTest(key=key), self.assertRaises(ValueError):
                compare(old, bad)

    def test_r19_keeps_10_gib_and_only_graphics_runtime_changes(self):
        api = runpy.run_path(str(SCRIPTS / 'verify-dual-candidate.py'))
        compare, mod = api['compare_r18a'], api['payload']
        args = ('build-tag=dual-r18 epoch=8 buttons=1 sheng-tap-ms=175 '
                'dpu-layers=2 audio=4 log-audio=1 offline-legacy-unit-scale=2 usb=1 '
                'gpu-dcvs=1 gpu-dcvs-active-min=5 gpu-metal=1 vsync=120 cpufreq=4 '
                'backlight=1 touch=4 dpu-ubwc=2 log=1 log-display=1 log-power=1 '
                'log-sys=1 diag=0 window-auto=0')
        old = dict(self.before, kernel_args=args, kernel_sha256='r18a', tablet_model=pack['TABLET_MODEL'])
        new = copy.deepcopy(old)
        new.update(kernel_args=args.replace('dual-r18', 'dual-r19').replace('epoch=8', 'epoch=9'),
                   kernel_sha256='r19', payload_kernel_sha256='r19-compact')
        changed = {mod.CONFIG, mod.KERNEL, mod.KERNEL + '.adt', mod.KERNEL + '.crypto-hmac.json',
                   mod.KERNEL + '.gpuaddon', mod.KERNEL + '.trustcache'}
        for key in changed:
            new['firmware_files'][key] += '-changed'
        compare(old, new)
        for key in mod.FILES:
            bad = copy.deepcopy(new)
            bad['firmware_files'][key] = old['firmware_files'][key] if key in changed else 'unexpected'
            with self.subTest(key=key), self.assertRaises(ValueError):
                compare(old, bad)
        for a, b in (('window-auto=0', 'window-auto=1'), ('gpu-metal=1', 'gpu-metal=0'),
                     ('diag=0', 'diag=0 data-reset=1'), ('dual-r19', 'dual-r18'),
                     ('log-power=1', 'log-power=1 log-power=1')):
            with self.subTest(arg=a), self.assertRaises(ValueError):
                compare(old, dict(new, kernel_args=new['kernel_args'].replace(a, b)))
        with self.assertRaises(ValueError):
            compare(old, dict(new, tablet_model='other'))

    def test_r19_metal_inventory_modes_and_assets(self):
        check = runpy.run_path(str(SCRIPTS / 'verify-dual-candidate.py'))['compare_metal']
        base = 'addons/NativeAdrenoMetal.bundle/'
        program, info, signature = (base + name for name in
                                    ('NativeAdrenoMetal', 'gpu-build.json', '_CodeSignature/CodeResources'))
        def metadata(value, shaders=384):
            return 0o644, json.dumps(dict(unsigned_executable_sha256=value, shaders=shaders)).encode()
        old = {str(i): (0o644, b'asset') for i in range(65)}
        old.update({program: (0o755, b'old'), info: metadata('a'*64), signature: (0o644, b'sig1')})
        new = old | {program: (0o755, b'new'), info: metadata('b'*64), signature: (0o644, b'sig2')}
        self.assertEqual(check(old, new)['unchanged_files'], 65)
        for changes in ({program: (0o644, b'new')}, {info: metadata('c'*64, 383)},
                        {signature: old[signature]}, {program: old[program]}, {info: metadata('z'*64)},
                        {'1': (0o644, b'unexpected')}, {'extra': (0o644, b'')}):
            with self.assertRaises(ValueError):
                check(old, new | changes)
        del new['1']
        with self.assertRaises(ValueError):
            check(old, new)

    def test_integrated_r25t_display_migration(self):
        from sheng.brightness import b1
        from sheng_release import compare

        base = 'addons/NativeAdrenoMetal.bundle/'
        manifest = base + 'gpu-build.json'
        def bundle(label):
            return {base + 'NativeAdrenoMetal': (0o755, label.encode()),
                    base + '_CodeSignature/CodeResources': (0o644, label.encode()),
                    manifest: (0o644, json.dumps(dict(unsigned_executable_sha256=label * 64)).encode()),
                    'wifi-bin/sheng-selfcheck': (0o755, label.encode())}

        common = {str(i): (0o644, b'asset') for i in range(62)}
        legacy = {name: (0o755, name.encode()) for name in compare.R25T_DISPLAY}
        digests = {name: hashlib.sha256(value).hexdigest() for name, (_, value) in legacy.items()}
        service, library = (b1.OVERLAY + '/' + name for name in (b1.SERVICE, b1.LIBRARY))
        endpoint = b'host display\0' + b1.INSTALL_NAME.encode() + b'\0'
        adapter = b'DisplayBrightnessFactorWithFade\0BKDisplayBrightnessController\0initBLControl:\0' + endpoint
        old = common | bundle('a') | legacy
        new = common | bundle('b') | {service: (0o755, endpoint), library: (0o755, adapter)}
        def check(left, right):
            return compare.compare_metal(left, right, integrated=True)

        with patch.object(b1, 'ENDPOINT_SHA256', hashlib.sha256(endpoint).hexdigest()):
            with self.assertRaises(ValueError):
                check(old, new)  # Invented bytes cannot pass the real control hashes.
            with patch.dict(compare.R25T_DISPLAY, digests):
                result = check(old, new)
                self.assertEqual(result['unchanged_files'], 62)
                self.assertEqual(set(result['runtime_changed']), set(new) - set(common))
                with self.assertRaises(ValueError):
                    compare.compare_metal(old, new)
                for name in legacy:
                    with self.assertRaises(ValueError):
                        check(old | {name: (0o755, b'wrong control')}, new)
                for change in ({service: (0o755, b'other')}, {library: (0o755, b'other')},
                               {library: (0o644, adapter)}, {'0': (0o644, b'unrelated')},
                               {'1': (0o755, b'asset')}, {'extra': (0o644, b'asset')}):
                    with self.assertRaises(ValueError):
                        check(old, new | change)
                with self.assertRaises(ValueError):
                    check(old, common | bundle('b') | legacy)

    def test_r22_metal_only_contract(self):
        api = runpy.run_path(str(SCRIPTS / 'verify-dual-candidate.py'))
        check, mod = api['compare_r22'], api['payload']
        old = dict(kernel_args='epoch=7 build-tag=dual-r20 log=1',
                   kernel_sha256='same', payload_kernel_sha256='equal', tablet_model='keep',
                   firmware_files={p: 'old' for p in mod.FILES})
        new = copy.deepcopy(old)
        new['kernel_args'] = 'epoch=9 build-tag=dual-r22 log=1'
        for key in (mod.CONFIG, mod.KERNEL + '.adt', mod.KERNEL + '.gpuaddon', mod.KERNEL + '.trustcache'):
            new['firmware_files'][key] = 'updated'
        check(old, new)
        cache = copy.deepcopy(new)
        cache['kernel_args'] = 'epoch=10 build-tag=dual-c22 log=1'
        for k in cache['firmware_files']:
            if cache['firmware_files'][k] == 'updated':
                cache['firmware_files'][k] = 'air'
        check(new, cache, cache=True)
        viewport = copy.deepcopy(cache)
        viewport['kernel_args'] = 'epoch=11 build-tag=dual-r23 log=1'
        for k in viewport['firmware_files']:
            if viewport['firmware_files'][k] == 'air':
                viewport['firmware_files'][k] = 'r23'
        check(cache, viewport, viewport=True)
        for invalid in (old, new, viewport, cache | {'kernel_sha256': 'changed'}):
            with self.assertRaises(ValueError):
                check(invalid, viewport, viewport=True)
        with self.assertRaises(ValueError):
            check(cache, viewport, cache=True, viewport=True)
        with self.assertRaises(ValueError):
            check(old, cache, cache=True)
        with self.assertRaises(ValueError):
            check(new, cache)
        with self.assertRaises(ValueError):
            check(new, cache | {'payload_kernel_sha256': 'different'}, cache=True)
        for key in mod.FILES:
            bad = copy.deepcopy(new)
            bad['firmware_files'][key] = ('old' if bad['firmware_files'][key] != 'old' else 'changed')
            with self.subTest(key=key), self.assertRaises(ValueError):
                check(old, bad)
        for key in ('kernel_sha256', 'payload_kernel_sha256', 'tablet_model'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                check(old, new | {key: 'wrong'})
        for args in ('epoch=4 build-tag=dual-r20 log=1', 'epoch=9 build-tag=dual-r22 log=1 log=0',
                     'epoch=x build-tag=dual-r22 log=1', 'epoch=9 build-tag=dual-r22 log=0',
                     'epoch=9 build-tag=dual-r22 log=1 data-reset=1'):
            with self.subTest(args=args), self.assertRaises(ValueError):
                check(old, new | dict(kernel_args=args))

    def test_r20_encoder_reader_contract(self):
        from sheng import sheng_ui_policy as ui
        check = runpy.run_path(str(SCRIPTS / 'verify-dual-candidate.py'))['verify_perf_schema']
        source = (SCRIPTS.parent / 'package/ShengPerf.inc').read_text()
        fmt = source.split('static const char fmt[]', 1)[1].split(';', 1)[0]
        prefix = ''.join(re.findall('"([^"]*)"', fmt)).encode()
        suffix = b'\0 lost=%u,%u,%u\n\0'
        marker = ui.MARKER + str(ui.profile()).encode() + b'\0'
        both = prefix + suffix + marker + ui.INTERACTION
        self.assertEqual(check(both, governor=True, interaction=True)['simulated_latches'], 360)
        for bad in (both.replace(ui.INTERACTION, b''), both.replace(b'eco=', b'old='),
                    both.replace(b'eco=%u,', b'eco='), both + ui.INTERACTION):
            with self.assertRaises(ValueError):
                check(bad, governor=True, interaction=True)
        prefix = re.sub(rb'eco=[^ ]+ ', b'', prefix)
        self.assertEqual(check(prefix + suffix + marker, governor=True)['simulated_latches'], 360)
        with self.assertRaises(ValueError):
            check(prefix + suffix + marker)
        kernel = re.sub(rb'governor=[^ ]+ ', b'', prefix) + suffix
        with self.assertRaises(ValueError):
            check(kernel + marker, governor=True)
        self.assertEqual(check(kernel)['simulated_latches'], 360)
        for bad in (kernel + kernel, kernel[:-2], kernel.replace(b'us=%llu', b'us=%u'),
                    kernel.replace(b'heat=%d', b'heat=%u'), kernel.replace(b'usb_link', b'wrong')):
            with self.assertRaises(ValueError):
                check(bad)

    def test_r17_packed_gpu_policy(self):
        check = runpy.run_path(str(SCRIPTS / 'verify-dual-candidate.py'))['check_gpu_tail']
        old = (b'owner-staged-apps=1 owner-dataprotect=1 uefi-watchdog=1 thermal=1 '
               b'gpu-dcvs-boost-ms=100 gpu-dcvs-hid-boost=1\0')
        new = old.replace(b'ms=100', b'ms=200')
        check(old, new)
        for bad in (old, new + new, new[:-1], new.replace(b'thermal=1', b'thermal=0'),
                    new.replace(b'ms=200', b'ms=2000'), new.replace(b'hid-boost=1', b'hid-boost=0')):
            with self.assertRaises(ValueError):
                check(old, bad)

    def test_r12_excludes_only_the_board_respawn(self):
        verify = runpy.run_path(str(SCRIPTS / 'verify-dual-candidate.py'))
        prefix = b'owner-staged-apps=1 owner-dataprotect=1 uefi-watchdog=1 disable-jobs='
        old = prefix + b'com.apple.cameracaptured,com.apple.CommCenter,com.apple.ReportMemoryException'
        new = old + b',com.apple.fairplayd.A2'
        check = verify['check_usb_exclusions']
        check(old + b' ', new + b' ')
        for invalid in (old, new + b',com.apple.adid', new + b'.other', new + b' ' + new):
            with self.assertRaises(ValueError):
                check(old + b' ', invalid + b' ')
        with self.assertRaises(ValueError):
            check(new + b' ', new + b' ')

    def test_only_selfcheck_changes(self):
        compare = runpy.run_path(str(SCRIPTS / 'verify-dual-candidate.py'))['compare_probe']
        probe = 'wifi-bin/sheng-selfcheck'
        original = {str(i): (0o644, b'asset') for i in range(67)}
        original[probe] = (0o755, b'original')
        new = dict(original)
        new[probe] = (0o755, b'usb-discovery-v1 ready=%s')
        self.assertEqual(compare(original, new), probe)
        for changes in ({probe: (0o644, new[probe][1])}, {probe: (0o755, b'not probe')},
                        {'1': (0o755, b'asset')}, {'2': (0o644, b'new')}, {'extra': (0o644, b'')}):
            with self.assertRaises(ValueError):
                compare(original, new | changes)
        with self.assertRaises(ValueError):
            compare(new, original)

    def test_usb_role_source_guard(self):
        adapt = runpy.run_path(str(SCRIPTS / 'sheng/sheng_usb_ready.py'))['adapt']
        mock = ('#include "OriginalUsbXdciABI.h"\nvoid roleThread(void *, wait_result_t) {\n'
                '        enterRole(role);\n'
                '            if (gRoleApplied != kRoleHost) IOLockSleep(gRoleLock, &gRoleWanted, THREAD_UNINT);')
        self.assertIn('retry.check(device, attached,', adapt(mock))
        for bad in (mock + mock, '', mock.replace('enterRole(role)', 'enterRole(other)'), adapt(mock)):
            with self.assertRaises(ValueError):
                adapt(bad)

    def test_two_layers_only(self):
        before = dict(self.after, kernel_sha256='R5')
        after = dict(before, kernel_args='epoch=4 build-tag=dual-r6 dpu-layers=2 log=1 awdl=0')
        self.display(before, after)
        for replacement in ('', 'dpu-layers=1', 'dpu-layers=2 dpu-layers=2', 'dpu-layers=2 usb=2'):
            with self.subTest(value=replacement), self.assertRaises(ValueError):
                self.display(before, dict(after, kernel_args=after['kernel_args'].replace('dpu-layers=2', replacement)))
        for field in ('kernel_sha256', 'payload_kernel_sha256'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.display(before, dict(after, **{field: 'unknown'}))

    def test_display_rejects_changed_efi(self):
        before = dict(self.after, kernel_sha256='R5')
        for path in self.fixed:
            after = copy.deepcopy(before)
            after['firmware_files'][path] += 'x'
            after['kernel_args'] = 'epoch=4 build-tag=dual-r6 dpu-layers=2 log=1 awdl=0'
            with self.subTest(file=path), self.assertRaises(ValueError):
                self.display(before, after)

    def test_boot_options(self):
        for args in ('epoch=3 build-tag=dual-r4 log=1 awdl=0',
                     'epoch=3 build-tag=dual-r5 log=1 awdl=1',
                     'epoch=3 epoch=4 build-tag=dual-r5 log=1 awdl=0',
                     'epoch=3 build-tag=dual-r5 build-tag=dual-r5 log=1 awdl=0',
                     'epoch=x build-tag=dual-r5 log=1 awdl=0'):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.check(self.before, dict(self.after, kernel_args=args))


class Watchdog(unittest.TestCase):
    class Sample:
        base = 0
        data = b''

        def __init__(self, shift=0):
            self.var, self.fn = shift + 0x2100, shift + 0x1234
            self.site = hook.SITES[hook.OWNER]
            self.names = {self.var: [hook.HOOK], self.fn: [hook.FUNCTION]}
            self.links = {self.site: (self.var,), self.var: (self.fn,)}
            self.entries = {'com.apple.kernel': (0, self), hook.OWNER: (0, self)}

        def symbols(self):
            return self.names

        def fixups(self):
            return self.links

        def section(self, va):
            if va == self.site:
                return dict(segment='__DATA_CONST', name='__got', va=va, size=8)
            if va == self.var:
                return dict(segment='__DATA', name='__data', va=va - 0x100, size=0x200)
            if va == self.fn:
                return dict(segment='__TEXT_EXEC', name='__text', va=va, size=4)

    def setUp(self):
        self.raw, self.out = self.Sample(), self.Sample(0x5000)
        self.binding = dict(name=hook.HOOK, how='reviewed', native=hex(self.raw.var))

    def check(self):
        return hook.check_image(self.out, lambda data, entry: entry,
                                {'data': {hook.ORIGINAL: self.binding}}, self.raw)

    def test_relocated_variable(self):
        self.assertEqual(self.check(), 1)
        self.binding['native'] = hex(self.out.var)
        with self.assertRaisesRegex(ValueError, 'offset'):
            self.check()

    def test_missing_direct_or_stale_reference(self):
        for target in (0, self.out.fn, self.raw.var, int(hook.ORIGINAL, 16)):
            self.out.links[self.out.site] = (target,)
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, 'watchdog must import'):
                self.check()
        del self.out.links[self.out.site]
        with self.assertRaises(ValueError):
            self.check()

    def test_wrong_callback_or_ambiguous_export(self):
        self.out.links[self.out.var] = (self.raw.fn,)
        with self.assertRaisesRegex(ValueError, 'initializer'):
            self.check()
        self.out.names[0x9000] = [hook.HOOK]
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            self.check()

    def test_other_client_excluded(self):
        self.out.entries[hook.TRACE] = (0, self.out)
        with self.assertRaisesRegex(ValueError, 'processor trace'):
            self.check()

    def test_diagnostic_stub_allowlist(self):
        limits = json.loads((SCRIPTS / 'sheng-prelink/24A446-limits.json').read_bytes())
        slide = 0x1f000000000
        stubs = {owner: {hex(int(k, 16) + slide): n for k, n in targets.items()}
                 for owner, targets in limits['stubbed'].items()}
        record = dict(inputs=dict(kernelcache_sha256=limits['kernelcache_sha256']), mapping_complete=True,
                      missing={}, statistics={}, closure=[hook.OWNER], allow_missing=True,
                      stub_symbol='_unixnu_fileset_unmapped', collection_slide=hex(slide), stubbed=stubs)
        hook.check_profile(record)
        owner = next(iter(stubs))
        other = {owner: {'0xa': 1}}
        for changes in (dict(missing={hook.OWNER: {'0xb': 1}}), dict(mapping_complete=False),
                        dict(closure=[hook.OWNER, hook.TRACE]), dict(stubbed=other),
                        dict(statistics={'closure_pointers_unmapped': 1}), dict(stub_symbol='_other')):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                hook.check_profile(dict(record, **changes))
        stubs[owner][next(iter(stubs[owner]))] += 1
        with self.assertRaises(ValueError):
            hook.check_profile(record)


class Images(unittest.TestCase):
    def test_boot_log_is_explicit_and_bounded(self):
        self.assertEqual(pack['log_options'](False), ['log=0'])
        args = pack['log_options'](True)
        self.assertEqual(set(args), {'log=1', 'diag=0', 'log-sys=1', 'log-display=1',
                                     'log-power=1', 'log-gpu=1', 'log-audio=1'})
        self.assertEqual(len({x.partition('=')[0] for x in args}), len(args))
        self.assertLessEqual(914 + len(' '.join(args)) - len('log=0'), 1000)
        with self.assertRaisesRegex(ValueError, 'requires --boot-log'):
            pack['log_options'](False, True)
        early = pack['log_options'](True, True)
        self.assertEqual(set(early), (set(args) - {'log-audio=1'}) | {'storage-probe=1'})
        self.assertEqual(len(early), len(set(early)))
        self.assertLessEqual(914 + len(' '.join(early)) - len('log=0'), 1000)

    def setUp(self):
        self.chosen = ('device-tree', 'chosen')
        self.before = {self.chosen: {n: b'test' for n in ('unique-chip-id', 'chip-id',
                                                          'root-matching', 'dram-base', 'dram-size')},
                       ('device-tree', 'defaults'): {'kern.maxvnodes': bytes(4)},
                       ('device-tree', 'product'): {}}
        self.before[self.chosen]['random-seed'] = bytes(256)
        self.after = copy.deepcopy(self.before)
        self.after[self.chosen]['random-seed'] = b'T' * 256
        self.after['device-tree', 'defaults']['kern.maxvnodes'] = struct.pack('<I', 32768)
        self.after['device-tree', 'product']['product-soc-name'] = b'Snapdragon 8 Gen 2\0'

        self.audio = ('device-tree', 'product', 'audio')
        self.after[self.audio] = {'name': b'audio\0', 'acoustic-id': struct.pack('<I', 2029)}

    def test_audio_selector(self):
        report = pack['compare'](self.before, self.after)
        self.assertEqual(report['acoustic_id'], 2029)
        self.assertIn('acoustic-id', report['changed_properties'])
        for value in (0, 8023, 2028, 2029 << 8):
            bad = copy.deepcopy(self.after)
            bad[self.audio]['acoustic-id'] = struct.pack('<I', value)
            with self.subTest(value=value), self.assertRaises(ValueError):
                pack['compare'](self.before, bad)
            with self.assertRaises(ValueError):
                pack['compare']({**self.before, self.audio: bad[self.audio]}, self.after)

    def test_audio_node_is_exact(self):
        for change in ('missing', 'extra-key', 'extra-child', 'wrong-parent', 'wrong-width'):
            bad = copy.deepcopy(self.after)
            if change == 'missing':
                del bad[self.audio]
            elif change == 'extra-key':
                bad[self.audio]['speaker-trim-gains'] = b'bad'
            elif change == 'extra-child':
                bad[(*self.audio, 'test')] = {}
            elif change == 'wrong-parent':
                bad['device-tree', 'audio'] = bad.pop(self.audio)
            else:
                bad[self.audio]['acoustic-id'] = struct.pack('<Q', 2029)
            with self.subTest(change=change), self.assertRaises(ValueError):
                pack['compare'](self.before, bad)

    def test_24a446_native_tablet_flags(self):
        f = pack['features']
        root = ('device-tree',)
        base = copy.deepcopy(self.after)
        base[root] = {'model': b'iPad17,3\0', 'compatible': b'J820AP\0xiaomi,sheng\0qcom,sm8550\0',
                      'model-number': b'A3360\0', 'regulatory-model-number': b'A3360\0'}
        base[f.PRODUCT].update({'model': b'J820AP\0', 'product-name': b'iPad Pro 13-inch (M5)\0',
                                'product-soc-name': b'Apple M5\0', 'artwork-display-gamut': b'sRGB\0',
                                'thin-bezel': struct.pack('<I', 1)})
        new = copy.deepcopy(base)
        new[self.chosen]['random-seed'] = bytes([0x69]) * 256
        new[f.PRODUCT].update(f.PROFILE)
        new[f.MAPS] = dict(f.MAP_PROPERTIES)
        report = pack['compare'](base, new, 'A3360', ipad_features=16)
        self.assertEqual(report['changed_properties'], sorted(f.CHANGES + ['random-seed']))
        self.assertEqual(len(f.CHANGES), 25)
        self.assertEqual(len(f.MARKERS), 6)
        for k in ('ui-floating-live-app', 'ui-pinned-app', 'ui-overlay-app', 'ui-pip'):
            self.assertEqual(new[f.PRODUCT][k], b'')
        for k in ('medusa-overlay-app-capability', 'display-mirroring', 'bluetooth-le', 'supports-apple-pencil'):
            self.assertEqual(new[f.PRODUCT][k], struct.pack('<I', 1))
        for key, value in f.PROFILE.items():
            for malformed in (None, value + b'\0', bytes(8)):
                bad = copy.deepcopy(new)
                if malformed is None:
                    del bad[f.PRODUCT][key]
                else:
                    bad[f.PRODUCT][key] = malformed
                with self.subTest(key=key, value=malformed), self.assertRaises(ValueError):
                    pack['compare'](base, bad, 'A3360', ipad_features=16)
        for path, key, value in [(f.MAPS, 'adaptive-ui', b'\0'), (f.MAPS, '3d-maps', b'\1'),
                                 (f.PRODUCT, 'artwork-display-gamut', b'P3\0'),
                                 (f.PRODUCT, 'supports-apple-pencil', bytes(4)),
                                 (f.PRODUCT, 'device-perf-memory-class', bytes(4)),
                                 (f.PRODUCT, 'oled-display', b'\1'),
                                 (self.audio, 'supports-always-listening', b'\1'),
                                 (root, 'serial-number', b'test')]:
            bad = copy.deepcopy(new)
            bad[path][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                pack['compare'](base, bad, 'A3360', ipad_features=16)
        with self.assertRaises(ValueError):
            pack['compare'](base, new, 'A3360')
        with self.assertRaises(ValueError):
            pack['compare'](base, new, ipad_features=16)
        del new[f.MAPS]
        with self.assertRaises(ValueError):
            pack['compare'](base, new, 'A3360', ipad_features=16)

    def test_r16_panel_geometry_and_types(self):
        f = pack['features']
        board = tomllib.loads((SCRIPTS.parent / 'board.toml').read_text())
        profile = board['os_overrides']['ipados-27.0.1-24A446']
        product = profile['adt']['product']
        self.assertEqual(product['string']['compatible-device-fallback'], 'iPad16,5')
        self.assertEqual(f.PROFILE['compatible-device-fallback'], b'iPad16,5\0')
        for key in ('ui-background-quality', 'ui-weather-quality'):
            self.assertEqual(product['u32'][key], 100)
            self.assertEqual(f.PROFILE[key], b'\x64\0\0\0')
        corner = bytes.fromhex(product['bytes']['display-corner-radius'])
        self.assertEqual(corner, f.PROFILE['display-corner-radius'])
        num, den = struct.unpack('<II', corner)
        self.assertEqual((num, den), (33, 1))
        self.assertEqual(num * product['u32']['artwork-scale-factor'], 66 * den)
        args = profile['payload'].get('kernel_args', board['payload']['kernel_args'])
        self.assertEqual([x for x in args if x.startswith('offline-legacy-unit-scale=')],
                         ['offline-legacy-unit-scale=2'])
        self.assertEqual(product['audio'], {'u32': {'acoustic-id': 2029}})
        for group in ('u32', 'bytes', 'string'):
            self.assertFalse({'memory-configurations', 'device-perf-memory-class',
                              'bluetooth-lea2', 'iap2-protocol-supported'} & product[group].keys())

    def test_r15_to_r16_exact_delta(self):
        f = pack['features']
        base = copy.deepcopy(self.after)
        base['device-tree',] = {'model': b'iPad17,3\0', 'compatible': b'J820AP\0xiaomi,sheng\0qcom,sm8550\0',
                                'model-number': b'A3360\0', 'regulatory-model-number': b'A3360\0'}
        base[f.PRODUCT].update({'model': b'J820AP\0', 'product-name': b'iPad Pro 13-inch (M5)\0',
                                'product-soc-name': b'Apple M5\0', 'artwork-display-gamut': b'sRGB\0',
                                'thin-bezel': struct.pack('<I', 1)})
        old = copy.deepcopy(base)
        old[self.chosen]['random-seed'] = b'X' * 256
        old[f.PRODUCT].update(f.R15_PROFILE)
        old[f.MAPS] = dict(f.MAP_PROPERTIES)
        self.assertEqual(len(f.R15_CHANGES), 21)
        report = pack['compare'](base, old, 'A3360', ipad_features=15)
        self.assertEqual(report['changed_properties'], sorted(f.R15_CHANGES + ['random-seed']))
        new = copy.deepcopy(old)
        new[self.chosen]['random-seed'] = b'Y' * 256
        new[f.PRODUCT].update(f.R16_PROPERTIES)
        report = pack['compare'](old, new, 'A3360', ipad_features=16)
        self.assertEqual(report['changed_properties'], sorted(['random-seed', 'display-corner-radius',
                         'ui-background-quality', 'ui-weather-quality', 'compatible-device-fallback']))
        for tree, revision in ((old, 16), (new, 15), (new, 17)):
            with self.subTest(revision=revision), self.assertRaises(ValueError):
                f.verify(tree, revision)
        for key, value in [('display-corner-radius', struct.pack('<II', 30, 1)),
                           ('display-corner-radius', struct.pack('<II', 66, 1)),
                           ('display-corner-radius', struct.pack('>II', 33, 1)),
                           ('display-corner-radius', struct.pack('<II', 33, 0)),
                           ('display-corner-radius', struct.pack('<f', 33.0)),
                           ('compatible-device-fallback', b'iPad16,5'),
                           ('compatible-device-fallback', b'iPad17,3\0'),
                           ('ui-background-quality', struct.pack('<I', 1)),
                           ('ui-weather-quality', struct.pack('<I', 99))]:
            bad = copy.deepcopy(new)
            bad[f.PRODUCT][key] = value
            with self.subTest(field=key, value=value), self.assertRaises(ValueError):
                pack['compare'](old, bad, 'A3360', ipad_features=16)

    def test_tablet_product_is_non_unique_and_board_specific(self):
        root, product = ('device-tree',), ('device-tree', 'product')
        old = copy.deepcopy(self.after)
        old[root] = {'model': b'iPad17,3\0', 'compatible': b'J820AP\0xiaomi,sheng\0qcom,sm8550\0'}
        old[product]['model'] = b'J120AP\0'
        sku = 'A3360'
        new = copy.deepcopy(old)
        new[self.chosen]['random-seed'] = bytes([0x69]) * 256
        new[root].update({'model-number': sku.encode() + b'\0',
                          'regulatory-model-number': sku.encode() + b'\0'})
        new[product].update({'product-name': b'iPad Pro 13-inch (M5)\0', 'product-soc-name': b'Apple M5\0',
                             'model': b'J820AP\0'})
        summary = pack['compare'](old, new, sku)
        self.assertEqual(summary['changed_properties'], sorted(pack['TABLET_DELTA'] + ['random-seed']))
        for path, name in ((root, 'region-info'), (root, 'serial-number'), (root, 'model-number'),
                           (root, 'regulatory-model-number'), (root, 'compatible'), (root, 'model'),
                           (product, 'model'), (product, 'product-soc-name'), (product, 'product-name'), (self.chosen, 'unique-chip-id')):
            bad = copy.deepcopy(new)
            bad[path][name] = b'wrong\0'
            with self.subTest(path=path, name=name), self.assertRaises(ValueError):
                pack['compare'](old, bad, sku)
        with self.assertRaises(ValueError):
            pack['compare'](old, new)
        with self.assertRaises(ValueError):
            pack['compare'](old, new, 'not-a-model')

    def test_pack_requires_public_m5_display_profile(self):
        raw = {'root': {'string': {'model': 'iPad17,3', 'compatible': 'J820AP', 'model-number': 'A3360',
                                    'regulatory-model-number': 'A3360'}},
               'product': {'string': {'model': 'J820AP', 'product-name': 'iPad Pro 13-inch (M5)',
                                      'product-soc-name': 'Apple M5'}}}
        pack['check_tablet_model'](raw)
        for node, values in raw.items():
            for key in values['string']:
                bad = copy.deepcopy(raw)
                bad[node]['string'][key] = 'different'
                with self.subTest(node=node, key=key), self.assertRaises(ValueError):
                    pack['check_tablet_model'](bad)

    def test_private_adt(self):
        self.assertEqual(pack['compare'](self.before, self.after)['nodes'], 4)
        for key in ('root-matching', 'unique-chip-id', 'dram-base', 'random-seed',
                    'unapproved-key', 'kern.maxvnodes', 'product-soc-name'):
            changed = copy.deepcopy(self.after)
            changed[self.chosen][key] = bytes(256)
            with self.subTest(key=key), self.assertRaises(ValueError):
                pack['compare'](self.before, changed)
        self.after.pop(('device-tree', 'product'))
        with self.assertRaises(ValueError):
            pack['compare'](self.before, self.after)

    def test_adt_header(self):
        for raw in (b'\0' * 8, b'\0' * 32, struct.pack('<II', 1, 0)):
            with self.assertRaises(ValueError):
                pack['read_adt'](raw)

    def test_shader_index(self):
        key = b'k' * 32
        body = b'sample'
        hdr = struct.pack('<4s6I', b'NMAC', 13, 6, 0x43050A01, len(body), 0, 4) + bytes(36) + key
        item = hdr + hashlib.sha256(hdr + body).digest() + body
        data = struct.pack('<8sII32sQQ', b'NMAIRPK1', 1, 0, key, 64, len(item)) + item
        check = runtime['check_shaders']
        self.assertEqual(check(data, 1), 1)
        for idx in (0, 8, 12, 16, 48, 56, 64, 68, 72, 76, 80, 120, 128, 160, len(data)-1):
            with self.subTest(byte=idx), self.assertRaises(ValueError):
                check(data[:idx] + bytes([data[idx] ^ 1]) + data[idx+1:], 1)
        with self.assertRaises(ValueError):
            check(data, 384)


if __name__ == '__main__':
    unittest.main()
