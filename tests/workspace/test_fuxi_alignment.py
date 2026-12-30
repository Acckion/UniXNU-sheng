#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the fuxi review gates on isolated input mutations."""
from pathlib import Path
import sys
import tempfile
import unittest

BOARD = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BOARD / 'scripts'))
from fuxi import alignment as audit


class Coverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.top = audit.load_index(BOARD / audit.TOP)
        cls.drivers = audit.load_index(BOARD / audit.DRIVERS, nested=True)

    def test_snapshots(self):
        audit.snapshot(self.top, audit.TOP_SNAPSHOT)
        audit.snapshot(self.drivers, audit.DRIVER_SNAPSHOT)
        self.assertEqual(len(self.top), 290)
        self.assertEqual(len(self.drivers), 1194)
        for area, count in (('drivers', 21), ('patches', 32), ('scripts', 49), ('package', 141)):
            self.assertEqual(sum(k.startswith(area + '/') for k in self.top), count)

    def test_review_notes(self):
        item = self.top['scripts/build-ath12k-wifi.py']
        for key, value in [('reason', ''), ('change_note', '-'), ('usage', 'maybe'),
                           ('source', '../other'), ('local_reference', '/other')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                audit.review([{**item, key: value}])
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            audit.review([item, item])
        for field in ('sheng_object', 'runtime_object'):
            entry = next(v for v in self.drivers.values()
                         if v['git_object'] != v[field] and v[field] != '-')
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'delta'):
                audit.review([dict(entry, change_note='-')], nested=True)

    def test_upstream_removal_and_drift(self):
        for index, digest in ((self.top, audit.TOP_SNAPSHOT), (self.drivers, audit.DRIVER_SNAPSHOT)):
            key = next(iter(index))
            for delta in [None, {'git_object': '0' * 40}, {'mode': '000000'}]:
                changed = dict(index)
                if delta:
                    changed[key] = {**changed[key], **delta}
                else:
                    del changed[key]
                with self.assertRaisesRegex(ValueError, 'inventory changed'):
                    audit.snapshot(changed, digest)

    def test_exact_names_allow_tablet_extensions(self):
        entry = {'drivers/File.cpp': ('100644', 'abcd')}
        audit.compare_files(entry, {**entry, 'drivers/Sheng.cpp': ('100644', 'ffff')}, 'test')
        for bad in ({}, {'drivers/file.cpp': ('100644', 'abcd')}, {'drivers/File.cpp': ('100755', 'abcd')}):
            with self.assertRaisesRegex(ValueError, 'mismatched'):
                audit.compare_files(entry, bad, 'test')

    def test_changed_script_requires_an_inline_note(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'example.py'
            path.write_text('print(0)\n')
            path.chmod(0o644)
            data = dict(source=path.name, local_reference=path.name, mode='100644',
                        git_object=audit.blob(path), comparison='exact', resolution='tablet')
            index = {path.name: ('100644', data['git_object'])}
            audit.check_entry(root, data, index)
            path.write_text('print(1)\n')
            with self.assertRaisesRegex(ValueError, 'inline'):
                audit.check_entry(root, data, index)
            path.write_text('# sheng vs fuxi: select the tablet clock for this fixture\nprint(1)\n')
            with self.assertRaisesRegex(ValueError, 'undocumented change'):
                audit.check_entry(root, data, index)
            data['comparison'] = 'adapted'
            audit.check_entry(root, data, index)
            path.chmod(0o755)
            with self.assertRaisesRegex(ValueError, 'executable bit'):
                audit.check_entry(root, data, index)

    def test_graphics_pin_and_runtime_are_separate(self):
        key = 'drivers/NativeMetal'
        row = self.top[key]
        staged = {key: ('160000', audit.GRAPHICS[key])}
        audit.check_entry(BOARD, row, staged)
        self.assertNotEqual(audit.GRAPHICS[key], audit.RUNTIME)
        with self.assertRaisesRegex(ValueError, 'revision'):
            audit.check_entry(BOARD, row, {key: ('160000', row['git_object'])})
        with self.assertRaisesRegex(ValueError, 'driver reference'):
            audit.check_entry(BOARD, dict(row, local_reference='NativeMetal@' + audit.GRAPHICS[key]), staged)

    def test_inactive_script_and_series(self):
        for name in ('scripts/build-qcom-iris.py', 'patches/xnu/series'):
            changed = {**self.top, name: dict(self.top[name], usage='selected')}
            with self.subTest(name=name), self.assertRaises(ValueError):
                audit.check_routes(BOARD, changed)

    def status(self):
        modules = [dict(kind='driver', name=Path(k).name,
                        revision=audit.GRAPHICS.get(k, v['git_object']))
                   for k, v in self.top.items() if v['mode'] == '160000' and v['usage'] == 'selected']
        return dict(device=str(BOARD), configured=True, modules=modules,
                    components=[{'id': m['name']} for m in modules], patch_order=[],
                    board={'os': {'name': 'ipados-27.0.1-24A446'}, 'board': {'name': 'sheng'},
                           'patch_series': ['os:patches/xnu/series', 'arch:patches/xnu/series',
                                            'device:patches/ipados27-dual/series']})

    def test_phone_hardware_and_patches_are_not_selected(self):
        audit.check_selection(BOARD, self.top, self.status())
        for name in ('QcomQshSensors', 'FuxiCamera', 'QcomSdx70Baseband'):
            status = self.status()
            status['components'].append({'id': name})
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'full phone component'):
                audit.check_selection(BOARD, self.top, status)
        status = self.status()
        status['modules'][0]['revision'] = 'wrong'
        with self.assertRaisesRegex(ValueError, 'wrong module'):
            audit.check_selection(BOARD, self.top, status)
        status = self.status()
        status['patch_order'].append(str(BOARD / 'patches/xnu/fuxi-platform-sleep.patch'))
        with self.assertRaisesRegex(ValueError, 'patch selected directly'):
            audit.check_selection(BOARD, self.top, status)

    def test_scope_of_identical_series_names(self):
        for value in ('device:patches/xnu/series', 'scripts/build-qca-bluetooth.py',
                      'device:scripts/build-qcom-iris.py --help', 'build-fuxi-dtb.py --input',
                      'ios-27.0.1-24A446-v57ap'):
            status = self.status()
            status['board']['patch_series'].append(value)
            with self.subTest(value=value), self.assertRaises(ValueError):
                audit.check_selection(BOARD, self.top, status)


if __name__ == '__main__':
    unittest.main()
