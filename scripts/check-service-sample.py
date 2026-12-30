#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Summarize an NDJSON stream or a paired USB session. Retain fixed labels, counts and clock offsets."""
import argparse
import asyncio
from collections import Counter
import json
import logging
import os
from pathlib import Path
import re
import sys

GROUPS = {
    'framework': 'runningboardd lsd SpringBoard backboardd containermanagerd dasd',
    'clock': 'timed',
    'network': 'trustd mDNSResponder nsurlsessiond networkserviceproxy wifid nehelper configd',
    'account': 'appleidsetupd akd accountsd adid appleaccountd securityd mobileactivationd cdpd com.apple.sbd ProtectedCloudKeySyncing',
    'store': 'AppStore appstored amsaccountsd amsengagementd appstorecomponentsd itunesstored storekitd installd',
    'assets': 'jetpackassetd mobileassetd',
    'cloud': 'cloudd bird fileproviderd cloudphotod contactsd calaccessd dataaccessd',
    'notifications': 'apsd identityservicesd usernotificationsd',
    'startup': 'sheng-selfcheck sheng-store-start',
}
INDEX = {n: group for group, s in GROUPS.items() for n in s.split()}
# Only fixed signals. Neither a phase name nor the presence of a process indicates success.
SIGNALS = {
    'adi-start-mention': r'\bADIProvisioningStart\b',
    'adi-end-mention': r'\bADIProvisioningEnd\b',
    'specific-error-43004': r'(?<![\w.])-43004(?!\w|\.\d)',
    'two-factor-mention': r'\b(two.factor|second.factor|AKSecondFactorAlert)\b',
    'keychain-mention': r'\b(keychain|SecItemAdd|SecItemCopyMatching)\b',
    'xpc-lost': r'\b(connection (?:invalidated|interrupted)|XPC_ERROR_CONNECTION_INVALID|XPC_ERROR_CONNECTION_INTERRUPTED)\b',
    'transport-error': r'NSURLErrorDomain|kCFErrorDomainCFNetwork',
    'tls-error': r'certificate (?:has expired|invalid|is not yet valid)|(?:SSL|TLS) handshake (?:failed|error)',
    'timeout': r'\b(timed out|timeout)\b',
    'permission-denied': r'\b(permission denied|operation not permitted|EPERM|EACCES)\b',
    'asset-cache-mention': r'JetPackCache|app\.jetpack|JetPackAsset',
    'container-mention': r'InternalDaemon|AppGroup|container lookup',
    'cloudkit-error': r'\b(CKErrorDomain|CKInternalErrorDomain)\b',
    'push-registration-mention': r'\b(registerForRemoteNotifications|didRegisterForRemoteNotifications|apsConnection)\b',
}
MATCH = {k: re.compile(v, re.IGNORECASE) for k, v in SIGNALS.items()}
LAYOUT = re.compile(r'\blayout-v1 visible=([0-9a-f]{2}) missing=([0-9a-f]{2}) denied=([0-9a-f]{2}) other=([0-9a-f]{2})\b')
PATHS = ('catalogue', 'media-resource', 'second-factor-ui', 'app-parent', 'daemon-parent',
         'extension-parent', 'group-parent', 'temporary-parent')
STATES = ('visible', 'missing', 'denied', 'other')
PARENT_LAYOUT = re.compile(
    r'\bparents-v2 visible=([0-9a-f]{2}) missing=([0-9a-f]{2}) denied=([0-9a-f]{2}) '
    r'links=([0-9a-f]{2}) other=([0-9a-f]{2})\b')
PARENT_PATHS = (*PATHS[3:], 'system-daemon-parent')
PARENT_STATES = ('visible', 'missing', 'denied', 'link', 'other')
TEMP_LAYOUT = re.compile(
    r'(?:sheng-selfcheck )?temp-v1 mobile=([01]) dirs=([0-9a-f]{2}) rwx=([0-9a-f]{2}) '
    r'owner=([0-9a-f]{2}) group=([0-9a-f]{2}) missing=([0-9a-f]{2}) denied=([0-9a-f]{2}) '
    r'links=([0-9a-f]{2}) other=([0-9a-f]{2})')
