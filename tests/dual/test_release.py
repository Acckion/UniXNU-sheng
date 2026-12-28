#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Host checks using invented data only. No mount, tablet or network needed."""
import copy
import hashlib
from pathlib import Path
import runpy
import struct
import sys
import unittest
import zlib

SCRIPTS = Path(__file__).resolve().parents[2] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import sheng_addon
import sheng_data_volume as volume

service = runpy.run_path(str(SCRIPTS / 'check-apple-services.py'))
pack = runpy.run_path(str(SCRIPTS / 'pack-sheng-dual.py'))
runtime = runpy.run_path(str(SCRIPTS / 'verify-sheng-runtime.py'))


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

    def test_incomplete_kernel(self):
        with self.assertRaisesRegex(ValueError, 'missing tablet policy'):
            service['check_kernel'](b'bad', [])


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

    def test_private_adt(self):
        self.assertEqual(pack['compare'](self.before, self.after)['nodes'], 3)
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
