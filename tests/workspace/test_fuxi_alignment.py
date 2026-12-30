#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the fuxi review gates on isolated input mutations."""
from pathlib import Path
import shutil
import sys
import tomllib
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

    def test_documented_patch_usage(self):
        audit.check_routes(BOARD, self.top)
        for name, usage in (('scripts/build-qcom-iris.py', 'selected'),
                            (audit.DUAL, 'reference'),
                            ('patches/xnu/fuxi-cpu-idle.patch', 'reference'),
                            ('patches/xnu/fuxi-platform-sleep.patch', 'selected'),
                            ('patches/xnu/fuxi-appsync-user-trust.patch', 'reference')):
            changed = {**self.top, name: dict(self.top[name], usage=usage)}
            with self.subTest(name=name), self.assertRaises(ValueError):
                audit.check_routes(BOARD, changed)

    def test_device_manifests_and_shared_content(self):
        config = tomllib.loads((BOARD / 'board.toml').read_text())
        defaults = config['kernel']['patch_series']
        for system, manifest, count in (
            ('ipados-17.7.11-21H461', audit.IPADOS17, 3),
            ('ipados-26.5.2-23F84', audit.LEGACY, 27),
            ('macos-27.3-26C5035r', audit.LEGACY, 27),
            ('ipados-27.0.1-24A446', audit.DUAL, 39),
        ):
            override = config['os_overrides'].get(system, {}).get('kernel', {})
            routes = override.get('patch_series', defaults)
            with self.subTest(system=system):
                self.assertEqual([p for p in routes if p.startswith('device:')], ['device:' + manifest])
                self.assertEqual(len(audit.series_paths(BOARD, manifest)), count)
        self.assertEqual(audit.DUAL, 'patches/xnu/series')
        self.assertEqual(len(audit.SHARED), 13)

    def test_reject_split_duplicate_and_escaping_patches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / audit.XNU
            shutil.copytree(BOARD / audit.XNU, directory)
            audit.check_kernel_layout(root, self.top)
            split = directory.with_name('xnu-legacy')
            split.mkdir()
            with self.assertRaisesRegex(ValueError, 'one device'):
                audit.check_kernel_layout(root, self.top)
            split.rmdir()
            series = root / audit.DUAL
            original = series.read_text()
            for line in ('../outside.patch', 'subdir/sheng-test.patch',
                         'fuxi-amp-edge.patch', 'sheng-no-such.patch'):
                series.write_text(original + line + '\n')
                with self.subTest(line=line), self.assertRaises(ValueError):
                    audit.check_kernel_layout(root, self.top)
            series.write_text(original)
            dst = directory / 'sheng-kernel-timebase.patch'
            dst.write_bytes((directory / 'fuxi-amp-edge.patch').read_bytes())
            with self.assertRaisesRegex(ValueError, 'duplicate XNU'):
                audit.check_kernel_layout(root, self.top)

    def status(self):
        modules = [dict(kind='driver', name=Path(k).name,
                        revision=audit.GRAPHICS.get(k, v['git_object']))
                   for k, v in self.top.items() if v['mode'] == '160000' and v['usage'] == 'selected']
        return dict(device=str(BOARD), configured=True, modules=modules,
                    components=[{'id': m['name']} for m in modules],
                    patch_order=[str(p) for p in audit.series_paths(BOARD, audit.DUAL)],
                    board={'os': {'name': 'ipados-27.0.1-24A446'}, 'board': {'name': 'sheng'},
                           'kernel': {'patch_series': ['arch:patches/xnu/series', 'os:patches/xnu/series',
                                                       'device:' + audit.DUAL]}})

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

    def test_full_device_path_and_order(self):
        for action in ('swap', 'other_directory', 'duplicate', 'missing'):
            status = self.status()
            paths = status['patch_order']
            if action == 'swap':
                paths[0], paths[1] = paths[1], paths[0]
            elif action == 'other_directory':
                paths[0] = str(BOARD / 'other' / Path(paths[0]).name)
            elif action == 'duplicate':
                paths.insert(0, paths[0])
            else:
                paths.pop()
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, 'paths or order'):
                audit.check_selection(BOARD, self.top, status)

    def test_scope_of_identical_series_names(self):
        for value in ('device:patches/xnu/series', 'scripts/build-qca-bluetooth.py',
                      'device:scripts/build-qcom-iris.py --help', 'build-fuxi-dtb.py --input',
                      'ios-27.0.1-24A446-v57ap'):
            status = self.status()
            status['board']['kernel']['patch_series'].insert(1, value)
            with self.subTest(value=value), self.assertRaises(ValueError):
                audit.check_selection(BOARD, self.top, status)


if __name__ == '__main__':
    unittest.main()
