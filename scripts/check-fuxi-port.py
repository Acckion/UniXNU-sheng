#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Reconcile the full Xiaomi 13 source inventory with the sheng J820AP target.

No downloads. Do not use a file count to infer feature parity. Unchanged code,
hardware substitutions, disabled features and tests remain separate in the index.
"""
from pathlib import Path
from collections import Counter
import argparse
import json
import subprocess

from fuxi import alignment

HERE = Path(__file__).resolve().parents[1]
CORE = 'e839161d2405ef2fcb4bea26ba72e6203aabc1bf'
METAL = alignment.RUNTIME
REF = alignment.TOP
DUAL = 'patches/ipados27-dual/'
XNU = 'patches/xnu-12377/'
EXACT = set('ArmCpu AppleKeyStoreState NativeIOA2Audio Ath12kWifi QcaBluetooth QcomDwc3 '
            'QcomIris ShengHidInput ShengUfs'.split())
LATER = {'Adreno740': '9bf91609', 'GopFramebuffer': '526b52c1', 'NativeMetal': METAL}
# RF01 links portable QSH clients from the device submodule through the
# display/HID build. It must not also enable the phone's full DSP component.
EMBEDDED = {'QcomQshSensors'}
SUBSTITUTES = {
    'AppleAuthStore': ('stock-services', 'docs/apple-services.md'),
    'FuxiCamera': ('unavailable', 'package/CameraProbe.cpp'),
    'FuxiFtsTouch': ('tablet', 'drivers/ShengNovatekTouch'),
    'QcomCs35l41Audio': ('tablet', 'package/AudioProbe.cpp'),
    'QcomDsiDcsDisplay': ('tablet', 'package/LegacyDisplayProbe.cpp'),
    'QcomPmicFlash': ('unavailable', 'docs/fuxi-port.md'),
    'QcomPmicHaptics': ('unavailable', 'docs/fuxi-port.md'),
    'QcomSdx70Baseband': ('phone-only', 'dts/sheng.dts'),
}
# The reference's 28 XNU diffs. Source equivalence and reverse-applicability
# are separate checks. Overlapping patches can prevent a clean reverse apply.
PATCH = {
    'amp-edge': ('same', XNU+'zzyf-sheng-amp.patch'),
    'edge-matrix': ('same', XNU+'zzzzzzzzzzz-sheng-edge-matrix.patch'),
    'cpu-sched-ccidx': ('same', XNU+'sheng-cpu-sched-ccidx.patch'),
    'edge-prime-cpu': ('same', DUAL+'fuxi-edge-prime-cpu.patch'),
    'perf-strip-dev-overhead': ('same', DUAL+'fuxi-perf-strip-dev-overhead.patch'),
    'window-memory-excluded-ranges': ('same', DUAL+'fuxi-window-memory-excluded-ranges.patch'),
    'cpu-idle': ('included', XNU+'zzye-sheng-cpu-idle.patch'),
    'psci-idle': ('included', XNU+'sheng-psci-idle.patch'),
    'dyld-pager-source-release': ('included', XNU+'vmwait-dyld-pager-source-release.patch'),
    'platform-sleep': ('tablet', XNU+'sheng-platform-sleep.patch'),
    'source-storage': ('tablet', 'scripts/build-sheng-dual-ufs.py'),
    'ios27-bringup': ('tablet', XNU+'zzzz-sheng-ipados27-bringup.patch'),
    'watchdog-policy': ('tablet', 'package/BootWatchdogPolicy.c'),
    'staged-apps-union': ('tablet', 'package/BootLog.c'),
    'wifi-launchd-cache': ('tablet', XNU+'sheng-wifi-launchd-cache.patch'),
    'bluetooth-runtime': ('tablet', XNU+'sheng-bluetooth-runtime.patch'),
    'dataprotect-create': ('tablet', 'package/BootWatchdogPolicy.c'),
    'jetsam-floor': ('adapted', DUAL+'fuxi-jetsam-floor.patch'),
    'virtual-timebase-24m': ('partial', DUAL+'fuxi-kernel-timebase.patch'),
    'cmcapture-v57-overlay': ('phone-only', 'package/CameraProbe.cpp'),
    'vt-kobj-grant': ('excluded', 'scripts/checks/check-tablet-io.py'),
    'adreno-sandbox': ('excluded', 'docs/tablet-graphics.md'),
    'vmm-present-proc-filter': ('excluded', 'docs/apple-services.md'),
    'jetpack-cache-sandbox': ('excluded', 'docs/apple-services.md'),
    'apple-auth-store-inject': ('stock-services', 'docs/apple-services.md'),
    'apple-auth-store-mount': ('stock-services', 'docs/apple-services.md'),
    'appsync-runtime': ('stock-services', 'docs/apple-services.md'),
    'appsync-user-trust': ('stock-services', 'docs/apple-services.md'),
}
SAME_FILE = {('package/'+n):('package/fuxi-wifi/'+n) for n in ('WifiStateMachine.h', 'WifiScanPolicy.h')}
SAME_FILE.update({('package/'+n):('package/'+n) for n in
                  ('WifiProtocol.h', 'tests/wifi_protocol_host.cpp', 'tests/wifi_state_machine_host.cpp')})
BOARD = {
    'FuxiAdc5Therm.h': 'package/ThermalProbe.cpp',
    'FuxiAudioCapture.h': 'package/AudioProbe.cpp',
    'FuxiButtonProbe.cpp': 'package/ButtonProbe.cpp',
    'FuxiHidButtons.cpp': 'package/ButtonProbe.cpp',
    'FuxiHidThermal.cpp': 'package/ThermalLevel.cpp',
    'FuxiHidThermal.h': 'package/ThermalPolicy.h',
    'FuxiMmRails.cpp': 'package/ShengPlatformPower.cpp',
    'FuxiMmRails.h': 'package/ShengPowerBus.h',
    'FuxiSleep.cpp': 'package/ShengSleep.cpp',
    'FuxiUvcProto.h': 'package/ShengUvcProto.h',
    'FuxiVirtualUvc.cpp': 'package/ShengVirtualUvc.cpp',
    'FuxiWifiGlue.c': 'package/ShengWifiControl.inc',
    'NetworkStackProbe.cpp': 'package/WifiNet.cpp',
    'ShengQrtr.h': 'package/ShengQrtr.c',
    'jb/FuxiDisplayWake.m': 'scripts/appsync/BacklightMode.m',
}
REFUSED = {'scripts/build-appsync.py', 'scripts/build-debug-ssh.py', 'package/jb/FuxiPasscode.m',
           'package/fuxi-sh.m'}


need = alignment.require
git = alignment.git
blob = alignment.blob


def target(path, entry):
    # Presence is insufficient: a pristine V57AP source can be intentionally
    # inactive, while a copy with a different path can be selected by sheng.
    if path in REFUSED:
        return 'excluded', 'docs/fuxi-port.md'
    if path == 'patches/apple-auth-store/fuxi-prefs.patch':
        return 'excluded', 'docs/apple-services.md'
    if path.startswith('patches/xnu/fuxi-'):
        return PATCH[Path(path).stem.removeprefix('fuxi-')]
    if path == 'patches/adreno740/cpu-table-replay.patch':
        return 'included', 'scripts/checks/check-tablet-gpu.py'
    if path == 'patches/darwinboot/01-entry-poc-clean.patch':
        return 'tablet', 'tools/dual-menu/menu.py'
    if path in SAME_FILE:
        return 'same', SAME_FILE[path]
    if path.startswith('package/') and path[8:] in BOARD:
        return 'tablet', BOARD[path[8:]]
    if path == 'package/SoftwareAesProbe.cpp':
        return 'adapted', 'package/SoftwareAES/SoftwareAesProbe.cpp'
    return entry['resolution'], entry['local_reference']


def matches_patch(repo, file):
    subprocess.run(['git', 'apply', '--no-index', '--reverse', '--check', str(file)], cwd=repo, check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fuxi', required=True, type=Path)
    p.add_argument('--unixnu', required=True, type=Path)
    p.add_argument('--metal', required=True, type=Path, help='independent NativeMetal runtime checkout')
    p.add_argument('--status', required=True, type=Path, help='resolved unixnu status JSON')
    p.add_argument('--tree', type=Path, required=True, help='compiled sheng tree')
    p.add_argument('--write', action='store_true', help='refresh the source index after review')
    opts = p.parse_args()
    fx = opts.fuxi.resolve(strict=True)
    need(git(opts.unixnu, 'rev-parse', 'HEAD') == CORE, 'unexpected core')
    need(git(opts.metal, 'rev-parse', 'HEAD') == METAL, 'unexpected runtime driver')
    report = json.loads(opts.status.read_text())
    inventory, children = alignment.audit(HERE, fuxi=fx, metal=opts.metal, report=report)
    board = report['board']
    need(board['os']['name'] == 'ipados-27.0.1-24A446' and board['board']['name'] == 'sheng',
         'wrong device or OS')
    selected = {e['id'] for e in report['components']}
    used = EXACT | set(LATER) | {'ShengNovatekTouch', 'DarwinBoot', 'ArmDTPlatform'}
    need(used <= selected and selected.isdisjoint(set(SUBSTITUTES) | EMBEDDED), 'device selections differ')
    need('install' not in board['payload'] and not board['payload']['runtime']['appsync']
         and not board['payload']['runtime']['apple_auth_compat'],
         'unexpected install or account override')
    order = [Path(p).name for p in report['patch_order']]
    rules = [Path(s).name for s in (HERE/DUAL/'series').read_text().splitlines()
             if s.strip() and not s.startswith('#')]
    need(rules == order[-len(rules):], 'wrong device patch order')
    modules = {e['name']: e for e in report['modules'] if e['kind'] == 'driver'}
    device_pins = {line.split('\t')[1]: line.split()[1]
                   for line in git(HERE, 'ls-files', '--stage', 'drivers').splitlines()
                   if line.startswith('160000 ')}
    rows, totals, drivers, patches = [], Counter(), set(), set()
    for raw in git(fx, 'ls-tree', '-r', '--full-tree', 'HEAD').splitlines():
        left, src = raw.split('\t')
        mode, kind, sha = left.split()
        if kind == 'commit':
            name = Path(src).name
            drivers.add(name)
            if name in EMBEDDED:
                where = HERE / src
                need(device_pins.get(src) == sha and (where / 'SensorsSsc.c').is_file(),
                     'wrong embedded client ' + name)
                need(git(where, 'rev-parse', 'HEAD') == sha and not
                     git(where, 'status', '--porcelain', '--untracked-files=no'),
                     'modified embedded client ' + name)
                how, dst = 'same-pin', name + '@' + sha
            elif name in SUBSTITUTES:
                how, dst = SUBSTITUTES[name]
            else:
                item = modules[name]
                where = opts.metal if name == 'NativeMetal' else Path(item['path'])
                revision = git(where, 'rev-parse', 'HEAD')
                if name in EXACT:
                    need(revision == sha, 'wrong shared pin ' + name)
                    how = 'same-pin'
                else:
                    need(revision.startswith(LATER[name]), 'wrong companion ' + name)
                    how = 'later-pin'
                if name != 'NativeMetal':
                    need(revision == item['revision'], 'status pin differs for ' + name)
                    if src in device_pins:
                        need(device_pins[src] == revision, 'staged gitlink differs for ' + name)
                    else:
                        need(git(opts.unixnu, 'rev-parse', 'HEAD:' + src) == revision,
                             'core gitlink differs for ' + name)
                dst = name + '@' + revision
        else:
            need(kind == 'blob' and mode in ('100644', '100755'), 'unexpected type')
            how, dst = target(src, inventory[src])
            if src.startswith('patches/xnu/fuxi-'):
                patches.add(Path(src).stem.removeprefix('fuxi-'))
                if how == 'included':
                    need(blob(fx/src) == sha, 'modified source ' + src)
                    matches_patch(opts.tree/'.cache/xnu-work', fx/src)
                if dst.startswith('patches/'):
                    need(Path(dst).name in rules, 'inactive board patch ' + dst)
            if src == 'patches/adreno740/cpu-table-replay.patch':
                need(blob(fx/src) == sha, 'modified Adreno patch')
                matches_patch(opts.unixnu/'drivers/Adreno740', fx/src)
            if how == 'same':
                need(blob(HERE/dst) == sha, 'source bytes differ ' + src)
        if how not in ('same-pin', 'later-pin'):
            need((HERE/dst).exists(), 'missing local anchor ' + dst)
        totals[how] += 1
        reviewed = dict(inventory[src], git_object=sha, resolution=how, local_reference=dst)
        rows.append('\t'.join(reviewed[field] for field in alignment.TOP_COLUMNS))
    need(drivers == EXACT | LATER.keys() | SUBSTITUTES.keys() | EMBEDDED and patches == PATCH.keys()
         and len(rows) == len(inventory), 'review scope changed')
    expected = '\t'.join(alignment.TOP_COLUMNS) + '\n' + '\n'.join(rows) + '\n'
    if opts.write:
        (HERE/REF).write_text(expected)
    need((HERE/REF).read_text() == expected, 'refresh coverage only after reviewing the change')
    print('PASS', len(rows), 'paths,', len(drivers), 'gitlinks,', len(children), 'driver files,',
          len(patches), 'XNU patches,',
          len(selected), 'selected components,', len(order), 'ordered patches')
    print(json.dumps(dict(totals), sort_keys=True))


if __name__ == '__main__':
    main()