TEMP_NAMES = ('mobile-tmp', 'shared-tmp', 'mobile-container-temp', 'system-container-temp',
              'mobile-container-root', 'system-data-root', 'mobile-internal-daemons', 'mobile-caches')
LIMIT = 1 << 20
TYPE_NAMES = ('store', 'apple-id', 'apple-account', 'sso', 'cloudkit')
TYPE_STATES = ('match', 'unseen', 'different', 'failed')
TYPE_REPORT = re.compile(
    r'(?:sheng-selfcheck )?types-v1 (?:skipped|round=([12]) (?:timeout|'
    r'match=([0-9a-f]{2}) unseen=([0-9a-f]{2}) different=([0-9a-f]{2}) failed=([0-9a-f]{2})))')


def type_labels(message):
    # Every bit must describe exactly one caller-visible result. Never infer
    # a missing account or missing database from a caller's view.
    match = TYPE_REPORT.fullmatch(message)
    if not match:
        raise ValueError('invalid account type report')
    if match[1] is None:
        return 'skipped', ('identity-mismatch',)
    prefix = 'round' + match[1]
    if match[2] is None:
        return prefix, (prefix + '/timeout',)
    masks = tuple(int(n, 16) for n in match.groups()[1:])
    if any(m >> len(TYPE_NAMES) for m in masks) or any(
            sum((m >> bit) & 1 for m in masks) != 1 for bit in range(len(TYPE_NAMES))):
        raise ValueError('invalid account type mask')
    return prefix, tuple(prefix + '/' + name + '/' + state
                         for bit, name in enumerate(TYPE_NAMES)
                         for state, mask in zip(TYPE_STATES, masks, strict=True) if mask & (1 << bit))


def temporary_labels(message):
    """No string or numeric field from the message is retained verbatim."""
    match = TEMP_LAYOUT.fullmatch(message)
    if not match:
        raise ValueError('bad temporary parent event')
    mobile, dirs, rwx, owner, group, missing, denied, links, other = (int(n, 16) for n in match.groups())
    states = (dirs, missing, denied, links, other)
    if (rwx | owner | group) & ~dirs or any(
            sum((mask >> i) & 1 for mask in states) != 1 for i in range(len(TEMP_NAMES))):
        raise ValueError('bad parent mask')
    if not mobile:
        return ('observer/identity-mismatch',)
    labels = ['observer/mobile']
    for n, name in enumerate(TEMP_NAMES):
        bit = 1 << n
        state = next(k for k, mask in zip(PARENT_STATES, states, strict=True) if bit & mask)
        labels.append(name + '/' + state)
        if bit & dirs:
            labels.extend((name + ('/rwx' if bit & rwx else '/rwx-unavailable'),
                           name + ('/owner-mobile' if bit & owner else '/other-owner'),
                           name + ('/group-mobile' if bit & group else '/other-group')))
    return tuple(labels)


STORE_OUTCOMES = ('has-storefront','no-network','incomplete-types','no-storefront',
                  'framework-error','deadline','missing-provider','wrong-context')


def store_labels(message):
    """Only fixed labels. A known region cannot certify sign-in or the Store UI."""
    if message == 'sheng-store L1 linked':
        return ['linked']
    m = re.fullmatch(r'sheng-store L1 done=([0-7]) round=([0-3]) types=(0|[1-9]|[12][0-9]|3[01])', message)
    if not m:
        raise ValueError('unrecognized outcome')
    result, n, mask = map(int, m.groups())
    if ((not n and (mask or result not in (1,4,5,7))) or
        (result in (0,3) and (mask & 3) != 3) or (result == 2 and (mask & 3) == 3) or
        (result in (6,7) and mask)):
        raise ValueError('inconsistent outcome')
    return ['result/' + STORE_OUTCOMES[result], 'round/' + str(n)] + [
        'type/' + label for bit, label in enumerate(TYPE_NAMES) if mask & (1 << bit)]


