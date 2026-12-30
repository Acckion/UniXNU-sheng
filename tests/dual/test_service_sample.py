#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
import io
import json
from contextlib import asynccontextmanager, redirect_stderr
from pathlib import Path
import runpy
import unittest
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

SCRIPTS = Path(__file__).resolve().parents[2]/'scripts'
APP = runpy.run_path(str(SCRIPTS/'checks/check-service-sample.py'))
CLOCK = runpy.run_path(str(SCRIPTS/'sheng/sheng_account_clock.py'))
with patch.object(sys, 'path', [str(SCRIPTS), *sys.path]):
    INVENTORY = runpy.run_path(str(SCRIPTS/'check-apple-services.py'))
JOB = INVENTORY['account_job']
FLOW = runpy.run_path(str(SCRIPTS / 'sheng/sheng_service_focus.py'))['classify_flow']


def receipt(*lines):
    return APP['classify'](io.BytesIO(b''.join(s + b'\n' for s in lines)))


def event(name, msg):
    return json.dumps(dict(processImagePath='/local/' + name, eventMessage=msg,
                           arbitrary='UNRELATED')).encode()


class Signals(unittest.TestCase):
    def test_type_rounds_are_independent_caller_observations(self):
        one = 'types-v1 round=1 match=11 unseen=02 different=04 failed=08'
        two = 'types-v1 round=2 match=1f unseen=00 different=00 failed=00'
        result = receipt(event('akd', two), event('sheng-selfcheck', 'sheng-selfcheck ' + one),
                         event('sheng-selfcheck', two))
        scores = result['account_types']
        self.assertEqual(sum(scores.values()), 10)
        for label in ('store/match', 'apple-id/unseen', 'apple-account/different', 'sso/failed', 'cloudkit/match'):
            self.assertEqual(scores['round1/' + label], 1)
        self.assertTrue(all(scores['round2/' + name + '/match'] == 1 for name in APP['TYPE_NAMES']))
        self.assertNotIn('com.apple.account.', json.dumps(result))
        self.assertFalse(receipt(event('unknown', one))['account_types'])
        self.assertEqual(receipt(event('sheng-selfcheck', 'types-v1 skipped'))['account_types'],
                         {'identity-mismatch': 1})
        late = receipt(event('sheng-selfcheck', two))['account_types']
        self.assertEqual(sum(late.values()), 5)
        self.assertFalse(any(k.startswith('round1/') for k in late))

    def test_corrupt_or_cross_boot_type_samples_are_not_combined(self):
        one = 'types-v1 round=1 match=1f unseen=00 different=00 failed=00'
        timeout = 'types-v1 round=1 timeout'
        two = 'types-v1 round=2 timeout'
        self.assertEqual(receipt(event('sheng-selfcheck', timeout))['account_types'], {'round1/timeout': 1})
        for pair in ((one,one), (one,timeout), (timeout,two), (two,timeout), ('types-v1 skipped',one)):
            sample = receipt(*(event('sheng-selfcheck', value) for value in pair))
            self.assertFalse(sample['account_types'])
            self.assertGreater(sample['records']['conflicting-types'], 0)
        bad = (one.replace('=1f', '=3f'), one.replace('=1f', '=1e'), one.replace('failed=00','failed=08'),
               one + '\nHIDDEN', one + one, 'unknown ' + one, one.replace('round=1', 'round=3'))
        sample = receipt(*(event('sheng-selfcheck', badrow) for badrow in bad))
        self.assertEqual(sample['records']['invalid-types'], len(bad))
        self.assertNotIn('HIDDEN', json.dumps(sample))
        self.assertFalse(sample['account_types'])

    def test_type_observer_binary_requires_all_five_names_and_public_query(self):
        table = INVENTORY['tablet']
        markers = [b'types-v1 round=%u match=', b'types-v1 skipped\0', b'types-v1 round=%u timeout\0',
                   b'accountTypeWithAccountTypeIdentifier:\0',
                   *[b'com.apple.account.'+kind.encode()+b'\0' for kinds in table.TYPE_PLUGINS.values()
                     for kind in kinds]]
        self.assertEqual(len(markers),9)
        self.assertIs(table.type_observer(b'old'),False)
        for n in range(len(markers)):
            with self.assertRaises(ValueError):
                table.type_observer(b''.join(markers[:n]+markers[n+1:]))
        with self.assertRaises(ValueError):
            table.type_observer(b''.join(markers))

    def test_temp_observer_inventory(self):
        probe = INVENTORY['tablet'].temp_observer
        old = b'layout-v1 visible=\0parents-v2 visible=\0/private/var/containers/Data/InternalDaemon\0'
        bits = [b'temp-v1 mobile=', b'mobile/tmp', b'tmp', b'containers/Temp', b'containers/Data',
                b'mobile/Containers', b'mobile/Library/Caches', b'mobile/Containers/Temp',
                b'mobile/Containers/Data/InternalDaemon']
        entries = [bits[0], *(b'/private/var/' + p + b'\0' for p in bits[1:])]
        self.assertIs(probe(old), False)
        self.assertIs(probe(old + b''.join(entries)), True)
        for missing in range(len(entries)):
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                probe(old + b''.join(entries[:missing] + entries[missing+1:]))

    def test_temp_masks_require_mobile_and_distinct_directories(self):
        msg = ('temp-v1 mobile=1 dirs=83 rwx=81 owner=81 group=82 missing=04 '
               'denied=08 links=20 other=50')
        result = receipt(event('sheng-selfcheck', 'sheng-selfcheck ' + msg),
                         event('akd', msg), event('sheng-selfcheck', msg.replace('mobile=1', 'mobile=0')))
        temp = result['temporary']
        for label in ('observer/mobile', 'observer/identity-mismatch', 'mobile-tmp/other-group',
                      'mobile-tmp/rwx', 'shared-tmp/rwx-unavailable', 'mobile-container-temp/missing',
                      'system-container-temp/denied', 'system-data-root/link', 'mobile-caches/owner-mobile'):
            self.assertEqual(temp[label], 1, label)
        malformed = [msg.replace('group=82', 'group=86'), msg.replace('owner=81', 'owner=85'),
                     msg.replace('rwx=81', 'rwx=91'), msg.replace('other=50', 'other=00'),
                     msg.replace('denied=08', 'denied=0c'), msg + '\nHIDDEN', msg + msg]
        report = receipt(*(event('sheng-selfcheck', m) for m in malformed))
        self.assertEqual(report['records']['invalid-temporary'], len(malformed))
        self.assertFalse(report['temporary'])
        self.assertNotIn('HIDDEN', json.dumps(report))

    def test_account_network_loss_is_distinct_from_registration_end(self):
        message = 'Start provisioning request failed! Error Domain=NSURLErrorDomain Code=-1005'
        self.assertEqual(set(FLOW('akd', message)), {'provision-start-request-failure',
                                                     'provision-start-request-connection-lost'})
        self.assertNotIn('provision-start-request-connection-lost',
                         FLOW('akd', message + ' NSURLErrorDomain Code=-1001'))
        for bad in (message + '0', message + '\nADIProvisioningEnd failed',
                    'https://example.invalid/' + message.replace(' ', '%20')):
            self.assertNotIn('provision-start-request-connection-lost', FLOW('akd', bad))
        self.assertFalse(FLOW('AppStore', message))
        end = 'ADIProvisioningEnd failed. Error: -43004'
        self.assertEqual(set(FLOW('adid', end)), {'adi-end-failed', 'adi-end-failed-minus-43004'})
        self.assertEqual(FLOW('akd', message + ' ' + end), ('ambiguous-provisioning-stage',))
        self.assertNotIn('adi-end-failed-minus-43004', FLOW('akd', end + '7'))
        self.assertNotIn('adi-end-failed-minus-43004', FLOW('akd', 'ADIProvisioningEnd failed. Other error -43004'))
        self.assertFalse(FLOW('AppStore', end))

    def test_store_and_interactive_account_signals_are_disjoint(self):
        self.assertEqual(FLOW('AppStore', 'We did not receive a media token. user=PRIVATE'),
                         ('media-request-missing',))
        self.assertEqual(FLOW('AppStore', 'Response status code is: 401'), ('media-http-401',))
        self.assertFalse(FLOW('adid', 'Response status code is: 401'))
        self.assertFalse(FLOW('akd', 'NSOSStatusErrorDomain Code=-25308'))
        self.assertEqual(FLOW('securityd', 'SecItemCopyMatching NSOSStatusErrorDomain Code=-25308'),
                         ('keychain-interaction-blocked',))
        self.assertEqual(FLOW('akd', 'errSecItemNotFound'), ('keychain-item-absent',))
        self.assertNotIn('keychain-interaction-blocked', FLOW('adid', 'keychain: error -25308'))
        self.assertFalse(FLOW('akd', 'https://placeholder.invalid/?token=errSecItemNotFound'))
        self.assertFalse(FLOW('adid', 'secret=errSecItemNotFound'))
        self.assertFalse(FLOW('adid', 'no error\nerrSecItemNotFound'))

    def test_probe_version_from_binary_and_rejection_of_partial_build(self):
        version = INVENTORY['tablet'].layout_version
        legacy = b'layout-v1 visible='
        marker = b'parents-v2 visible='
        extra = b'/private/var/containers/Data/InternalDaemon\0'
        self.assertEqual(version(legacy), 1)
        self.assertEqual(version(legacy + marker + extra), 2)
        for invalid in (b'', legacy + marker, legacy + extra, marker + extra):
            with self.assertRaises(ValueError):
                version(invalid)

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

    def test_parent_coverage_is_disjoint_and_preserves_missing_vs_denied(self):
        msg = 'parents-v2 visible=05 missing=20 denied=08 links=02 other=10'
        result = receipt(event('sheng-selfcheck', 'sheng-selfcheck ' + msg),
                         event('akd', msg), event('sheng-selfcheck', msg + ' ' + msg),
                         event('sheng-selfcheck', msg.replace('05', '85')),
                         event('sheng-selfcheck', msg.replace('20', '00')),
                         event('sheng-selfcheck', msg.replace('05', '07')),
                         event('sheng-selfcheck', msg.replace('links=', '')),
                         event('sheng-selfcheck', msg + '\nother user=HIDDEN'))
        self.assertEqual(result['records']['invalid-parents'], 6)
        self.assertEqual(result['parents'], {'system-daemon-parent/missing': 1,
            'group-parent/denied': 1, 'temporary-parent/other': 1, 'daemon-parent/link': 1,
            'app-parent/visible': 1, 'extension-parent/visible': 1})
        self.assertEqual(result['startup'], {})
        self.assertEqual(receipt(event('AppStore', msg))['parents'], {})
        self.assertNotIn('HIDDEN', json.dumps(result))

    def test_bad_input(self):
        result = receipt(b'{', b'null', b'\xfe', b'X' * (APP['LIMIT'] + 4), event('adid', '-430040'))
        self.assertEqual(result['records']['oversize'], 1)
        self.assertEqual(result['records']['malformed'], 2)
        self.assertEqual(result['groups']['account']['specific-error-43004'], 0)
        self.assertEqual(result['groups']['account']['adid'], 1)


