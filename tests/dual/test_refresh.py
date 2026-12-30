# SPDX-License-Identifier: GPL-3.0-only
"""Host-only negative controls for 24A446 geometry and refresh experiments."""
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
import runpy

SCRIPTS = Path(__file__).resolve().parents[2] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
from sheng import sheng_refresh as rate
from sheng import sheng_metal_stats as stats
from sheng import sheng_state_windows as windows
from test_state_windows import sample


class Pacing(unittest.TestCase):
    tokens = 'build-tag=dual-r25 vsync=120 vsync-fixed=0 dpu-vblank=1 dpu-scanout=2 dpu-layers=2'.split()

    def test_selection(self):
        for tag, mode, option in [(rate.ADAPTIVE, 0, {}), (rate.FIXED, 1, {'fixed': True}),
                                  (rate.OBSERVE, 0, {'ui': 'observe'}), (rate.RENDER, 0, {'ui': 'render'})]:
            keys = ['epoch=10', *self.tokens, 'window-auto=0', 'backlight=1']
            old = keys.copy()
            selected = rate.select(keys, **option)
            self.assertEqual(rate.profile(selected), tag)
            self.assertEqual(selected[0], old[0])
            self.assertEqual(selected[1], 'build-tag=' + tag)
            self.assertEqual(selected[3], f'vsync-fixed={mode}')
            self.assertEqual(selected[4:], old[4:])
            self.assertEqual(keys, old)
        with self.assertRaises(ValueError):
            rate.select(self.tokens, True, 'observe')
        with self.assertRaises(ValueError):
            rate.select(self.tokens, ui='both')

    def test_profile_validation(self):
        for i, k in enumerate(self.tokens):
            for row in (self.tokens + [k], self.tokens[:i] + self.tokens[i+1:],
                        [v if v != k else k.split('=')[0]+'=5' for v in self.tokens]):
                with self.assertRaises(ValueError):
                    rate.profile(row)
        with self.assertRaises(ValueError):
            rate.select(rate.select(self.tokens, True))

    def test_capability_exact_and_scoped(self):
        emitted = []
        def node(name, props=(), children=()):
            emitted.append((name, props, children))
            return name
        tree = SimpleNamespace(node=node)
        with rate.display_node(tree):
            tree.node('arm-io', [('old', b'1')], ['gop-display'])
        self.assertIs(tree.node, node)
        self.assertEqual(emitted[0], ('disp0', [('supports-apt', b'\x01\0\0\0')], ()))
        self.assertEqual(emitted[1], ('arm-io', [('old', b'1')], ('gop-display', 'disp0')))
        for n in (0, 2):
            with self.assertRaises(ValueError):
                with rate.display_node(tree):
                    for _ in range(n):
                        tree.node('arm-io')
            self.assertIs(tree.node, node)
        with self.assertRaises(RuntimeError):
            with rate.display_node(tree):
                raise RuntimeError
        self.assertIs(tree.node, node)
        rate.check_display({}, {rate.DISPLAY: dict(rate.PROPERTIES)})
        for extra in ({'supports-apt': b'\1'}, {'reg': b'0'}, {'compatible': b'gop-display'},
                      {'supports-apt': b'\0\0\0\1'}, {'name': b'disp0'}):
            with self.assertRaises(ValueError):
                rate.check_display({}, {rate.DISPLAY: {**rate.PROPERTIES, **extra}})
        with self.assertRaises(ValueError):
            rate.check_display({rate.DISPLAY: {}}, {rate.DISPLAY: rate.PROPERTIES})

    def test_private_receipt_difference(self):
        verify = runpy.run_path(str(SCRIPTS / 'verify-dual-candidate.py'))
        p = verify['payload']
        compare = verify['compare_r22']
        files = dict.fromkeys(p.FILES, 1)
        new_files = dict(files)
        for key in (p.CONFIG, p.KERNEL + '.adt', p.KERNEL + '.gpuaddon', p.KERNEL + '.trustcache'):
            new_files[key] = 2
        old_args = ['epoch=7', 'build-tag=dual-r24', 'vsync=120', 'vsync-fixed=1',
                    'dpu-vblank=1', 'dpu-scanout=2', 'dpu-layers=2', 'window-auto=0']
        old = dict(firmware_files=files, kernel_args=' '.join(old_args),
                   kernel_sha256=1, payload_kernel_sha256=1, tablet_model='unchanged')
        for row in [self.tokens, rate.select(self.tokens, True), rate.select(self.tokens, ui='observe'),
                    rate.select(self.tokens, ui='render')]:
            new = dict(old, firmware_files=new_files, kernel_args=' '.join(['epoch=11', *row, 'window-auto=0']))
            compare(old, new, pacing=True)
            for bad in (dict(new, kernel_args=new['kernel_args'].replace('window-auto=0', 'window-auto=1')),
                        dict(new, kernel_args=new['kernel_args'] + ' epoch=8'), dict(new, kernel_sha256=5),
                        dict(new, firmware_files={**new_files, p.KERNEL: 3})):
                with self.assertRaises(ValueError):
                    compare(old, bad, pacing=True)