class Startup:
    """Keep legacy samples separate. Neither a denied nor an absent report means missing."""
    def __init__(self):
        self.legacy = Counter()
        self.parents = Counter()
        self.temporary = Counter()
        self.types = Counter()
        self.store = Counter()
        self.type_rounds = set()
        self.errors = Counter()

    def observe(self, name, message):
        if name == 'sheng-store-start':
            if not isinstance(message, str) or not message.startswith('sheng-store L1 '):
                return
            try:
                labels = store_labels(message)
                if (labels[0] in self.store or
                    (labels[0].startswith('result/') and any(k.startswith('result/') for k in self.store))):
                    raise ValueError('duplicate startup')
                self.store.update(labels)
            except ValueError:
                self.errors['invalid-store-start'] += 1
            return
        if name != 'sheng-selfcheck' or not isinstance(message, str) or len(message) > 512:
            return
        if 'types-v1' in message:
            try:
                key, labels = type_labels(message)
            except ValueError:
                self.errors['invalid-types'] += 1
                return
            if (key in self.type_rounds or 'skipped' in self.type_rounds
                    or (key == 'skipped' and self.type_rounds)
                    or ('round1/timeout' in self.types and key == 'round2')
                    or ('round1/timeout' in labels and 'round2' in self.type_rounds)):
                self.errors['conflicting-types'] += 1
                self.types.clear()
            elif not self.errors['conflicting-types']:
                self.type_rounds.add(key)
                self.types.update(labels)
            return
        if 'temp-v1' in message:
            try:
                self.temporary.update(temporary_labels(message))
            except ValueError:
                self.errors['invalid-temporary'] += 1
            return
        for tag, expr, paths, states, counts, error in (
                ('layout-v1', LAYOUT, PATHS, STATES, self.legacy, 'invalid-layout'),
                ('parents-v2', PARENT_LAYOUT, PARENT_PATHS, PARENT_STATES, self.parents, 'invalid-parents')):
            if tag not in message:
                continue
            matches = expr.findall(message)
            if ('\n' in message or '\r' in message or len(matches) != 1
                    or message.count('layout-v1') + message.count('parents-v2') != 1):
                self.errors[error] += 1
                continue
            masks = [int(x, 16) for x in matches[0]]
            if (any(n >> len(paths) for n in masks)
                    or any(sum((n >> i) & 1 for n in masks) != 1 for i in range(len(paths)))):
                self.errors[error] += 1
                continue
            for i, path in enumerate(paths):
                counts[path + '/' + next(state for state, n in zip(states, masks) if n & (1 << i))] += 1


# Additional output is opt-in. All emitted values belong to fixed vocabularies.
PHASE = {
    'adi-start': MATCH['adi-start-mention'],
    'adi-end': MATCH['adi-end-mention'],
    'second-factor': MATCH['two-factor-mention'],
    'keychain': MATCH['keychain-mention'],
    'jetpack': MATCH['asset-cache-mention'],
    'container': MATCH['container-mention'],
    'push': MATCH['push-registration-mention'],
    'cloud': MATCH['cloudkit-error'],
    'time-sync': re.compile(r'\b(?:NTP|SNTP|network time|settimeofday|updateSystemTime)\b', re.I),
    'model-resource': re.compile(r'\b(?:freezer_app_ranking_model|MLModel|CoreML)\b', re.I),
}
# Keep each match local. Large gaps, newlines and repeated phases are ambiguous.
ADI_RESULT = re.compile(
    r'\bADIProvisioning(Start|End)\b(?:\(\))?[ \t]{0,12}(?:(?:return(?:ed)?|result|status|'
    r'failed(?: with)?|error|err|code)\b[ \t]{0,12}(?:[:=][ \t]{0,12})?){1,2}'
    r'(-43004|-8007|0)(?!\w|\.\d)', re.I)
HTTP_STATUS = re.compile(
    r'\b(?:HTTP(?:/\d(?:\.\d)?)?(?:[ \t]{1,8}status(?:[ \t]{0,8}code)?)?|statusCode)\b'
    r'(?:[ \t]{0,8}[:=][ \t]{0,8}|[ \t]{1,8})([1-5])[0-9]{2}\b(?!\.\d)', re.I)
KNOWN_CODES = {'-43004': 'status-minus-43004', '-8007': 'status-minus-8007', '0': 'status-zero'}
ERROR_MARKERS = ('permission-denied', 'tls-error', 'transport-error', 'xpc-lost', 'timeout', 'cloudkit-error')
LIMIT_EVENTS = 96


