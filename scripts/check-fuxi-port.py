#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Reconcile the full Xiaomi 13 source inventory with the sheng J820AP target.

No downloads. Do not use a file count to infer feature parity. Unchanged code,
hardware substitutions, disabled features and tests remain separate in the index.
"""
from pathlib import Path
from collections import Counter
import argparse
import hashlib
import json
import subprocess

HERE = Path(__file__).resolve().parents[1]
SRC = '6f0cb0da31890bd6b0b8b56804c2adaed4c3002c'
TREE = 'a561c6e11bbc1c3d1843e4c6bfbb1e89d14c32c3'
CORE = 'e839161d2405ef2fcb4bea26ba72e6203aabc1bf'
METAL = '19d7e705ad716b3659908a7bc2eb7536de0b65e0'
REF = 'docs/fuxi-files.tsv'
DUAL = 'patches/ipados27-dual/'
XNU = 'patches/xnu-12377/'
EXACT = set('ArmCpu AppleKeyStoreState NativeIOA2Audio Ath12kWifi QcaBluetooth QcomDwc3 '
            'QcomIris ShengHidInput ShengUfs'.split())
LATER = {'Adreno740': '9bf91609', 'GopFramebuffer': '526b52c1', 'NativeMetal': METAL}
# RF01 links portable QSH clients from the device submodule through the
# display/HID build. It must not also enable the phone's full DSP component.
EMBEDDED = {'QcomQshSensors'}
SUBSTITUTES = {
    'AppleAuthStore': ('partial', 'docs/rf02l-store.md'),
    'FuxiCamera': ('unavailable', 'package/CameraProbe.cpp'),
    'FuxiFtsTouch': ('tablet', 'drivers/ShengNovatekTouch'),
    'QcomCs35l41Audio': ('tablet', 'package/AudioProbe.cpp'),
    'QcomDsiDcsDisplay': ('tablet', 'package/LegacyDisplayProbe.cpp'),
    'QcomPmicFlash': ('unavailable', 'docs/fuxi-port.md'),
    'QcomPmicHaptics': ('unavailable', 'docs/fuxi-port.md'),
    'QcomSdx70Baseband': ('phone-only', 'dts/sheng.dts'),
}
# The reference's 30 XNU diffs. Source equivalence and reverse-applicability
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
    'csops-entitlements-teamid': ('included', 'scripts/check-fuxi-port.py'),
    'vm-apple-protect-decrypt-err': ('included', 'scripts/check-fuxi-port.py'),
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
    'vt-kobj-grant': ('excluded', 'scripts/check-tablet-io.py'),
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
           'upstream-patches/AppleAuthStore-fuxi-prefs.patch', 'package/fuxi-sh.m'}


def need(value, error):
    if not value:
        raise ValueError(error)


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], text=True).strip()


def blob(path):
    raw = path.read_bytes()
    return hashlib.sha1(f'blob {len(raw)}\0'.encode() + raw, usedforsecurity=False).hexdigest()


def target(path, sha):
    p = Path(path)
    if path in REFUSED:
        return 'excluded', 'docs/fuxi-port.md'
    if path.startswith('patches/xnu/fuxi-'):
        return PATCH[p.stem.removeprefix('fuxi-')]
    if path == 'patches/adreno740/cpu-table-replay.patch':
        return 'included', 'scripts/check-tablet-gpu.py'
    if path == 'patches/darwinboot/01-entry-poc-clean.patch':
        return 'tablet', 'tools/dual-menu/menu.py'
    if path in SAME_FILE:
        return 'same', SAME_FILE[path]
    if path.startswith(('package/', 'scripts/')) and (HERE/path).is_file() and blob(HERE/path) == sha:
        return 'same', path
    if path == 'LICENSE':
        return 'same', 'LICENSE'
    if path.startswith('evidence/'):
        return 'phone-evidence', 'porting.toml'
    if path.startswith('tools/FuxiAssistant/'):
        return 'excluded', 'docs/fuxi-port.md'
    if path.startswith('package/'):
        name = path[8:]
        if name in BOARD:
            return 'tablet', BOARD[name]
        if name == 'SoftwareAesProbe.cpp':
            return 'adapted', 'package/SoftwareAES/SoftwareAesProbe.cpp'
        if name == 'ModemProbe.cpp':
            return 'phone-only', 'dts/sheng.dts'
        if name == 'fuxi-logdump.m':
            return 'partial', 'package/BootDiagExport.c'
        if 'selfcheck' in name:
            return 'adapted', 'scripts/tablet-selfcheck/sheng-selfcheck.m'
        if name.startswith('tests/'):
            return 'test-source', path if (HERE/path).is_file() else 'docs/fuxi-port.md'
        if name == '.gitkeep':
            return 'metadata', 'board.toml'
        if 'Camera' in name:
            return 'unavailable', 'package/CameraProbe.cpp'
        if name in {'CpuFreqProbe.cpp', 'GpuDcvsPolicy.h', 'GpuPowerProbe.cpp', 'WifiNet.cpp',
                    'WifiProbe.cpp', 'WifiAwdl.cpp', 'BootWatchdogPolicy.c', 'ShengBattery.cpp'}:
            return 'adapted', path
        need((HERE/path).is_file(), 'no board disposition for ' + path)
        return 'tablet', path
    if path.startswith('scripts/'):
        if p.name == 'build-fuxi-runtime.py':
            return 'partial', 'scripts/fuxi/metal.py'
        if p.name == 'prepare-fuxi-data-seed.py':
            return 'partial', 'scripts/fuxi/store_seed.py'
        if 'v57' in path or 'camera' in path or '/policies/' in path:
            return 'phone-only', 'board.toml'
        if 'firmware' in path:
            return 'tablet', 'proprietary-files.txt'
        if 'gpu' in path or 'gmu' in path or 'adreno' in path:
            return 'tablet', 'scripts/check-tablet-gpu.py'
        if 'root' in path or 'data-seed' in path:
            return 'tablet', 'scripts/pack-sheng-dual.py'
        if 'usb' in path or 'uvc' in path or 'iris' in path:
            return 'tablet', 'scripts/check-tablet-io.py'
        if 'display' in path or 'touch' in path:
            return 'tablet', 'scripts/build-gop-legacy-display-27.py'
        return 'tablet', path if (HERE/path).is_file() else 'board.toml'
    if path.startswith('firmware/') or path == 'proprietary-files.txt':
        return 'tablet', 'proprietary-files.txt'
    if path.startswith('dts/'):
        return 'tablet', 'dts/sheng.dts'
    if path.startswith(('configs/', 'os-profiles/', 'patches/')) or path == 'board.toml':
        return 'tablet', 'board.toml'
    return 'metadata', 'docs/fuxi-port.md'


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
    need(git(fx, 'rev-parse', 'HEAD') == SRC and git(fx, 'rev-parse', 'HEAD^{tree}') == TREE,
         'unreviewed reference revision')
    need(git(opts.unixnu, 'rev-parse', 'HEAD') == CORE, 'unexpected core')
    need(git(opts.metal, 'rev-parse', 'HEAD') == METAL, 'unexpected runtime driver')
    report = json.loads(opts.status.read_text())
    board = report['board']
    need(board['os']['name'] == 'ipados-27.0.1-24A446' and board['board']['name'] == 'sheng',
         'wrong device or OS')
    selected = {e['id'] for e in report['components']}
    used = EXACT | set(LATER) | {'ShengNovatekTouch', 'DarwinBoot', 'ArmDTPlatform'}
    need(used <= selected and selected.isdisjoint(set(SUBSTITUTES) | EMBEDDED), 'device selections differ')
    need('install' not in board['payload'] and not board['payload']['runtime']['appsync']
         and not board['payload']['runtime']['apple_auth_compat']
         and board['payload']['runtime'].get('apple_auth_store') == 'sheng-native-v1',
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
            how, dst = target(src, sha)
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
        rows.append('\t'.join([src, sha, how, dst]))
    need(drivers == EXACT | LATER.keys() | SUBSTITUTES.keys() | EMBEDDED and patches == PATCH.keys()
         and len(rows) == 291, 'review scope changed')
    expected = 'source\tgit_object\tresolution\tlocal_reference\n' + '\n'.join(rows) + '\n'
    if opts.write:
        (HERE/REF).write_text(expected)
    need((HERE/REF).read_text() == expected, 'refresh coverage only after reviewing the change')
    print('PASS', len(rows), 'paths,', len(drivers), 'gitlinks,', len(patches), 'XNU patches,',
          len(selected), 'selected components,', len(order), 'ordered patches')
    print(json.dumps(dict(totals), sort_keys=True))


if __name__ == '__main__':
    main()
