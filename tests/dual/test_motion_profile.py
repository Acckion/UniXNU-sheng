#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Build and validate the single RF01 motion profile. No ROM or device."""
import copy
import hashlib
from pathlib import Path
import runpy
import sys
import tempfile
import tomllib
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[2] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
m = runpy.run_path(str(SCRIPTS / 'pack-sheng-dual.py'))
check_tree = runpy.run_path(str(SCRIPTS / 'verify-dual-candidate.py'))['check_r25t_tree']
mount = m['mount']
sensor = runpy.run_path(str(SCRIPTS / 'read-sheng-motion.py'))
root, product = m['ROOT'], m['PRODUCT']
value = bytes(range(20))
digest = hashlib.sha256(value).hexdigest()


def fake():
    return {root: dict(name=b'device-tree\0', model=b'iPad17,3\0'),
            product: {'name': b'product\0', 'sub-product-type': b'iPad17,3\0',
                      'unique-model': b'J820AP\0', 'product-id': value}}


def serialize(tree, path=root):
    children = [node for node in tree if node[:-1] == path]
    props = tree[path]
    raw = bytearray(struct.pack('<II', len(props), len(children)))
    for name, value in props.items():
        raw.extend(struct.pack('<32sI', name.encode('ascii'), len(value)))
        raw.extend(value)
        raw.extend(bytes(-len(value) % 4))
    for node in children:
        raw.extend(serialize(tree, node))
    return bytes(raw)