class Observations:
    """Only relate fields in one log row. Adjacent records may be concurrent operations."""
    def __init__(self, focus=None):
        self.focus = None
        if focus is not None:
            from sheng_service_focus import Focus
            self.focus = Focus(focus, INDEX)
        self.totals = Counter()
        self.samples = []
        self.seen = 0

    def observe(self, name, message):
        if not isinstance(name, str) or name not in INDEX or not isinstance(message, str) or len(message) > LIMIT:
            return
        self.seen += 1
        original = message
        phases = [k for k, pattern in PHASE.items() if pattern.search(message)]
        flags = [k for k in ERROR_MARKERS if MATCH[k].search(message)]
        group = INDEX[name]
        if group != 'account':
            phases = [k for k in phases if k not in ('adi-start', 'adi-end', 'second-factor')]
        if group != 'clock' and 'time-sync' in phases:
            phases.remove('time-sync')
        if name != 'dasd' and 'model-resource' in phases:
            phases.remove('model-resource')
        # Match the name of the emitter, never a service mentioned in the text.
        if '\n' in message or '\r' in message:
            message = ''  # Never join a phase and a result across lines.
        if group in ('account', 'store', 'assets') and phases:
            classes = {hit[1] for hit in HTTP_STATUS.finditer(message)}
            if classes:
                flags.append('multiple-http-classes' if len(classes) > 1 else 'http-' + next(iter(classes)) + 'xx')
        if name == 'dasd' and 'model-resource' in phases:
            if re.search(r'\b(?:empty|missing|nil|null|ENOENT)\b', message, re.I):
                flags.append('resource-unavailable')
        if name == 'jetpackassetd' and 'jetpack' in phases and re.search(
                r'\b(?:not found|ENOENT|no such file or directory)\b', message, re.I):
            flags.append('asset-missing')
        if group == 'account' and any(x in phases for x in ('adi-start', 'adi-end')):
            hits = ADI_RESULT.findall(message)
            if len(hits) == 1 and len(phases) == 1 and len(re.findall(
                    r'\bADIProvisioning(?:Start|End)\b', message, re.I)) == 1:
                flags.append(KNOWN_CODES[hits[0][1]])
            elif hits or MATCH['specific-error-43004'].search(message):
                flags.append('unassigned-code')
        if self.focus:
            focused = flags
            if group == 'account' and MATCH['specific-error-43004'].search(message):
                focused = [*flags, 'mentions-minus-43004']
                if 'adi-end' in phases and re.search(r'\b(?:failed|failure)\b', message, re.I):
                    focused.append('adi-end-error-mention')
            self.focus.observe(name, original, phases, focused)
        if not phases and not flags:
            return
        row = dict(process=name, context=phases, signals=flags)
        key = name + '/' + ('+'.join(phases) or 'general')
        self.totals[key] += 1
        # Cap retained order but keep fixed per-process counts even on long streams.
        for flag in flags:
            self.totals[name + '/signal/' + flag] += 1
        if len(self.samples) < LIMIT_EVENTS:
            self.samples.append(row)

    def result(self):
        return dict(accepted=self.seen, counts=self.totals, first_records=self.samples,
                    limit=LIMIT_EVENTS, scope='same-record-only', server_material='unobserved',
                    persistent_write='unobserved', account_success='unobserved',
                    **(dict(focus=self.focus.result()) if self.focus else {}))


