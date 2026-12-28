#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Reduce a user-supplied NDJSON log stream to fixed categories. No credentials, raw output or network."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import sys

GROUPS = {
    'framework': 'runningboardd lsd SpringBoard backboardd containermanagerd',
    'clock': 'timed',
    'network': 'trustd mDNSResponder nsurlsessiond networkserviceproxy wifid nehelper configd',
    'account': 'appleidsetupd akd accountsd adid appleaccountd securityd mobileactivationd',
    'store': 'AppStore appstored amsaccountsd amsengagementd appstorecomponentsd itunesstored storekitd installd',
    'assets': 'jetpackassetd mobileassetd',
    'cloud': 'cloudd bird fileproviderd cloudphotod contactsd calaccessd dataaccessd',
    'notifications': 'apsd identityservicesd usernotificationsd',
    'startup': 'sheng-selfcheck',
}
INDEX = {n: group for group, s in GROUPS.items() for n in s.split()}
# Only fixed signals. Neither a phase name nor the presence of a process indicates success.
SIGNALS = {
    'adi-start-mention': r'\bADIProvisioningStart\b',
    'adi-end-mention': r'\bADIProvisioningEnd\b',
    'specific-error-43004': r'(?<![0-9])-43004(?![0-9])',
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
LIMIT = 1 << 20


def classify(stream):
    counts = {name: Counter() for name in GROUPS}
    stats = Counter()
    layouts = Counter()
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
        stats['recognized'] += 1
        group = counts[INDEX[name]]
        group[name] += 1
        for key, pattern in MATCH.items():
            if pattern.search(msg):
                group[key] += 1
        if name != 'sheng-selfcheck':
            continue
        entry = LAYOUT.search(msg)
        if entry:
            masks = [int(x, 16) for x in entry.groups()]
            if not all(sum((n >> i) & 1 for n in masks) == 1 for i in range(8)):
                stats['invalid-layout'] += 1
                continue
            for i, tag in enumerate(PATHS):
                layouts[tag + '/' + next(state for state, n in zip(STATES, masks) if n & (1 << i))] += 1
    return dict(schema=1, records=stats, groups=counts, startup=layouts,
                outcome='diagnostic-only', hardware_verified=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path, help='new private JSON file outside this checkout')
    a = p.parse_args()
    result = json.dumps(classify(sys.stdin.buffer), sort_keys=True, indent=2) + '\n'
    if not a.out:
        sys.stdout.write(result)
        return
    if a.out.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
        p.error('keep local reports outside the source checkout')
    os.umask(0o077)
    with a.out.open('x') as out:
        out.write(result)


if __name__ == '__main__':
    main()