def details(*events):
    stream = io.BytesIO(b''.join(event(name, msg) + b'\n' for name, msg in events))
    return APP['classify'](stream, details=True)['observations']


class ServiceDetail(unittest.TestCase):
    def test_start_and_end_are_separate(self):
        obs = details(('akd', 'ADIProvisioningStart returned 0 HTTP/1.1 200'),
                      ('adid', 'ADIProvisioningEnd() failed with code: -43004. HTTP status:200'),
                      ('appleaccountd', 'statusCode=503 connection interrupted'))
        start, end, other = obs['first_records']
        self.assertEqual((start['context'], end['context']), (['adi-start'], ['adi-end']))
        self.assertEqual(set(start['signals']), {'http-2xx', 'status-zero'})
        self.assertEqual(set(end['signals']), {'http-2xx', 'status-minus-43004'})
        self.assertEqual(other['signals'], ['xpc-lost'])
        for key in ('server_material', 'persistent_write', 'account_success'):
            self.assertEqual(obs[key], 'unobserved')

    def test_ambiguous_rows(self):
        obs = details(('akd', 'ADIProvisioningEnd'), ('adid', 'code=-43004'),
                      ('akd', 'ADIProvisioningStart error -43004 ADIProvisioningEnd'),
                      ('akd', 'ADIProvisioningEnd status=-430040'),
                      ('akd', 'ADIProvisioningEnd returned 0.67'),
                      ('akd', 'ADIProvisioningEnd\nstatus=-43004 HTTP 503'),
                      ('adid', 'ADIProvisioningEnd() failed with error -43004 keychain'),
                      ('akd', 'ADIProvisioningEnd HTTP 200 HTTP/2 503 result=-43004'))
        counts = obs['counts']
        self.assertFalse(any('/signal/status-' in k or '/signal/http-' in k for k in counts))
        self.assertEqual(counts['akd/signal/multiple-http-classes'], 1)
        self.assertEqual(counts['adid/signal/unassigned-code'], 1)
        self.assertFalse(any(row['signals'] for row in obs['first_records'][:1]))

    def test_different_services_and_privacy(self):
        obs = details(('jetpackassetd', 'JetPackAsset not found statusCode=404 id=PRIVATE'),
                      ('AppStore', 'JetPackCache permission denied secret=HIDDEN'),
                      ('dasd', 'CoreML missing /private/example'),
                      ('adid', 'ADIProvisioningEnd: opaque -43004'),
                      ('timed', 'SNTP connection interrupted'),
                      ('apsd', 'apsConnection timed out'),
                      ('bird', 'CKErrorDomain'),
                      ('SpringBoard', 'ADIProvisioningEnd error=-43004'),
                      ('OTHER', 'ADIProvisioningEnd status=-43004'))
        for k in ('jetpackassetd/signal/http-4xx', 'jetpackassetd/signal/asset-missing',
                  'AppStore/signal/permission-denied', 'dasd/signal/resource-unavailable',
                  'adid/signal/unassigned-code', 'timed/time-sync', 'apsd/push', 'bird/cloud'):
            self.assertEqual(obs['counts'][k], 1, k)
        for text in ('PRIVATE', 'HIDDEN', '/private/', 'opaque', 'ADIProvisioningEnd', 'OTHER', 'SpringBoard'):
            self.assertNotIn(text, json.dumps(obs))

    def test_records_are_bounded(self):
        obj = APP['Observations']()
        obj.observe([], 'ADIProvisioningEnd')
        obj.observe('adid', None)
        obj.observe('adid', 'X' * (APP['LIMIT'] + 1))
        obj.observe('adid', 'ADIProvisioningEnd err' + ' ' * 50000 + '-8007')
        for _ in range(110):
            obj.observe('adid', 'ADIProvisioningEnd result=-8007')
        data = obj.result()
        self.assertEqual(len(data['first_records']), APP['LIMIT_EVENTS'])
        self.assertEqual(data['accepted'], 111)
        self.assertEqual(data['counts']['adid/signal/status-minus-8007'], 110)
        self.assertNotIn('observations', receipt(event('akd', 'timeout')))

    def test_adid_launch_policy(self):
        job = {'Label': 'com.apple.adid', 'ProgramArguments': ['/usr/libexec/adid'],
               'UserName': 'mobile', 'GroupName': 'mobile', 'com.apple.security.system-container': True,
               'RunAtLoad': False, 'KeepAlive': {'Crashed': True}, 'EnablePressuredExit': True}
        self.assertEqual(JOB(job)['state_persistence'], 'unobserved')
        for k, v in [('Program', '/bin/false'), ('GroupName', 'root'), ('RunAtLoad', 0), ('KeepAlive', True),
                     ('KeepAlive', {'Crashed': 1}), ('KeepAlive', {'Crashed': True, 'Other': True}),
                     ('com.apple.security.system-container', False), ('EnablePressuredExit', False)]:
            with self.subTest(key=k), self.assertRaises(ValueError):
                JOB({**job, k: v})

    def test_recovery_and_endpoint_scope(self):
        self.assertEqual(set(INVENTORY['GROUPS']['account_recovery'].split()), {
            'cdpd', 'SecureBackupDaemon', 'protectedcloudstorage.protectedcloudkeysyncing'})
        endpoints = INVENTORY['ENDPOINTS']
        for label, names in {
            'cdpd': 'cdp.daemon',
            'SecureBackupDaemon': 'SecureBackupDaemon SecureBackupDaemon.concurrent',
            'protectedcloudstorage.protectedcloudkeysyncing': 'protectedcloudstorage.protectedcloudkeysyncing',
            'appleidsetupd': 'appleidsetup.xpc appleidsetupd.setup.xpc',
            'appleaccountd': 'aa.daemon.xpc aa.identity.xpc aa.accountService.xpc aps.appleaccountd',
            'trustd': 'trustd', 'dasd': 'duetactivityscheduler'
        }.items():
            self.assertEqual(set(endpoints[label].split()), set(names.split()), label)
        obs = details(*[(p, 'keychain operation') for p in
                        ('cdpd', 'com.apple.sbd', 'ProtectedCloudKeySyncing')])
        self.assertEqual(obs['accepted'], 3)
        self.assertEqual(obs['persistent_write'], 'unobserved')

    def test_disabled_or_malformed_mach_endpoint(self):
        check = INVENTORY['declared_endpoints']
        for value in (True, {'ResetAtClose': True}):
            self.assertEqual(check('adid', {'MachServices': {'com.apple.adid': value}}), ['com.apple.adid'])
        for value in [False, None, 0, 1, 'yes', []]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                check('adid', {'MachServices': {'com.apple.adid': value}})
        for fake in [{}, {'MachServices': ['com.apple.adid']}]:
            with self.assertRaises(ValueError):
                check('adid', fake)

    def test_status_code_boundaries(self):
        values = ['503.1', '30277', '2xx', '500ab', '10000', '010', '800']
        for status in values:
            with self.subTest(status=status):
                row = details(('akd', 'ADIProvisioningEnd HTTP status=' + status))['first_records'][0]
                self.assertEqual(row['signals'], [])

    def test_sensitive_cli_options_require_exact_names(self):
        for script, flag in ((APP, '--paired-s=20'), (CLOCK, '--advance')):
            fn = script['main']
            with patch.object(sys, 'argv', ['test', flag]), redirect_stderr(io.StringIO()), \
                 patch.object(script['asyncio'], 'run') as invoke:
                with self.assertRaises(SystemExit) as stop:
                    fn()
                self.assertEqual(stop.exception.code, 2)
                invoke.assert_not_called()