async def paired_summary(seconds, focus=None):
    """Use the existing paired session only. No setup changes or sign-in calls."""
    from pymobiledevice3.services.os_trace import OsTraceService
    from pymobiledevice3.services.diagnostics import DiagnosticsService
    from sheng_perf import connect
    from sheng_account_clock import sample, target_ok
    client = await asyncio.wait_for(connect(), 10)
    try:
        async with asyncio.timeout(8):
            async with DiagnosticsService(client) as diag:
                if not target_ok(await diag.ioregistry(name='product')):
                    raise ValueError('unexpected tablet')
        data = Observations(focus)
        layout = Startup()
        clock = (await sample(client))[0]
        status = 'ended'

        async def snapshot():
            async with asyncio.timeout(10):
                async with OsTraceService(client) as service:
                    listing = (await service.get_pid_list())['Payload']
                    return sorted({v.get('ProcessName') for v in listing.values()
                                   if isinstance(v, dict) and isinstance(v.get('ProcessName'), str)}
                                  & INDEX.keys())

        active = await snapshot()
        try:
            async with asyncio.timeout(seconds):
                async with OsTraceService(client) as service:
                    if focus:
                        print('Paired observer ready', file=sys.stderr, flush=True)
                    async for entry in service.syslog():
                        path = entry.filename
                        if isinstance(path, str):
                            name = os.path.basename(path)
                            data.observe(name, entry.message)
                            layout.observe(name, entry.message)
        except TimeoutError:
            status = 'elapsed'
        except Exception:
            status = 'interrupted'
        result = dict(schema=2, observations=data.result(), capture=status, clock_before=clock,
                      startup=layout.legacy, parents=layout.parents, temporary=layout.temporary,
                      account_types=layout.types, store_start=layout.store,
                      layout_errors=layout.errors,
                      seen_at_start=active, outcome='diagnostic-only', hardware_verified=False)
        if focus:
            try:
                result['seen_at_end'] = await snapshot()
            except Exception:
                result['seen_at_end'] = None
        try:
            result['clock_after'] = (await sample(client))[0]
        except Exception:
            result['clock_after'] = None
        return result
    finally:
        await client.close()


def classify(stream, *, details=False, focus=None):
    details = details or focus is not None
    observations = Observations(focus) if details else None
    counts = {name: Counter() for name in GROUPS}
    stats = Counter()
    layout = Startup()
    while True:
        line = stream.readline(LIMIT+1)
        if not line:
            break
        if len(line) > LIMIT:
            while line and not line.endswith(b'\n'):
                line = stream.readline(LIMIT+1)
            stats['oversize'] += 1
            continue
        try:
            obj = json.loads(line.decode('utf-8'))
        except (UnicodeDecodeError, ValueError, RecursionError):
            stats['malformed'] += 1
            continue
        if not isinstance(obj, dict):
            stats['ignored'] += 1
            continue
        raw = obj.get('processImagePath') or obj.get('process')
        msg = obj.get('eventMessage')
        if not isinstance(raw, str) or not isinstance(msg, str):
            stats['ignored'] += 1
            continue
        name = raw.rsplit('/', 1)[-1]
        if name not in INDEX:
            stats['ignored'] += 1
            continue
        if details:
            observations.observe(name, msg)
        stats['recognized'] += 1
        group = counts[INDEX[name]]
        group[name] += 1
        for key, pattern in MATCH.items():
            if pattern.search(msg):
                group[key] += 1
        layout.observe(name, msg)
    stats.update(layout.errors)
    return dict(schema=2 if details else 1, records=stats, groups=counts, startup=layout.legacy,
                parents=layout.parents, temporary=layout.temporary,
                account_types=layout.types, store_start=layout.store,
                **(dict(observations=observations.result()) if details else {}),
                outcome='diagnostic-only', hardware_verified=False)


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument('--out', type=Path, help='new private JSON file outside this checkout')
    p.add_argument('--details', action='store_true', help='correlate allowlisted signals within each input row')
    p.add_argument('--focus', choices=['account', 'store', 'cloud', 'push'],
                   help='include bounded per-service summaries and events, implies --details')
    p.add_argument('--paired-seconds', type=int, help='capture bounded paired USB events instead of stdin, 5 to 90 s')
    a = p.parse_args()
    if a.out and (a.out.resolve().is_relative_to(Path(__file__).resolve().parents[1]) or
                  a.out.exists() or a.out.is_symlink()):
        p.error('use a new private output outside the source checkout')
    if a.paired_seconds is not None:
        if not 5 <= a.paired_seconds <= 90:
            p.error('choose 5 to 90 seconds')
        logging.disable(logging.CRITICAL)  # Suppress device-library diagnostics on stderr.
        try:
            report = asyncio.run(paired_summary(a.paired_seconds, a.focus))
        except Exception:
            sys.exit('No verified USB session. No raw data was saved.')
    else:
        report = classify(sys.stdin.buffer, details=a.details, focus=a.focus)
    result = json.dumps(report, sort_keys=True, indent=2) + chr(10)
    if not a.out:
        sys.stdout.write(result)
        return
    os.umask(0o077)
    with a.out.open('x') as out:
        out.write(result)


if __name__ == '__main__':
    main()
