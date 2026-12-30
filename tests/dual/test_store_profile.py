#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline AppleAuthStore profile tests, no USB, account data or network."""
from pathlib import Path
import io
import json
import plistlib
import runpy
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

BOARD = Path(__file__).resolve().parents[2]
SCRIPTS = BOARD/'scripts'
with patch.object(sys, 'path', [str(SCRIPTS), *sys.path]):
    import sheng_store as store
OBSERVE = runpy.run_path(str(SCRIPTS/'check-service-sample.py'))
LAYOUT = runpy.run_path(str(SCRIPTS/'fuxi/store_seed.py'))


class StoreProfile(unittest.TestCase):
    def test_independent_selection(self):
        board = tomllib.loads((BOARD/'board.toml').read_text())
        os = board['os_overrides']['ipados-27.0.1-24A446']
        options = dict(board['payload']['runtime'] | os['payload']['runtime'],
                       build='24A446',target='ios27',page_size=16384)
        self.assertTrue(store.selected(options))
        self.assertFalse(store.selected({}))
        for delta in ({'appsync':True}, {'apple_auth_compat':True}, {'target':'macos27'},
                      {'page_size':4096}, {'build':'24A447'}, {'apple_auth_store':True}):
            with self.assertRaises(ValueError):
                store.selected(options | delta)

    def test_original_job_preservation(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            old, new = root/'original.plist', root/'combined.plist'
            jobs = {'/System/Library/LaunchDaemons/com.apple.accountsd.plist':
                    dict(Label='com.apple.accountsd', UserName='mobile')}
            source = dict(LaunchDaemons=jobs, Options={'unrelated': True})
            old.write_bytes(plistlib.dumps(source,fmt=plistlib.FMT_BINARY))
            (root/store.JOB).parent.mkdir()
            (root/store.JOB).write_bytes(plistlib.dumps(store.CONFIG))
            if sys.platform == 'darwin':
                record = store.owner_merge(old,root,new)
                self.assertEqual(record['added_jobs'],[store.CACHE_PATH])
                self.assertEqual(plistlib.loads(new.read_bytes()),
                    dict(source, LaunchDaemons=jobs | {store.CACHE_PATH:store.CONFIG}))
                self.assertEqual(plistlib.loads(old.read_bytes()),source)
                with self.assertRaises(ValueError):
                    store.owner_merge(new,root,root/'again')
            for collision in ({'Label':store.LABEL},
                              {'Label':'other','ProgramArguments':store.CONFIG['ProgramArguments']},
                              {'Label':'other','Program':store.CONFIG['ProgramArguments'][0]}):
                bad = {'LaunchDaemons':dict(jobs, other=collision)}
                old.write_bytes(plistlib.dumps(bad))
                with self.assertRaises(ValueError):
                    store.owner_merge(old,root,root/'collision')

    def test_unrecognised_artifacts(self):
        for key in store.FILES:
            with self.assertRaises(ValueError):
                store.check_entries({key:(0o644,b'')},None)
        with self.assertRaises(ValueError):
            store.check_entries({},dict(device_tested=True))
        for data in (b'', bytes(32), bytes(98)):
            with self.assertRaises(ValueError):
                store.layout(data,library=False)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'unexpected').touch()
            with self.assertRaisesRegex(ValueError,'unexpected store stage'):
                store.describe(root)
            (root/'redirect').symlink_to(root)
            with self.assertRaisesRegex(ValueError,'invalid store stage'):
                store.describe(root)

    def test_user_data_never_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            tree = Path(directory)
            (tree/'containers').mkdir()
            (tree/'mobile').mkdir()
            prefs = tree/'mobile/prefs'
            prefs.write_bytes(b'unchanged')
            prefs.chmod(0o600)
            created = LAYOUT['prepare'](tree)
            self.assertEqual(len(set(created)),len(created))
            self.assertTrue(set(LAYOUT['PARENTS']).issubset(created))
            self.assertEqual(LAYOUT['prepare'](tree), [])
            self.assertEqual(prefs.read_bytes(),b'unchanged')
            self.assertEqual(prefs.stat().st_mode & 0o777,0o600)
            self.assertFalse((tree/'keybags').exists())

    def test_seed_traversal(self):
        with tempfile.TemporaryDirectory() as directory:
            tree = Path(directory)
            (tree/'containers').mkdir()
            (tree/'mobile').mkdir()
            (tree/'elsewhere').mkdir()
            path = tree/'mobile/Containers'
            path.symlink_to(tree/'elsewhere')
            with self.assertRaises(OSError):
                LAYOUT['prepare'](tree)
            self.assertEqual(list((tree/'elsewhere').iterdir()),[])
            path.unlink()
            path.touch()
            with self.assertRaises(OSError):
                LAYOUT['prepare'](tree)
            self.assertTrue(path.is_file())

    def test_no_ambiguous_store_signal(self):
        def event(name,msg):
            return (json.dumps(dict(process=name,eventMessage=msg)) + '\n').encode()
        name = 'sheng-store-start'
        first = 'sheng-store L1 linked'
        done = 'sheng-store L1 done=0 round=1 types=31'
        stream = event(name,first)+event('akd',done)+event(name,done)+event(name,done)
        stream += event(name,done + ' unrelated') + event(name,'sheng-store L1 done=0 round=0 types=0')
        result = OBSERVE['classify'](io.BytesIO(stream))
        labels = result['store_start']
        self.assertEqual(labels['linked'],1)
        self.assertEqual(labels['result/has-storefront'],1)
        self.assertEqual(labels['type/apple-id'],1)
        self.assertEqual(result['records']['invalid-store-start'],3)
        self.assertFalse(result['hardware_verified'])
        self.assertFalse(result['account_types'])
        self.assertNotIn('unrelated', json.dumps(result))
        marker = OBSERVE['store_labels']
        for status, n, mask in ((1,0,0),(2,3,1),(3,3,7),(4,1,5),(5,2,3),(6,1,0),(7,0,0)):
            msg = f'sheng-store L1 done={status} round={n} types={mask}'
            self.assertEqual(marker(msg)[0], 'result/' + OBSERVE['STORE_OUTCOMES'][status])
        for status, n, mask in ((0,1,1),(2,1,31),(0,0,31),(4,0,12),(6,1,4),(8,1,0),(4,2,32)):
            with self.assertRaises(ValueError):
                marker(f'sheng-store L1 done={status} round={n} types={mask}')


if __name__ == '__main__':
    unittest.main()