class ClockTest(unittest.IsolatedAsyncioTestCase):
    now = 1798500000.0

    def test_invalid_reply_or_clock_jump(self):
        for value in (True, '123', None, float('nan'), float('inf'), 1):
            with self.assertRaises(ValueError):
                CLOCK['elapsed'](self.now, value, self.now, 0)
        for start, end, rtt in ((1, 0, 0.1), (0, 1, 1), (0, 1, 0.1), (0, 0, -0.1)):
            with self.assertRaises(ValueError):
                CLOCK['elapsed'](self.now+start, self.now, self.now+end, rtt)
        self.assertAlmostEqual(CLOCK['elapsed'](self.now, self.now+1, self.now+0.2, 0.2), 0.9, places=5)

    def test_only_the_expected_counter_layout(self):
        props = {'ShengMotion': bytes(76), 'ShengMotionDetail': bytes(112),
                 'ShengMotionDelivery': b'\x01'+bytes(99)}
        self.assertTrue(CLOCK['target_ok'](props))
        for v in [None, {}, {**props, 'ShengMotionDetail': 'a'*112}, {**props, 'ShengMotion': bytes(75)},
                  {**props, 'ShengMotionDelivery': bytes(100)}]:
            self.assertFalse(CLOCK['target_ok'](v))

    async def probe(self, offsets, write=False, result=None, kind=float):
        times = [kind(self.now+x) if type(x) in (float, int) else x for x in offsets]
        request = AsyncMock(return_value=result)
        if isinstance(result, Exception):
            request.side_effect = result
        client = SimpleNamespace(get_value=AsyncMock(side_effect=times), label='test',
                                 service=SimpleNamespace(send_recv_plist=request))
        fake_clock = SimpleNamespace(time=lambda: self.now, monotonic=lambda: 5.0)
        function = CLOCK['measure']
        with patch.dict(function.__globals__, time=fake_clock), patch.object(CLOCK['asyncio'], 'sleep', AsyncMock()):
            info = await function(client, write)
        self.assertTrue(all(c.kwargs == {'key': CLOCK['KEY']} for c in client.get_value.await_args_list))
        return info, client

    async def test_default_has_no_write(self):
        info, client = await self.probe([-969, -968, -969])
        self.assertEqual(info['before']['tablet_minus_mac_s'], -969)
        self.assertEqual(info['write'], 'not-requested')
        client.service.send_recv_plist.assert_not_awaited()

    async def test_race_bounds_and_uncertain_readings(self):
        for skew in (-86401, -15, 0, 900):
            info, client = await self.probe([skew]*3, True)
            self.assertEqual(info['write'], 'outside-forward-window')
            client.service.send_recv_plist.assert_not_awaited()
        info, client = await self.probe([-969]*3 + [0], True)
        self.assertEqual(info['write'], 'clock-changed')
        client.service.send_recv_plist.assert_not_awaited()
        with self.assertRaises(ValueError):
            await self.probe([-969, -969, 0], True)

    async def test_success_requires_readback(self):
        for kind in (int, float):
            info, client = await self.probe([-969]*4+[0]*3, True, {'Request': 'SetValue'}, kind)
            client.service.send_recv_plist.assert_awaited_once_with(
                dict(Label='test', Request='SetValue', Key=CLOCK['KEY'], Value=kind(self.now)))
            self.assertIs(type(client.service.send_recv_plist.await_args.args[0]['Value']), kind)
            self.assertEqual(info['write'], 'acknowledged')
            self.assertTrue(info['observed_alignment'])
            self.assertEqual(info['sign_in'], 'untested')
            self.assertEqual(info['survives_restart'], 'untested')
        info, _ = await self.probe([-969]*7, True, {'Request': 'SetValue'})
        self.assertFalse(info['observed_alignment'])

    async def test_rejected_and_lost_responses(self):
        info, client = await self.probe([-969]*7, True, {'Error': 'Rejected'})
        self.assertEqual(info['write'], 'not-accepted')
        self.assertFalse(info['observed_alignment'])
        client.service.send_recv_plist.assert_awaited_once()
        info, client = await self.probe([-969]*4+[TimeoutError()], True, TimeoutError())
        self.assertEqual(info['write'], 'outcome-unknown')
        self.assertIsNone(info['observed_alignment'])
        client.service.send_recv_plist.assert_awaited_once()

    async def test_missing_or_mismatched_reply_is_inconclusive(self):
        for reply in [None, {}, {'Request': 'GetValue'}, {'Request': 'SetValue', 'Result': 'Unknown'},
                      ConnectionResetError()]:
            with self.subTest(reply=reply):
                info, client = await self.probe([-969]*4, True, reply)
                self.assertEqual(info['write'], 'outcome-unknown')
                self.assertIsNone(info['observed_alignment'])
                client.service.send_recv_plist.assert_awaited_once()
                self.assertEqual(client.get_value.await_count, 4)