class MotionClass(unittest.TestCase):
    def test_control_is_separate_only_for_a_matching_r26_tree(self):
        select = runpy.run_path(str(SCRIPTS / 'verify-dual-candidate.py'))['control_path']
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            tree, control = root / 'tree', root / 'baseline'
            staged, native = root / 'kernel/kernel.macho', tree / 'native'
            tree.mkdir()
            staged.parent.mkdir()
            for path in (staged, control, native):
                path.touch()
            args = dict(tree=tree, reference_r25t=True, policy_trial=[staged, native], control_kernel=control)
            self.assertEqual(select(SimpleNamespace(**args)), control)
            self.assertEqual(select(SimpleNamespace(**(args | dict(control_kernel=None)))), staged)
            for change in (dict(reference_r25t=None), dict(policy_trial=None),
                           dict(policy_trial=[control, native]), dict(policy_trial=[staged, control])):
                with self.assertRaises(ValueError):
                    select(SimpleNamespace(**(args | change)))

    def test_roundtrip(self):
        tree = fake()
        tree[product+('maps',)] = {'name': b'maps\0', 'empty': b''}
        tree[root+('chosen',)] = {'name': b'chosen\0', 'unaligned': b'123'}
        data = serialize(tree)
        self.assertEqual(m['read_adt'](data), tree)
        self.assertEqual(serialize(m['read_adt'](data)), data)
        for bad in (data[:-1], data + bytes(4), bytes(8)):
            with self.assertRaises(ValueError):
                m['read_adt'](bad)

    def test_stock_flags_are_opt_in(self):
        data = bytearray(serialize(fake()))
        struct.pack_into('<I', data, 40, 0x8000000c)
        with self.assertRaises(ValueError):
            m['read_adt'](data)
        self.assertEqual(m['read_adt'](data, stock_flags=True), fake())
        with self.assertRaises(ValueError):
            m['read_adt'](data[:-1], stock_flags=True)

    def test_class_is_pinned_to_build_and_model(self):
        with self.assertRaises(ValueError):
            m['public_class'](fake())
        with patch.dict(m['public_class'].__globals__, CLASS_HASH=digest):
            self.assertEqual(m['public_class'](fake()), value)
            for node, name in ((root, 'model'), (product, 'unique-model'),
                               (product, 'sub-product-type'), (product, 'product-id')):
                tree = fake()
                tree[node][name] = bytes(len(tree[node][name]))
                with self.assertRaises(ValueError):
                    m['public_class'](tree)
                del tree[node][name]
                with self.assertRaises(ValueError):
                    m['public_class'](tree)

    def profile(self):
        data = tomllib.loads((SCRIPTS.parent / "board.toml").read_text())
        from copy import deepcopy
        cfg = deepcopy(data["adt"])
        for node, properties in data["os_overrides"]["ipados-27.0.1-24A446"]["adt"].items():
            for kind, pairs in properties.items():
                cfg.setdefault(node, {}).setdefault(kind, {}).update(pairs)
        # UniXNU supplies the OS target identity before merging the board override.
        cfg['root']['string'].update(model='iPad17,3', compatible='J820AP')
        return cfg

    def test_paired_audio_inventory(self):
        evidence = (b'ShengAudioInit', b'[audio-init] ep=', b'[audio-client] ep=', b'[audio-path] ep=',
                    b'NativeIOA2Device', b'HPMic', b'input streams', b'output streams')
        kernel = b'\0'.join(evidence)
        m['verify_audio_kernel'](kernel)
        for item in evidence:
            with self.subTest(item=item), self.assertRaises(ValueError):
                m['verify_audio_kernel'](kernel.replace(item, b''))
        common = (kernel, b'ShengAudioPolicy',
                  b'/private/var/mobile/Library/Preferences/com.apple.audio.virtualaudio.plist',
                  b'<key>ProductIDOverride</key><integer>8010</integer>')
        prior = b'\0'.join(common + (b'RF01M audio default', b'RF01M audio remove', b'rf01m-rm'))
        with self.assertRaises(ValueError):
            m['verify_audio_kernel'](prior, policy=True)
        new = (b'RF01N audio default', b'RF01N audio remove', b'rf01n-rm', b'ShengAudioInput')
        trial = b'\0'.join(common + new)
        m['verify_audio_kernel'](trial, policy=True)
        for item in new:
            with self.subTest(item=item), self.assertRaises(ValueError):
                m['verify_audio_kernel'](trial.replace(item, b''), policy=True)

    def test_public_class_only(self):
        from copy import deepcopy
        cfg = self.profile()
        expected = deepcopy(cfg)
        expected["product"]["bytes"]["product-id"] = value.hex()
        select = m["select_motion_class"]
        with patch.dict(select.__globals__, read_class=lambda _: value):
            select(cfg, None)
            self.assertEqual(cfg, expected)
            with self.assertRaises(ValueError):
                select(cfg, None)

    def test_duplicate_type_rejected(self):
        select = m["select_motion_class"]
        for key in ("string", "u32", "u64", "bytes", "strings"):
            cfg = self.profile()
            cfg["product"].setdefault(key, {})["product-id"] = "duplicate"
            with self.assertRaises(ValueError):
                select(cfg, None)

    def test_reject_unrelated_stock_tree(self):
        with self.assertRaises(ValueError):
            m["read_class"](Path(__file__))

    def test_integrated_profile_is_atomic(self):
        verify = m["check_integrated_payload"]
        self.assertFalse(verify(b"legacy", {}, "dual-r26"))
        with self.assertRaises(ValueError):
            verify(b"sheng-motion-usb-down-v1\0", {}, "dual-r26")
        with self.assertRaises(ValueError):
            verify(b"ShengAudioPolicy", {}, "dual-r26")
        with patch.dict(verify.__globals__, CLASS_HASH=digest):
            with self.assertRaises(ValueError):
                verify(b"legacy", fake(), "dual-r26")
            with self.assertRaises(ValueError):
                verify(b"ShengMotionDisplay", fake(), "rf01n-18")
            with patch.dict(verify.__globals__, verify_motion_kernel=lambda _: None,
                            verify_audio_kernel=lambda _, policy: self.assertTrue(policy)):
                tree = fake()
                with self.assertRaises(ValueError):
                    verify(b"ShengMotionDisplay", tree, "dual-r26")
                tree[mount.PANEL] = {mount.ROTATION: struct.pack('<I', 270)}
                tree[mount.CHOSEN] = {mount.BOOT_KEY: struct.pack('<I', 90)}
                self.assertTrue(verify(b"ShengMotionDisplay", tree, "dual-r26"))
                for tag in ("dual-c26", "dual-b26", "dual-r25", "dual-r26x"):
                    with self.assertRaises(ValueError):
                        verify(b"ShengMotionDisplay", tree, tag)
                tree[mount.PANEL][mount.ROTATION] = struct.pack('<I', 90)
                tree[mount.CHOSEN][mount.BOOT_KEY] = struct.pack('<I', 270)
                with self.assertRaises(ValueError):
                    verify(b"ShengMotionDisplay", tree, "dual-r26")

    def test_only_the_validated_mount_can_differ_from_r25t(self):
        fixups = b"".join(value.encode() + b"\0" for value in
                          tomllib.loads((SCRIPTS.parent / "board.toml").read_text())["payload"].get("text_fixups", []))
        old = fake()
        del old[product]['product-id']
        old[mount.PANEL] = {mount.ROTATION: struct.pack('<I', 90)}
        old[mount.CHOSEN] = {mount.BOOT_KEY: struct.pack('<I', 270), 'random-seed': bytes(256),
                             'text-fixups': fixups}
        new = copy.deepcopy(old)
        new[mount.CHOSEN]['random-seed'] = bytes(range(256))
        check_tree(old, new, integrated=False)
        new[product]['product-id'] = value
        new[mount.PANEL][mount.ROTATION] = struct.pack('<I', 270)
        new[mount.CHOSEN][mount.BOOT_KEY] = struct.pack('<I', 90)
        with patch.dict(check_tree.__globals__['pack']['public_class'].__globals__, CLASS_HASH=digest):
            check_tree(old, new, integrated=True)
            for path, key, data in (
                    (mount.PANEL, mount.ROTATION, struct.pack('<I', 90)),
                    (mount.CHOSEN, mount.BOOT_KEY, struct.pack('<I', 270)),
                    (mount.CHOSEN, mount.ROTATION, bytes(4)),
                    (mount.CHOSEN, 'random-seed', bytes(256)),
                    (mount.CHOSEN, 'text-fixups', bytes(8)),
                    (mount.PANEL, 'display-scale', bytes(4)),
                    (product, 'product-id', bytes(20))):
                with self.subTest(key=key), patch.dict(new[path], {key: data}), self.assertRaises(ValueError):
                    check_tree(old, new, integrated=True)
            with patch.dict(old[mount.PANEL], new[mount.PANEL]), self.assertRaises(ValueError):
                check_tree(old, new, integrated=True)

    def test_missing_and_retired_services(self):
        evidence = (b'<key>CAEnableMedina</key><false/>', b'RF01N display mobile', b'RF01N display root',
                    b'ShengMotionDisplay', b'ShengMotionDelivery', b'QcomQshSensorDevice',
                    b'QcomQshCompassHidService', b'sheng-motion-usb-down-v1\0',
                    b'/private/var/mobile/Library/Preferences/com.apple.coreanimation.plist',
                    b'/private/var/root/Library/Preferences/com.apple.coreanimation.plist')
        kernel = b'\0'.join(evidence)
        verify = m['verify_motion_kernel']
        verify(kernel)
        for key in evidence:
            with self.assertRaises(ValueError):
                verify(kernel.replace(key, b''))
        for key in (b'ShengOrientationClient', b'_sheng_orientation_open', b'[rf-abort]',
                    b'_rf_abort_capture', b'RF01K undo mobile', b'RF01L undo mobile', b'_sheng_motion_replay'):
            with self.assertRaises(ValueError):
                verify(kernel + key)

    def test_usb_reports_a_class_label_only(self):
        f = sensor['motion_class']
        self.assertEqual(f(None), 'unavailable')
        self.assertEqual(f({}), 'absent')
        self.assertEqual(f({'product-id': None}), 'other')
        self.assertEqual(f({'product-id': value}), 'other')
        self.assertEqual(f.__globals__['MOTION_CLASS_SHA256'], m['CLASS_HASH'])
        with patch.dict(f.__globals__, MOTION_CLASS_SHA256=digest):
            self.assertEqual(f({'product-id': value}), 'j820ap')
            self.assertEqual(f({'product-id': value[:-1]}), 'other')


if __name__ == '__main__':
    unittest.main()
