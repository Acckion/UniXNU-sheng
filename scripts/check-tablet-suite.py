#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run offline sheng regressions. No device transport, installation or account data."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

DEVICE = Path(__file__).resolve().parents[1]
HOST = """sheng-dp sheng-dp-pipe sheng-sleep backlight-curve
          audio-client audio-command audio-enhancement audio-lifecycle audio-mic audio-stock audio-stream
          audioreach battery charge-thermal display-standby gpu-dcvs-policy keyboard-cover keyboard-link
          keyboard-service keyboard-trace panel-power power-policy qrtr qsh-als stock-build stock-import
          thermal-level thermal-policy touch-diag-export
          touch touch-lid touch-wake wifi-awdl wifi-link wifi-log-export wifi-scan wifi-scan-policy wifi-scan-result"""
BOARD = """boot-watchdog-policy wcn-power wifi-association tablet-awdl tablet-network tablet-battery
           tablet-governors tablet-input tablet-sensors"""


def cases(a):
    """Ordered command list shared by discovery and execution."""
    os_args = () if a.host_only else ('--os-root', a.os_root)
    xnu_args = ('--xnu-work', a.xnu_work) if a.xnu_work else ()
    tests = [('scripts/host/check-' + name + '-host.py',) for name in HOST.split()]
    tests.extend(('scripts/checks/check-' + name + '.py',) for name in BOARD.split())
    tests += [
        ('scripts/host/check-cpufreq-snapshot-host.py', '--interaction'),
        ('scripts/check-sheng-motion.py',),
        ('scripts/read-sheng-motion.py', '--self-test'),
        ('tests/tablet-bluetooth/replay.py',),
        ('tests/tablet-bluetooth/bootlog.py',),
        ('tests/tablet-usb/replay.py',),
        ('tests/brightness/test_restore.py',),
        ('tests/brightness/test_packaging.py',),
        ('tests/tablet-display/replay.py', a.tree),
        ('tests/tablet-audio/replay.py', a.tree),
    ]
    tests.extend((p.relative_to(DEVICE).as_posix(),) for p in sorted((DEVICE / "tests/dual").glob("test_*.py")))
    tests += [
        ('scripts/checks/check-sheng-dual-ufs.py', '--sanitize'),
        ('scripts/checks/check-sheng-early-ufs.py',),
        ('scripts/checks/check-tablet-clock.py', '--tree', a.tree, *xnu_args),
        ('scripts/checks/check-tablet-io.py', '--unixnu', a.unixnu),
        ('scripts/checks/check-tablet-spans.py', '--tree', a.tree),
        ('tests/tablet-gpu/staged_submit.py', a.tree),
        ('tests/workspace/test_inputs.py',),
        ('tests/workspace/test_layout.py',),
        ('tests/workspace/test_fuxi_alignment.py',),
        ('scripts/fuxi/alignment.py', '--metal', a.metal),
        ('tests/workspace/test_display_codegen.py',),
        ('tests/tablet-gpu/test_profiles.py',),
        ('tests/tablet-gpu/expand_profiles.py', '--tree', a.tree, '--metal', a.metal),
        ('scripts/checks/check-tablet-gpu.py', '--unixnu', a.unixnu, '--tree', a.tree, '--fuxi', a.fuxi, '--pm4'),
        ('scripts/tablet-graphics/check.py', '--native-metal', a.metal, '--unixnu', a.unixnu,
         '--fuxi', a.fuxi, *os_args),
        ('scripts/host/test-a740-single-tile.py', a.metal),
        ('scripts/tablet-selfcheck/build.py', '--test', '--out', a.out/'selfcheck' if a.out else None),
    ]
    if len(set(test[0] for test in tests)) != len(tests):
        raise ValueError("duplicate suite command")
    return tests


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('unixnu', 'tree', 'fuxi', 'metal', 'out', 'xnu-work'):
        parser.add_argument('--' + key, type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--os-root', type=Path, help='inspect resources in an already available OS directory')
    mode.add_argument('--host-only', action='store_true', help='explicitly skip the OS resource inspection')
    parser.add_argument('--list', action='store_true', help='print selected checks without executing them')
    parser.add_argument('--only', action='append', metavar='CHECK', help='exact path or unique filename, repeatable')
    a = parser.parse_args()
    all_tests = cases(a)
    paths = {file for file, *_ in all_tests}
    names = [Path(file).name for file in paths]
    bad = {name for name in a.only or () if name not in paths and names.count(name) != 1}
    if bad:
        parser.error("unknown or ambiguous checks: " + ", ".join(sorted(bad)))
    tests = [test for test in all_tests if not a.only or test[0] in a.only or Path(test[0]).name in a.only]
    for file, *_ in tests:
        if not (DEVICE / file).is_file():
            parser.error("missing check: " + file)
    if a.list:
        for file, *_ in tests:
            print(file)
        return
    if not (a.host_only or a.os_root):
        parser.error("provide --os-root or choose --host-only")
    needs_tree = any(file.endswith('/check-touch-host.py') for file, *_ in tests)
    if not a.out or (needs_tree and not a.tree) or any(value is None for _, *args in tests for value in args):
        parser.error("provide --out and the selected checks' --unixnu, --tree, --fuxi and --metal inputs")
    out = a.out.resolve()
    if out.is_relative_to(DEVICE) or out.exists():
        parser.error('select a new log directory outside the source checkout')
    if a.host_only:
        print("Host-only run. OS resource inspection omitted.", flush=True)
    out.mkdir(mode=0o700, parents=True)
    results = {}
    for file, *args in tests:
        # The stock touch harness resolves the SoC kit, SPI source and real
        # Novatek image relative to the fully assembled tree.
        path = (a.tree.resolve() if file == 'scripts/host/check-touch-host.py' else DEVICE) / file
        if path != DEVICE / file and path.read_bytes() != (DEVICE / file).read_bytes():
            raise ValueError('touch harness differs from the checkout')
        dest = out / (file.replace('/', '-') + '.log')
        command = [sys.executable, '-B', path, *(x.resolve(strict=False) if isinstance(x, Path) else x for x in args)]
        if file.startswith("tests/dual/"):
            command = [sys.executable, "-B", path.parent / "run_offline.py", "--only", path.name]
        start = time.monotonic()
        with dest.open('xb') as stream:
            status = subprocess.run(command, cwd=DEVICE, stdout=stream, stderr=subprocess.STDOUT,
                                    env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1')).returncode
        results[file] = dict(code=status, seconds=round(time.monotonic() - start, 2))
        print('PASS' if status == 0 else 'FAIL', file, flush=True)
        (out/'host.json').write_text(json.dumps(results, indent=2) + '\n')
    failed = [name for name, result in results.items() if result['code']]
    print(len(tests) - len(failed), 'of', len(tests), 'host test commands passed')
    if failed:
        raise SystemExit('Inspect individual logs for ' + ', '.join(failed))


if __name__ == '__main__':
    main()