class PairedFixture(unittest.IsolatedAsyncioTestCase):
    """Inject all paired services. These tests cannot initiate a USB session."""
    async def test_paired_observer_reduces_data_even_on_disconnect(self):
        client = SimpleNamespace(close=AsyncMock())
        fake_clock = SimpleNamespace(
            target_ok=lambda x: x == 'expected',
            sample=AsyncMock(side_effect=[({'tablet_minus_mac_s': -42}, int), TimeoutError()]))
        connect = AsyncMock(return_value=client)

        async def stream():
            yield SimpleNamespace(filename='/s/akd', message='ADIProvisioningEnd result=-43004 HIDDEN')
            yield SimpleNamespace(filename='/s/sheng-selfcheck', message='layout-v1 visible=ff missing=00 denied=00 other=00')
            yield SimpleNamespace(filename='/s/sheng-selfcheck', message='parents-v2 visible=1f missing=00 denied=20 links=00 other=00')
            yield SimpleNamespace(filename='/s/UNRELATED', message='keychain HIDDEN')
            raise ConnectionError('PRIVATE')

        @asynccontextmanager
        async def trace(c):
            self.assertIs(c, client)
            yield SimpleNamespace(
                get_pid_list=AsyncMock(return_value={'Payload': {
                    '20': {'ProcessName': 'akd'}, '40': {'ProcessName': 'HIDDEN'}}}),
                syslog=stream)

        @asynccontextmanager
        async def diagnostics(c):
            self.assertIs(c, client)
            yield SimpleNamespace(ioregistry=AsyncMock(return_value='expected'))

        modules = {
            # A stale import path must fail the fixture before any USB enumeration.
            'pymobiledevice3.lockdown': None,
            'pymobiledevice3.usbmux': None,
            'sheng.sheng_perf': SimpleNamespace(connect=connect),
            'sheng.sheng_account_clock': fake_clock,
            'pymobiledevice3.services.os_trace': SimpleNamespace(OsTraceService=trace),
            'pymobiledevice3.services.diagnostics': SimpleNamespace(DiagnosticsService=diagnostics),
        }
        with patch.dict(sys.modules, modules):
            result = await APP['paired_summary'](5)
            self.assertEqual(result['seen_at_start'], ['akd'])
            self.assertEqual(sum(result['startup'].values()), 8)
            self.assertEqual(result['parents']['system-daemon-parent/denied'], 1)
            self.assertEqual(sum(result['parents'].values()), 6)
            self.assertFalse(result['layout_errors'])
            self.assertEqual(result['capture'], 'interrupted')
            self.assertEqual(result['observations']['counts']['akd/signal/status-minus-43004'], 1)
            self.assertIsNone(result['clock_after'])
            self.assertFalse(result['hardware_verified'])
            self.assertNotRegex(json.dumps(result), 'PRIVATE|HIDDEN|UNRELATED|/s/')
            client.close.assert_awaited_once()
            fake_clock.target_ok = lambda x: False
            with self.assertRaisesRegex(ValueError, 'unexpected tablet'):
                await APP['paired_summary'](5)
            self.assertEqual(client.close.await_count, 2)
            self.assertEqual(fake_clock.sample.await_count, 2)
            fake_clock.target_ok = lambda x: True
            fake_clock.sample = AsyncMock(return_value=({'tablet_minus_mac_s': 0}, int))
            with patch.object(sys, 'path', [str(SCRIPTS), *sys.path]), redirect_stderr(io.StringIO()):
                report = await APP['paired_summary'](5, 'account')
            self.assertEqual(report['seen_at_end'], ['akd'])
            self.assertEqual(report['capture'], 'interrupted')
            self.assertEqual(report['observations']['focus']['signals']['akd/status-minus-43004'], 1)
            self.assertNotRegex(json.dumps(report), 'PRIVATE|HIDDEN|UNRELATED|/s/')


