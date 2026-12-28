#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
import io
import json
from pathlib import Path
import runpy
import unittest

APP = runpy.run_path(str(Path(__file__).resolve().parents[2]/'scripts/check-service-sample.py'))


def receipt(*lines):
    return APP['classify'](io.BytesIO(b''.join(s + b'\n' for s in lines)))


def event(name, msg):
    return json.dumps(dict(processImagePath='/local/' + name, eventMessage=msg,
                           arbitrary='UNRELATED')).encode()


class Signals(unittest.TestCase):
    def test_scope(self):
        result = receipt(event('akd', 'ADIProvisioningEnd code=-43004 user=EXAMPLE'),
                         event('AppStore', 'JetPackCache: permission denied'),
                         event('apsd', 'connection interrupted'),
                         event('bird', 'CKErrorDomain'),
                         event('unknown', 'ADIProvisioningStart -43004'))
        self.assertEqual(result['groups']['account']['specific-error-43004'], 1)
        self.assertEqual(result['groups']['account']['adi-start-mention'], 0)
        self.assertEqual(result['groups']['store']['asset-cache-mention'], 1)
        self.assertEqual(result['groups']['notifications']['xpc-lost'], 1)
        self.assertEqual(result['groups']['cloud']['cloudkit-error'], 1)
        self.assertFalse(result['hardware_verified'])
        for key in ('UNRELATED', 'unknown', 'EXAMPLE', '/local/', 'user=', 'JetPackCache'):
            self.assertNotIn(key, json.dumps(result))

    def test_layout(self):
        msg = 'layout-v1 visible=9f missing=20 denied=40 other=00'
        result = receipt(event('sheng-selfcheck', msg), event('apsd', msg),
                         event('sheng-selfcheck', msg.replace('9f', 'ff')))
        self.assertEqual(result['startup']['catalogue/visible'], 1)
        self.assertEqual(result['startup']['group-parent/denied'], 1)
        self.assertEqual(result['records']['invalid-layout'], 1)
        self.assertEqual(sum(result['startup'].values()), 8)

    def test_bad_input(self):
        result = receipt(b'{', b'null', b'\xfe', b'X' * (APP['LIMIT'] + 4), event('adid', '-430040'))
        self.assertEqual(result['records']['oversize'], 1)
        self.assertEqual(result['records']['malformed'], 2)
        self.assertEqual(result['groups']['account']['specific-error-43004'], 0)
        self.assertEqual(result['groups']['account']['adid'], 1)


if __name__ == '__main__':
    unittest.main()