def line(kind, values):
    name, layout = stats.SCHEMAS[kind]
    return name + ' ' + ' '.join(f'{key}={values[key]}' for key in layout.split())


def record(kind, **values):
    return stats.decode(line(kind, values))


def composed(n, i, active=1):
    data = dict(n=n, on=active, linear=3*i, fetch=2*i, raster=i, planned=i, bounded=2*i,
                reads=7*i, barriers=6*i, offered=i*active, kept=0, tiles=0, saved=i*active,
                clipped=3000*i, scissors=4*i*active, lost=0)
    return n, 'compose', data


class Measurement(unittest.TestCase):
    def test_join(self):
        records = sample(1024, 1) + [composed(1024, 1)] + sample(1280, 2) + [composed(1280, 2)]
        out = windows.report(records, 1024, 1280, compose=True)
        v = out['total']['composition']
        self.assertEqual(v['extra_viewport_bytes_avoided'], 120)
        self.assertEqual(v['scissor_bytes_avoided'], 432)
        self.assertTrue(v['active'])
        # The new fields stay optional for R24 archived traces.
        windows.report(records[:-1], 1024, 1280)
        with self.assertRaises(ValueError):
            windows.report(records[:-1], 1024, 1280, compose=True)
        with self.assertRaises(ValueError):
            windows.report(records, 1024, 1280, compose=True, baseline=True)

    def test_inconsistent(self):
        one = composed(1024, 1)
        for field, value in [('fetch', 0), ('bounded', 0), ('kept', 1), ('clipped', 0),
                             ('on', 0), ('on', 2), ('n', 512), ('barriers', 3), ('reads', 3)]:
            self.assertIsNone(record('compose', **dict(one[2], **{field:value})))
        for two, kind in [(composed(1280, 2), 'observed'), (composed(1280, 2, 0), 'reset-or-out-of-order')]:
            self.assertEqual(stats.summarize([one, two])['compose']['status'], kind)
        transition = [composed(768, 1, 0), composed(1024, 2)]
        self.assertEqual(stats.summarize(transition)['compose']['status'], 'activation-boundary')
        self.assertFalse(stats.summarize([composed(512, 1, 0), composed(768, 2, 0)])['compose']['active'])
        two = composed(1280, 2)
        two[2]['lost'] = 1
        self.assertEqual(stats.summarize([one, two])['compose']['status'], 'incomplete')

    def test_geometry(self):
        screen = dict(n=1, pw=3048, ph=2032, fw=1016, fh=1524, cw=1524, ch=1016,
                      sw=1524, sh=1016, ww=1524, wh=1016, ori=3, locked=0,
                      scale100=200, native100=200, maxfps=120, low=0, thermal=0)
        rows = []
        for d in (screen, dict(screen, n=2), dict(screen, n=3, fw=1524, fh=1016, ori=1, maxfps=60)):
            rows.append((len(rows), *record('screen', **d)))
        out = stats.summarize(rows)['screen']
        self.assertEqual(len(out['changes']), 2)
        self.assertTrue(out['changes'][0]['orientation_matches_screen'])
        self.assertFalse(out['changes'][-1]['orientation_matches_screen'])
        self.assertFalse(out['changes'][-1]['fixed_portrait'])
        self.assertEqual(stats.summarize(rows[::-1])['screen']['status'], 'reset-or-out-of-order')
        for k, v in [('ori', 5), ('cw', 0), ('ph', 4000), ('locked', 4), ('maxfps', 0),
                     ('n', 1 << 32), ('thermal', 4), ('low', 2)]:
            self.assertIsNone(record('screen', **dict(screen, **{k:v})))
        self.assertIsNone(stats.decode(line('screen', screen) + ' extra=0'))

    def test_capture_counts(self):
        base = dict(rt=4, rt3=3, frag=2, fr3=1, cs=4, cap=3, rd=2, fb=2, g1=0, g3=1, sh=0, other=1, match=1)
        for policy, label in enumerate(('default','option-unavailable','option-set','already-set','not-confirmed')):
            rows = [(i, *record('blur', n=i*256, policy=policy, **{k:value*i for k,value in base.items()}))
                    for i in (1,2)]
            out = stats.summarize(rows)['blur']
            self.assertEqual(out['policy'], label)
            self.assertTrue(out['matched_rotated_source'])
        for key, val in [('match', 2), ('rd', 1), ('fb', 3), ('cap', 5), ('g3', 0), ('rt3', 5)]:
            self.assertIsNone(record('blur', n=256, policy=0, **dict(base, **{key:val})))
        self.assertIsNone(record('blur', n=256, policy=5, **base))


if __name__ == '__main__':
    unittest.main()