class FeatureCapture(unittest.TestCase):
    def observe(self, focus, *rows):
        stream = io.BytesIO(b''.join(event(p, m) + b'\n' for p, m in rows))
        with patch.object(sys, 'path', [str(SCRIPTS), *sys.path]):
            report = APP['classify'](stream, focus=focus)
        return report['observations']['focus']

    def test_early_noise_and_tail(self):
        obs = self.observe('store', *([('SpringBoard', 'timeout')] * 155),
                           *([('appstored', 'cache')] * 80),
                           ('jetpackassetd', 'JetPackAsset not found HTTP/2 404'),
                           ('appstored', 'NSURLErrorDomain Code=-1004'))
        self.assertEqual(obs['records'], {'appstored': 81, 'jetpackassetd': 1})
        self.assertEqual(obs['omitted'], 65)
        self.assertEqual(len(obs['events']), 17)
        self.assertIn('cannot-connect', obs['events'][-1]['labels'])
        self.assertIn('http-404', obs['events'][-2]['labels'])
        self.assertIn('asset-missing', obs['events'][-2]['labels'])
        self.assertEqual(obs['signals']['appstored/cache'], 80)
        self.assertEqual(obs['events'][-1]['order'], 82)

    def test_midstream_signals_survive_eviction_without_inferring_a_cause(self):
        noise = [('akd', 'cache')] * 12
        obs = self.observe('store', *noise,
                           ('akd', 'ADIProvisioningEnd failed for operation ABC error -43004'),
                           ('AppStore', 'HTTP/2 401'),
                           ('akd', 'error -43004'),
                           ('akd', 'error -43004.5 and X-43004 and -430040'),
                           ('AppStore', 'AMSErrorDomain Code=1 media token request timeout'),
                           *noise)
        self.assertEqual(obs['first_last_order']['akd/mentions-minus-43004'], [13, 15])
        self.assertEqual(obs['first_last_order']['akd/adi-end-error-mention'], [13, 13])
        self.assertEqual(obs['first_last_order']['AppStore/http-401'], [14, 14])
        self.assertEqual(obs['signals']['akd/unassigned-code'], 1)
        self.assertEqual(obs['signals']['AppStore/media-token-mention'], 1)
        self.assertNotIn('akd/status-minus-43004', obs['signals'])
        self.assertFalse(any(e['order'] == 13 for e in obs['events']))
        self.assertNotIn('ABC', json.dumps(obs))

    def test_media_and_directory_mentions_remain_independent(self):
        obs = self.observe('store',
            ('akd', 'sandbox has no temporary directory'),
            ('akd', 'access denied /var/mobile/Containers/Temp/XSECRET'),
            ('jetpackassetd', '/private/var/mobile/Containers/Data/InternalDaemon/PRIVATE/JetPackCache'),
            ('containermanagerd', '/private/var/containers/Data/InternalDaemon missing'),
            ('AppStore', 'AMSErrorDomain Code=1 timeout'),
            ('AppStore', 'AMSErrorDomain Code=306 statusCode=401'),
            ('AppStore', 'AMSErrorDomain Code=203'),
            ('AppStore', 'AMSErrorDomain Code=306.7 AMSErrorDomain Code=10'),
            ('AppStore', 'AMSErrorDomain Code=307 NSPOSIXErrorDomain Code=306'),
            ('AppStore', '/var/mobile/Containers/TempBackup /var/containers/Data/InternalDaemon.tmp'),
            ('AppStore', '/fake/var/mobile/Containers/Temp /private/var/containers/Data/InternalDaemonXYZ'))
        for sig in ('akd/no-temporary-directory', 'akd/seed-temp', 'jetpackassetd/seed-mobile-daemon',
                    'containermanagerd/seed-system-daemon', 'AppStore/http-401',
                    'AppStore/media-code-1', 'AppStore/media-code-203', 'AppStore/media-code-306'):
            self.assertEqual(obs['signals'][sig], 1)
        self.assertFalse(any(k.startswith('AppStore/seed-') for k in obs['signals']))
        self.assertNotIn('seed-temp', obs['events'][0]['labels'])
        self.assertNotRegex(json.dumps(obs), r'XSECRET|PRIVATE|/var/|307|306\.7')

    def test_no_data_or_implicit_success(self):
        obs = self.observe('account',
            ('akd', 'ADIProvisioningEnd returned 0 HTTP 200 token=SECRET payload=NEVER'),
            ('adid', 'ADIProvisioningEnd code=-43004 user=private@example.com'),
            ('securityd', 'NSOSStatusErrorDomain Code=-12743 account=UNRELATED'),
            ('accountsd', 'password=XXXX 937146 token=TOKEN statusCode=888'),
            ('akd', 'NSURLErrorDomain Code=-1204 <secret> /folder/else'),
            ('akd', 'two-factor key=123456\nHTTP 404'),
            ('akd', 'error' * 2000),
            ('unused', 'NSCocoaErrorDomain Code=4099'))
        self.assertEqual(obs['outcome'], 'unverified')
        self.assertEqual(obs['skipped'], 2)
        self.assertNotRegex(json.dumps(obs), 'SECRET|NEVER|example|12743|UNRELATED|XXXX|937146|TOKEN|'
                            '888|secret|folder|123456|unused|http-404')
        self.assertEqual(obs['signals']['adid/status-minus-43004'], 1)
        self.assertEqual(obs['signals']['akd/certificate-not-yet-valid'], 1)
        self.assertEqual(obs['signals']['akd/status-zero'], 1)

    def test_connection_endpoint_attribution(self):
        obs = self.observe('store',
            ('AppStore', 'connection invalidated com.apple.appstorecomponentsd.xpc'),
            ('appstored', 'XPC_ERROR_CONNECTION_INTERRUPTED com.apple.jetpackassetd.xpc'),
            ('AppStore', 'com.apple.appstorecomponentsd.xpc is ready'),
            ('appstored', 'connection interrupted com.apple.appstorecomponentsd.xpc.suffix'),
            ('appstored', 'connection interrupted com.apple.apsd com.apple.bird'),
            ('jetpackassetd', 'cache NSPOSIXErrorDomain Code=13'))
        signals = obs['signals']
        for key in ('AppStore/mentions-appstorecomponentsd', 'appstored/mentions-jetpackassetd',
                    'appstored/multiple-services', 'jetpackassetd/file-denied'):
            self.assertEqual(signals[key], 1)
        self.assertNotIn('appstored/mentions-appstorecomponentsd', signals)
        self.assertNotIn('appstored/mentions-apsd', signals)
        self.assertNotIn('com.apple', json.dumps(obs))

    def test_code_scopes_and_http(self):
        obs = self.observe('store', ('AppStore', 'NSCocoaErrorDomain Code=-1003 statusCode=401'),
                           ('AppStore', 'NSURLErrorDomain Code=-10030 http 5032'),
                           ('jetpackassetd', 'HTTP/1.1 403 HTTP 200'),
                           ('appstored', 'statusCode: 213'),
                           ('appstored', 'AMSErrorDomain Code=123456'))
        labels = obs['signals']
        self.assertNotIn('AppStore/host-not-found', labels)
        self.assertNotIn('AppStore/http-503', labels)
        self.assertEqual(labels['AppStore/http-401'], 1)
        self.assertEqual(labels['jetpackassetd/http-multiple'], 1)
        self.assertEqual(labels['appstored/http-2xx'], 1)
        self.assertNotRegex(json.dumps(obs), '123456|213|10030')

    def test_scope_and_backwards_compatibility(self):
        obs = self.observe('cloud', ('bird', 'CKErrorDomain'), ('AppStore', 'timeout'),
                           ('cloudd', 'HTTP 503'), ('trustd', 'TLS handshake failed'))
        self.assertEqual(set(obs['records']), {'bird','cloudd','trustd'})
        self.assertNotIn('focus', details(('akd', 'auth')))
        obs = self.observe('push', ('apsd', 'apsConnection interrupted'), ('AppStore', 'failed'))
        self.assertEqual(set(obs['records']), {'apsd'})

    def test_known_services_are_declared(self):
        focus = runpy.run_path(str(SCRIPTS/'sheng/sheng_service_focus.py'))
        self.assertTrue(set(focus['SUPPORT']).issubset(APP['INDEX']))
        for service, keys in focus['ENDPOINTS'].items():
            self.assertTrue(set(keys.split()).issubset(INVENTORY['ENDPOINTS'][service].split()))


if __name__ == '__main__':
    unittest.main()
