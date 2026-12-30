#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the sheng transport and the pinned QSH implementation offline."""
import os
import plistlib
from pathlib import Path
import shlex
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
QSH = ROOT / 'drivers/QcomQshSensors'
BOARD = ROOT / 'package'
TESTS = ROOT / 'tests/tablet-sensors'
CORE = ('SensorsCore', 'SensorsCompass', 'SensorsHid', 'SensorsFixed', 'SensorsPb',
        'SensorsOrient', 'SensorsSsc', 'FuxiSensorsHidLog')


def main():
    if not (QSH / 'SensorsCore.c').is_file():
        raise SystemExit('Initialize the drivers/QcomQshSensors submodule at the recorded revision.')
    flags = shlex.split(os.environ.get('CC', 'clang')) + [
        '-std=c11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
        '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
        '-I', BOARD, '-I', QSH,
    ]
    with tempfile.TemporaryDirectory() as out:
        display = Path(out) / 'display-default'
        subprocess.run([*flags, '-std=gnu11', '-Wno-unused-parameter',
                        TESTS / 'display-default.c', '-o', display], check=True)
        settings = plistlib.loads(subprocess.check_output([display], cwd=out, timeout=10))
        if set(settings) != {'CAEnableMedina'} or settings['CAEnableMedina'] is not False:
            raise ValueError('unexpected tablet display plist')
        print('PASS RF01N display default, repeat boot, failed staging and preservation')
        route = plistlib.loads(subprocess.check_output([display, '--audio'], cwd=out, timeout=10))
        if route != {'ProductIDOverride': 8010} or type(route['ProductIDOverride']) is not int:
            raise ValueError('unexpected VirtualAudio configuration')
        print('PASS RF01N route default, collisions, interrupted writes and exact removal')
        for name in ('motion', 'motion-geometry'):
            exe = Path(out) / name
            board = [BOARD / 'ShengMotion.c', BOARD / 'QcomQrtr.c'] if name == 'motion' else []
            units = CORE if board else ('SensorsCompass', 'SensorsFixed')
            subprocess.run([*flags, TESTS / (name + '.c'), *board,
                            *(QSH / (unit + '.c') for unit in units),
                            '-o', exe, '-lm'], check=True)
            subprocess.run([exe], check=True)
            if name == 'motion':
                for mode in ('--retry', '--attach', '--wire'):
                    subprocess.run([exe, mode], check=True)


if __name__ == '__main__':
    main()
