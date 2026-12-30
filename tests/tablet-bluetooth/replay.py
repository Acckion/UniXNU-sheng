#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the actual pinned H4 parser and the sheng scan adapter on a host."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
from sheng.sheng_tablet_bluetooth import adapt

bt = Path(os.environ.get('QCA_BLUETOOTH_DIR') or ROOT / 'drivers/QcaBluetooth')
with tempfile.TemporaryDirectory(prefix='sheng-bt-') as d:
    folder = Path(d)
    core = adapt(bt, folder, ROOT / 'package/ShengBluetoothScan.h')
    for test in (Path(__file__).with_name('scan.c'), bt / 'tests/coex_test.c'):
        output = folder / test.stem
        cc = ['clang', '-std=c11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
              '-Wno-unused-parameter', '-Wno-sign-compare', '-fsanitize=address,undefined',
              '-fno-omit-frame-pointer', '-I' + str(folder)]
        cc += ['-I' + str(bt / sub) for sub in ('include', 'src', 'shim', 'out/linux')]
        subprocess.run([*cc, core, test, '-o', output], check=True)
        subprocess.run([output], check=True, env=dict(os.environ, UBSAN_OPTIONS='halt_on_error=1'))
